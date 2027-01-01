#!/usr/bin/env python3
"""Pre-training measurement contract audit and Null/Shuffled/Mean/Oracle sanity baselines."""
from __future__ import annotations

import argparse
import csv
import json
import math
import random
import sys
from pathlib import Path
from typing import Any


def _safe_float(x: Any) -> float:
    if x is None:
        return math.nan
    if isinstance(x, bool):
        return 1.0 if x else 0.0
    s = str(x).strip()
    if s == "" or s.lower() in ("na", "n/a", "none", "null"):
        return math.nan
    try:
        return float(s)
    except ValueError:
        return math.nan


def _parse_bool(x: Any) -> bool:
    if isinstance(x, bool):
        return x
    if isinstance(x, (int, float)):
        return bool(x) and not (isinstance(x, float) and math.isnan(x))
    s = str(x).strip().lower()
    return s in ("1", "true", "t", "yes", "y")


def _load_matrix(path: Path, key: str | None = None) -> tuple[list[str], list[list[float]]]:
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh, delimiter=delim)
            header = next(reader, None)
            if not header or len(header) < 2:
                raise ValueError(f"Expected ID column + >=1 feature column in {path}")
            cols = [c.strip() for c in header[1:]]
            rows = []
            for r in reader:
                if not r:
                    continue
                vals = [_safe_float(r[j + 1] if (j + 1) < len(r) else "") for j in range(len(cols))]
                rows.append(vals)
            return cols, rows
    if ext in (".npy", ".npz"):
        try:
            import numpy as np  # type: ignore
        except ImportError as exc:
            raise RuntimeError("Loading .npy/.npz requires numpy.") from exc
        if ext == ".npy":
            arr = np.load(path)
        else:
            with np.load(path, allow_pickle=False) as z:
                k = key or ("y" if "y" in z.files else z.files[0])
                arr = z[k]
        arr2 = np.atleast_2d(np.asarray(arr, dtype=float))
        return [f"f_{j}" for j in range(arr2.shape[1])], arr2.tolist()
    raise ValueError(f"Unsupported matrix format: {ext} (expected .csv, .tsv, .npy, .npz)")


def _load_mask(path: Path, n_rows: int, n_cols: int, key: str | None = None) -> list[list[bool]]:
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh, delimiter=delim)
            header = next(reader, None)
            if not header:
                raise ValueError(f"Empty mask file: {path}")
            mask: list[list[bool]] = []
            for r in reader:
                if not r:
                    continue
                mask.append([_parse_bool(r[j + 1] if (j + 1) < len(r) else "0") for j in range(n_cols)])
    elif ext in (".npy", ".npz"):
        try:
            import numpy as np  # type: ignore
        except ImportError as exc:
            raise RuntimeError("Loading .npy/.npz mask requires numpy.") from exc
        if ext == ".npy":
            arr = np.load(path)
        else:
            with np.load(path, allow_pickle=False) as z:
                k = key or ("measured_mask" if "measured_mask" in z.files else z.files[0])
                arr = z[k]
        arr2 = np.atleast_2d(arr).astype(bool)
        mask = arr2.tolist()
    else:
        raise ValueError(f"Unsupported mask format: {ext}")
    if len(mask) != n_rows or any(len(r) != n_cols for r in mask):
        raise ValueError(f"Mask shape mismatch: expected ({n_rows}, {n_cols})")
    return mask


