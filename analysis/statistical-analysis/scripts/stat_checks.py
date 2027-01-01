#!/usr/bin/env python3
"""Pure-stdlib rigorous statistical checks for paired experiments and multiplicity."""

from __future__ import annotations

import argparse
import csv
import json
import math
import random
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Sequence


def _betacf(a: float, b: float, x: float) -> float:
    """Continued fraction for regularized incomplete beta function (Lentz method)."""
    max_iter = 200
    eps = 3.0e-12
    fpmin = 1.0e-30
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def betainc(a: float, b: float, x: float) -> float:
    """Regularized incomplete beta function I_x(a, b)."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    ln_bt = (
        math.lgamma(a + b)
        - math.lgamma(a)
        - math.lgamma(b)
        + a * math.log(x)
        + b * math.log(1.0 - x)
    )
    bt = math.exp(ln_bt)
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_two_sided_p(t_stat: float, df: int) -> float:
    """Exact two-sided p-value for Student's t distribution."""
    if df <= 0:
        return 1.0
    if math.isinf(t_stat):
        return 0.0
    x = df / (df + t_stat * t_stat)
    return min(1.0, max(0.0, betainc(0.5 * df, 0.5, x)))


def norm_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def norm_ppf(p: float) -> float:
    """Acklam rational approximation to the inverse standard normal CDF."""
    if not (0.0 < p < 1.0):
        raise ValueError(f"p must be in (0, 1), got {p}")
    a = (
        -3.969683028665376e01,
        2.209460984245205e02,
        -2.759285104469687e02,
        1.383577518672690e02,
        -3.066479806614716e01,
        2.506628277459239e00,
    )
    b = (
        -5.447609879822406e01,
        1.615858368580409e02,
        -1.556989798598866e02,
        6.680131188771972e01,
        -1.328068155288572e01,
    )
    c = (
        -7.784894002430293e-03,
        -3.223964580411365e-01,
        -2.400758277161838e00,
        -2.549732539343734e00,
        4.374664141464968e00,
        2.938163982698783e00,
    )
    d = (
        7.784695709041462e-03,
        3.224671290700398e-01,
        2.445134137142996e00,
        3.754408661907416e00,
    )
    plow = 0.02425
    phigh = 1.0 - plow
    if p < plow:
        q = math.sqrt(-2.0 * math.log(p))
        return (
            ((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]
        ) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)
    if p <= phigh:
        q = p - 0.5
        r = q * q
        return (
            (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q
        ) / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1.0)
    q = math.sqrt(-2.0 * math.log(1.0 - p))
    return -(
        ((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]
    ) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1.0)


def skewness_kurtosis(values: Sequence[float]) -> dict[str, float | None]:
    """Compute sample skewness, excess kurtosis, and Jarque-Bera chi-sq(2) proxy."""
    n = len(values)
    if n < 3:
        return {"skewness": None, "excess_kurtosis": None, "jb_stat": None, "jb_p": None}
    mu = statistics.fmean(values)
    m2 = sum((x - mu) ** 2 for x in values) / n
    if m2 <= 0.0:
        return {"skewness": 0.0, "excess_kurtosis": 0.0, "jb_stat": 0.0, "jb_p": 1.0}
    m3 = sum((x - mu) ** 3 for x in values) / n
    m4 = sum((x - mu) ** 4 for x in values) / n
    g1 = m3 / (m2 ** 1.5)
    g2 = m4 / (m2 ** 2.0) - 3.0
    jb = (n / 6.0) * (g1 * g1 + 0.25 * g2 * g2)
    # Chi-square with df=2 has exact survival function exp(-x / 2).
    jb_p = math.exp(-0.5 * jb)
    return {
        "skewness": round(g1, 4),
        "excess_kurtosis": round(g2, 4),
        "jb_stat": round(jb, 4),
        "jb_p": round(jb_p, 6),
    }


def _average_ranks(abs_vals: Sequence[float]) -> tuple[list[float], list[int]]:
    indexed = sorted(enumerate(abs_vals), key=lambda pair: pair[1])
    ranks = [0.0] * len(abs_vals)
    tie_sizes: list[int] = []
    i = 0
    while i < len(indexed):
        j = i
        while j < len(indexed) and indexed[j][1] == indexed[i][1]:
            j += 1
        avg_rank = 0.5 * (i + 1 + j)
        for k in range(i, j):
            ranks[indexed[k][0]] = avg_rank
        if j - i > 1:
            tie_sizes.append(j - i)
        i = j
    return ranks, tie_sizes


