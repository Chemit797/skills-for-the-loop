#!/usr/bin/env python3
"""1:1 metric parity harness with toy vectors, anchors, and boundary assertions."""

from __future__ import annotations

import argparse
import importlib.util
import json
import math
import sys
from pathlib import Path
from typing import Any, Callable


def is_undefined(value: Any) -> bool:
    """Return True when a metric result represents an undefined value."""
    if value is None:
        return True
    if isinstance(value, float) and math.isnan(value):
        return True
    if isinstance(value, str) and value.strip().lower() in {"nan", "none", "null", "undefined"}:
        return True
    return False


def values_match(actual: Any, expected: Any, atol: float, rtol: float) -> tuple[bool, str]:
    """Compare metric outputs strictly separating undefined values from 0.0."""
    if is_undefined(expected):
        if is_undefined(actual):
            return True, "both_undefined"
        return False, f"expected undefined, got {actual!r} (must not coerce to 0.0)"
    if is_undefined(actual):
        return False, f"expected {expected!r}, got undefined"
    if isinstance(expected, bool) or isinstance(actual, bool):
        ok = type(actual) is type(expected) and actual == expected
        return ok, "bool_match" if ok else f"bool mismatch: actual={actual!r}, expected={expected!r}"
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if math.isinf(float(expected)) or math.isinf(float(actual)):
            ok = float(actual) == float(expected)
            return ok, "inf_match" if ok else f"inf mismatch: actual={actual!r}, expected={expected!r}"
        ok = math.isclose(float(actual), float(expected), rel_tol=rtol, abs_tol=atol)
        diff = abs(float(actual) - float(expected))
        return ok, f"abs_diff={diff:.3e}"
    ok = actual == expected
    return ok, "exact_match" if ok else f"mismatch: actual={actual!r}, expected={expected!r}"


def load_callable(spec: str) -> Callable[..., Any]:
    """Load callable from 'path/to/module.py:func_name' or 'builtin:<name>'."""
    if spec.startswith("builtin:"):
        name = spec.split(":", 1)[1]
        if name not in BUILTIN_METRICS:
            raise ValueError(f"Unknown builtin metric '{name}'. Available: {sorted(BUILTIN_METRICS)}")
        return BUILTIN_METRICS[name]
    if ":" not in spec:
        raise ValueError(f"Metric spec must be 'module_path.py:func_name' or 'builtin:name', got {spec!r}")
    path_str, func_name = spec.rsplit(":", 1)
    path = Path(path_str).expanduser().resolve()
    if not path.exists():
        raise FileNotFoundError(f"Metric module not found: {path}")
    mod_spec = importlib.util.spec_from_file_location(f"parity_mod_{path.stem}", path)
    if mod_spec is None or mod_spec.loader is None:
        raise RuntimeError(f"Failed to load module spec from {path}")
    module = importlib.util.module_from_spec(mod_spec)
    mod_spec.loader.exec_module(module)
    fn = getattr(module, func_name, None)
    if not callable(fn):
        raise ValueError(f"Attribute '{func_name}' in {path} is not callable")
    return fn


def bounded_linear_scale(
    value: float | None,
    baseline: float,
    reference: float,
    clip_min: float | None = None,
    clip_max: float | None = None,
) -> float | None:
    """Scale raw value using fixed anchors (b, r) with optional native policy bounds."""
    if is_undefined(value):
        return None
    denom = float(reference) - float(baseline)
    if denom == 0.0:
        return None
    scaled = (float(value) - float(baseline)) / denom
    if clip_min is not None:
        scaled = max(float(clip_min), scaled)
    if clip_max is not None:
        scaled = min(float(clip_max), scaled)
    return scaled


