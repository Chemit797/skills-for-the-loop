#!/usr/bin/env python3
"""Paired per-item score join, bootstrap CI, exact 4-quadrant decomposition, and safe AST slicing."""

from __future__ import annotations

import argparse
import ast
import csv
import json
import math
import random
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

QUADRANT_NAMES = ("both_hit_shift", "rescued_only", "lost_only", "neither")
ALLOWED_BINOPS = {ast.And, ast.Or}
ALLOWED_CMPOPS = {ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn}
ALLOWED_UNARYOPS = {ast.Not, ast.USub, ast.UAdd}


def load_table(path: Path) -> list[dict[str, Any]]:
    if path.suffix.lower() == ".jsonl":
        rows: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                rows.append(json.loads(line))
        return rows
    with path.open("r", encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def coerce_literal(val: Any) -> Any:
    if isinstance(val, (bool, int, float)) or val is None:
        return val
    if not isinstance(val, str):
        return val
    s = val.strip()
    if s == "" or s.lower() in {"none", "null"}:
        return None
    if s.lower() == "true":
        return True
    if s.lower() == "false":
        return False
    try:
        return int(s) if "." not in s and "e" not in s.lower() else float(s)
    except ValueError:
        return s


def parse_score(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, bool):
        return 1.0 if val else 0.0
    if isinstance(val, (int, float)):
        f = float(val)
        return None if not math.isfinite(f) else f
    s = str(val).strip()
    if s == "" or s.lower() in {"nan", "none", "null", "inf", "-inf", "undefined"}:
        return None
    try:
        f = float(s)
        return None if not math.isfinite(f) else f
    except ValueError:
        return None


def compile_safe_slice(expr: str) -> ast.Expression:
    """Parse and validate a restricted boolean metadata filter expression without eval()."""
    tree = ast.parse(expr, mode="eval")
    for node in ast.walk(tree):
        if isinstance(
            node,
            (
                ast.Expression,
                ast.BoolOp,
                ast.UnaryOp,
                ast.Compare,
                ast.Name,
                ast.Load,
                ast.Constant,
                ast.List,
                ast.Tuple,
                ast.Set,
                ast.And,
                ast.Or,
                ast.Not,
                ast.USub,
                ast.UAdd,
                ast.Eq,
                ast.NotEq,
                ast.Lt,
                ast.LtE,
                ast.Gt,
                ast.GtE,
                ast.In,
                ast.NotIn,
            ),
        ):
            continue
        raise ValueError(f"Unsafe or unsupported syntax in --slice: {type(node).__name__}")
    return tree


def _eval_node(node: ast.AST, env: dict[str, Any]) -> Any:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body, env)
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id not in env:
            return None
        return env[node.id]
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        vals = [_eval_node(elt, env) for elt in node.elts]
        return set(vals) if isinstance(node, ast.Set) else vals
    if isinstance(node, ast.UnaryOp):
        if type(node.op) not in ALLOWED_UNARYOPS:
            raise ValueError(f"Disallowed unary operator: {type(node.op).__name__}")
        val = _eval_node(node.operand, env)
        if isinstance(node.op, ast.Not):
            return not bool(val)
        if val is None:
            raise ValueError("Cannot apply numeric sign to None")
        return -val if isinstance(node.op, ast.USub) else +val
    if isinstance(node, ast.BoolOp):
        if type(node.op) not in ALLOWED_BINOPS:
            raise ValueError(f"Disallowed boolean operator: {type(node.op).__name__}")
        if isinstance(node.op, ast.And):
            return all(bool(_eval_node(v, env)) for v in node.values)
        return any(bool(_eval_node(v, env)) for v in node.values)
    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, env)
        for op, comp in zip(node.ops, node.comparators):
            right = _eval_node(comp, env)
            if type(op) not in ALLOWED_CMPOPS:
                raise ValueError(f"Disallowed comparator: {type(op).__name__}")
            if isinstance(op, ast.Eq):
                ok = left == right
            elif isinstance(op, ast.NotEq):
                ok = left != right
            elif isinstance(op, ast.In):
                ok = right is not None and left in right
            elif isinstance(op, ast.NotIn):
                ok = right is not None and left not in right
            else:
                if left is None or right is None:
                    return False
                if isinstance(op, ast.Lt):
                    ok = left < right
                elif isinstance(op, ast.LtE):
                    ok = left <= right
                elif isinstance(op, ast.Gt):
                    ok = left > right
                else:
                    ok = left >= right
            if not ok:
                return False
            left = right
        return True
    raise ValueError(f"Unsupported AST node: {type(node).__name__}")