def wilcoxon_signed_rank(diffs: Sequence[float]) -> dict[str, float | int | None]:
    """Wilcoxon signed-rank test (zero-dropped) with rank-biserial correlation."""
    nz = [d for d in diffs if d != 0.0]
    nr = len(nz)
    if nr == 0:
        return {
            "n_nonzero": 0,
            "w_plus": 0.0,
            "w_minus": 0.0,
            "rank_biserial": 0.0,
            "z_approx": 0.0,
            "p_wilcoxon_approx": 1.0,
        }
    ranks, tie_sizes = _average_ranks([abs(d) for d in nz])
    w_plus = sum(r for d, r in zip(nz, ranks) if d > 0.0)
    w_minus = sum(r for d, r in zip(nz, ranks) if d < 0.0)
    total_rank = nr * (nr + 1) / 2.0
    r_rb = (w_plus - w_minus) / total_rank if total_rank > 0 else 0.0
    mean_w = 0.5 * total_rank
    tie_corr = sum(t ** 3 - t for t in tie_sizes) / 48.0
    var_w = nr * (nr + 1) * (2 * nr + 1) / 24.0 - tie_corr
    if var_w <= 0.0:
        z_val = 0.0
        p_val = 1.0
    else:
        diff_w = abs(w_plus - mean_w)
        # Continuity correction.
        z_num = max(0.0, diff_w - 0.5)
        z_val = math.copysign(z_num / math.sqrt(var_w), w_plus - mean_w)
        p_val = 2.0 * (1.0 - norm_cdf(abs(z_val)))
    return {
        "n_nonzero": nr,
        "w_plus": round(w_plus, 4),
        "w_minus": round(w_minus, 4),
        "rank_biserial": round(r_rb, 4),
        "z_approx": round(z_val, 4),
        "p_wilcoxon_approx": round(min(1.0, max(0.0, p_val)), 6),
    }


def _percentile(sorted_vals: Sequence[float], q: float) -> float:
    if not sorted_vals:
        raise ValueError("Empty sample")
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = int(math.ceil(pos))
    if lo == hi:
        return sorted_vals[lo]
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def bootstrap_ci(
    values: Sequence[float], n_boot: int = 2000, alpha: float = 0.05, seed: int = 42
) -> dict[str, list[float]]:
    rng = random.Random(seed)
    n = len(values)
    means: list[float] = []
    medians: list[float] = []
    for _ in range(n_boot):
        sample = [values[rng.randrange(n)] for _ in range(n)]
        means.append(statistics.fmean(sample))
        medians.append(statistics.median(sample))
    means.sort()
    medians.sort()
    lo_q = alpha / 2.0
    hi_q = 1.0 - alpha / 2.0
    return {
        "mean_ci": [round(_percentile(means, lo_q), 6), round(_percentile(means, hi_q), 6)],
        "median_ci": [
            round(_percentile(medians, lo_q), 6),
            round(_percentile(medians, hi_q), 6),
        ],
    }


def power_and_mde(
    n: int, alpha: float = 0.05, power: float = 0.80, target_dz: float | None = None
) -> dict[str, float | int | None]:
    """Two-sided normal-approx paired MDE (Cohen's dz) and required n."""
    if n < 2:
        raise ValueError("n must be >= 2")
    z_alpha = norm_ppf(1.0 - alpha / 2.0)
    z_beta = norm_ppf(power)
    # Small-df adjustment heuristic (+0.5 * z_alpha^2 / (n - 1)) via ncp ~= sqrt(n)*dz
    mde_dz = (z_alpha + z_beta) / math.sqrt(n)
    req_n: int | None = None
    if target_dz is not None:
        if abs(target_dz) <= 0.0:
            raise ValueError("target_dz must be non-zero")
        raw_n = ((z_alpha + z_beta) / abs(target_dz)) ** 2
        # Add 2 for small-sample t-tail margin on paired design.
        req_n = max(2, int(math.ceil(raw_n)) + 2)
    return {
        "n": n,
        "alpha": alpha,
        "power": power,
        "mde_dz": round(mde_dz, 4),
        "target_dz": target_dz,
        "required_n_for_target_dz": req_n,
    }