def mrr_at_k(
    truth_id: str | None,
    ranked_ids: list[str],
    k: int = 10,
    scores: list[float] | None = None,
    tie_mode: str = "pessimistic",
) -> float | None:
    """Hand-calculable MRR@K with explicit empty-truth and tie-handling rules."""
    if truth_id is None or truth_id == "":
        return None
    if not ranked_ids or k <= 0:
        return 0.0
    top_ids = ranked_ids[:k]
    if truth_id not in top_ids:
        return 0.0
    idx = top_ids.index(truth_id)
    if scores is None:
        return 1.0 / (idx + 1)
    top_scores = scores[:k]
    if len(top_scores) != len(top_ids) or any(
        isinstance(s, float) and math.isnan(s) for s in top_scores
    ):
        return None
    target_score = top_scores[idx]
    greater = sum(1 for s in top_scores if s > target_score)
    equal = sum(1 for s in top_scores if s == target_score)
    if tie_mode == "pessimistic":
        rank = greater + equal
    elif tie_mode == "optimistic":
        rank = greater + 1
    elif tie_mode == "average":
        rank = greater + (equal + 1) / 2.0
    else:
        raise ValueError(f"Unsupported tie_mode: {tie_mode}")
    return 1.0 / rank


def jaccard_set(
    y_true: list[str] | set[str],
    y_pred: list[str] | set[str],
    both_empty_value: float | None = 1.0,
) -> float | None:
    """Set Jaccard with explicit both-empty semantics."""
    s_true = set(y_true)
    s_pred = set(y_pred)
    union = s_true | s_pred
    if not union:
        return both_empty_value
    return len(s_true & s_pred) / len(union)


def masked_nmae(
    y_true: list[float | None],
    y_pred: list[float | None],
    min_valid: int = 1,
) -> float | None:
    """Normalized MAE over finite paired entries; returns None when undefined."""
    if len(y_true) != len(y_pred):
        raise ValueError("y_true and y_pred must have equal length")
    abs_err: list[float] = []
    abs_true: list[float] = []
    for t, p in zip(y_true, y_pred):
        if is_undefined(t) or is_undefined(p):
            continue
        tf, pf = float(t), float(p)
        if not (math.isfinite(tf) and math.isfinite(pf)):
            continue
        abs_err.append(abs(pf - tf))
        abs_true.append(abs(tf))
    if len(abs_true) < min_valid:
        return None
    denom = sum(abs_true) / len(abs_true)
    if denom == 0.0:
        return None
    return (sum(abs_err) / len(abs_err)) / denom


BUILTIN_METRICS: dict[str, Callable[..., Any]] = {
    "mrr_at_k": mrr_at_k,
    "jaccard_set": jaccard_set,
    "masked_nmae": masked_nmae,
    "bounded_linear_scale": bounded_linear_scale,
}


def invoke_metric(fn: Callable[..., Any], payload: dict[str, Any]) -> Any:
    """Invoke a metric callable from a spec input dict."""
    args = payload.get("args", [])
    kwargs = payload.get("kwargs", {})
    if not isinstance(args, list) or not isinstance(kwargs, dict):
        raise ValueError("Case input must contain list 'args' and/or dict 'kwargs'")
    return fn(*args, **kwargs)