def quantile(xs: list[float], q: float) -> float:
    s = sorted(xs)
    pos = (len(s) - 1) * q
    lo, hi = math.floor(pos), math.ceil(pos)
    return s[lo] if lo == hi else s[lo] + (s[hi] - s[lo]) * (pos - lo)


def paired_bootstrap(deltas: list[float], n_boot: int, seed: int, ci: float) -> dict[str, Any]:
    n = len(deltas)
    if n == 0:
        return {"n_valid": 0, "mean_delta": None, "ci_low": None, "ci_high": None, "p_win": None}
    rng = random.Random(seed)
    boot_means: list[float] = []
    for _ in range(n_boot):
        total = 0.0
        for _ in range(n):
            total += deltas[rng.randrange(n)]
        boot_means.append(total / n)
    alpha = (1.0 - ci) / 2.0
    return {
        "n_valid": n,
        "n_boot": n_boot,
        "seed": seed,
        "ci_level": ci,
        "mean_delta": sum(deltas) / n,
        "median_boot_delta": quantile(boot_means, 0.5),
        "ci_low": quantile(boot_means, alpha),
        "ci_high": quantile(boot_means, 1.0 - alpha),
        "p_win": sum(1 for x in boot_means if x > 0.0) / n_boot,
        "win_count": sum(1 for d in deltas if d > 0.0),
        "loss_count": sum(1 for d in deltas if d < 0.0),
        "tie_count": sum(1 for d in deltas if d == 0.0),
        "p_win_note": "Fraction of bootstrap resamples strictly > 0; NOT a hypothesis-test p-value (identical inputs yield 0.0).",
    }


def summarize_records(
    records: list[dict[str, Any]],
    hit_threshold: float,
    direction: str,
    n_boot: int,
    seed: int,
    ci: float,
) -> dict[str, Any]:
    valid = [r for r in records if r["aligned_delta"] is not None]
    n = len(valid)
    quad_buckets: dict[str, list[float]] = {q: [] for q in QUADRANT_NAMES}
    raw_quad_buckets: dict[str, list[float]] = {q: [] for q in QUADRANT_NAMES}
    for r in valid:
        q = r["quadrant"]
        quad_buckets[q].append(r["aligned_delta"])
        raw_quad_buckets[q].append(r["raw_delta"])

    deltas_aligned = [r["aligned_delta"] for r in valid]
    deltas_raw = [r["raw_delta"] for r in valid]
    mean_aligned = sum(deltas_aligned) / n if n else None
    mean_raw = sum(deltas_raw) / n if n else None

    quadrants: dict[str, dict[str, Any]] = {}
    contrib_sum_aligned = 0.0
    contrib_sum_raw = 0.0
    for q in QUADRANT_NAMES:
        vals_a = quad_buckets[q]
        vals_r = raw_quad_buckets[q]
        contrib_a = (sum(vals_a) / n) if n else 0.0
        contrib_r = (sum(vals_r) / n) if n else 0.0
        contrib_sum_aligned += contrib_a
        contrib_sum_raw += contrib_r
        quadrants[q] = {
            "count": len(vals_a),
            "share": (len(vals_a) / n) if n else 0.0,
            "mean_delta_within_quadrant": (sum(vals_a) / len(vals_a)) if vals_a else None,
            "aligned_contribution_to_total": contrib_a,
            "raw_contribution_to_total": contrib_r,
        }

    sum_err_aligned = abs(contrib_sum_aligned - mean_aligned) if mean_aligned is not None else 0.0
    sum_err_raw = abs(contrib_sum_raw - mean_raw) if mean_raw is not None else 0.0
    if n > 0 and (sum_err_aligned > 1e-12 or sum_err_raw > 1e-12):
        raise AssertionError(
            f"Quadrant decomposition conservation failed: aligned_err={sum_err_aligned}, raw_err={sum_err_raw}"
        )

    boot = paired_bootstrap(deltas_aligned, n_boot=n_boot, seed=seed, ci=ci)
    return {
        "direction": direction,
        "hit_threshold": hit_threshold,
        "n_valid": n,
        "parent_mean": (sum(r["parent_score"] for r in valid) / n) if n else None,
        "candidate_mean": (sum(r["cand_score"] for r in valid) / n) if n else None,
        "raw_mean_delta": mean_raw,
        "aligned_mean_delta": mean_aligned,
        "bootstrap_aligned": boot,
        "quadrants": quadrants,
        "quadrant_sum_check": {
            "aligned_sum": contrib_sum_aligned if n else None,
            "aligned_error": sum_err_aligned,
            "raw_sum": contrib_sum_raw if n else None,
            "raw_error": sum_err_raw,
            "exact_match": bool(sum_err_aligned <= 1e-12 and sum_err_raw <= 1e-12),
        },
    }