def adjust_pvalues(pvals: Sequence[float], alpha: float = 0.05) -> list[dict[str, float | int | bool]]:
    """Compute Bonferroni, Holm-Bonferroni, and Benjamini-Hochberg FDR q-values."""
    m = len(pvals)
    if m == 0:
        return []
    for p in pvals:
        if not (0.0 <= p <= 1.0):
            raise ValueError(f"p-value out of [0, 1]: {p}")

    bonf = [min(1.0, p * m) for p in pvals]

    order = sorted(range(m), key=lambda i: pvals[i])
    holm = [0.0] * m
    running_max = 0.0
    for rank_idx, orig_idx in enumerate(order):
        adj = min(1.0, pvals[orig_idx] * (m - rank_idx))
        running_max = max(running_max, adj)
        holm[orig_idx] = running_max

    bh = [0.0] * m
    running_min = 1.0
    for rank_idx in range(m - 1, -1, -1):
        orig_idx = order[rank_idx]
        adj = min(1.0, pvals[orig_idx] * m / (rank_idx + 1))
        running_min = min(running_min, adj)
        bh[orig_idx] = running_min

    rows = []
    for i, p in enumerate(pvals):
        rows.append(
            {
                "index": i,
                "p_raw": round(p, 6),
                "p_bonferroni": round(bonf[i], 6),
                "p_holm": round(holm[i], 6),
                "q_bh": round(bh[i], 6),
                "reject_bonferroni": bonf[i] < alpha,
                "reject_holm": holm[i] < alpha,
                "reject_bh": bh[i] < alpha,
            }
        )
    return rows


def analyze_paired_group(
    name: str,
    vals_a: Sequence[float] | None,
    vals_b: Sequence[float] | None,
    diffs: Sequence[float],
    alpha: float,
    power: float,
    n_boot: int,
    seed: int,
    min_effect: float,
) -> dict[str, object]:
    n = len(diffs)
    if n < 2:
        raise ValueError(f"Group '{name}' needs at least 2 paired observations, got {n}")
    mean_d = statistics.fmean(diffs)
    med_d = statistics.median(diffs)
    sd_d = statistics.stdev(diffs)
    se_d = sd_d / math.sqrt(n)
    if sd_d > 0.0:
        t_stat = mean_d / se_d
        p_t = student_t_two_sided_p(t_stat, n - 1)
        dz = mean_d / sd_d
        # Small-sample Hedges' gz factor J(df).
        j_factor = 1.0 - 3.0 / (4.0 * (n - 1) - 1.0) if n > 2 else 1.0
        gz = dz * j_factor
    else:
        t_stat = 0.0 if mean_d == 0.0 else math.copysign(math.inf, mean_d)
        p_t = 1.0 if mean_d == 0.0 else 0.0
        dz = 0.0 if mean_d == 0.0 else math.copysign(math.inf, mean_d)
        gz = dz

    norm_info = skewness_kurtosis(diffs)
    var_ratio: float | None = None
    if vals_a is not None and vals_b is not None and len(vals_a) >= 2 and len(vals_b) >= 2:
        va = statistics.variance(vals_a)
        vb = statistics.variance(vals_b)
        lo_v = min(va, vb)
        hi_v = max(va, vb)
        var_ratio = round(hi_v / lo_v, 4) if lo_v > 0.0 else (math.inf if hi_v > 0.0 else 1.0)

    wilc = wilcoxon_signed_rank(diffs)
    boot = bootstrap_ci(diffs, n_boot=n_boot, alpha=alpha, seed=seed)
    pwr = power_and_mde(n=n, alpha=alpha, power=power, target_dz=None)

    flags: list[str] = []
    if n < 15:
        flags.append("small_n_lt_15")
    sk = norm_info["skewness"]
    ku = norm_info["excess_kurtosis"]
    jbp = norm_info["jb_p"]
    if sk is not None and abs(sk) > 1.0:
        flags.append("skewed_abs_gt_1")
    if ku is not None and abs(ku) > 2.0:
        flags.append("heavy_or_flat_tails")
    if jbp is not None and jbp < 0.05:
        flags.append("jb_normality_rejected")
    if var_ratio is not None and (math.isinf(var_ratio) or var_ratio >= 4.0):
        flags.append("variance_ratio_ge_4")

    primary_p = float(wilc["p_wilcoxon_approx"]) if flags else p_t
    return {
        "group": name,
        "n": n,
        "mean_diff": round(mean_d, 6),
        "median_diff": round(med_d, 6),
        "sd_diff": round(sd_d, 6),
        "t_stat": round(t_stat, 4) if math.isfinite(t_stat) else str(t_stat),
        "p_paired_t": round(p_t, 6),
        "cohen_dz": round(dz, 4) if math.isfinite(dz) else str(dz),
        "hedges_gz": round(gz, 4) if math.isfinite(gz) else str(gz),
        "normality_proxy": norm_info,
        "variance_ratio": var_ratio if var_ratio is None or math.isfinite(var_ratio) else "inf",
        "wilcoxon": wilc,
        "bootstrap": boot,
        "power_mde": pwr,
        "assumption_flags": flags,
        "primary_test": "wilcoxon" if flags else "paired_t",
        "primary_p_raw": round(primary_p, 6),
        "min_effect_threshold": min_effect,
    }


