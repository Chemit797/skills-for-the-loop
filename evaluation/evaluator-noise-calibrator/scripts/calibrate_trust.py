#!/usr/bin/env python3
"""Multi-seed parent_noise floor and 3-capability proxy evaluator trust calibrator (A/B/C/D)."""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
from pathlib import Path
from typing import Any


def quantile(values: list[float], q: float) -> float:
    """Linear-interpolated quantile matching standard statistical definition."""
    if not values:
        raise ValueError("Cannot compute quantile of empty list")
    xs = sorted(values)
    if len(xs) == 1:
        return xs[0]
    pos = (len(xs) - 1) * q
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return xs[lo]
    return xs[lo] + (xs[hi] - xs[lo]) * (pos - lo)


def average_ranks(values: list[float]) -> list[float]:
    """1-based average ranks handling ties exactly."""
    n = len(values)
    indexed = sorted(enumerate(values), key=lambda kv: kv[1])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and indexed[j + 1][1] == indexed[i][1]:
            j += 1
        avg_rank = (i + j) / 2.0 + 1.0
        for k in range(i, j + 1):
            ranks[indexed[k][0]] = avg_rank
        i = j + 1
    return ranks


def pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 2:
        return None
    mx = sum(xs) / len(xs)
    my = sum(ys) / len(ys)
    vx = sum((x - mx) ** 2 for x in xs)
    vy = sum((y - my) ** 2 for y in ys)
    if vx == 0.0 or vy == 0.0:
        return None
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / math.sqrt(vx * vy)


def spearman_rho(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) != len(ys) or len(xs) < 3:
        return None
    return pearson(average_ranks(xs), average_ranks(ys))


def auroc_mann_whitney(neg_scores: list[float], pos_scores: list[float]) -> float | None:
    """AUROC that pos_scores > neg_scores (with ties scored 0.5)."""
    if not neg_scores or not pos_scores:
        return None
    wins = 0.0
    total = len(neg_scores) * len(pos_scores)
    for p in pos_scores:
        for n in neg_scores:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return wins / total


def compute_parent_noise(parent_runs: dict[str, list[float]]) -> dict[str, Any]:
    """Compute per-fold multi-seed noise floor with explicit zero-variance guard."""
    per_fold: dict[str, dict[str, Any]] = {}
    for fold, raw_vals in sorted(parent_runs.items()):
        vals = [float(v) for v in raw_vals if v is not None and math.isfinite(float(v))]
        n = len(vals)
        if n == 0:
            per_fold[fold] = {"n_seeds": 0, "can_compute_zscore": False, "zero_variance_flag": False}
            continue
        mean = sum(vals) / n
        std = statistics.stdev(vals) if n >= 2 else None
        zero_var = std is not None and std == 0.0
        can_z = std is not None and std > 0.0
        per_fold[fold] = {
            "n_seeds": n,
            "mean": mean,
            "sample_std": std,
            "range": max(vals) - min(vals),
            "min": min(vals),
            "max": max(vals),
            "quantiles": {
                "q05": quantile(vals, 0.05),
                "q25": quantile(vals, 0.25),
                "q50": quantile(vals, 0.50),
                "q75": quantile(vals, 0.75),
                "q95": quantile(vals, 0.95),
            },
            "cv": (std / abs(mean)) if (std is not None and mean != 0.0) else None,
            "zero_variance_flag": zero_var,
            "can_compute_zscore": can_z,
        }
    return {
        "per_fold": per_fold,
        "note": "sample_std reflects stochastic seed noise only, not generalization error. Never divide d/std when zero_variance_flag is true.",
    }


def _align(value: float, direction: str) -> float:
    return value if direction == "higher" else -value


def eval_screening(receipts: list[dict[str, Any]], direction: str) -> dict[str, Any]:
    broken = [_align(float(r["local_score"]), direction) for r in receipts if r.get("category") == "broken"]
    valid = [_align(float(r["local_score"]), direction) for r in receipts if r.get("category") != "broken"]
    if not broken or not valid:
        return {"status": "insufficient_evidence", "n_broken": len(broken), "n_valid": len(valid)}
    auroc = auroc_mann_whitney(broken, valid)
    threshold = (max(broken) + min(valid)) / 2.0 if max(broken) < min(valid) else quantile(valid, 0.1)
    recall = sum(1 for b in broken if b < threshold) / len(broken)
    gap = min(valid) - max(broken)
    return {
        "status": "evaluated",
        "n_broken": len(broken),
        "n_valid": len(valid),
        "auroc": auroc,
        "broken_recall": recall,
        "strict_separation_gap": gap,
        "passed": bool(auroc is not None and auroc >= 0.80 and recall >= 0.80),
    }