def _index_unique(rows: list[dict[str, Any]], id_col: str, label: str) -> dict[str, dict[str, Any]]:
    idx: dict[str, dict[str, Any]] = {}
    for r in rows:
        if id_col not in r:
            raise ValueError(f"Column '{id_col}' missing from {label}")
        rid = str(r[id_col]).strip()
        if not rid:
            raise ValueError(f"Empty ID found in {label}")
        if rid in idx:
            raise ValueError(f"Duplicate ID '{rid}' found in {label}")
        idx[rid] = r
    return idx


def decompose(
    cand_rows: list[dict[str, Any]],
    parent_rows: list[dict[str, Any]],
    id_col: str,
    score_col: str,
    metadata_rows: list[dict[str, Any]] | None = None,
    direction: str = "higher",
    hit_threshold: float = 0.0,
    slice_expr: str | None = None,
    group_by: list[str] | None = None,
    n_boot: int = 1000,
    seed: int = 42,
    ci: float = 0.95,
    allow_unmatched: bool = False,
    min_group_n: int = 2,
) -> dict[str, Any]:
    if direction not in {"higher", "lower"}:
        raise ValueError("direction must be 'higher' or 'lower'")
    cand_idx = _index_unique(cand_rows, id_col, "candidate")
    parent_idx = _index_unique(parent_rows, id_col, "parent")
    meta_idx = _index_unique(metadata_rows, id_col, "metadata") if metadata_rows is not None else {}

    cand_only = sorted(set(cand_idx) - set(parent_idx))
    parent_only = sorted(set(parent_idx) - set(cand_idx))
    if (cand_only or parent_only) and not allow_unmatched:
        raise ValueError(
            f"Unmatched IDs detected (cand_only={len(cand_only)}, parent_only={len(parent_only)}). "
            "Use --allow-unmatched only after investigating."
        )

    common_ids = sorted(set(cand_idx) & set(parent_idx))
    slice_ast = compile_safe_slice(slice_expr) if slice_expr else None

    joined: list[dict[str, Any]] = []
    filtered_out = 0
    undefined_rows = {"both_undefined": 0, "cand_only_undefined": 0, "parent_only_undefined": 0}

    for rid in common_ids:
        cr = cand_idx[rid]
        pr = parent_idx[rid]
        mr = meta_idx.get(rid, {})
        env: dict[str, Any] = {}
        for src in (pr, cr, mr):
            for k, v in src.items():
                if k != score_col:
                    env[k] = coerce_literal(v)
        if slice_ast is not None and not bool(_eval_node(slice_ast, env)):
            filtered_out += 1
            continue

        cs = parse_score(cr.get(score_col))
        ps = parse_score(pr.get(score_col))
        if cs is None or ps is None:
            if cs is None and ps is None:
                undefined_rows["both_undefined"] += 1
            elif cs is None:
                undefined_rows["cand_only_undefined"] += 1
            else:
                undefined_rows["parent_only_undefined"] += 1
            continue

        # Define hit relative to direction: higher means > threshold; lower means < threshold.
        p_hit = (ps > hit_threshold) if direction == "higher" else (ps < hit_threshold)
        c_hit = (cs > hit_threshold) if direction == "higher" else (cs < hit_threshold)
        if p_hit and c_hit:
            quad = "both_hit_shift"
        elif (not p_hit) and c_hit:
            quad = "rescued_only"
        elif p_hit and (not c_hit):
            quad = "lost_only"
        else:
            quad = "neither"

        raw_d = cs - ps
        aligned_d = raw_d if direction == "higher" else -raw_d
        joined.append(
            {
                "id": rid,
                "parent_score": ps,
                "cand_score": cs,
                "raw_delta": raw_d,
                "aligned_delta": aligned_d,
                "quadrant": quad,
                "meta": env,
            }
        )

    overall = summarize_records(joined, hit_threshold, direction, n_boot=n_boot, seed=seed, ci=ci)

    subgroups: list[dict[str, Any]] = []
    worst_regressions: list[dict[str, Any]] = []
    for col in group_by or []:
        buckets: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for rec in joined:
            val = rec["meta"].get(col)
            buckets[str(val) if val is not None else "<MISSING>"].append(rec)
        for gval, recs in sorted(buckets.items()):
            stats = summarize_records(recs, hit_threshold, direction, n_boot=min(n_boot, 500), seed=seed, ci=ci)
            row = {
                "column": col,
                "value": gval,
                "n_valid": stats["n_valid"],
                "aligned_mean_delta": stats["aligned_mean_delta"],
                "ci_low": stats["bootstrap_aligned"]["ci_low"],
                "ci_high": stats["bootstrap_aligned"]["ci_high"],
                "rescued_count": stats["quadrants"]["rescued_only"]["count"],
                "lost_count": stats["quadrants"]["lost_only"]["count"],
                "quadrant_exact_match": stats["quadrant_sum_check"]["exact_match"],
            }
            subgroups.append(row)
            if stats["n_valid"] >= min_group_n and (stats["aligned_mean_delta"] or 0.0) < 0.0:
                worst_regressions.append(row)

    worst_regressions.sort(key=lambda r: r["aligned_mean_delta"])
    return {
        "join_summary": {
            "candidate_rows": len(cand_idx),
            "parent_rows": len(parent_idx),
            "common_ids": len(common_ids),
            "cand_only_ids": len(cand_only),
            "parent_only_ids": len(parent_only),
            "slice_expr": slice_expr,
            "filtered_out_by_slice": filtered_out,
        },
        "undefined_rows": undefined_rows,
        "overall": overall,
        "subgroups": subgroups,
        "worst_regressions": worst_regressions,
    }