def _quantile(sorted_vals: list[float], q: float) -> float:
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _ranks_with_ties(vals: list[float]) -> list[float]:
    n = len(vals)
    order = sorted(range(n), key=lambda i: vals[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg_rank = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg_rank
        i = j + 1
    return ranks


def _pearson(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 2:
        return None
    ma = sum(a) / n
    mb = sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 1e-18 or vb <= 1e-18:
        return None
    cov = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    return cov / math.sqrt(va * vb)


def _spearman(a: list[float], b: list[float]) -> float | None:
    if len(a) < 2:
        return None
    return _pearson(_ranks_with_ties(a), _ranks_with_ties(b))


def _metrics(y_true: list[float], y_pred: list[float]) -> dict[str, float | None]:
    n = len(y_true)
    if n == 0:
        return {"n": 0, "mae": None, "rmse": None, "pearson": None, "spearman": None}
    abs_err = sum(abs(t - p) for t, p in zip(y_true, y_pred))
    sq_err = sum((t - p) ** 2 for t, p in zip(y_true, y_pred))
    pr = _pearson(y_true, y_pred)
    sr = _spearman(y_true, y_pred)
    return {
        "n": n,
        "mae": round(abs_err / n, 6),
        "rmse": round(math.sqrt(sq_err / n), 6),
        "pearson": round(pr, 6) if pr is not None else None,
        "spearman": round(sr, 6) if sr is not None else None,
    }


def _infer_scale_hint(vals: list[float]) -> dict[str, Any]:
    if not vals:
        return {"hint": "empty", "integer_fraction": None, "zero_fraction": None, "negative_fraction": None}
    n = len(vals)
    vmin, vmax = min(vals), max(vals)
    int_frac = sum(1 for v in vals if abs(v - round(v)) < 1e-6) / n
    zero_frac = sum(1 for v in vals if v == 0.0) / n
    neg_frac = sum(1 for v in vals if v < 0.0) / n
    if neg_frac > 0.01:
        hint = "centered_or_delta_response (contains negatives)"
    elif vmin >= 0.0 and vmax <= 1.0:
        hint = "probability_or_unit_scaled_[0,1]"
    elif vmin >= 0.0 and int_frac > 0.98 and vmax >= 10.0:
        hint = "raw_integer_counts_like"
    elif vmin >= 0.0 and vmax <= 20.0 and int_frac < 0.95:
        hint = "log1p_or_normalized_nonnegative_like"
    else:
        hint = "unbounded_positive_scale_check_units"
    return {
        "hint": hint,
        "integer_fraction": round(int_frac, 5),
        "zero_fraction": round(zero_frac, 5),
        "negative_fraction": round(neg_frac, 5),
    }


def run_audit(
    col_names: list[str],
    y_true: list[list[float]],
    *,
    mask: list[list[bool]] | None = None,
    y_pred: list[list[float]] | None = None,
    allow_negative: bool = True,
    loo_mean: bool = False,
    seed: int = 42,
) -> dict[str, Any]:
    n_rows = len(y_true)
    n_cols = len(col_names)
    if mask is None:
        mask = [[True] * n_cols for _ in range(n_rows)]

    nan_measured = inf_measured = neg_measured = 0
    unmeasured_count = 0
    unmeasured_zero_count = 0
    unmeasured_nan_count = 0

    measured_vals: list[float] = []
    measured_coords: list[tuple[int, int, float]] = []
    feat_vals: list[list[float]] = [[] for _ in range(n_cols)]

    for i in range(n_rows):
        for j in range(n_cols):
            v = y_true[i][j]
            if not mask[i][j]:
                unmeasured_count += 1
                if math.isnan(v):
                    unmeasured_nan_count += 1
                elif v == 0.0:
                    unmeasured_zero_count += 1
                continue
            if math.isnan(v):
                nan_measured += 1
            elif math.isinf(v):
                inf_measured += 1
            else:
                if v < 0.0:
                    neg_measured += 1
                measured_vals.append(v)
                measured_coords.append((i, j, v))
                feat_vals[j].append(v)

    issues: list[dict[str, str]] = []
    if nan_measured > 0:
        issues.append({"severity": "FAIL", "code": "nan_in_measured", "message": f"{nan_measured} NaN values inside measured_mask=True"})
    if inf_measured > 0:
        issues.append({"severity": "FAIL", "code": "inf_in_measured", "message": f"{inf_measured} Inf values inside measured_mask=True"})
    if not allow_negative and neg_measured > 0:
        issues.append({"severity": "FAIL", "code": "negative_disallowed", "message": f"{neg_measured} negative measured values found"})
    if unmeasured_count > 0 and unmeasured_zero_count > 0:
        issues.append(
            {
                "severity": "WARN",
                "code": "unmeasured_filled_zero",
                "message": f"{unmeasured_zero_count}/{unmeasured_count} unmeasured entries contain 0.0 — never drop measured_mask or treat as true zeros",
            }
        )

    # Distribution & variance inflation diagnostics
    if measured_vals:
        sv = sorted(measured_vals)
        mean = sum(sv) / len(sv)
        var = sum((x - mean) ** 2 for x in sv) / len(sv)
        std = math.sqrt(var)
        iqr = _quantile(sv, 0.75) - _quantile(sv, 0.25)
        outliers = sum(1 for x in sv if std > 1e-12 and abs((x - mean) / std) > 5.0)
        stats: dict[str, Any] = {
            "count": len(sv),
            "min": round(sv[0], 6),
            "q05": round(_quantile(sv, 0.05), 6),
            "median": round(_quantile(sv, 0.5), 6),
            "q95": round(_quantile(sv, 0.95), 6),
            "max": round(sv[-1], 6),
            "mean": round(mean, 6),
            "std": round(std, 6),
            "variance": round(var, 6),
            "iqr": round(iqr, 6),
            "outliers_z_gt_5": outliers,
        }
    else:
        stats = {"count": 0}
        issues.append({"severity": "FAIL", "code": "no_measured_values", "message": "No finite measured values available"})

    feat_vars = []
    const_features = []
    for j, fv in enumerate(feat_vals):
        if len(fv) < 2:
            continue
        fm = sum(fv) / len(fv)
        fvar = sum((x - fm) ** 2 for x in fv) / len(fv)
        feat_vars.append(fvar)
        if fvar <= 1e-12:
            const_features.append(col_names[j])
    var_ratio = None
    if feat_vars:
        sfv = sorted(feat_vars)
        p01 = max(1e-12, _quantile(sfv, 0.01))
        p99 = _quantile(sfv, 0.99)
        var_ratio = round(p99 / p01, 2)
        if var_ratio > 1e4:
            issues.append(
                {
                    "severity": "WARN",
                    "code": "variance_inflation",
                    "message": f"Feature variance ratio p99/p01={var_ratio} (>1e4); check heteroscedasticity or scaling",
                }
            )
    if const_features:
        issues.append(
            {
                "severity": "WARN",
                "code": "constant_features",
                "message": f"{len(const_features)} constant features detected (e.g., {', '.join(const_features[:5])})",
            }
        )

    # Sanity baselines computed strictly on finite measured entries
    flat_true = [v for _, _, v in measured_coords]
    null_pred = [0.0] * len(flat_true)
    rng = random.Random(seed)
    shuf_pred = list(flat_true)
    rng.shuffle(shuf_pred)

    feat_sum = [sum(fv) for fv in feat_vals]
    feat_cnt = [len(fv) for fv in feat_vals]
    mean_pred = []
    for _, j, v in measured_coords:
        if loo_mean and feat_cnt[j] > 1:
            mean_pred.append((feat_sum[j] - v) / (feat_cnt[j] - 1))
        else:
            mean_pred.append(feat_sum[j] / max(1, feat_cnt[j]))

    baselines: dict[str, Any] = {
        "null_zero": _metrics(flat_true, null_pred),
        "shuffled": _metrics(flat_true, shuf_pred),
        "mean_common_response": _metrics(flat_true, mean_pred),
        "oracle": _metrics(flat_true, flat_true),
    }
    if y_pred is not None:
        if len(y_pred) != n_rows or any(len(r) != n_cols for r in y_pred):
            raise ValueError(f"Prediction shape mismatch: expected ({n_rows}, {n_cols})")
        cand_flat = []
        cand_bad = 0
        for i, j, _ in measured_coords:
            pv = y_pred[i][j]
            if not math.isfinite(pv):
                cand_bad += 1
                cand_flat.append(0.0)
            else:
                cand_flat.append(pv)
        if cand_bad:
            issues.append({"severity": "FAIL", "code": "invalid_in_pred", "message": f"{cand_bad} NaN/Inf in candidate predictions"})
        baselines["candidate"] = _metrics(flat_true, cand_flat)

    n_fail = sum(1 for x in issues if x["severity"] == "FAIL")
    n_warn = sum(1 for x in issues if x["severity"] == "WARN")
    overall = "FAIL" if n_fail else ("WARN" if n_warn else "PASS")

    return {
        "overall_status": overall,
        "shape": [n_rows, n_cols],
        "mask_summary": {
            "total_entries": n_rows * n_cols,
            "measured_valid": len(measured_coords),
            "unmeasured": unmeasured_count,
            "unmeasured_zeros": unmeasured_zero_count,
            "unmeasured_nans": unmeasured_nan_count,
            "nan_in_measured": nan_measured,
            "inf_in_measured": inf_measured,
            "negative_in_measured": neg_measured,
        },
        "scale_hint": _infer_scale_hint(measured_vals),
        "distribution": stats,
        "feature_variance": {
            "n_constant_features": len(const_features),
            "constant_examples": const_features[:10],
            "p99_over_p01": var_ratio,
        },
        "loo_mean_used": loo_mean,
        "baselines": baselines,
        "issues": issues,
    }


def _demo_data(seed: int) -> tuple[list[str], list[list[float]], list[list[bool]], list[list[float]]]:
    rng = random.Random(seed)
    n_rows, n_cols = 30, 12
    cols = [f"feat_{j:02d}" for j in range(n_cols)]
    common = [rng.gauss(0.0, 0.9) for _ in range(n_cols)]
    common[0] = 0.0  # constant feature demo
    y_true: list[list[float]] = []
    mask: list[list[bool]] = []
    y_pred: list[list[float]] = []
    for i in range(n_rows):
        row_t = []
        row_m = []
        row_p = []
        for j in range(n_cols):
            is_meas = rng.random() > 0.12
            row_m.append(is_meas)
            if not is_meas:
                row_t.append(0.0)  # intentionally unmeasured zero placeholder
                row_p.append(0.0)
            elif j == 0:
                row_t.append(0.0)
                row_p.append(0.0)
            else:
                val = common[j] + rng.gauss(0.0, 0.35)
                if i == 5 and j == 3:
                    val = 7.5  # outlier demo
                row_t.append(round(val, 4))
                row_p.append(round(val + rng.gauss(0.0, 0.22), 4))
        y_true.append(row_t)
        mask.append(row_m)
        y_pred.append(row_p)
    return cols, y_true, mask, y_pred


def _print_report(rep: dict[str, Any]) -> None:
    print(f"=== Measurement Sanity Check: {rep['overall_status']} ===")
    ms = rep["mask_summary"]
    print(
        f"Shape={rep['shape']} | measured_valid={ms['measured_valid']}/{ms['total_entries']} "
        f"| unmeasured={ms['unmeasured']} (zeros={ms['unmeasured_zeros']}, nans={ms['unmeasured_nans']})"
    )
    print(f"Scale hint: {rep['scale_hint']['hint']}")
    d = rep["distribution"]
    if d.get("count"):
        print(
            f"Stats: min={d['min']} med={d['median']} max={d['max']} mean={d['mean']} "
            f"std={d['std']} IQR={d['iqr']} outliers(|z|>5)={d['outliers_z_gt_5']}"
        )
    print(f"Variance ratio p99/p01={rep['feature_variance']['p99_over_p01']} | constant_feats={rep['feature_variance']['n_constant_features']}")
    print("Baselines (measured entries only):")
    for name, b in rep["baselines"].items():
        print(f"  {name:22s} n={b['n']:4d}  MAE={b['mae']}  RMSE={b['rmse']}  r={b['pearson']}  rho={b['spearman']}")
    for it in rep["issues"]:
        print(f"[{it['severity']}] {it['code']}: {it['message']}")


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Audit measurement contract and compute Null/Shuffled/Mean/Oracle sanity baselines.")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--y-true", help="Ground-truth matrix (.csv/.tsv/.npy/.npz).")
    src.add_argument("--demo", action="store_true", help="Run pure-stdlib synthetic demo.")
    p.add_argument("--y-pred", default=None, help="Optional candidate predictions matching --y-true shape.")
    p.add_argument("--mask", default=None, help="Optional boolean measured_mask file matching --y-true shape.")
    p.add_argument("--y-key", default=None, help="Array key when --y-true is .npz.")
    p.add_argument("--pred-key", default=None, help="Array key when --y-pred is .npz.")
    p.add_argument("--mask-key", default=None, help="Array key when --mask is .npz.")
    p.add_argument("--disallow-negative", action="store_true", help="Flag negative measured values as FAIL.")
    p.add_argument("--loo-mean", action="store_true", help="Use leave-one-out per-feature mean baseline.")
    p.add_argument("--seed", type=int, default=42, help="Random seed for shuffled baseline / demo.")
    p.add_argument("--json-out", default=None, help="Optional JSON report output path.")
    p.add_argument("--fail-on-error", action="store_true", help="Exit with code 1 when overall status is FAIL.")
    return p


def main() -> int:
    args = build_arg_parser().parse_args()
    if args.demo:
        cols, y_true, mask, y_pred = _demo_data(args.seed)
    else:
        yt_path = Path(args.y_true)
        if not yt_path.exists():
            print(f"[ERROR] File not found: {yt_path}", file=sys.stderr)
            return 2
        cols, y_true = _load_matrix(yt_path, key=args.y_key)
        mask = _load_mask(Path(args.mask), len(y_true), len(cols), key=args.mask_key) if args.mask else None
        y_pred = _load_matrix(Path(args.y_pred), key=args.pred_key)[1] if args.y_pred else None

    rep = run_audit(
        cols,
        y_true,
        mask=mask,
        y_pred=y_pred,
        allow_negative=not args.disallow_negative,
        loo_mean=args.loo_mean,
        seed=args.seed,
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