def assign_verdicts(
    groups: list[dict[str, object]], alpha: float, min_effect: float
) -> list[dict[str, object]]:
    pvals = [float(g["primary_p_raw"]) for g in groups]
    adj = adjust_pvalues(pvals, alpha=alpha)
    for g, a in zip(groups, adj):
        g["multiplicity"] = a
        boot = g["bootstrap"]
        assert isinstance(boot, dict)
        mean_ci = boot["mean_ci"]
        med_ci = boot["median_ci"]
        flags = list(g["assumption_flags"])  # type: ignore[arg-type]
        dz_raw = g["cohen_dz"]
        abs_dz = abs(float(dz_raw)) if isinstance(dz_raw, (int, float)) else math.inf
        mde_dz = float(g["power_mde"]["mde_dz"])  # type: ignore[index]
        ci = med_ci if flags else mean_ci
        ci_excludes_zero = (ci[0] > 0.0) or (ci[1] < 0.0)
        eff_val = float(g["median_diff"]) if flags else float(g["mean_diff"])
        meets_min_effect = abs(eff_val) >= min_effect
        raw_sig = float(a["p_raw"]) < alpha
        bh_sig = bool(a["reject_bh"])

        if bh_sig and ci_excludes_zero and meets_min_effect:
            verdict = "supported_nonparam" if flags else "supported"
        elif raw_sig and (not bh_sig or not ci_excludes_zero or not meets_min_effect):
            verdict = "stat_only_fragile"
        elif (not raw_sig) and abs_dz < mde_dz and not ci_excludes_zero:
            verdict = "underpowered_inconclusive"
        elif flags and not ci_excludes_zero:
            verdict = "assumption_violation_use_nonparam"
        else:
            verdict = "null_or_opposite"
        g["verdict_rule"] = "multiplicity_and_effect_and_ci_required_no_bare_p"
        g["verdict"] = verdict
    return groups


def load_csv_groups(
    path: Path,
    col_a: str | None,
    col_b: str | None,
    col_diff: str | None,
    group_col: str | None,
) -> dict[str, tuple[list[float] | None, list[float] | None, list[float]]]:
    buckets_a: dict[str, list[float]] = defaultdict(list)
    buckets_b: dict[str, list[float]] = defaultdict(list)
    buckets_d: dict[str, list[float]] = defaultdict(list)
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError("CSV has no header row")
        fields = set(reader.fieldnames)
        if group_col and group_col not in fields:
            raise ValueError(f"Missing --group-col '{group_col}' in CSV header: {reader.fieldnames}")
        if col_diff and col_diff not in fields:
            raise ValueError(f"Missing --col-diff '{col_diff}' in CSV header: {reader.fieldnames}")
        if not col_diff:
            if not col_a or not col_b:
                raise ValueError("Provide either --col-diff or both --col-a and --col-b")
            for col in (col_a, col_b):
                if col not in fields:
                    raise ValueError(f"Missing column '{col}' in CSV header: {reader.fieldnames}")
        for row in reader:
            gname = row[group_col].strip() if group_col else "all"
            if col_diff:
                buckets_d[gname].append(float(row[col_diff]))
            else:
                va = float(row[col_a])  # type: ignore[index]
                vb = float(row[col_b])  # type: ignore[index]
                buckets_a[gname].append(va)
                buckets_b[gname].append(vb)
                buckets_d[gname].append(vb - va)
    result: dict[str, tuple[list[float] | None, list[float] | None, list[float]]] = {}
    for gname, ds in buckets_d.items():
        if col_diff:
            result[gname] = (None, None, ds)
        else:
            result[gname] = (buckets_a[gname], buckets_b[gname], ds)
    return result


