#!/usr/bin/env python3
"""Maintain a generic append-only experiment lineage ledger (history.jsonl + DIRECTIONS.md)."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from decimal import Decimal
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.parse import quote, urlsplit

SCOPES = ("local", "official", "external")
STATUSES = ("scored", "unrun", "failed", "identical_output", "cancelled")
STATUS_LABELS = {
    "scored": "scored",
    "unrun": "unrun",
    "failed": "failed",
    "identical_output": "identical_output",
    "cancelled": "cancelled",
}
ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]*$")


def fail(msg: str) -> None:
    raise ValueError(msg)


def is_number(val: object) -> bool:
    return type(val) in (int, float) and math.isfinite(val)


def dec(val: int | float) -> Decimal:
    return Decimal(str(val))


def esc_md(val: object) -> str:
    return str(val).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("|", "\\|").replace("\n", " ")


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows: list[dict] = []
    for lineno, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except ValueError as exc:
            fail(f"{path}:{lineno}: invalid JSON: {exc}")
        if not isinstance(obj, dict):
            fail(f"{path}:{lineno}: record must be a JSON object")
        rows.append(obj)
    return rows


def check_evidence_ref(ref: str, project: Path | None) -> str:
    if ref.startswith("source:"):
        return ref
    if ref.startswith("https://") or ref.startswith("http://"):
        if not urlsplit(ref).netloc:
            fail(f"Invalid URL evidence_ref: {ref}")
        return ref
    raw_path, _, _ = ref.partition("#")
    if not raw_path or "\\" in raw_path:
        fail(f"Invalid evidence_ref path (use POSIX relative path): {ref}")
    p = Path(raw_path)
    if p.is_absolute() or ".." in p.parts:
        fail(f"evidence_ref must not escape project root: {ref}")
    if project is not None:
        resolved = (project / raw_path).resolve()
        root = project.resolve()
        if not resolved.is_relative_to(root) or not resolved.is_file():
            fail(f"evidence_ref not found under project root: {ref}")
    return ref


def validate_ledger(rows: list[dict], project: Path | None = None) -> dict[str, dict]:
    by_id: dict[str, dict] = {}
    for idx, row in enumerate(rows, 1):
        ident = row.get("id")
        if not isinstance(ident, str) or not ID_RE.match(ident):
            fail(f"Row {idx}: invalid or missing id")
        if ident in by_id:
            fail(f"Duplicate id: {ident}")
        by_id[ident] = row

        for field in ("direction", "change"):
            val = row.get(field)
            if not isinstance(val, str) or not val.strip():
                fail(f"{ident}: missing non-empty '{field}'")

        status = row.get("status")
        if status not in STATUSES:
            fail(f"{ident}: invalid status '{status}', expected one of {STATUSES}")

        parent_id = row.get("parent_id")
        if parent_id is not None and (not isinstance(parent_id, str) or parent_id == ident):
            fail(f"{ident}: invalid parent_id '{parent_id}'")

        refs = row.get("evidence_refs", [])
        if not isinstance(refs, list) or not all(isinstance(r, str) and r.strip() for r in refs):
            fail(f"{ident}: evidence_refs must be a list of non-empty strings")
        for ref in refs:
            check_evidence_ref(ref, project)

        metrics = row.get("metrics") or {}
        if not isinstance(metrics, dict):
            fail(f"{ident}: metrics must be a dict keyed by scope {SCOPES}")
        unknown_scopes = set(metrics) - set(SCOPES)
        if unknown_scopes:
            fail(f"{ident}: unknown metric scope(s): {sorted(unknown_scopes)}")

        protocols = row.get("protocols") or {}
        if not isinstance(protocols, dict) or set(protocols) - set(SCOPES):
            fail(f"{ident}: protocols must be a dict keyed by scope {SCOPES}")
        for scope, proto in protocols.items():
            if not isinstance(proto, str) or not proto.strip():
                fail(f"{ident}: protocols[{scope}] must be a non-empty string")

        numeric_count = 0
        for scope, bucket in metrics.items():
            if not isinstance(bucket, dict):
                fail(f"{ident}: metrics.{scope} must be a dict")
            for k, v in bucket.items():
                if not isinstance(k, str) or not k.strip():
                    fail(f"{ident}: empty metric name in scope '{scope}'")
                if v is None:
                    continue
                if not is_number(v):
                    fail(f"{ident}: metrics.{scope}.{k} must be finite number or null")
                numeric_count += 1

        if status == "scored" and numeric_count == 0:
            fail(f"{ident}: status 'scored' requires at least one numeric metric")
        if status in ("unrun", "failed", "cancelled") and numeric_count > 0:
            fail(f"{ident}: status '{status}' must not carry numeric metrics")

    # Cross-record references and cycle detection.
    for ident, row in by_id.items():
        pid = row.get("parent_id")
        if pid is not None and pid not in by_id:
            fail(f"{ident}: parent_id '{pid}' not found in ledger")
        same_as = row.get("same_as")
        if row["status"] == "identical_output":
            if same_as is not None:
                if same_as == ident or same_as not in by_id:
                    fail(f"{ident}: invalid same_as '{same_as}'")
                anchor_metrics = by_id[same_as].get("metrics") or {}
                child_metrics = row.get("metrics") or {}
                for scope in set(anchor_metrics) & set(child_metrics):
                    for key in set(anchor_metrics[scope]) & set(child_metrics[scope]):
                        av, cv = anchor_metrics[scope][key], child_metrics[scope][key]
                        if av is not None and cv is not None and dec(av) != dec(cv):
                            fail(f"{ident}: identical_output metric mismatch vs {same_as} at {scope}.{key}")
            elif not row.get("evidence_refs"):
                fail(f"{ident}: identical_output requires same_as or evidence_refs proving equality")
        elif same_as is not None and same_as not in by_id:
            fail(f"{ident}: same_as '{same_as}' not found in ledger")

    for ident in by_id:
        seen: set[str] = set()
        cur: str | None = ident
        while cur is not None:
            if cur in seen:
                fail(f"Cycle detected involving id '{cur}'")
            seen.add(cur)
            cur = by_id[cur].get("parent_id")

    return by_id


def compute_deltas(row: dict, by_id: dict[str, dict]) -> dict[str, dict[str, str]]:
    """Compute child - parent deltas strictly within matching scope and protocol."""
    pid = row.get("parent_id")
    if not pid or pid not in by_id:
        return {}
    parent = by_id[pid]
    p_metrics = parent.get("metrics") or {}
    c_metrics = row.get("metrics") or {}
    p_proto = parent.get("protocols") or {}
    c_proto = row.get("protocols") or {}
    out: dict[str, dict[str, str]] = {}
    for scope in SCOPES:
        if scope not in p_metrics or scope not in c_metrics:
            continue
        if scope in p_proto and scope in c_proto and p_proto[scope] != c_proto[scope]:
            continue
        diffs: dict[str, str] = {}
        for metric, cv in c_metrics[scope].items():
            pv = p_metrics[scope].get(metric)
            if cv is not None and pv is not None:
                delta = dec(cv) - dec(pv)
                sign = "+" if delta >= 0 else ""
                diffs[metric] = f"{sign}{delta}"
        if diffs:
            out[scope] = diffs
    return out


def format_metrics(metrics: dict, scope_filter: str | None = None) -> str:
    parts = []
    for scope in SCOPES:
        if scope_filter and scope != scope_filter:
            continue
        bucket = metrics.get(scope)
        if not bucket:
            continue
        kv = ", ".join(f"{esc_md(k)}={v}" for k, v in sorted(bucket.items()) if v is not None)
        if kv:
            parts.append(f"`{scope}`: {kv}")
    return "; ".join(parts) if parts else "—"


def format_deltas(deltas: dict[str, dict[str, str]]) -> str:
    parts = []
    for scope in SCOPES:
        bucket = deltas.get(scope)
        if not bucket:
            continue
        kv = ", ".join(f"{esc_md(k)} {esc_md(v)}" for k, v in sorted(bucket.items()))
        parts.append(f"`{scope}`: {kv}")
    return "; ".join(parts) if parts else "—"


def format_ref(ref: str, out_dir: Path, project: Path | None) -> str:
    if ref.startswith("source:"):
        return f"`{esc_md(ref)}`"
    if ref.startswith(("http://", "https://")):
        return f"[link]({quote(ref, safe='/:#?&=%.-_')})"
    raw_path, _, anchor = ref.partition("#")
    if project is None:
        return f"`{esc_md(ref)}`"
    target = (project / raw_path).resolve()
    rel = os.path.relpath(target, out_dir).replace(os.sep, "/")
    suffix = f"#{esc_md(anchor)}" if anchor else ""
    return f"[{esc_md(target.name)}]({quote(rel, safe='/.-_')}){suffix}"


def render_directions(rows: list[dict], out_dir: Path, title: str = "Experiment Lineage", project: Path | None = None) -> bytes:
    by_id = validate_ledger(rows, project=project)
    directions: dict[str, list[dict]] = {}
    for row in rows:
        directions.setdefault(row["direction"], []).append(row)

    lines = [
        f"# {esc_md(title)}",
        "",
        "Generated from `history.jsonl` (append-only). Deltas are computed strictly within matching scope (`local`/`official`/`external`) and matching protocol.",
        "",
        "| Direction | ID | Parent | Status | Change | Metrics | Delta vs Parent |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        deltas = compute_deltas(row, by_id)
        lines.append(
            "| {dir} | `{id}` | {parent} | `{status}` | {change} | {metrics} | {deltas} |".format(
                dir=esc_md(row["direction"]),
                id=esc_md(row["id"]),
                parent=f"`{esc_md(row['parent_id'])}`" if row.get("parent_id") else "—",
                status=STATUS_LABELS[row["status"]],
                change=esc_md(row["change"]),
                metrics=format_metrics(row.get("metrics") or {}),
                deltas=format_deltas(deltas),
            )
        )

    for direction, items in directions.items():
        lines += ["", f"## {esc_md(direction)}", ""]
        for row in items:
            deltas = compute_deltas(row, by_id)
            parent_str = f"parent `{row['parent_id']}`" if row.get("parent_id") else "root"
            refs = ", ".join(format_ref(r, out_dir, project) for r in row.get("evidence_refs", [])) or "none"
            lines.append(f"- **`{esc_md(row['id'])}`** ({parent_str}, `{row['status']}`): {esc_md(row['change'])}")
            lines.append(f"  - Metrics: {format_metrics(row.get('metrics') or {})} | Delta: {format_deltas(deltas)}")
            if row.get("same_as"):
                lines.append(f"  - Same output as: `{esc_md(row['same_as'])}`")
            lines.append(f"  - Evidence: {refs}")
            if row.get("note"):
                lines.append(f"  - Note: {esc_md(row['note'])}")

    if not rows:
        lines += ["", "_No experiments recorded yet._"]

    return ("\n".join(lines).rstrip() + "\n").encode("utf-8")


def encode_jsonl(rows: list[dict]) -> bytes:
    return "".join(json.dumps(r, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n" for r in rows).encode("utf-8")


def atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fh:
        tmp_name = fh.name
        try:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        except BaseException:
            fh.close()
            Path(tmp_name).unlink(missing_ok=True)
            raise
    try:
        os.replace(tmp_name, path)
    finally:
        Path(tmp_name).unlink(missing_ok=True)


@contextmanager
def ledger_lock(folder: Path):
    folder.mkdir(parents=True, exist_ok=True)
    lock_path = folder / ".history-write.lock"
    try:
        handle = lock_path.open("x", encoding="utf-8")
    except FileExistsError:
        fail(f"Lock exists ({lock_path}); confirm no other writer is active before removing it")
    try:
        with handle:
            handle.write(str(os.getpid()))
        yield
    finally:
        lock_path.unlink(missing_ok=True)


def cmd_init(ledger: Path, title: str, force: bool) -> dict:
    if ledger.name != "history.jsonl":
        fail("Ledger filename must be history.jsonl")
    dest = ledger.with_name("DIRECTIONS.md")
    if ledger.exists() and not force:
        fail(f"Ledger already exists: {ledger} (pass --force to reinitialize)")
    with ledger_lock(ledger.parent):
        atomic_write(ledger, b"")
        atomic_write(dest, render_directions([], dest.parent, title=title))
    return {"action": "init", "ledger": str(ledger), "directions": str(dest), "records": 0}


def cmd_append(ledger: Path, batch: Path, title: str, project: Path | None) -> dict:
    if ledger.name != "history.jsonl":
        fail("Ledger filename must be history.jsonl")
    if not ledger.exists():
        fail(f"Ledger not found: {ledger} (run init first)")
    new_rows = read_jsonl(batch)
    if not new_rows:
        fail("Batch JSONL is empty")
    dest = ledger.with_name("DIRECTIONS.md")
    with ledger_lock(ledger.parent):
        existing = read_jsonl(ledger)
        combined = existing + new_rows
        rendered = render_directions(combined, dest.parent, title=title, project=project)
        old_bytes = ledger.read_bytes()
        sep = b"\n" if old_bytes and not old_bytes.endswith(b"\n") else b""
        atomic_write(ledger, old_bytes + sep + encode_jsonl(new_rows))
        atomic_write(dest, rendered)
    return {"action": "append", "appended": len(new_rows), "total": len(combined), "directions": str(dest)}


def cmd_check(ledger: Path, title: str, project: Path | None) -> dict:
    if not ledger.exists():
        fail(f"Ledger not found: {ledger}")
    dest = ledger.with_name("DIRECTIONS.md")
    rows = read_jsonl(ledger)
    expected = render_directions(rows, dest.parent, title=title, project=project)
    if not dest.exists():
        fail(f"Missing rendered file: {dest}")
    if dest.read_bytes() != expected:
        fail("DIRECTIONS.md is out of sync with history.jsonl (re-render via append or check)")
    return {"action": "check", "ok": True, "records": len(rows)}


def cmd_query(
    ledger: Path,
    rec_id: str | None = None,
    direction: str | None = None,
    scope: str | None = None,
    status: str | None = None,
    metric: str | None = None,
) -> dict:
    rows = read_jsonl(ledger)
    by_id = validate_ledger(rows)
    matches = []
    for row in rows:
        if rec_id and row["id"] != rec_id:
            continue
        if direction and row["direction"] != direction:
            continue
        if status and row["status"] != status:
            continue
        metrics = row.get("metrics") or {}
        if scope and scope not in metrics:
            continue
        if metric:
            scopes_to_check = [scope] if scope else list(metrics.keys())
            if not any(metric in (metrics.get(s) or {}) for s in scopes_to_check):
                continue
        entry = dict(row)
        entry["deltas_vs_parent"] = compute_deltas(row, by_id)
        matches.append(entry)
    return {"action": "query", "count": len(matches), "records": matches}


def run_demo(demo_dir: Path | None) -> int:
    with tempfile.TemporaryDirectory(prefix="lineage_demo_") as tmp:
        root = demo_dir.resolve() if demo_dir else Path(tmp)
        ledger = root / "history.jsonl"
        batch = root / "batch.jsonl"
        sample_rows = [
            {
                "id": "exp-001",
                "parent_id": None,
                "direction": "baseline",
                "change": "Linear probe on default split",
                "status": "scored",
                "protocols": {"local": "cv5_v1", "official": "board_v1"},
                "metrics": {
                    "local": {"f1": 0.72, "loss": 0.54},
                    "official": {"f1": 0.70},
                },
                "evidence_refs": ["source:demo-run-001"],
            },
            {
                "id": "exp-002",
                "parent_id": "exp-001",
                "direction": "regularization",
                "change": "Add weight decay 1e-2 with frozen split",
                "status": "scored",
                "protocols": {"local": "cv5_v1", "external": "holdout_ext"},
                "metrics": {
                    "local": {"f1": 0.75, "loss": 0.49},
                    "external": {"f1": 0.68},
                },
                "evidence_refs": ["source:demo-run-002"],
            },
            {
                "id": "exp-003",
                "parent_id": "exp-002",
                "direction": "regularization",
                "change": "Duplicate config re-run verified byte-identical",
                "status": "identical_output",
                "same_as": "exp-002",
                "metrics": {},
                "evidence_refs": ["source:demo-sha-check-003"],
            },
            {
                "id": "exp-004",
                "parent_id": "exp-002",
                "direction": "architecture",
                "change": "Deeper residual head (OOM before eval)",
                "status": "failed",
                "metrics": {},
                "evidence_refs": ["source:demo-oom-004"],
            },
            {
                "id": "exp-005",
                "parent_id": "exp-001",
                "direction": "architecture",
                "change": "Queued cosine schedule ablation",
                "status": "unrun",
                "metrics": {},
                "evidence_refs": ["source:demo-plan-005"],
            },
            {
                "id": "exp-006",
                "parent_id": "exp-002",
                "direction": "regularization",
                "change": "Dropout 0.5 sweep cancelled mid-epoch",
                "status": "cancelled",
                "metrics": {},
                "evidence_refs": ["source:demo-stop-006"],
            },
        ]
        cmd_init(ledger, title="Demo Experiment Lineage", force=True)
        atomic_write(batch, encode_jsonl(sample_rows))
        appended = cmd_append(ledger, batch, title="Demo Experiment Lineage", project=None)
        checked = cmd_check(ledger, title="Demo Experiment Lineage", project=None)
        queried = cmd_query(ledger, scope="local", metric="f1")
        print(
            json.dumps(
                {
                    "demo": True,
                    "ledger": str(ledger),
                    "directions": str(ledger.with_name("DIRECTIONS.md")),
                    "appended": appended["appended"],
                    "check_ok": checked["ok"],
                    "exp002_deltas": next(r["deltas_vs_parent"] for r in queried["records"] if r["id"] == "exp-002"),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--demo", action="store_true", help="Run synthetic demo ledger in a temp directory")
    parser.add_argument("--demo-dir", type=Path, help="Optional directory to persist --demo outputs")
    sub = parser.add_subparsers(dest="command")

    p_init = sub.add_parser("init", help="Create empty history.jsonl and DIRECTIONS.md")
    p_init.add_argument("--ledger", type=Path, required=True)
    p_init.add_argument("--title", default="Experiment Lineage")
    p_init.add_argument("--force", action="store_true")

    p_app = sub.add_parser("append", help="Validate and append a JSONL batch, then re-render DIRECTIONS.md")
    p_app.add_argument("--ledger", type=Path, required=True)
    p_app.add_argument("--batch", type=Path, required=True)
    p_app.add_argument("--title", default="Experiment Lineage")
    p_app.add_argument("--project", type=Path, help="Optional project root to verify relative evidence_refs")

    p_chk = sub.add_parser("check", help="Validate history.jsonl and check DIRECTIONS.md sync")
    p_chk.add_argument("--ledger", type=Path, required=True)
    p_chk.add_argument("--title", default="Experiment Lineage")
    p_chk.add_argument("--project", type=Path)

    p_qry = sub.add_parser("query", help="Filter lineage records and show computed parent-child deltas")
    p_qry.add_argument("--ledger", type=Path, required=True)
    p_qry.add_argument("--id", dest="rec_id")
    p_qry.add_argument("--direction")
    p_qry.add_argument("--scope", choices=SCOPES)
    p_qry.add_argument("--status", choices=STATUSES)
    p_qry.add_argument("--metric")

    args = parser.parse_args()
    try:
        if args.demo:
            return run_demo(args.demo_dir)
        if not args.command:
            parser.error("Specify a subcommand (init/append/check/query) or --demo")
        if args.command == "init":
            res = cmd_init(args.ledger.resolve(), args.title, args.force)
        elif args.command == "append":
            res = cmd_append(
                args.ledger.resolve(),
                args.batch.resolve(),
                args.title,
                args.project.resolve() if args.project else None,
            )
        elif args.command == "check":
            res = cmd_check(
                args.ledger.resolve(),
                args.title,
                args.project.resolve() if args.project else None,
            )
        else:
            res = cmd_query(
                args.ledger.resolve(),
                rec_id=args.rec_id,
                direction=args.direction,
                scope=args.scope,
                status=args.status,
                metric=args.metric,
            )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