def run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="slice_decompose_demo_") as tmp:
        root = Path(tmp)
        cand_rows = [
            {"id": "q1", "mrr": "1.0", "protocol": "A", "difficulty": "easy"},
            {"id": "q2", "mrr": "0.5", "protocol": "A", "difficulty": "hard"},
            {"id": "q3", "mrr": "0.25", "protocol": "B", "difficulty": "hard"},
            {"id": "q4", "mrr": "0.0", "protocol": "B", "difficulty": "hard"},
            {"id": "q5", "mrr": "0.0", "protocol": "B", "difficulty": "easy"},
            {"id": "q6", "mrr": "nan", "protocol": "B", "difficulty": "hard"},
            {"id": "q7", "mrr": "0.5", "protocol": "B", "difficulty": "hard"},
        ]
        parent_rows = [
            {"id": "q1", "mrr": "0.5", "protocol": "A", "difficulty": "easy"},
            {"id": "q2", "mrr": "0.0", "protocol": "A", "difficulty": "hard"},
            {"id": "q3", "mrr": "0.5", "protocol": "B", "difficulty": "hard"},
            {"id": "q4", "mrr": "0.5", "protocol": "B", "difficulty": "hard"},
            {"id": "q5", "mrr": "0.0", "protocol": "B", "difficulty": "easy"},
            {"id": "q6", "mrr": "0.5", "protocol": "B", "difficulty": "hard"},
            {"id": "q7", "mrr": "1.0", "protocol": "B", "difficulty": "hard"},
        ]
        cp = root / "cand.jsonl"
        pp = root / "parent.jsonl"
        cp.write_text("\n".join(json.dumps(r) for r in cand_rows) + "\n", encoding="utf-8", newline="\n")
        pp.write_text("\n".join(json.dumps(r) for r in parent_rows) + "\n", encoding="utf-8", newline="\n")

        full = decompose(
            load_table(cp),
            load_table(pp),
            id_col="id",
            score_col="mrr",
            direction="higher",
            hit_threshold=0.0,
            group_by=["protocol", "difficulty"],
            n_boot=500,
            seed=2026,
            min_group_n=2,
        )
        assert full["overall"]["quadrant_sum_check"]["exact_match"]
        assert full["undefined_rows"]["cand_only_undefined"] == 1
        assert full["worst_regressions"][0]["value"] == "B"

        sliced = decompose(
            load_table(cp),
            load_table(pp),
            id_col="id",
            score_col="mrr",
            slice_expr="protocol == 'B' and difficulty != 'easy'",
            n_boot=200,
            seed=2026,
        )
        assert sliced["overall"]["n_valid"] == 3
        assert sliced["overall"]["quadrant_sum_check"]["exact_match"]

        blocked_injection = False
        try:
            compile_safe_slice("__import__('os').system('echo bad')")
        except ValueError:
            blocked_injection = True
        assert blocked_injection

        print(
            json.dumps(
                {
                    "demo_status": "PASS",
                    "overall_n_valid": full["overall"]["n_valid"],
                    "overall_mean_delta": round(full["overall"]["aligned_mean_delta"], 6),
                    "quadrant_exact_match": full["overall"]["quadrant_sum_check"]["exact_match"],
                    "undefined_rows": full["undefined_rows"],
                    "worst_regression": full["worst_regressions"][0],
                    "sliced_n_valid": sliced["overall"]["n_valid"],
                    "blocked_unsafe_slice_expr": blocked_injection,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Paired per-item score decomposition into 4 exact quadrants with safe --slice."
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in self-test.")
    parser.add_argument("--candidate", type=Path, help="Candidate per-item CSV or JSONL.")
    parser.add_argument("--parent", type=Path, help="Parent per-item CSV or JSONL.")
    parser.add_argument("--metadata", type=Path, default=None, help="Optional metadata CSV/JSONL.")
    parser.add_argument("--id-col", default="id")
    parser.add_argument("--score-col", default="score")
    parser.add_argument("--direction", choices=["higher", "lower"], default="higher")
    parser.add_argument("--hit-threshold", type=float, default=0.0)
    parser.add_argument("--slice", dest="slice_expr", default=None, help="Safe AST boolean filter expression.")
    parser.add_argument("--group-by", default="", help="Comma-separated metadata columns for subgroup breakdown.")
    parser.add_argument("--min-group-n", type=int, default=5)
    parser.add_argument("--n-boot", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--ci", type=float, default=0.95)
    parser.add_argument("--allow-unmatched", action="store_true")
    parser.add_argument("--out", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.demo:
        return run_demo()
    if not args.candidate or not args.parent:
        parser.print_help()
        return 1

    meta_rows = load_table(args.metadata) if args.metadata else None
    groups = [g.strip() for g in args.group_by.split(",") if g.strip()]
    report = decompose(
        load_table(args.candidate),
        load_table(args.parent),
        id_col=args.id_col,
        score_col=args.score_col,
        metadata_rows=meta_rows,
        direction=args.direction,
        hit_threshold=args.hit_threshold,
        slice_expr=args.slice_expr,
        group_by=groups,
        n_boot=args.n_boot,
        seed=args.seed,
        ci=args.ci,
        allow_unmatched=args.allow_unmatched,
        min_group_n=args.min_group_n,
    )
    text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