def build_demo_data() -> dict[str, tuple[list[float] | None, list[float] | None, list[float]]]:
    # Synthetic paired slices: one consistent gain, one noisy borderline, one outlier-skewed, one flat.
    base_1 = [0.42, 0.45, 0.48, 0.44, 0.50, 0.47, 0.43, 0.49, 0.46, 0.41, 0.52, 0.46, 0.44, 0.48, 0.47, 0.45]
    cand_1 = [0.48, 0.52, 0.53, 0.49, 0.55, 0.51, 0.50, 0.56, 0.50, 0.46, 0.57, 0.52, 0.49, 0.53, 0.51, 0.50]

    base_2 = [0.51, 0.49, 0.53, 0.50, 0.48, 0.52, 0.50, 0.47, 0.54, 0.49, 0.51, 0.50]
    cand_2 = [0.53, 0.50, 0.55, 0.51, 0.47, 0.53, 0.49, 0.50, 0.55, 0.48, 0.53, 0.51]

    base_3 = [0.30, 0.31, 0.29, 0.30, 0.32, 0.31, 0.30, 0.29, 0.31, 0.30, 0.32, 0.30]
    cand_3 = [0.31, 0.31, 0.28, 0.30, 0.32, 0.30, 0.31, 0.28, 0.32, 0.30, 0.31, 0.58]

    base_4 = [0.60, 0.62, 0.58, 0.61, 0.59, 0.63, 0.57, 0.60, 0.62, 0.59]
    cand_4 = [0.59, 0.63, 0.57, 0.60, 0.61, 0.62, 0.58, 0.59, 0.63, 0.58]

    return {
        "slice_consistent_gain": (base_1, cand_1, [b - a for a, b in zip(base_1, cand_1)]),
        "slice_small_fragile": (base_2, cand_2, [b - a for a, b in zip(base_2, cand_2)]),
        "slice_outlier_skewed": (base_3, cand_3, [b - a for a, b in zip(base_3, cand_3)]),
        "slice_null_noise": (base_4, cand_4, [b - a for a, b in zip(base_4, cand_4)]),
    }