def pairwise_concordance(items: list[dict[str, Any]], direction: str, close_margin: float | None = None) -> tuple[float | None, int]:
    concord = 0.0
    total = 0
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            ei = _align(float(items[i]["external_score"]), direction)
            ej = _align(float(items[j]["external_score"]), direction)
            if ei == ej:
                continue
            if close_margin is not None and abs(ei - ej) > close_margin:
                continue
            li = _align(float(items[i]["local_score"]), direction)
            lj = _align(float(items[j]["local_score"]), direction)
            total += 1
            if li == lj:
                concord += 0.5
            elif (li - lj) * (ei - ej) > 0:
                concord += 1.0
    if total == 0:
        return None, 0
    return concord / total, total


def eval_ordering(
    receipts: list[dict[str, Any]],
    direction: str,
    top_k: int,
    close_margin: float | None,
) -> dict[str, Any]:
    paired = [
        r
        for r in receipts
        if r.get("category") != "broken"
        and r.get("local_score") is not None
        and r.get("external_score") is not None
    ]
    if len(paired) < 3:
        return {"status": "insufficient_evidence", "n_items": len(paired)}
    loc_all = [_align(float(r["local_score"]), direction) for r in paired]
    ext_all = [_align(float(r["external_score"]), direction) for r in paired]
    global_rho = spearman_rho(loc_all, ext_all)
    global_pair_acc, n_global_pairs = pairwise_concordance(paired, direction)

    ranked_ext = sorted(paired, key=lambda r: _align(float(r["external_score"]), direction), reverse=True)
    top_items = ranked_ext[: min(top_k, len(ranked_ext))]
    top_rho = spearman_rho(
        [_align(float(r["local_score"]), direction) for r in top_items],
        [_align(float(r["external_score"]), direction) for r in top_items],
    )
    top_pair_acc, n_top_pairs = pairwise_concordance(top_items, direction, close_margin=close_margin)
    divergence = bool(
        global_rho is not None
        and top_pair_acc is not None
        and global_rho >= 0.70
        and top_pair_acc < 0.65
    )
    return {
        "status": "evaluated",
        "n_items": len(paired),
        "global_spearman_rho": global_rho,
        "global_pairwise_acc": global_pair_acc,
        "n_global_pairs": n_global_pairs,
        "top_k": len(top_items),
        "top_k_spearman_rho": top_rho,
        "top_k_pairwise_acc": top_pair_acc,
        "n_top_k_pairs": n_top_pairs,
        "global_vs_topk_divergence_warning": divergence,
    }


def eval_gain_estimation(
    receipts: list[dict[str, Any]],
    pairs: list[dict[str, str]] | None,
    direction: str,
) -> dict[str, Any]:
    by_id = {
        r["id"]: r
        for r in receipts
        if r.get("category") != "broken"
        and r.get("local_score") is not None
        and r.get("external_score") is not None
    }
    pair_list = pairs or []
    if not pair_list:
        baselines = [r for r in by_id.values() if r.get("category") == "baseline"]
        if baselines:
            parent_id = baselines[0]["id"]
            pair_list = [{"parent_id": parent_id, "candidate_id": rid} for rid in by_id if rid != parent_id]

    abs_err_model: list[float] = []
    abs_err_zero: list[float] = []
    sign_hits = 0
    sign_total = 0
    for pr in pair_list:
        pid, cid = pr["parent_id"], pr["candidate_id"]
        if pid not in by_id or cid not in by_id:
            continue
        ld = _align(float(by_id[cid]["local_score"]) - float(by_id[pid]["local_score"]), direction)
        ed = _align(float(by_id[cid]["external_score"]) - float(by_id[pid]["external_score"]), direction)
        abs_err_model.append(abs(ld - ed))
        abs_err_zero.append(abs(ed))
        if ed != 0.0:
            sign_total += 1
            if ld * ed > 0:
                sign_hits += 1

    if not abs_err_model:
        return {"status": "insufficient_evidence", "n_pairs": 0}
    mae_model = sum(abs_err_model) / len(abs_err_model)
    mae_zero = sum(abs_err_zero) / len(abs_err_zero)
    skill = (1.0 - mae_model / mae_zero) if mae_zero > 0.0 else None
    return {
        "status": "evaluated",
        "n_pairs": len(abs_err_model),
        "mae_model": mae_model,
        "mae_zero_change": mae_zero,
        "skill_vs_zero_change": skill,
        "beats_zero_change": bool(mae_model < mae_zero),
        "sign_agreement": (sign_hits / sign_total) if sign_total > 0 else None,
    }