def evaluate_anchors(anchors: list[dict[str, Any]], atol: float) -> list[dict[str, Any]]:
    """Verify official anchor direction, scaling bounds, and local panel span ratio."""
    results: list[dict[str, Any]] = []
    for item in anchors:
        metric = item["metric"]
        direction = item["direction"]
        if direction not in {"higher", "lower"}:
            raise ValueError(f"Anchor '{metric}' direction must be 'higher' or 'lower'")
        off_b = float(item["official_baseline"])
        off_r = float(item["official_reference"])
        off_span = off_r - off_b
        expected_sign = 1.0 if direction == "higher" else -1.0
        direction_ok = (off_span * expected_sign) > 0.0

        clip_min = item.get("clip_min")
        clip_max = item.get("clip_max")
        null_scaled = bounded_linear_scale(off_b, off_b, off_r, clip_min, clip_max)
        oracle_scaled = bounded_linear_scale(off_r, off_b, off_r, clip_min, clip_max)
        null_ok = null_scaled is not None and math.isclose(null_scaled, 0.0, abs_tol=atol)
        oracle_ok = oracle_scaled is not None and math.isclose(oracle_scaled, 1.0, abs_tol=atol)

        entry: dict[str, Any] = {
            "metric": metric,
            "direction": direction,
            "official_span": off_span,
            "official_direction_ok": direction_ok,
            "null_anchor_scaled": null_scaled,
            "oracle_anchor_scaled": oracle_scaled,
            "anchor_identity_ok": direction_ok and null_ok and oracle_ok,
        }

        if "panel_baseline" in item and "panel_reference" in item:
            pan_b = float(item["panel_baseline"])
            pan_r = float(item["panel_reference"])
            pan_span = pan_r - pan_b
            min_ratio = float(item.get("min_span_ratio", 0.25))
            ratio = (pan_span / off_span) if off_span != 0.0 else None
            sign_aligned = (pan_span * expected_sign) > 0.0
            eligible = bool(direction_ok and sign_aligned and ratio is not None and ratio >= min_ratio)
            entry.update(
                {
                    "panel_span": pan_span,
                    "panel_span_ratio": ratio,
                    "panel_direction_ok": sign_aligned,
                    "min_span_ratio": min_ratio,
                    "eligible": eligible,
                }
            )
            if "panel_null_observed" in item:
                obs_null = bounded_linear_scale(
                    item["panel_null_observed"], off_b, off_r, clip_min, clip_max
                )
                entry["panel_null_on_official_scale"] = obs_null
        else:
            entry["eligible"] = direction_ok and null_ok and oracle_ok
        results.append(entry)
    return results


def run_parity_suite(
    spec: dict[str, Any],
    candidate_fn: Callable[..., Any] | None,
    reference_fn: Callable[..., Any] | None = None,
    default_atol: float = 1e-9,
    default_rtol: float = 1e-7,
) -> dict[str, Any]:
    """Execute parity cases and anchor checks, returning a structured report."""
    case_results: list[dict[str, Any]] = []
    failed_cases: list[str] = []

    for case in spec.get("cases", []):
        cid = case["id"]
        category = case.get("category", "general")
        atol = float(case.get("atol", default_atol))
        rtol = float(case.get("rtol", default_rtol))
        metric_name = case.get("metric")
        fn = candidate_fn if candidate_fn is not None else BUILTIN_METRICS[metric_name]
        ref = reference_fn

        error: str | None = None
        actual: Any = None
        ref_actual: Any = None
        ok = False
        detail = ""
        try:
            actual = invoke_metric(fn, case.get("input", {}))
            if ref is not None:
                ref_actual = invoke_metric(ref, case.get("input", {}))
                ok_ref, detail_ref = values_match(actual, ref_actual, atol, rtol)
                if "expected" in case:
                    ok_exp, detail_exp = values_match(actual, case["expected"], atol, rtol)
                    ok = ok_ref and ok_exp
                    detail = f"vs_ref={detail_ref}; vs_expected={detail_exp}"
                else:
                    ok = ok_ref
                    detail = f"vs_ref={detail_ref}"
            else:
                ok, detail = values_match(actual, case["expected"], atol, rtol)
        except Exception as exc:  # noqa: BLE001
            error = f"{type(exc).__name__}: {exc}"
            ok = False
            detail = error

        if not ok:
            failed_cases.append(cid)
        case_results.append(
            {
                "id": cid,
                "category": category,
                "metric": metric_name,
                "passed": ok,
                "actual": actual,
                "expected": case.get("expected"),
                "reference_actual": ref_actual if ref is not None else None,
                "detail": detail,
                "error": error,
            }
        )

    anchor_checks = evaluate_anchors(spec.get("anchors", []), default_atol)
    anchor_identity_failed = [a["metric"] for a in anchor_checks if not a["anchor_identity_ok"]]
    parity_scope = "reference_implementation" if reference_fn is not None else "spec_only"
    all_passed = (len(failed_cases) == 0) and (len(anchor_identity_failed) == 0)

    return {
        "suite_name": spec.get("suite_name", "unnamed"),
        "parity_scope": parity_scope,
        "passed": all_passed,
        "summary": {
            "total_cases": len(case_results),
            "passed_cases": len(case_results) - len(failed_cases),
            "failed_cases": len(failed_cases),
            "total_anchors": len(anchor_checks),
            "anchor_identity_failed": len(anchor_identity_failed),
            "ineligible_panels": [a["metric"] for a in anchor_checks if not a["eligible"]],
        },
        "failed_cases": failed_cases,
        "anchor_identity_failed": anchor_identity_failed,
        "case_results": case_results,
        "anchor_checks": anchor_checks,
        "note": (
            "Ineligible panels reflect insufficient anchor span, not code parity failure; "
            "do not rescale anchors to hide weak panels."
        ),
    }


