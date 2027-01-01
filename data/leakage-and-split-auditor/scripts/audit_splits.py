#!/usr/bin/env python3
"""Audit train/val/test CSV/TSV/JSONL splits for entity, batch, time, reverse-pair, and lineage leaks."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys
import tempfile
from collections import defaultdict
from itertools import combinations
from pathlib import Path
from typing import Any


def _load_rows(path: Path) -> list[dict[str, str]]:
    ext = path.suffix.lower()
    if ext == ".jsonl":
        rows: list[dict[str, str]] = []
        with path.open("r", encoding="utf-8-sig") as fh:
            for line in fh:
                s = line.strip()
                if not s:
                    continue
                obj = json.loads(s)
                if isinstance(obj, dict):
                    rows.append({str(k): "" if v is None else str(v) for k, v in obj.items()})
        return rows
    delim = "\t" if ext == ".tsv" else ","
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        return [{str(k): "" if v is None else str(v) for k, v in r.items()} for r in csv.DictReader(fh, delimiter=delim)]


def _parse_time(raw: str) -> tuple[int, Any] | None:
    s = raw.strip()
    if not s:
        return None
    try:
        return (0, float(s))
    except ValueError:
        pass
    for candidate in (s, s.replace("Z", "+00:00")):
        try:
            d = dt.datetime.fromisoformat(candidate)
            return (1, d.timestamp())
        except ValueError:
            pass
    try:
        d = dt.date.fromisoformat(s[:10])
        return (1, float(d.toordinal()))
    except ValueError:
        return None


def _split_csv_arg(val: str | None) -> list[str]:
    if not val:
        return []
    return [x.strip() for x in val.split(",") if x.strip()]


def _root_ancestor(node: str, parent_map: dict[str, str]) -> str:
    cur = node
    seen: set[str] = set()
    while cur in parent_map and parent_map[cur] and parent_map[cur] != cur:
        if cur in seen:
            break
        seen.add(cur)
        cur = parent_map[cur]
    return cur


def audit_splits(
    splits: dict[str, list[dict[str, str]]],
    *,
    id_col: str | None = None,
    entity_cols: list[str] | None = None,
    study_cols: list[str] | None = None,
    time_col: str | None = None,
    pair_cols: tuple[str, str] | None = None,
    lineage_col: str | None = None,
    parent_col: str | None = None,
    max_examples: int = 15,
) -> dict[str, Any]:
    entity_cols = entity_cols or []
    study_cols = study_cols or []
    names = [k for k in splits.keys() if splits[k]]
    findings: list[dict[str, Any]] = []

    def add_finding(check: str, severity: str, detail: str, count: int, examples: list[Any]) -> None:
        findings.append(
            {
                "check": check,
                "severity": severity,
                "count": count,
                "detail": detail,
                "examples": examples[:max_examples],
            }
        )

    # 1) Exact ID overlap
    if id_col:
        id_sets = {s: {r.get(id_col, "").strip() for r in splits[s] if r.get(id_col, "").strip()} for s in names}
        for a, b in combinations(names, 2):
            ov = sorted(id_sets[a] & id_sets[b])
            if ov:
                add_finding("id_overlap", "FAIL", f"{a} vs {b} share {len(ov)} exact '{id_col}' values", len(ov), ov)

    # 2) Entity / group overlap
    for col in entity_cols:
        sets = {s: {r.get(col, "").strip() for r in splits[s] if r.get(col, "").strip()} for s in names}
        for a, b in combinations(names, 2):
            ov = sorted(sets[a] & sets[b])
            if ov:
                add_finding(f"entity_overlap:{col}", "FAIL", f"{a} vs {b} share {len(ov)} '{col}' entities", len(ov), ov)

    # 3) Study / batch overlap
    for col in study_cols:
        sets = {s: {r.get(col, "").strip() for r in splits[s] if r.get(col, "").strip()} for s in names}
        for a, b in combinations(names, 2):
            ov = sorted(sets[a] & sets[b])
            if ov:
                add_finding(f"study_overlap:{col}", "WARN", f"{a} vs {b} share {len(ov)} '{col}' studies/batches", len(ov), ov)

    # 4) Temporal leakage (train should strictly precede val/test if chronological split)
    if time_col:
        parsed_by_split: dict[str, list[float]] = {}
        raw_by_split: dict[str, set[str]] = {}
        for s in names:
            vals = []
            raws = set()
            for r in splits[s]:
                rv = r.get(time_col, "").strip()
                if not rv:
                    continue
                raws.add(rv)
                p = _parse_time(rv)
                if p is not None:
                    vals.append(p[1])
            parsed_by_split[s] = vals
            raw_by_split[s] = raws
        for a, b in combinations(names, 2):
            exact_ov = sorted(raw_by_split[a] & raw_by_split[b])
            if exact_ov:
                add_finding(f"time_exact_overlap:{time_col}", "WARN", f"{a} vs {b} share {len(exact_ov)} exact timestamps", len(exact_ov), exact_ov)
        if "train" in parsed_by_split and parsed_by_split["train"]:
            tr_max = max(parsed_by_split["train"])
            for hold in ("val", "test"):
                if hold in parsed_by_split and parsed_by_split[hold]:
                    ho_min = min(parsed_by_split[hold])
                    if tr_max >= ho_min:
                        n_leak = sum(1 for v in parsed_by_split["train"] if v >= ho_min)
                        add_finding(
                            f"temporal_inversion:train_vs_{hold}",
                            "FAIL",
                            f"train max({time_col}) >= {hold} min({time_col}) ({n_leak} train rows at/after {hold} start)",
                            n_leak,
                            [f"train_max={tr_max}", f"{hold}_min={ho_min}"],
                        )

    # 5) Bidirectional pair pseudo-replication (a,b) vs (b,a)
    pair_summary: dict[str, Any] | None = None
    if pair_cols:
        ca, cb = pair_cols
        directed_by_split: dict[str, set[tuple[str, str]]] = {}
        canon_by_split: dict[str, set[tuple[str, str]]] = {}
        total_rows = 0
        total_canon: set[tuple[str, str]] = set()
        for s in names:
            dset: set[tuple[str, str]] = set()
            cset: set[tuple[str, str]] = set()
            within_rev: list[str] = []
            for r in splits[s]:
                va = r.get(ca, "").strip()
                vb = r.get(cb, "").strip()
                if not va or not vb:
                    continue
                total_rows += 1
                pair = (va, vb)
                rev = (vb, va)
                if rev in dset and va != vb:
                    within_rev.append(f"{va}<->{vb}")
                dset.add(pair)
                canon = (va, vb) if va <= vb else (vb, va)
                cset.add(canon)
                total_canon.add(canon)
            directed_by_split[s] = dset
            canon_by_split[s] = cset
            if within_rev:
                uniq_rev = sorted(set(within_rev))
                add_finding(
                    f"reverse_pair_within:{s}",
                    "WARN",
                    f"{s} contains {len(uniq_rev)} bidirectional pairs (a,b) and (b,a) — pseudo-replication risk",
                    len(uniq_rev),
                    uniq_rev,
                )
        for a, b in combinations(names, 2):
            cross_exact = sorted(directed_by_split[a] & directed_by_split[b])
            if cross_exact:
                add_finding(
                    f"pair_exact_overlap:{a}_vs_{b}",
                    "FAIL",
                    f"{a} vs {b} share {len(cross_exact)} identical directed pairs",
                    len(cross_exact),
                    [f"({x},{y})" for x, y in cross_exact],
                )
            cross_canon = sorted(canon_by_split[a] & canon_by_split[b])
            rev_only = [p for p in cross_canon if p not in set(cross_exact) and (p[1], p[0]) not in set(cross_exact)]
            if rev_only:
                add_finding(
                    f"reverse_pair_cross:{a}_vs_{b}",
                    "FAIL",
                    f"{a} vs {b} share {len(rev_only)} reversed pairs (a,b) in one and (b,a) in the other",
                    len(rev_only),
                    [f"{x}<->{y}" for x, y in rev_only],
                )
        pair_summary = {"directed_rows": total_rows, "unique_undirected_pairs": len(total_canon)}

    # 6) Derivative lineage leaks (explicit lineage_col and/or parent_col -> root chaining)
    if lineage_col:
        l_sets = {s: {r.get(lineage_col, "").strip() for r in splits[s] if r.get(lineage_col, "").strip()} for s in names}
        for a, b in combinations(names, 2):
            ov = sorted(l_sets[a] & l_sets[b])
            if ov:
                add_finding(f"lineage_overlap:{lineage_col}", "FAIL", f"{a} vs {b} share {len(ov)} '{lineage_col}' lineages", len(ov), ov)

    if parent_col and id_col:
        parent_map: dict[str, str] = {}
        for s in names:
            for r in splits[s]:
                rid = r.get(id_col, "").strip()
                pid = r.get(parent_col, "").strip()
                if rid and pid:
                    parent_map[rid] = pid
        roots_by_split: dict[str, dict[str, list[str]]] = {s: defaultdict(list) for s in names}
        for s in names:
            for r in splits[s]:
                rid = r.get(id_col, "").strip()
                if not rid:
                    continue
                root = _root_ancestor(rid, parent_map)
                roots_by_split[s][root].append(rid)
        for a, b in combinations(names, 2):
            ov = sorted(set(roots_by_split[a].keys()) & set(roots_by_split[b].keys()))
            if ov:
                ex = [f"root={rt} ({a}:{roots_by_split[a][rt][:2]} vs {b}:{roots_by_split[b][rt][:2]})" for rt in ov[:max_examples]]
                add_finding(f"derivative_ancestor_leak:{parent_col}", "FAIL", f"{a} vs {b} share {len(ov)} derivative root ancestors", len(ov), ex)

    n_fail = sum(1 for f in findings if f["severity"] == "FAIL")
    n_warn = sum(1 for f in findings if f["severity"] == "WARN")
    overall = "FAIL" if n_fail else ("WARN" if n_warn else "PASS")

    return {
        "overall_status": overall,
        "split_counts": {s: len(splits[s]) for s in names},
        "pair_summary": pair_summary,
        "summary": {"fail": n_fail, "warn": n_warn, "total_findings": len(findings)},
        "findings": findings,
    }


def _print_report(rep: dict[str, Any]) -> None:
    print(f"=== Split Leakage Audit: {rep['overall_status']} ===")
    print("Splits:", ", ".join(f"{k}={v}" for k, v in rep["split_counts"].items()))
    if rep["pair_summary"]:
        ps = rep["pair_summary"]
        print(f"Pairs: directed_rows={ps['directed_rows']} unique_undirected={ps['unique_undirected_pairs']}")
    if not rep["findings"]:
        print("No leaks or pseudo-replication warnings detected.")
        return
    for f in rep["findings"]:
        print(f"[{f['severity']}] {f['check']} (n={f['count']}): {f['detail']}")
        if f["examples"]:
            print("  examples:", ", ".join(str(x) for x in f["examples"][:6]))


def _run_demo() -> tuple[dict[str, list[dict[str, str]]], dict[str, Any]]:
    with tempfile.TemporaryDirectory(prefix="split_audit_demo_") as tmp:
        d = Path(tmp)
        (d / "train.csv").write_text(
            "id,parent_id,entity,study,time,node_a,node_b,lineage\n"
            "r1,,E1,S1,2026-01-01,A,B,L1\n"
            "r2,,E2,S1,2026-01-02,B,A,L2\n"
            "r3,r1,E3,S2,2026-01-15,C,D,L1\n",
            encoding="utf-8",
            newline="\n",
        )
        (d / "val.csv").write_text(
            "id,parent_id,entity,study,time,node_a,node_b,lineage\n"
            "r4,r3,E4,S2,2026-01-10,D,C,L3\n"
            "r5,,E2,S3,2026-01-12,X,Y,L4\n",
            encoding="utf-8",
            newline="\n",
        )
        (d / "test.csv").write_text(
            "id,parent_id,entity,study,time,node_a,node_b,lineage\n"
            "r6,,E5,S4,2026-02-01,M,N,L1\n",
            encoding="utf-8",
            newline="\n",
        )
        splits = {
            "train": _load_rows(d / "train.csv"),
            "val": _load_rows(d / "val.csv"),
            "test": _load_rows(d / "test.csv"),
        }
    rep = audit_splits(
        splits,
        id_col="id",
        entity_cols=["entity"],
        study_cols=["study"],
        time_col="time",
        pair_cols=("node_a", "node_b"),
        lineage_col="lineage",
        parent_col="parent_id",
    )
    return splits, rep


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Audit train/val/test CSV/TSV/JSONL splits for leakage and pseudo-replication.")
    p.add_argument("--demo", action="store_true", help="Run synthetic leak demo showcasing all detectors.")
    p.add_argument("--train", help="Train split file (.csv/.tsv/.jsonl).")
    p.add_argument("--val", help="Val split file (.csv/.tsv/.jsonl).")
    p.add_argument("--test", help="Test split file (.csv/.tsv/.jsonl).")
    p.add_argument("--single", help="Single table containing a split column.")
    p.add_argument("--split-col", default="split", help="Split column name when using --single.")
    p.add_argument("--id-col", default=None, help="Sample/row ID column.")
    p.add_argument("--entity-cols", default=None, help="Comma-separated entity/group columns.")
    p.add_argument("--study-cols", default=None, help="Comma-separated study/batch columns.")
    p.add_argument("--time-col", default=None, help="Timestamp/date column for temporal leakage check.")
    p.add_argument("--pair-cols", default=None, help="Two comma-separated columns for bidirectional pair check (colA,colB).")
    p.add_argument("--lineage-col", default=None, help="Explicit lineage/family/source column.")
    p.add_argument("--parent-col", default=None, help="Parent row ID column (requires --id-col) for ancestor chaining.")
    p.add_argument("--max-examples", type=int, default=15, help="Max overlapping examples per finding.")
    p.add_argument("--json-out", default=None, help="Optional JSON report output path.")
    p.add_argument("--fail-on-error", action="store_true", help="Exit with code 1 when any FAIL finding occurs.")
    return p


def main() -> int:
    args = build_arg_parser().parse_args()
    if args.demo:
        _, rep = _run_demo()
    else:
        splits: dict[str, list[dict[str, str]]] = {}
        if args.single:
            sp = Path(args.single)
            if not sp.exists():
                print(f"[ERROR] File not found: {sp}", file=sys.stderr)
                return 2
            for row in _load_rows(sp):
                tag = row.get(args.split_col, "").strip() or "<missing>"
                splits.setdefault(tag, []).append(row)
        else:
            for name, p_str in (("train", args.train), ("val", args.val), ("test", args.test)):
                if p_str:
                    p = Path(p_str)
                    if not p.exists():
                        print(f"[ERROR] File not found: {p}", file=sys.stderr)
                        return 2
                    splits[name] = _load_rows(p)
        if len(splits) < 2 and not args.pair_cols:
            print("[ERROR] Provide at least two splits (--train/--val/--test or --single) or --pair-cols.", file=sys.stderr)
            return 2
        pair_cols: tuple[str, str] | None = None
        if args.pair_cols:
            parts = _split_csv_arg(args.pair_cols)
            if len(parts) != 2:
                print("[ERROR] --pair-cols must be exactly two comma-separated column names.", file=sys.stderr)
                return 2
            pair_cols = (parts[0], parts[1])

        rep = audit_splits(
            splits,
            id_col=args.id_col,
            entity_cols=_split_csv_arg(args.entity_cols),
            study_cols=_split_csv_arg(args.study_cols),
            time_col=args.time_col,
            pair_cols=pair_cols,
            lineage_col=args.lineage_col,
            parent_col=args.parent_col,
            max_examples=args.max_examples,
        )

    _print_report(rep)
    if args.json_out:
        out = Path(args.json_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    if args.fail_on_error and rep["overall_status"] == "FAIL":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