def assign_trust_grade(
    screen: dict[str, Any],
    ordering: dict[str, Any],
    gain: dict[str, Any],
) -> tuple[str, str, str]:
    screen_eval = screen["status"] == "evaluated"
    order_eval = ordering["status"] == "evaluated"
    gain_eval = gain["status"] == "evaluated"

    if not screen_eval and not order_eval:
        return ("D", "D_insufficient: missing both broken controls and paired external receipts", "none_until_calibrated")

    if screen_eval and not screen["passed"]:
        return ("D", "D_failed: evaluator failed coarse broken-run screening", "do_not_use_until_fixed")

    top_acc = ordering.get("top_k_pairwise_acc")
    top_rho = ordering.get("top_k_spearman_rho")
    n_top_pairs = ordering.get("n_top_k_pairs", 0)
    beats_zero = bool(gain.get("beats_zero_change"))
    n_gain_pairs = gain.get("n_pairs", 0)

    if (
        screen_eval
        and screen["passed"]
        and order_eval
        and gain_eval
        and (top_acc is not None and top_acc >= 0.80)
        and (top_rho is not None and top_rho >= 0.70)
        and n_top_pairs >= 6
        and beats_zero
        and n_gain_pairs >= 4
    ):
        return ("A", "Strong screening, top-k close-leader ordering, and delta MAE beats zero-change forecast", "screen_rank_and_delta_estimate")

    if order_eval and (top_acc is not None and top_acc >= 0.70) and n_top_pairs >= 3 and (not screen_eval or screen["passed"]):
        return ("B", "Reliable ordering near leaders; gain magnitude not yet beating zero-change forecast or screening missing", "screen_and_rank_only")

    if screen_eval and screen["passed"]:
        return ("C", "Reliable for coarse failure screening only; close-leader ordering is weak or untested", "coarse_failure_screen_only")

    global_rho = ordering.get("global_spearman_rho")
    if order_eval and global_rho is not None and global_rho >= 0.60:
        return ("C", "Coarse global trend present, but top-k ordering or screening evidence is insufficient", "coarse_directional_check_only")

    return ("D", "D_failed: insufficient separation and weak ordering near selection boundary", "do_not_rank_candidates")


def calibrate(payload: dict[str, Any], top_k: int = 5, direction: str | None = None, close_margin: float | None = None) -> dict[str, Any]:
    eff_dir = direction or payload.get("direction", "higher")
    if eff_dir not in {"higher", "lower"}:
        raise ValueError("direction must be 'higher' or 'lower'")
    eff_margin = close_margin if close_margin is not None else payload.get("close_margin")
    parent_noise = compute_parent_noise(payload.get("parent_runs", {}))
    receipts = payload.get("receipts", [])
    screen = eval_screening(receipts, eff_dir)
    ordering = eval_ordering(receipts, eff_dir, top_k=top_k, close_margin=eff_margin)
    gain = eval_gain_estimation(receipts, payload.get("pairs"), eff_dir)
    grade, reason, rec_use = assign_trust_grade(screen, ordering, gain)

    limitations: list[str] = []
    if screen["status"] != "evaluated":
        limitations.append("No broken/negative-control runs evaluated for screening capability.")
    if ordering.get("global_vs_topk_divergence_warning"):
        limitations.append("Global Spearman rho is high but top-k pairwise accuracy is weak; do not rely on global correlation for close leaders.")
    if gain["status"] == "evaluated" and not gain["beats_zero_change"]:
        limitations.append("Delta MAE does not beat a zero-change forecast; do not treat local deltas as calibrated external gain predictions.")
    zero_folds = [f for f, d in parent_noise["per_fold"].items() if d.get("zero_variance_flag")]
    if zero_folds:
        limitations.append(f"Zero-variance parent noise on fold(s) {zero_folds}; d/std is undefined on those folds.")

    return {
        "evaluator_name": payload.get("evaluator_name", "unnamed"),
        "direction": eff_dir,
        "parent_noise": parent_noise,
        "capabilities": {
            "screening": screen,
            "ordering": ordering,
            "gain_estimation": gain,
        },
        "trust_grade": grade,
        "grade_reason": reason,
        "recommended_use": rec_use,
        "limitations": limitations,
    }