def starter_spec() -> dict[str, Any]:
    """Return a generic starter JSON specification."""
    return {
        "suite_name": "starter_metric_parity",
        "cases": [
            {
                "id": "toy_mrr_rank2",
                "category": "toy",
                "metric": "mrr_at_k",
                "input": {"kwargs": {"truth_id": "b", "ranked_ids": ["a", "b", "c"], "k": 5}},
                "expected": 0.5,
            },
            {
                "id": "tie_mrr_pessimistic",
                "category": "tie",
                "metric": "mrr_at_k",
                "input": {
                    "kwargs": {
                        "truth_id": "a",
                        "ranked_ids": ["a", "b", "c"],
                        "scores": [0.8, 0.8, 0.2],
                        "k": 5,
                        "tie_mode": "pessimistic",
                    }
                },
                "expected": 0.5,
            },
            {
                "id": "empty_mrr_truth",
                "category": "empty",
                "metric": "mrr_at_k",
                "input": {"kwargs": {"truth_id": "", "ranked_ids": ["a"], "k": 5}},
                "expected": None,
            },
            {
                "id": "empty_mrr_candidates",
                "category": "empty",
                "metric": "mrr_at_k",
                "input": {"kwargs": {"truth_id": "a", "ranked_ids": [], "k": 5}},
                "expected": 0.0,
            },
            {
                "id": "jaccard_both_empty",
                "category": "empty",
                "metric": "jaccard_set",
                "input": {"kwargs": {"y_true": [], "y_pred": [], "both_empty_value": 1.0}},
                "expected": 1.0,
            },
            {
                "id": "nmae_toy",
                "category": "toy",
                "metric": "masked_nmae",
                "input": {"kwargs": {"y_true": [2.0, 4.0], "y_pred": [3.0, 2.0], "min_valid": 2}},
                "expected": 0.5,
            },
            {
                "id": "nmae_nan_under_min_valid",
                "category": "nan",
                "metric": "masked_nmae",
                "input": {
                    "kwargs": {
                        "y_true": [2.0, float("nan")],
                        "y_pred": [2.5, 1.0],
                        "min_valid": 2,
                    }
                },
                "expected": None,
            },
            {
                "id": "nmae_zero_denom",
                "category": "zero_denom",
                "metric": "masked_nmae",
                "input": {"kwargs": {"y_true": [0.0, 0.0], "y_pred": [1.0, 2.0], "min_valid": 1}},
                "expected": None,
            },
            {
                "id": "scale_unclipped_above_one",
                "category": "scale_bounds",
                "metric": "bounded_linear_scale",
                "input": {"kwargs": {"value": 1.05, "baseline": 0.5, "reference": 0.9}},
                "expected": 1.375,
            },
            {
                "id": "scale_clipped_floor",
                "category": "scale_bounds",
                "metric": "bounded_linear_scale",
                "input": {
                    "kwargs": {
                        "value": 5.0,
                        "baseline": 1.0,
                        "reference": 0.4,
                        "clip_min": -6.0,
                    }
                },
                "expected": -6.0,
            },
        ],
        "anchors": [
            {
                "metric": "ranking_score",
                "direction": "higher",
                "official_baseline": 0.50,
                "official_reference": 0.95,
                "panel_baseline": 0.51,
                "panel_reference": 0.88,
                "panel_null_observed": 0.52,
                "min_span_ratio": 0.25,
            },
            {
                "metric": "error_metric_weak_panel",
                "direction": "lower",
                "official_baseline": 1.00,
                "official_reference": 0.20,
                "panel_baseline": 0.95,
                "panel_reference": 0.90,
                "clip_min": 0.0,
                "clip_max": 1.0,
                "min_span_ratio": 0.25,
            },
        ],
    }