def format_text(payload: dict[str, object]) -> str:
    lines: list[str] = ["=== Statistical Checks Summary ==="]
    if "groups" in payload:
        groups = payload["groups"]
        assert isinstance(groups, list)
        lines.append(
            f"{'group':<24} {'n':>3} {'mean_d':>9} {'dz':>7} {'r_rb':>7} "
            f"{'p_raw':>9} {'q_bh':>9} {'MDE_dz':>7} {'verdict'}"
        )
        for g in groups:
            m = g["multiplicity"]
            w = g["wilcoxon"]
            pm = g["power_mde"]
            lines.append(
                f"{g['group']:<24} {g['n']:>3} {g['mean_diff']:>9.5f} "
                f"{str(g['cohen_dz']):>7} {w['rank_biserial']:>7.3f} "
                f"{m['p_raw']:>9.5f} {m['q_bh']:>9.5f} {pm['mde_dz']:>7.3f} {g['verdict']}"
            )
            flags = g["assumption_flags"]
            if flags:
                lines.append(f"  flags[{g['primary_test']}]: {', '.join(flags)}")
            lines.append(
                f"  boot_mean_CI={g['bootstrap']['mean_ci']} boot_med_CI={g['bootstrap']['median_ci']}"
            )
    if "multiplicity_only" in payload:
        lines.append("index  p_raw     p_bonf    p_holm    q_bh      BH     Holm   Bonf")
        for r in payload["multiplicity_only"]:  # type: ignore[union-attr]
            lines.append(
                f"{r['index']:<6} {r['p_raw']:<9.5f} {r['p_bonferroni']:<9.5f} "
                f"{r['p_holm']:<9.5f} {r['q_bh']:<9.5f} "
                f"{str(r['reject_bh']):<6} {str(r['reject_holm']):<6} {r['reject_bonferroni']}"
            )
    if "power_estimate" in payload:
        pe = payload["power_estimate"]
        lines.append(f"Power/MDE: {json.dumps(pe, ensure_ascii=False)}")
    lines.append("Rule: Never decide from bare p-values; check multiplicity, effect size, CI, and assumptions.")
    return "\n".join(lines)


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Rigorous paired statistical checks using pure Python 3.10+ stdlib."
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in synthetic demo dataset.")
    parser.add_argument("--input", type=Path, help="Input CSV file with paired columns or diff column.")
    parser.add_argument("--col-a", type=str, help="Baseline column name in CSV.")
    parser.add_argument("--col-b", type=str, help="Candidate column name in CSV.")
    parser.add_argument("--col-diff", type=str, help="Precomputed (candidate - baseline) diff column.")
    parser.add_argument("--group-col", type=str, help="Optional column grouping multiple tests for FDR.")
    parser.add_argument("--pvalues", type=str, help="Comma-separated raw p-values for multiplicity correction.")
    parser.add_argument("--power-n", type=int, help="Sample size n for MDE / power calculation.")
    parser.add_argument("--target-dz", type=float, help="Target Cohen's dz for sample-size estimate.")
    parser.add_argument("--alpha", type=float, default=0.05, help="Significance threshold (default: 0.05).")
    parser.add_argument("--power", type=float, default=0.80, help="Target statistical power (default: 0.80).")
    parser.add_argument("--min-effect", type=float, default=0.0, help="Minimum raw effect size threshold (SESOI).")
    parser.add_argument("--n-boot", type=int, default=2000, help="Bootstrap resamples (default: 2000).")
    parser.add_argument("--seed", type=int, default=42, help="RNG seed for bootstrap (default: 42).")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="Output format.")
    parser.add_argument("--output", type=Path, help="Optional output file path.")
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if not (0.0 < args.alpha < 1.0):
        print("Error: --alpha must be in (0, 1).", file=sys.stderr)
        return 2
    if not (0.0 < args.power < 1.0):
        print("Error: --power must be in (0, 1).", file=sys.stderr)
        return 2
    if args.n_boot < 100:
        print("Error: --n-boot must be >= 100.", file=sys.stderr)
        return 2

    payload: dict[str, object] = {}
    did_work = False

    if args.demo or args.input:
        dataset = (
            build_demo_data()
            if args.demo
            else load_csv_groups(args.input, args.col_a, args.col_b, args.col_diff, args.group_col)
        )
        groups = [
            analyze_paired_group(
                name=gname,
                vals_a=va,
                vals_b=vb,
                diffs=ds,
                alpha=args.alpha,
                power=args.power,
                n_boot=args.n_boot,
                seed=args.seed,
                min_effect=args.min_effect,
            )
            for gname, (va, vb, ds) in dataset.items()
        ]
        assign_verdicts(groups, alpha=args.alpha, min_effect=args.min_effect)
        payload["groups"] = groups
        if args.demo and args.min_effect == 0.0:
            payload["note"] = "Demo uses synthetic data and min_effect=0.0; set --min-effect for domain SESOI."
        did_work = True

    if args.pvalues:
        pvals = [float(tok.strip()) for tok in args.pvalues.split(",") if tok.strip()]
        payload["multiplicity_only"] = adjust_pvalues(pvals, alpha=args.alpha)
        did_work = True

    if args.power_n is not None or args.demo:
        pn = args.power_n if args.power_n is not None else 12
        tdz = args.target_dz if args.target_dz is not None else (0.5 if args.demo else None)
        payload["power_estimate"] = power_and_mde(pn, alpha=args.alpha, power=args.power, target_dz=tdz)
        did_work = True

    if not did_work:
        print("Error: specify --demo, --input, --pvalues, or --power-n (see --help).", file=sys.stderr)
        return 2

    rendered = (
        json.dumps(payload, indent=2, ensure_ascii=False)
        if args.format == "json"
        else format_text(payload)
    )
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8", newline="\n")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