def check_candidate(
    noise_report: dict[str, Any],
    deltas: dict[str, float],
    primary_folds: list[str],
    guard_folds: list[str],
    warn_sigma: float = 2.0,
    reject_sigma: float = 2.0,
    guard_sigma: float = 3.0,
) -> dict[str, Any]:
    """Apply multi-fold sigma rule refusing z-scores on zero-variance folds."""
    per_fold_noise = noise_report.get("parent_noise", noise_report).get("per_fold", {})
    fold_details: dict[str, Any] = {}
    missing_or_zero: list[str] = []

    for fold in primary_folds + guard_folds:
        info = per_fold_noise.get(fold)
        d = deltas.get(fold)
        if info is None or d is None or not info.get("can_compute_zscore"):
            missing_or_zero.append(fold)
            fold_details[fold] = {
                "delta": d,
                "sigma": info.get("sample_std") if info else None,
                "zscore": None,
                "usable": False,
            }
        else:
            sigma = float(info["sample_std"])
            fold_details[fold] = {"delta": float(d), "sigma": sigma, "zscore": float(d) / sigma, "usable": True}

    if missing_or_zero:
        return {
            "verdict": "inconclusive",
            "reason": f"Missing or zero-variance noise on required fold(s): {missing_or_zero}",
            "folds": fold_details,
        }

    if any(fold_details[f]["zscore"] < -reject_sigma for f in primary_folds) or any(
        fold_details[f]["zscore"] < -guard_sigma for f in guard_folds
    ):
        return {"verdict": "reject_recommended", "reason": "Violated primary or guardrail negative-sigma floor", "folds": fold_details}

    if (
        all(fold_details[f]["zscore"] >= -1.0 for f in primary_folds)
        and any(fold_details[f]["zscore"] >= warn_sigma for f in primary_folds)
        and all(fold_details[f]["zscore"] >= -guard_sigma for f in guard_folds)
    ):
        return {"verdict": "adopt_recommended", "reason": "Cleared primary gain and guardrail conditions", "folds": fold_details}

    return {"verdict": "inconclusive", "reason": "Neither adopt nor reject sigma threshold met", "folds": fold_details}