def run_demo() -> int:
    """Run built-in self-test including negative checks against buggy metrics."""
    spec = starter_spec()
    report = run_parity_suite(spec, candidate_fn=None)
    assert report["passed"], f"Baseline demo suite failed: {report['failed_cases']}"
    assert report["summary"]["ineligible_panels"] == ["error_metric_weak_panel"]

    # Negative test 1: bug that coerces undefined zero-denominator NMAE to 0.0
    def buggy_nmae_zero(y_true: list[float | None], y_pred: list[float | None], min_valid: int = 1) -> float:
        res = masked_nmae(y_true, y_pred, min_valid=min_valid)
        return 0.0 if res is None else res

    nmae_spec = {
        "suite_name": "neg_zero_coerce",
        "cases": [c for c in spec["cases"] if c["metric"] == "masked_nmae"],
    }
    neg1 = run_parity_suite(nmae_spec, candidate_fn=buggy_nmae_zero, reference_fn=masked_nmae)
    assert not neg1["passed"], "Harness failed to catch 0.0 coercion bug"

    # Negative test 2: bug that uses optimistic tie-breaking instead of pessimistic
    def buggy_mrr_optimistic(**kwargs: Any) -> float | None:
        kwargs = dict(kwargs)
        kwargs["tie_mode"] = "optimistic"
        return mrr_at_k(**kwargs)

    mrr_spec = {
        "suite_name": "neg_tie_bug",
        "cases": [c for c in spec["cases"] if c["id"] == "tie_mrr_pessimistic"],
    }
    neg2 = run_parity_suite(mrr_spec, candidate_fn=buggy_mrr_optimistic, reference_fn=mrr_at_k)
    assert not neg2["passed"], "Harness failed to catch tie-ordering bug"

    summary = {
        "demo_status": "PASS",
        "baseline_suite_passed": report["passed"],
        "baseline_total_cases": report["summary"]["total_cases"],
        "ineligible_panels_detected": report["summary"]["ineligible_panels"],
        "caught_zero_coercion_bug": not neg1["passed"],
        "caught_tie_ordering_bug": not neg2["passed"],
        "neg_zero_failed_ids": neg1["failed_cases"],
        "neg_tie_failed_ids": neg2["failed_cases"],
    }
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="1:1 metric parity harness with toy vectors, anchors, and boundary assertions."
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in self-test and negative bug checks.")
    sub = parser.add_subparsers(dest="command")

    p_init = sub.add_parser("init-spec", help="Write a starter JSON parity specification.")
    p_init.add_argument("--out", type=Path, required=True, help="Output JSON path.")

    p_run = sub.add_parser("run", help="Run parity checks against a spec JSON.")
    p_run.add_argument("--spec", type=Path, required=True, help="Parity spec JSON file.")
    p_run.add_argument(
        "--metric",
        default=None,
        help="Candidate callable 'path.py:func' or 'builtin:name'. Omit only when every case specifies builtin metric.",
    )
    p_run.add_argument("--reference", default=None, help="Optional reference callable 'path.py:func' or 'builtin:name'.")
    p_run.add_argument("--atol", type=float, default=1e-9, help="Default absolute tolerance.")
    p_run.add_argument("--rtol", type=float, default=1e-7, help="Default relative tolerance.")
    p_run.add_argument("--out", type=Path, default=None, help="Optional output report JSON path.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.demo:
        return run_demo()

    if args.command == "init-spec":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        payload = starter_spec()
        args.out.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        print(json.dumps({"wrote": str(args.out), "cases": len(payload["cases"])}, ensure_ascii=False))
        return 0

    if args.command == "run":
        spec = json.loads(args.spec.read_text(encoding="utf-8"))
        cand_fn = load_callable(args.metric) if args.metric else None
        ref_fn = load_callable(args.reference) if args.reference else None
        report = run_parity_suite(spec, candidate_fn=cand_fn, reference_fn=ref_fn, default_atol=args.atol, default_rtol=args.rtol)
        text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8", newline="\n")
        print(text, end="")
        return 0 if report["passed"] else 2

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