def run_demo() -> int:
    parent_runs = {
        "F1": [0.501, 0.502, 0.500, 0.5015, 0.5005],
        "F2": [0.410, 0.414, 0.411, 0.409, 0.412],
        "F3": [0.600, 0.603, 0.597, 0.601, 0.599],
        "F_zero": [0.250, 0.250, 0.250, 0.250],
    }
    grade_a_payload = {
        "evaluator_name": "demo_grade_a",
        "direction": "higher",
        "parent_runs": parent_runs,
        "receipts": [
            {"id": "brk1", "category": "broken", "local_score": 0.05, "external_score": 0.04},
            {"id": "brk2", "category": "broken", "local_score": 0.10, "external_score": 0.08},
            {"id": "base", "category": "baseline", "local_score": 0.50, "external_score": 0.50},
            {"id": "c1", "category": "candidate", "local_score": 0.54, "external_score": 0.55},
            {"id": "c2", "category": "candidate", "local_score": 0.59, "external_score": 0.60},
            {"id": "c3", "category": "candidate", "local_score": 0.63, "external_score": 0.64},
            {"id": "c4", "category": "candidate", "local_score": 0.68, "external_score": 0.70},
        ],
    }
    # Global rho looks decent due to low baselines, but top-4 close leaders are scrambled and delta MAE loses to zero-change.
    grade_c_payload = {
        "evaluator_name": "demo_grade_c_scrambled_top",
        "direction": "higher",
        "parent_runs": parent_runs,
        "receipts": [
            {"id": "brk1", "category": "broken", "local_score": 0.01, "external_score": 0.02},
            {"id": "low1", "category": "baseline", "local_score": 0.10, "external_score": 0.12},
            {"id": "low2", "category": "baseline", "local_score": 0.20, "external_score": 0.21},
            {"id": "low3", "category": "baseline", "local_score": 0.30, "external_score": 0.31},
            {"id": "low4", "category": "baseline", "local_score": 0.40, "external_score": 0.40},
            {"id": "t1", "category": "candidate", "local_score": 0.85, "external_score": 0.60},
            {"id": "t2", "category": "candidate", "local_score": 0.62, "external_score": 0.61},
            {"id": "t3", "category": "candidate", "local_score": 0.79, "external_score": 0.62},
            {"id": "t4", "category": "candidate", "local_score": 0.58, "external_score": 0.63},
        ],
    }
    grade_d_payload = {
        "evaluator_name": "demo_grade_d_insufficient",
        "direction": "higher",
        "parent_runs": parent_runs,
        "receipts": [{"id": "only1", "category": "baseline", "local_score": 0.5, "external_score": 0.5}],
    }

    res_a = calibrate(grade_a_payload, top_k=5)
    res_c = calibrate(grade_c_payload, top_k=4)
    res_d = calibrate(grade_d_payload, top_k=5)

    assert res_a["trust_grade"] == "A", f"Expected A, got {res_a}"
    assert res_c["trust_grade"] == "C", f"Expected C, got {res_c}"
    assert res_d["trust_grade"] == "D", f"Expected D, got {res_d}"
    assert res_a["parent_noise"]["per_fold"]["F_zero"]["can_compute_zscore"] is False
    assert res_c["capabilities"]["ordering"]["global_vs_topk_divergence_warning"] is True

    cand_ok = check_candidate(res_a, {"F1": 0.0025, "F2": 0.001, "F3": -0.002}, ["F1", "F2"], ["F3"])
    cand_zero = check_candidate(res_a, {"F1": 0.0025, "F_zero": 0.01, "F3": 0.0}, ["F1", "F_zero"], ["F3"])
    assert cand_ok["verdict"] == "adopt_recommended"
    assert cand_zero["verdict"] == "inconclusive"

    print(
        json.dumps(
            {
                "demo_status": "PASS",
                "grade_a": res_a["trust_grade"],
                "grade_c": res_c["trust_grade"],
                "grade_c_divergence_warning": res_c["capabilities"]["ordering"]["global_vs_topk_divergence_warning"],
                "grade_d": res_d["trust_grade"],
                "zero_variance_guard_ok": not res_a["parent_noise"]["per_fold"]["F_zero"]["can_compute_zscore"],
                "check_candidate_adopt": cand_ok["verdict"],
                "check_candidate_zero_fold": cand_zero["verdict"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Compute parent_noise floor and A/B/C/D proxy trust calibration."
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in self-test comparing A/C/D evaluators.")
    sub = parser.add_subparsers(dest="command")

    p_cal = sub.add_parser("calibrate", help="Calibrate an evaluator from JSON input.")
    p_cal.add_argument("--input", type=Path, required=True)
    p_cal.add_argument("--top-k", type=int, default=5)
    p_cal.add_argument("--direction", choices=["higher", "lower"], default=None)
    p_cal.add_argument("--close-margin", type=float, default=None)
    p_cal.add_argument("--out", type=Path, default=None)

    p_chk = sub.add_parser("check-candidate", help="Evaluate candidate fold deltas against parent_noise.")
    p_chk.add_argument("--noise", type=Path, required=True)
    p_chk.add_argument("--deltas", type=Path, required=True)
    p_chk.add_argument("--primary-folds", required=True, help="Comma-separated primary fold IDs.")
    p_chk.add_argument("--guard-folds", default="", help="Comma-separated guardrail fold IDs.")
    p_chk.add_argument("--warn-sigma", type=float, default=2.0)
    p_chk.add_argument("--reject-sigma", type=float, default=2.0)
    p_chk.add_argument("--guard-sigma", type=float, default=3.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.demo:
        return run_demo()

    if args.command == "calibrate":
        payload = json.loads(args.input.read_text(encoding="utf-8"))
        report = calibrate(payload, top_k=args.top_k, direction=args.direction, close_margin=args.close_margin)
        text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(text, encoding="utf-8", newline="\n")
        print(text, end="")
        return 0

    if args.command == "check-candidate":
        noise = json.loads(args.noise.read_text(encoding="utf-8"))
        deltas = json.loads(args.deltas.read_text(encoding="utf-8"))
        primary = [x.strip() for x in args.primary_folds.split(",") if x.strip()]
        guards = [x.strip() for x in args.guard_folds.split(",") if x.strip()]
        res = check_candidate(
            noise,
            deltas,
            primary,
            guards,
            warn_sigma=args.warn_sigma,
            reject_sigma=args.reject_sigma,
            guard_sigma=args.guard_sigma,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["verdict"] != "reject_recommended" else 2

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
