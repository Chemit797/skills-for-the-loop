#!/usr/bin/env python3
"""Low-memory streaming .h5ad/.npz/.csv profiler to single-file offline HTML explorer."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import html
import json
import math
import random
import sys
from collections import Counter
from pathlib import Path
from typing import Any

MAX_CAT_LEVELS = 40
MAX_HIST_BINS = 24
DEFAULT_MAX_POINTS = 8000
DEFAULT_MAX_GENES_COLOR = 40
DEFAULT_CHUNK_SIZE = 2048


def _decode_val(val: Any) -> Any:
    if isinstance(val, bytes):
        return val.decode("utf-8", errors="replace")
    if hasattr(val, "item") and not isinstance(val, (str, bytes)):
        try:
            v = val.item()
            if isinstance(v, bytes):
                return v.decode("utf-8", errors="replace")
            return v
        except Exception:
            return str(val)
    return val


def _safe_float(val: Any) -> float | None:
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _histogram(values: list[float], bins: int = MAX_HIST_BINS) -> dict[str, Any]:
    clean = [v for v in values if math.isfinite(v)]
    if not clean:
        return {"edges": [], "counts": [], "min": None, "max": None, "mean": None, "median": None}
    vmin = min(clean)
    vmax = max(clean)
    clean_sorted = sorted(clean)
    n = len(clean_sorted)
    median = clean_sorted[n // 2] if n % 2 else 0.5 * (clean_sorted[n // 2 - 1] + clean_sorted[n // 2])
    mean = sum(clean_sorted) / n
    if vmax <= vmin:
        return {
            "edges": [round(vmin, 6), round(vmax + 1.0, 6)],
            "counts": [n],
            "min": round(vmin, 6),
            "max": round(vmax, 6),
            "mean": round(mean, 6),
            "median": round(median, 6),
        }
    width = (vmax - vmin) / bins
    counts = [0] * bins
    for v in clean_sorted:
        idx = int((v - vmin) / width)
        if idx >= bins:
            idx = bins - 1
        counts[idx] += 1
    edges = [round(vmin + i * width, 6) for i in range(bins + 1)]
    return {
        "edges": edges,
        "counts": counts,
        "min": round(vmin, 6),
        "max": round(vmax, 6),
        "mean": round(mean, 6),
        "median": round(median, 6),
    }


def _quantile(sorted_vals: list[float], q: float) -> float | None:
    if not sorted_vals:
        return None
    pos = q * (len(sorted_vals) - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, len(sorted_vals) - 1)
    frac = pos - lo
    return sorted_vals[lo] * (1.0 - frac) + sorted_vals[hi] * frac


def _load_gene_list(path: str | None) -> list[str]:
    if not path:
        return []
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig").strip()
    if not text:
        return []
    if p.suffix.lower() == ".json":
        obj = json.loads(text)
        if isinstance(obj, list):
            return [str(x).strip() for x in obj if str(x).strip()]
        if isinstance(obj, dict):
            for key in ("genes", "panel", "features", "var_names"):
                if isinstance(obj.get(key), list):
                    return [str(x).strip() for x in obj[key] if str(x).strip()]
        raise ValueError(f"Unsupported JSON gene list format in {p}")
    if p.suffix.lower() in (".csv", ".tsv"):
        delim = "\t" if p.suffix.lower() == ".tsv" else ","
        with p.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.reader(fh, delimiter=delim)
            rows = [r for r in reader if r and any(c.strip() for c in r)]
        if not rows:
            return []
        header = [h.strip().lower() for h in rows[0]]
        col_idx = 0
        for cand in ("gene", "gene_name", "gene_symbol", "symbol", "feature", "var_name", "id"):
            if cand in header:
                col_idx = header.index(cand)
                rows = rows[1:]
                break
        return [r[col_idx].strip() for r in rows if col_idx < len(r) and r[col_idx].strip()]
    return [line.strip() for line in text.splitlines() if line.strip() and not line.strip().startswith("#")]


def _unique_preserve(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _choose_sample_indices(n_obs: int, max_points: int, seed: int) -> list[int]:
    if n_obs <= max_points:
        return list(range(n_obs))
    rng = random.Random(seed)
    chosen = rng.sample(range(n_obs), max_points)
    chosen.sort()
    return chosen


def _summarize_obs_columns(
    obs_cols: dict[str, list[Any]],
    n_counts: list[float],
    n_genes: list[int],
    batch_col_override: str | None,
) -> tuple[dict[str, Any], list[str], list[str], str | None, list[dict[str, Any]]]:
    summaries: dict[str, Any] = {}
    cat_cols: list[str] = []
    num_cols: list[str] = []

    all_cols = dict(obs_cols)
    if "n_counts" not in all_cols:
        all_cols["n_counts"] = n_counts
    if "n_genes" not in all_cols:
        all_cols["n_genes"] = [float(x) for x in n_genes]

    n_obs = len(n_genes)
    for col, raw_vals in all_cols.items():
        if len(raw_vals) != n_obs:
            continue
        non_null = [v for v in raw_vals if v is not None and str(v) not in ("", "nan", "NaN", "None")]
        n_miss = n_obs - len(non_null)
        numeric_vals: list[float] = []
        is_num = False
        if non_null:
            parsed = [_safe_float(v) for v in non_null]
            valid_num = [v for v in parsed if v is not None]
            if len(valid_num) == len(non_null) and not all(isinstance(v, bool) for v in non_null):
                uniq_count = len(set(round(v, 8) for v in valid_num[:5000]))
                if uniq_count > 12 or col in ("n_counts", "n_genes") or any(not float(v).is_integer() for v in valid_num[:200]):
                    is_num = True
                    numeric_vals = valid_num
        if is_num:
            num_cols.append(col)
            summaries[col] = {
                "kind": "numeric",
                "missing": n_miss,
                "hist": _histogram(numeric_vals, bins=MAX_HIST_BINS),
            }
        else:
            counts = Counter(str(v) for v in non_null)
            top = counts.most_common(MAX_CAT_LEVELS)
            other = max(0, sum(counts.values()) - sum(c for _, c in top))
            if other > 0:
                top.append(("__other__", other))
            cat_cols.append(col)
            summaries[col] = {
                "kind": "categorical",
                "missing": n_miss,
                "n_unique": len(counts),
                "levels": [{"name": k, "count": int(v), "frac": round(v / max(1, n_obs), 5)} for k, v in top],
            }

    batch_col = batch_col_override if batch_col_override in summaries else None
    if batch_col is None:
        for cand in ("batch", "sample", "sample_id", "donor", "donor_id", "library", "plate", "dataset", "study", "site"):
            for col in cat_cols:
                if col.lower() == cand:
                    batch_col = col
                    break
            if batch_col:
                break
        if batch_col is None and cat_cols:
            batch_col = cat_cols[0]

    batch_rows: list[dict[str, Any]] = []
    if batch_col and batch_col in all_cols:
        grp_counts: Counter[str] = Counter()
        grp_gene_sum: Counter[str] = Counter()
        grp_umi_sum: Counter[str] = Counter()
        for idx, raw in enumerate(all_cols[batch_col]):
            key = "<missing>" if raw is None or str(raw) in ("", "nan", "NaN", "None") else str(raw)
            grp_counts[key] += 1
            grp_gene_sum[key] += n_genes[idx]
            grp_umi_sum[key] += n_counts[idx]
        for key, cnt in grp_counts.most_common(200):
            batch_rows.append(
                {
                    "batch": key,
                    "cells": int(cnt),
                    "fraction": round(cnt / max(1, n_obs), 5),
                    "mean_n_genes": round(grp_gene_sum[key] / max(1, cnt), 2),
                    "mean_n_counts": round(grp_umi_sum[key] / max(1, cnt), 2),
                }
            )
    return summaries, cat_cols, num_cols, batch_col, batch_rows


def _build_panel_summary(var_names: list[str], det_rates: list[float], panel_genes: list[str]) -> dict[str, Any]:
    if not panel_genes:
        return {"provided": False, "total": 0, "present": 0, "missing": 0, "coverage": None, "missing_genes": [], "present_genes": []}
    panel_uniq = _unique_preserve(panel_genes)
    var_index = {g: i for i, g in enumerate(var_names)}
    var_lower = {}
    for i, g in enumerate(var_names):
        var_lower.setdefault(g.lower(), g)
    present_genes = []
    missing_genes = []
    case_mismatch = []
    for g in panel_uniq:
        if g in var_index:
            i = var_index[g]
            present_genes.append({"gene": g, "detection_rate": round(det_rates[i], 5)})
        elif g.lower() in var_lower:
            matched = var_lower[g.lower()]
            i = var_index[matched]
            case_mismatch.append({"panel": g, "matched": matched})
            present_genes.append({"gene": matched, "detection_rate": round(det_rates[i], 5)})
        else:
            missing_genes.append(g)
    cov = len(present_genes) / max(1, len(panel_uniq))
    return {
        "provided": True,
        "total": len(panel_uniq),
        "present": len(present_genes),
        "missing": len(missing_genes),
        "coverage": round(cov, 5),
        "case_mismatch": case_mismatch[:200],
        "missing_genes": missing_genes[:2000],
        "missing_truncated": len(missing_genes) > 2000,
        "present_genes": sorted(present_genes, key=lambda x: -x["detection_rate"])[:300],
    }


def _select_color_genes(
    var_names: list[str],
    gene_means: list[float],
    gene_vars: list[float],
    requested_genes: list[str],
    max_genes_color: int,
) -> list[int]:
    name_to_idx = {g: i for i, g in enumerate(var_names)}
    chosen: list[int] = []
    seen: set[int] = set()
    for g in requested_genes:
        if g in name_to_idx and name_to_idx[g] not in seen:
            idx = name_to_idx[g]
            chosen.append(idx)
            seen.add(idx)
    ranked = sorted(range(len(var_names)), key=lambda i: (gene_vars[i], gene_means[i]), reverse=True)
    for idx in ranked:
        if len(chosen) >= max_genes_color:
            break
        if idx not in seen:
            chosen.append(idx)
            seen.add(idx)
    return chosen


def _assemble_payload(
    *,
    title: str,
    source_label: str,
    backend: str,
    n_obs: int,
    n_vars: int,
    total_nnz: int,
    var_names: list[str],
    gene_nnz: list[int],
    gene_sum: list[float],
    gene_sum_sq: list[float],
    cell_counts: list[float],
    cell_genes: list[int],
    obs_cols: dict[str, list[Any]],
    embeddings: dict[str, list[list[float]]],
    sample_idx: list[int],
    sampled_gene_expr: dict[int, list[float]],
    panel_genes: list[str],
    requested_genes: list[str],
    embedding_override: str | None,
    color_col_override: str | None,
    batch_col_override: str | None,
    max_genes_table: int = 500,
) -> dict[str, Any]:
    det_rates = [gene_nnz[i] / max(1, n_obs) for i in range(n_vars)]
    gene_means = [gene_sum[i] / max(1, n_obs) for i in range(n_vars)]
    gene_vars = [max(0.0, gene_sum_sq[i] / max(1, n_obs) - gene_means[i] ** 2) for i in range(n_vars)]
    gene_sparsity = [1.0 - r for r in det_rates]

    total_entries = max(1, n_obs * n_vars)
    global_sparsity = 1.0 - (total_nnz / total_entries)

    obs_summaries, cat_cols, num_cols, batch_col, batch_rows = _summarize_obs_columns(
        obs_cols, cell_counts, cell_genes, batch_col_override
    )

    color_gene_indices = _select_color_genes(
        var_names, gene_means, gene_vars, requested_genes, len(sampled_gene_expr) or DEFAULT_MAX_GENES_COLOR
    )
    gene_expr_map: dict[str, list[float]] = {}
    for idx in color_gene_indices:
        if idx in sampled_gene_expr:
            gene_expr_map[var_names[idx]] = [round(v, 4) for v in sampled_gene_expr[idx]]

    # Build top gene table (keep requested + highest variance + highest detection up to max_genes_table)
    req_set = set(requested_genes)
    order_var = sorted(range(n_vars), key=lambda i: (var_names[i] in req_set, gene_vars[i], gene_means[i]), reverse=True)
    top_genes = []
    for i in order_var[:max_genes_table]:
        name = var_names[i]
        top_genes.append(
            {
                "gene": name,
                "mean": round(gene_means[i], 5),
                "std": round(math.sqrt(gene_vars[i]), 5),
                "det_rate": round(det_rates[i], 5),
                "nnz": int(gene_nnz[i]),
                "has_scatter": name in gene_expr_map,
            }
        )

    # Compact sampled obs table aligned with sample_idx
    sampled_obs: dict[str, Any] = {}
    all_obs = dict(obs_cols)
    if "n_counts" not in all_obs:
        all_obs["n_counts"] = cell_counts
    if "n_genes" not in all_obs:
        all_obs["n_genes"] = [float(x) for x in cell_genes]

    for col in cat_cols:
        levels = [lv["name"] for lv in obs_summaries[col]["levels"] if lv["name"] != "__other__"]
        lv_map = {lv: i for i, lv in enumerate(levels)}
        codes = []
        for idx in sample_idx:
            raw = all_obs[col][idx] if idx < len(all_obs[col]) else None
            s = "<missing>" if raw is None or str(raw) in ("", "nan", "NaN", "None") else str(raw)
            codes.append(lv_map.get(s, -1))
        sampled_obs[col] = {"kind": "categorical", "labels": levels, "codes": codes}

    for col in num_cols:
        vals = []
        for idx in sample_idx:
            raw = all_obs[col][idx] if idx < len(all_obs[col]) else None
            f = _safe_float(raw)
            vals.append(round(f, 4) if f is not None else None)
        sampled_obs[col] = {"kind": "numeric", "values": vals}

    emb_names = list(embeddings.keys())
    default_emb = embedding_override if embedding_override in embeddings else (emb_names[0] if emb_names else None)
    default_color = color_col_override if color_col_override in sampled_obs else None
    if default_color is None:
        for cand in ("cell_type", "cluster", "leiden", "louvain", "batch", "sample"):
            for col in cat_cols:
                if col.lower() == cand:
                    default_color = col
                    break
            if default_color:
                break
        if default_color is None:
            default_color = cat_cols[0] if cat_cols else (num_cols[0] if num_cols else None)

    compact_embs = {
        k: [[round(pt[0], 4), round(pt[1], 4)] for pt in pts]
        for k, pts in embeddings.items()
    }

    cell_sparsity = [1.0 - (g / max(1, n_vars)) for g in cell_genes]
    counts_sorted = sorted(cell_counts)
    genes_sorted = sorted(float(g) for g in cell_genes)

    payload = {
        "meta": {
            "title": title,
            "source": source_label,
            "backend": backend,
            "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "n_obs": int(n_obs),
            "n_vars": int(n_vars),
            "n_sampled": len(sample_idx),
            "nnz": int(total_nnz),
            "sparsity": round(global_sparsity, 5),
            "median_counts": round(_quantile(counts_sorted, 0.5) or 0.0, 2),
            "median_genes": round(_quantile(genes_sorted, 0.5) or 0.0, 2),
            "n_genes_table": len(top_genes),
            "n_genes_color": len(gene_expr_map),
            "default_embedding": default_emb,
            "default_color": default_color,
            "batch_col": batch_col,
        },
        "obs_summaries": obs_summaries,
        "cat_cols": cat_cols,
        "num_cols": num_cols,
        "batch_rows": batch_rows,
        "var_hists": {
            "gene_detection_rate": _histogram(det_rates, bins=MAX_HIST_BINS),
            "gene_sparsity": _histogram(gene_sparsity, bins=MAX_HIST_BINS),
            "gene_mean": _histogram([math.log1p(max(0.0, m)) for m in gene_means], bins=MAX_HIST_BINS),
            "cell_sparsity": _histogram(cell_sparsity, bins=MAX_HIST_BINS),
        },
        "panel": _build_panel_summary(var_names, det_rates, panel_genes),
        "embeddings": compact_embs,
        "sampled_obs": sampled_obs,
        "top_genes": top_genes,
        "gene_expr": gene_expr_map,
    }
    return payload


def _read_h5_string_array(ds: Any, limit: int | None = None) -> list[Any]:
    arr = ds[:limit] if limit is not None else ds[:]
    return [_decode_val(x) for x in arr]


def _read_h5_dataframe(group: Any, max_cols: int = 24) -> tuple[list[str], dict[str, list[Any]]]:
    idx_key = group.attrs.get("_index", "_index")
    if isinstance(idx_key, bytes):
        idx_key = idx_key.decode("utf-8", errors="replace")
    if idx_key in group:
        index_vals = [str(x) for x in _read_h5_string_array(group[idx_key])]
    elif "index" in group:
        index_vals = [str(x) for x in _read_h5_string_array(group["index"])]
    else:
        index_vals = []

    cols: dict[str, list[Any]] = {}
    col_order = list(group.attrs.get("column-order", []))
    if col_order:
        keys = [_decode_val(k) for k in col_order]
    else:
        keys = [k for k in group.keys() if k not in (idx_key, "index", "__categories")]

    for k in keys:
        if len(cols) >= max_cols:
            break
        if k not in group or k in (idx_key, "index", "__categories"):
            continue
        item = group[k]
        if hasattr(item, "keys"):  # HDF5 Group -> categorical encoding
            if "categories" in item and "codes" in item:
                cats = [str(x) for x in _read_h5_string_array(item["categories"])]
                codes = item["codes"][:]
                cols[k] = [cats[int(c)] if 0 <= int(c) < len(cats) else None for c in codes]
        else:
            enc = _decode_val(item.attrs.get("encoding-type", ""))
            vals = _read_h5_string_array(item)
            if enc == "categorical" or "categories" in item.attrs:
                cat_ref = item.attrs.get("categories")
                if cat_ref is not None:
                    try:
                        cat_ds = group[cat_ref]
                        cats = [str(x) for x in _read_h5_string_array(cat_ds)]
                        vals = [cats[int(c)] if 0 <= int(c) < len(cats) else None for c in vals]
                    except Exception:
                        pass
            cols[k] = vals
    return index_vals, cols


def _profile_h5ad_h5py(
    path: Path,
    *,
    max_points: int,
    max_genes_color: int,
    chunk_size: int,
    seed: int,
    panel_genes: list[str],
    requested_genes: list[str],
    embedding_override: str | None,
    color_col_override: str | None,
    batch_col_override: str | None,
    title: str,
) -> dict[str, Any]:
    import h5py  # type: ignore
    import numpy as np  # type: ignore

    with h5py.File(path, "r") as fh:
        obs_names, obs_cols = _read_h5_dataframe(fh["obs"])
        var_names, _ = _read_h5_dataframe(fh["var"], max_cols=4)

        x_obj = fh["X"]
        if isinstance(x_obj, h5py.Group):
            enc = _decode_val(x_obj.attrs.get("encoding-type", ""))
            shape = tuple(int(s) for s in x_obj.attrs.get("shape", (len(obs_names), len(var_names))))
            n_obs, n_vars = shape
            if not var_names:
                var_names = [f"gene_{i}" for i in range(n_vars)]
            indptr = x_obj["indptr"][:]
            data_ds = x_obj["data"]
            indices_ds = x_obj["indices"]
            is_csc = "csc" in str(enc).lower()
        else:
            n_obs, n_vars = int(x_obj.shape[0]), int(x_obj.shape[1])
            if not var_names:
                var_names = [f"gene_{i}" for i in range(n_vars)]
            indptr = None
            is_csc = False

        sample_idx = _choose_sample_indices(n_obs, max_points, seed)
        sample_pos = {idx: pos for pos, idx in enumerate(sample_idx)}
        n_sample = len(sample_idx)

        gene_nnz = np.zeros(n_vars, dtype=np.int64)
        gene_sum = np.zeros(n_vars, dtype=np.float64)
        gene_sum_sq = np.zeros(n_vars, dtype=np.float64)
        cell_counts = np.zeros(n_obs, dtype=np.float64)
        cell_genes = np.zeros(n_obs, dtype=np.int64)
        total_nnz = 0

        if indptr is not None and not is_csc:
            # Streaming CSR by row chunks
            for start in range(0, n_obs, chunk_size):
                end = min(start + chunk_size, n_obs)
                p0, p1 = int(indptr[start]), int(indptr[end])
                if p1 == p0:
                    continue
                d_chunk = np.asarray(data_ds[p0:p1], dtype=np.float64)
                i_chunk = np.asarray(indices_ds[p0:p1], dtype=np.int64)
                nz_mask = d_chunk != 0.0
                d_nz = d_chunk[nz_mask]
                i_nz = i_chunk[nz_mask]
                total_nnz += int(d_nz.size)
                np.add.at(gene_nnz, i_nz, 1)
                np.add.at(gene_sum, i_nz, d_nz)
                np.add.at(gene_sum_sq, i_nz, d_nz * d_nz)
                local_ptr = indptr[start : end + 1] - p0
                row_lengths = np.diff(local_ptr)
                row_ids = np.repeat(np.arange(start, end, dtype=np.int64), row_lengths)
                row_ids_nz = row_ids[nz_mask]
                np.add.at(cell_genes, row_ids_nz, 1)
                np.add.at(cell_counts, row_ids_nz, d_nz)
        elif indptr is not None and is_csc:
            # Streaming CSC by column chunks
            for start in range(0, n_vars, chunk_size):
                end = min(start + chunk_size, n_vars)
                p0, p1 = int(indptr[start]), int(indptr[end])
                if p1 == p0:
                    continue
                d_chunk = np.asarray(data_ds[p0:p1], dtype=np.float64)
                r_chunk = np.asarray(indices_ds[p0:p1], dtype=np.int64)
                nz_mask = d_chunk != 0.0
                d_nz = d_chunk[nz_mask]
                r_nz = r_chunk[nz_mask]
                total_nnz += int(d_nz.size)
                local_ptr = indptr[start : end + 1] - p0
                col_lengths = np.diff(local_ptr)
                col_ids = np.repeat(np.arange(start, end, dtype=np.int64), col_lengths)
                col_ids_nz = col_ids[nz_mask]
                np.add.at(gene_nnz, col_ids_nz, 1)
                np.add.at(gene_sum, col_ids_nz, d_nz)
                np.add.at(gene_sum_sq, col_ids_nz, d_nz * d_nz)
                np.add.at(cell_genes, r_nz, 1)
                np.add.at(cell_counts, r_nz, d_nz)
        else:
            # Streaming dense dataset by row chunks
            for start in range(0, n_obs, chunk_size):
                end = min(start + chunk_size, n_obs)
                block = np.asarray(x_obj[start:end, :], dtype=np.float64)
                block = np.nan_to_num(block, nan=0.0, posinf=0.0, neginf=0.0)
                nz = block != 0.0
                total_nnz += int(nz.sum())
                gene_nnz += nz.sum(axis=0)
                gene_sum += block.sum(axis=0)
                gene_sum_sq += (block * block).sum(axis=0)
                cell_genes[start:end] = nz.sum(axis=1)
                cell_counts[start:end] = block.sum(axis=1)

        gene_means = gene_sum / max(1, n_obs)
        gene_vars = np.maximum(0.0, gene_sum_sq / max(1, n_obs) - gene_means * gene_means)
        color_indices = _select_color_genes(
            var_names, gene_means.tolist(), gene_vars.tolist(), requested_genes, max_genes_color
        )
        color_set = set(color_indices)
        sampled_gene_expr: dict[int, list[float]] = {idx: [0.0] * n_sample for idx in color_indices}

        # Second targeted lightweight pass only for selected top/requested genes on sampled rows
        if color_indices:
            if indptr is not None and not is_csc:
                for pos, row in enumerate(sample_idx):
                    p0, p1 = int(indptr[row]), int(indptr[row + 1])
                    if p1 == p0:
                        continue
                    cols = indices_ds[p0:p1]
                    vals = data_ds[p0:p1]
                    for c, v in zip(cols, vals):
                        ci = int(c)
                        if ci in color_set:
                            fv = float(v)
                            sampled_gene_expr[ci][pos] = fv if math.isfinite(fv) else 0.0
            elif indptr is not None and is_csc:
                for ci in color_indices:
                    p0, p1 = int(indptr[ci]), int(indptr[ci + 1])
                    if p1 == p0:
                        continue
                    rows = indices_ds[p0:p1]
                    vals = data_ds[p0:p1]
                    for r, v in zip(rows, vals):
                        pos = sample_pos.get(int(r))
                        if pos is not None:
                            fv = float(v)
                            sampled_gene_expr[ci][pos] = fv if math.isfinite(fv) else 0.0
            else:
                sorted_cols = sorted(color_indices)
                col_pos_map = {c: j for j, c in enumerate(sorted_cols)}
                for pos, row in enumerate(sample_idx):
                    row_vals = x_obj[row, sorted_cols]
                    for c in color_indices:
                        fv = float(row_vals[col_pos_map[c]])
                        sampled_gene_expr[c][pos] = fv if math.isfinite(fv) else 0.0

        embeddings: dict[str, list[list[float]]] = {}
        if "obsm" in fh and isinstance(fh["obsm"], h5py.Group):
            for key in fh["obsm"].keys():
                ds = fh["obsm"][key]
                if not hasattr(ds, "shape") or len(ds.shape) != 2 or ds.shape[0] != n_obs or ds.shape[1] < 2:
                    continue
                if key in ("X_umap", "spatial", "X_tsne", "X_pca") or len(embeddings) < 4:
                    pts = []
                    for r in sample_idx:
                        x0 = _safe_float(ds[r, 0])
                        x1 = _safe_float(ds[r, 1])
                        pts.append([x0 if x0 is not None else 0.0, x1 if x1 is not None else 0.0])
                    embeddings[key] = pts

    return _assemble_payload(
        title=title,
        source_label=path.name,
        backend="h5py-streaming",
        n_obs=n_obs,
        n_vars=n_vars,
        total_nnz=total_nnz,
        var_names=var_names,
        gene_nnz=gene_nnz.tolist(),
        gene_sum=gene_sum.tolist(),
        gene_sum_sq=gene_sum_sq.tolist(),
        cell_counts=cell_counts.tolist(),
        cell_genes=cell_genes.tolist(),
        obs_cols=obs_cols,
        embeddings=embeddings,
        sample_idx=sample_idx,
        sampled_gene_expr=sampled_gene_expr,
        panel_genes=panel_genes,
        requested_genes=requested_genes,
        embedding_override=embedding_override,
        color_col_override=color_col_override,
        batch_col_override=batch_col_override,
    )


def _profile_h5ad_anndata(
    path: Path,
    *,
    max_points: int,
    max_genes_color: int,
    chunk_size: int,
    seed: int,
    panel_genes: list[str],
    requested_genes: list[str],
    embedding_override: str | None,
    color_col_override: str | None,
    batch_col_override: str | None,
    title: str,
) -> dict[str, Any]:
    import anndata as ad  # type: ignore
    import numpy as np  # type: ignore

    adata = ad.read_h5ad(path, backed="r")
    try:
        n_obs, n_vars = adata.n_obs, adata.n_vars
        var_names = [str(x) for x in adata.var_names]
        obs_cols = {str(c): [None if (v != v) else _decode_val(v) for v in adata.obs[c].tolist()] for c in list(adata.obs.columns)[:24]}

        gene_nnz = np.zeros(n_vars, dtype=np.int64)
        gene_sum = np.zeros(n_vars, dtype=np.float64)
        gene_sum_sq = np.zeros(n_vars, dtype=np.float64)
        cell_counts = np.zeros(n_obs, dtype=np.float64)
        cell_genes = np.zeros(n_obs, dtype=np.int64)
        total_nnz = 0

        for start in range(0, n_obs, chunk_size):
            end = min(start + chunk_size, n_obs)
            chunk = adata.X[start:end]
            if hasattr(chunk, "tocsr"):
                csr = chunk.tocsr()
                d = np.asarray(csr.data, dtype=np.float64)
                nz = d != 0.0
                d_nz = d[nz]
                c_nz = csr.indices[nz]
                total_nnz += int(d_nz.size)
                np.add.at(gene_nnz, c_nz, 1)
                np.add.at(gene_sum, c_nz, d_nz)
                np.add.at(gene_sum_sq, c_nz, d_nz * d_nz)
                row_lengths = np.diff(csr.indptr)
                row_ids = np.repeat(np.arange(start, end, dtype=np.int64), row_lengths)[nz]
                np.add.at(cell_genes, row_ids, 1)
                np.add.at(cell_counts, row_ids, d_nz)
            else:
                arr = np.nan_to_num(np.asarray(chunk, dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
                nz = arr != 0.0
                total_nnz += int(nz.sum())
                gene_nnz += nz.sum(axis=0)
                gene_sum += arr.sum(axis=0)
                gene_sum_sq += (arr * arr).sum(axis=0)
                cell_genes[start:end] = nz.sum(axis=1)
                cell_counts[start:end] = arr.sum(axis=1)

        sample_idx = _choose_sample_indices(n_obs, max_points, seed)
        gene_means = gene_sum / max(1, n_obs)
        gene_vars = np.maximum(0.0, gene_sum_sq / max(1, n_obs) - gene_means * gene_means)
        color_indices = _select_color_genes(var_names, gene_means.tolist(), gene_vars.tolist(), requested_genes, max_genes_color)
        sampled_gene_expr: dict[int, list[float]] = {}
        if color_indices:
            sub = adata.X[sample_idx][:, color_indices]
            if hasattr(sub, "toarray"):
                sub = sub.toarray()
            sub = np.nan_to_num(np.asarray(sub, dtype=np.float64), nan=0.0)
            for j, ci in enumerate(color_indices):
                sampled_gene_expr[ci] = sub[:, j].tolist()

        embeddings: dict[str, list[list[float]]] = {}
        for key in list(adata.obsm.keys())[:6]:
            arr = adata.obsm[key]
            if len(arr.shape) == 2 and arr.shape[0] == n_obs and arr.shape[1] >= 2:
                sub = np.asarray(arr[sample_idx, :2], dtype=np.float64)
                embeddings[str(key)] = [[float(r[0]) if math.isfinite(r[0]) else 0.0, float(r[1]) if math.isfinite(r[1]) else 0.0] for r in sub]
    finally:
        if getattr(adata, "file", None) is not None:
            adata.file.close()

    return _assemble_payload(
        title=title,
        source_label=path.name,
        backend="anndata-backed",
        n_obs=n_obs,
        n_vars=n_vars,
        total_nnz=total_nnz,
        var_names=var_names,
        gene_nnz=gene_nnz.tolist(),
        gene_sum=gene_sum.tolist(),
        gene_sum_sq=gene_sum_sq.tolist(),
        cell_counts=cell_counts.tolist(),
        cell_genes=cell_genes.tolist(),
        obs_cols=obs_cols,
        embeddings=embeddings,
        sample_idx=sample_idx,
        sampled_gene_expr=sampled_gene_expr,
        panel_genes=panel_genes,
        requested_genes=requested_genes,
        embedding_override=embedding_override,
        color_col_override=color_col_override,
        batch_col_override=batch_col_override,
    )


def _profile_npz(
    path: Path,
    *,
    max_points: int,
    max_genes_color: int,
    chunk_size: int,
    seed: int,
    panel_genes: list[str],
    requested_genes: list[str],
    embedding_override: str | None,
    color_col_override: str | None,
    batch_col_override: str | None,
    title: str,
) -> dict[str, Any]:
    import numpy as np  # type: ignore

    with np.load(path, allow_pickle=True) as z:
        keys = set(z.files)
        if {"data", "indices", "indptr", "shape"}.issubset(keys):
            n_obs, n_vars = (int(x) for x in z["shape"])
            data = np.asarray(z["data"], dtype=np.float64)
            indices = np.asarray(z["indices"], dtype=np.int64)
            indptr = np.asarray(z["indptr"], dtype=np.int64)
            gene_nnz = np.zeros(n_vars, dtype=np.int64)
            gene_sum = np.zeros(n_vars, dtype=np.float64)
            gene_sum_sq = np.zeros(n_vars, dtype=np.float64)
            cell_counts = np.zeros(n_obs, dtype=np.float64)
            cell_genes = np.zeros(n_obs, dtype=np.int64)
            total_nnz = 0
            for start in range(0, n_obs, chunk_size):
                end = min(start + chunk_size, n_obs)
                p0, p1 = int(indptr[start]), int(indptr[end])
                if p1 == p0:
                    continue
                d = data[p0:p1]
                i = indices[p0:p1]
                nz = d != 0.0
                d_nz, i_nz = d[nz], i[nz]
                total_nnz += int(d_nz.size)
                np.add.at(gene_nnz, i_nz, 1)
                np.add.at(gene_sum, i_nz, d_nz)
                np.add.at(gene_sum_sq, i_nz, d_nz * d_nz)
                row_lengths = np.diff(indptr[start : end + 1])
                r_ids = np.repeat(np.arange(start, end, dtype=np.int64), row_lengths)[nz]
                np.add.at(cell_genes, r_ids, 1)
                np.add.at(cell_counts, r_ids, d_nz)
            dense_mat = None
        else:
            mat_key = "X" if "X" in keys else ("matrix" if "matrix" in keys else None)
            if mat_key is None:
                for k in z.files:
                    if z[k].ndim == 2:
                        mat_key = k
                        break
            if mat_key is None:
                raise ValueError("NPZ file must contain a 2D array (X/matrix) or CSR arrays (data, indices, indptr, shape).")
            dense_mat = np.nan_to_num(np.asarray(z[mat_key], dtype=np.float64), nan=0.0, posinf=0.0, neginf=0.0)
            n_obs, n_vars = dense_mat.shape
            nz = dense_mat != 0.0
            total_nnz = int(nz.sum())
            gene_nnz = nz.sum(axis=0)
            gene_sum = dense_mat.sum(axis=0)
            gene_sum_sq = (dense_mat * dense_mat).sum(axis=0)
            cell_genes = nz.sum(axis=1)
            cell_counts = dense_mat.sum(axis=1)
            data = indices = indptr = None

        var_names = [_decode_val(x) for x in z["var_names"]] if "var_names" in keys else [f"gene_{i}" for i in range(n_vars)]
        var_names = [str(x) for x in var_names]

        obs_cols: dict[str, list[Any]] = {}
        reserved = {"X", "matrix", "data", "indices", "indptr", "shape", "var_names", "obs_names", "embedding", "X_umap", "spatial"}
        for k in z.files:
            if k in reserved or k.startswith("obsm_"):
                continue
            arr = z[k]
            if arr.ndim == 1 and arr.shape[0] == n_obs:
                obs_cols[k] = [_decode_val(v) for v in arr.tolist()]

        sample_idx = _choose_sample_indices(n_obs, max_points, seed)
        gene_means = gene_sum / max(1, n_obs)
        gene_vars = np.maximum(0.0, gene_sum_sq / max(1, n_obs) - gene_means * gene_means)
        color_indices = _select_color_genes(var_names, gene_means.tolist(), gene_vars.tolist(), requested_genes, max_genes_color)
        color_set = set(color_indices)
        sampled_gene_expr: dict[int, list[float]] = {ci: [0.0] * len(sample_idx) for ci in color_indices}
        if dense_mat is not None:
            for ci in color_indices:
                sampled_gene_expr[ci] = dense_mat[sample_idx, ci].tolist()
        else:
            assert data is not None and indices is not None and indptr is not None
            for pos, r in enumerate(sample_idx):
                p0, p1 = int(indptr[r]), int(indptr[r + 1])
                for c, v in zip(indices[p0:p1], data[p0:p1]):
                    ci = int(c)
                    if ci in color_set:
                        sampled_gene_expr[ci][pos] = float(v) if math.isfinite(float(v)) else 0.0

        embeddings: dict[str, list[list[float]]] = {}
        for k in z.files:
            if k in ("embedding", "X_umap", "spatial") or k.startswith("obsm_"):
                arr = z[k]
                if arr.ndim == 2 and arr.shape[0] == n_obs and arr.shape[1] >= 2:
                    label = k.removeprefix("obsm_")
                    sub = arr[sample_idx, :2]
                    embeddings[label] = [[float(r[0]), float(r[1])] for r in sub]

    return _assemble_payload(
        title=title,
        source_label=path.name,
        backend="npz",
        n_obs=n_obs,
        n_vars=n_vars,
        total_nnz=total_nnz,
        var_names=var_names,
        gene_nnz=gene_nnz.tolist(),
        gene_sum=gene_sum.tolist(),
        gene_sum_sq=gene_sum_sq.tolist(),
        cell_counts=cell_counts.tolist(),
        cell_genes=cell_genes.tolist(),
        obs_cols=obs_cols,
        embeddings=embeddings,
        sample_idx=sample_idx,
        sampled_gene_expr=sampled_gene_expr,
        panel_genes=panel_genes,
        requested_genes=requested_genes,
        embedding_override=embedding_override,
        color_col_override=color_col_override,
        batch_col_override=batch_col_override,
    )


def _profile_csv(
    path: Path,
    *,
    obs_csv: Path | None,
    max_points: int,
    max_genes_color: int,
    seed: int,
    panel_genes: list[str],
    requested_genes: list[str],
    embedding_override: str | None,
    color_col_override: str | None,
    batch_col_override: str | None,
    title: str,
) -> dict[str, Any]:
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    # Pass 1: count rows and compute streaming gene/cell stats without storing full matrix
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh, delimiter=delim)
        header = next(reader, None)
        if not header or len(header) < 2:
            raise ValueError("CSV matrix must have a cell-id first column and >=1 gene column.")
        var_names = [h.strip() for h in header[1:]]
        n_vars = len(var_names)
        gene_nnz = [0] * n_vars
        gene_sum = [0.0] * n_vars
        gene_sum_sq = [0.0] * n_vars
        cell_counts: list[float] = []
        cell_genes: list[int] = []
        obs_ids: list[str] = []
        total_nnz = 0
        for row in reader:
            if not row:
                continue
            obs_ids.append(row[0].strip())
            c_sum = 0.0
            c_nnz = 0
            for j in range(n_vars):
                raw = row[j + 1] if (j + 1) < len(row) else "0"
                val = _safe_float(raw) or 0.0
                if val != 0.0:
                    total_nnz += 1
                    gene_nnz[j] += 1
                    gene_sum[j] += val
                    gene_sum_sq[j] += val * val
                    c_sum += val
                    c_nnz += 1
            cell_counts.append(c_sum)
            cell_genes.append(c_nnz)

    n_obs = len(obs_ids)
    sample_idx = _choose_sample_indices(n_obs, max_points, seed)
    sample_pos = {r: p for p, r in enumerate(sample_idx)}
    gene_means = [gene_sum[i] / max(1, n_obs) for i in range(n_vars)]
    gene_vars = [max(0.0, gene_sum_sq[i] / max(1, n_obs) - gene_means[i] ** 2) for i in range(n_vars)]
    color_indices = _select_color_genes(var_names, gene_means, gene_vars, requested_genes, max_genes_color)
    sampled_gene_expr = {ci: [0.0] * len(sample_idx) for ci in color_indices}

    # Pass 2: collect selected gene values on sampled rows only
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.reader(fh, delimiter=delim)
        next(reader, None)
        for r_idx, row in enumerate(reader):
            pos = sample_pos.get(r_idx)
            if pos is None:
                continue
            for ci in color_indices:
                raw = row[ci + 1] if (ci + 1) < len(row) else "0"
                sampled_gene_expr[ci][pos] = _safe_float(raw) or 0.0

    obs_cols: dict[str, list[Any]] = {}
    embeddings: dict[str, list[list[float]]] = {}
    if obs_csv and obs_csv.exists():
        o_delim = "\t" if obs_csv.suffix.lower() == ".tsv" else ","
        with obs_csv.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=o_delim)
            rows_by_id: dict[str, dict[str, str]] = {}
            rows_list: list[dict[str, str]] = []
            fieldnames = list(reader.fieldnames or [])
            id_col = fieldnames[0] if fieldnames else None
            for row in reader:
                rows_list.append(row)
                if id_col and row.get(id_col):
                    rows_by_id[row[id_col].strip()] = row
            aligned: list[dict[str, str]] = []
            if rows_by_id and sum(1 for oid in obs_ids if oid in rows_by_id) >= max(1, int(0.8 * n_obs)):
                aligned = [rows_by_id.get(oid, {}) for oid in obs_ids]
            elif len(rows_list) == n_obs:
                aligned = rows_list
            if aligned:
                meta_cols = [c for c in fieldnames if c != id_col]
                for c in meta_cols:
                    obs_cols[c] = [r.get(c, None) for r in aligned]
                # Auto-detect coordinate pairs
                for xk, yk, name in (
                    ("umap_1", "umap_2", "X_umap"),
                    ("umap1", "umap2", "X_umap"),
                    ("x", "y", "spatial"),
                    ("spatial_x", "spatial_y", "spatial"),
                ):
                    low = {c.lower(): c for c in meta_cols}
                    if xk in low and yk in low:
                        cx, cy = low[xk], low[yk]
                        pts = []
                        for r in sample_idx:
                            fx = _safe_float(aligned[r].get(cx)) or 0.0
                            fy = _safe_float(aligned[r].get(cy)) or 0.0
                            pts.append([fx, fy])
                        embeddings[name] = pts
                        obs_cols.pop(cx, None)
                        obs_cols.pop(cy, None)

    return _assemble_payload(
        title=title,
        source_label=path.name,
        backend="csv-stdlib",
        n_obs=n_obs,
        n_vars=n_vars,
        total_nnz=total_nnz,
        var_names=var_names,
        gene_nnz=gene_nnz,
        gene_sum=gene_sum,
        gene_sum_sq=gene_sum_sq,
        cell_counts=cell_counts,
        cell_genes=cell_genes,
        obs_cols=obs_cols,
        embeddings=embeddings,
        sample_idx=sample_idx,
        sampled_gene_expr=sampled_gene_expr,
        panel_genes=panel_genes,
        requested_genes=requested_genes,
        embedding_override=embedding_override,
        color_col_override=color_col_override,
        batch_col_override=batch_col_override,
    )


def _profile_demo(
    *,
    max_points: int,
    max_genes_color: int,
    seed: int,
    panel_genes: list[str],
    requested_genes: list[str],
    title: str,
) -> dict[str, Any]:
    """Pure-stdlib synthetic single-cell profiler demo with zero external dependencies."""
    rng = random.Random(seed)
    n_obs = 1800
    n_vars = 320
    var_names = [f"GENE_{i:04d}" for i in range(n_vars)]
    batches = ["batch_A", "batch_B", "batch_C", "batch_D"]
    batch_weights = [0.34, 0.28, 0.23, 0.15]
    cell_types = ["type_alpha", "type_beta", "type_gamma", "type_delta", "type_epsilon"]
    centers = [(-4.2, 2.4), (3.6, 3.0), (-2.8, -3.5), (3.8, -2.9), (0.2, 0.1)]
    sp_centers = [(20.0, 25.0), (75.0, 22.0), (25.0, 75.0), (78.0, 76.0), (50.0, 50.0)]

    obs_batch: list[str] = []
    obs_ct: list[str] = []
    obs_cond: list[str] = []
    obs_mito: list[float] = []
    umap_all: list[list[float]] = []
    sp_all: list[list[float]] = []

    cell_types_idx: list[int] = []
    for _ in range(n_obs):
        ct_i = rng.randrange(len(cell_types))
        cell_types_idx.append(ct_i)
        obs_ct.append(cell_types[ct_i])
        u = rng.random()
        acc = 0.0
        b_name = batches[-1]
        for bn, bw in zip(batches, batch_weights):
            acc += bw
            if u <= acc:
                b_name = bn
                break
        obs_batch.append(b_name)
        obs_cond.append("treated" if b_name in ("batch_B", "batch_D") else "control")
        obs_mito.append(round(max(0.005, min(0.28, rng.lognormvariate(-3.0, 0.55))), 4))
        cx, cy = centers[ct_i]
        b_shift = (batches.index(b_name) - 1.5) * 0.22
        umap_all.append([cx + b_shift + rng.gauss(0.0, 0.9), cy - b_shift + rng.gauss(0.0, 0.9)])
        sx, sy = sp_centers[ct_i]
        sp_all.append([max(0.0, min(100.0, sx + rng.gauss(0.0, 9.5))), max(0.0, min(100.0, sy + rng.gauss(0.0, 9.5)))])

    # Assign gene baselines & marker blocks (first 25 genes are clear cluster markers)
    base_prob = [min(0.85, max(0.02, rng.betavariate(1.2, 4.0))) for _ in range(n_vars)]
    gene_nnz = [0] * n_vars
    gene_sum = [0.0] * n_vars
    gene_sum_sq = [0.0] * n_vars
    cell_counts = [0.0] * n_obs
    cell_genes = [0] * n_obs
    total_nnz = 0

    sample_idx = _choose_sample_indices(n_obs, max_points, seed)
    sample_pos = {r: p for p, r in enumerate(sample_idx)}
    color_set_candidates = list(range(min(max_genes_color, n_vars)))
    name_to_idx = {g: i for i, g in enumerate(var_names)}
    req_idx = [name_to_idx[g] for g in requested_genes if g in name_to_idx]
    keep_idx = _unique_preserve([str(i) for i in (req_idx + color_set_candidates)])
    keep_ints = [int(x) for x in keep_idx[:max_genes_color]]
    keep_set = set(keep_ints)
    sampled_gene_expr = {ci: [0.0] * len(sample_idx) for ci in keep_ints}

    for r in range(n_obs):
        ct_i = cell_types_idx[r]
        s_pos = sample_pos.get(r)
        c_sum = 0.0
        c_nnz = 0
        for g in range(n_vars):
            p = base_prob[g]
            is_marker = (g < 25) and (g // 5 == ct_i)
            if is_marker:
                p = min(0.96, p + 0.52)
            if rng.random() < p:
                val = math.log1p(rng.expovariate(0.18 if is_marker else 0.75))
                total_nnz += 1
                gene_nnz[g] += 1
                gene_sum[g] += val
                gene_sum_sq[g] += val * val
                c_sum += val
                c_nnz += 1
                if s_pos is not None and g in keep_set:
                    sampled_gene_expr[g][s_pos] = val
        cell_counts[r] = c_sum
        cell_genes[r] = c_nnz

    if not panel_genes:
        panel_genes = [f"GENE_{i:04d}" for i in range(0, 120, 3)] + [f"MISSING_PANEL_{i:02d}" for i in range(1, 13)]

    return _assemble_payload(
        title=title,
        source_label="synthetic-demo",
        backend="stdlib-demo",
        n_obs=n_obs,
        n_vars=n_vars,
        total_nnz=total_nnz,
        var_names=var_names,
        gene_nnz=gene_nnz,
        gene_sum=gene_sum,
        gene_sum_sq=gene_sum_sq,
        cell_counts=cell_counts,
        cell_genes=cell_genes,
        obs_cols={"cell_type": obs_ct, "batch": obs_batch, "condition": obs_cond, "pct_mito": obs_mito},
        embeddings={
            "X_umap": [umap_all[i] for i in sample_idx],
            "spatial": [sp_all[i] for i in sample_idx],
        },
        sample_idx=sample_idx,
        sampled_gene_expr=sampled_gene_expr,
        panel_genes=panel_genes,
        requested_genes=requested_genes or ["GENE_0000", "GENE_0005", "GENE_0010"],
        embedding_override=None,
        color_col_override="cell_type",
        batch_col_override="batch",
    )


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__PAGE_TITLE__</title>
<style>
  :root {
    --bg: #f6f7f9;
    --surface: #ffffff;
    --ink: #18202c;
    --muted: #5a6577;
    --border: #dfe4ec;
    --accent: #0f766e;
    --accent-soft: #e6f4f2;
    --warn: #b45309;
    --warn-soft: #fef3c7;
    --danger: #b91c1c;
    --danger-soft: #fee2e2;
    --shadow: 0 1px 3px rgba(15, 23, 42, 0.06);
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #0f141c;
      --surface: #171f2b;
      --ink: #e5ecf4;
      --muted: #93a1b5;
      --border: #2a3547;
      --accent: #2dd4bf;
      --accent-soft: #113434;
      --warn: #fbbf24;
      --warn-soft: #3a2b10;
      --danger: #f87171;
      --danger-soft: #3f171a;
      --shadow: 0 1px 3px rgba(0, 0, 0, 0.35);
    }
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
    background: var(--bg);
    color: var(--ink);
    line-height: 1.45;
  }
  header {
    background: var(--surface);
    border-bottom: 1px solid var(--border);
    padding: 16px 24px;
    display: flex;
    flex-wrap: wrap;
    align-items: baseline;
    justify-content: space-between;
    gap: 12px;
  }
  header h1 { margin: 0; font-size: 20px; font-weight: 700; letter-spacing: -0.01em; }
  .meta-line { font-size: 12px; color: var(--muted); font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
  main { max-width: 1400px; margin: 0 auto; padding: 18px 20px 36px; display: grid; gap: 16px; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
  .kpi {
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    padding: 12px 14px; box-shadow: var(--shadow);
  }
  .kpi .label { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
  .kpi .val { font-size: 20px; font-weight: 700; margin-top: 2px; font-variant-numeric: tabular-nums; }
  .kpi .sub { font-size: 11px; color: var(--muted); }
  .grid-2 { display: grid; grid-template-columns: minmax(0, 1.45fr) minmax(300px, 1fr); gap: 16px; }
  .grid-even { display: grid; grid-template-columns: repeat(auto-fit, minmax(340px, 1fr)); gap: 16px; }
  @media (max-width: 960px) { .grid-2 { grid-template-columns: 1fr; } }
  .card {
    background: var(--surface); border: 1px solid var(--border); border-radius: 10px;
    padding: 14px 16px; box-shadow: var(--shadow); min-width: 0;
  }
  .card h2 { margin: 0 0 10px; font-size: 14px; font-weight: 700; display: flex; justify-content: space-between; align-items: center; gap: 8px; }
  .card h2 .tag { font-size: 11px; font-weight: 500; color: var(--muted); }
  .controls { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-bottom: 10px; }
  label.ctrl { font-size: 12px; color: var(--muted); display: inline-flex; align-items: center; gap: 5px; }
  select, input[type="text"], input[type="search"], button {
    font: inherit; font-size: 12px; color: var(--ink);
    background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 5px 8px;
  }
  button { cursor: pointer; background: var(--surface); }
  button:hover { border-color: var(--accent); color: var(--accent); }
  button.primary { background: var(--accent); color: #fff; border-color: var(--accent); }
  .canvas-wrap { position: relative; width: 100%; height: 430px; border: 1px solid var(--border); border-radius: 8px; overflow: hidden; background: var(--bg); }
  canvas { width: 100%; height: 100%; display: block; }
  #tooltip {
    position: absolute; pointer-events: none; display: none; z-index: 10;
    background: rgba(15, 23, 42, 0.92); color: #f8fafc; font-size: 11px;
    padding: 6px 8px; border-radius: 6px; max-width: 240px; white-space: pre-line;
    font-family: ui-monospace, SFMono-Regular, Consolas, monospace;
  }
  .legend { display: flex; flex-wrap: wrap; gap: 6px 12px; margin-top: 8px; font-size: 11px; max-height: 92px; overflow-y: auto; }
  .legend-item { display: inline-flex; align-items: center; gap: 4px; cursor: pointer; padding: 1px 4px; border-radius: 4px; }
  .legend-item.muted { opacity: 0.35; }
  .swatch { width: 10px; height: 10px; border-radius: 2px; flex: 0 0 auto; }
  .colorbar { height: 10px; border-radius: 4px; width: 180px; background: linear-gradient(90deg, #1d4ed8, #14b8a6, #facc15, #dc2626); border: 1px solid var(--border); }
  .table-wrap { overflow-x: auto; max-height: 330px; overflow-y: auto; border: 1px solid var(--border); border-radius: 8px; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; font-variant-numeric: tabular-nums; }
  th, td { text-align: left; padding: 6px 9px; border-bottom: 1px solid var(--border); white-space: nowrap; }
  th { position: sticky; top: 0; background: var(--surface); font-weight: 600; color: var(--muted); cursor: pointer; user-select: none; }
  td.num, th.num { text-align: right; }
  tr.clickable { cursor: pointer; }
  tr.clickable:hover { background: var(--accent-soft); }
  .pill { display: inline-block; padding: 1px 6px; border-radius: 999px; font-size: 11px; font-weight: 600; }
  .pill.ok { background: var(--accent-soft); color: var(--accent); }
  .pill.warn { background: var(--warn-soft); color: var(--warn); }
  .pill.miss { background: var(--danger-soft); color: var(--danger); }
  .chip-list { display: flex; flex-wrap: wrap; gap: 5px; max-height: 170px; overflow-y: auto; padding: 6px; background: var(--bg); border: 1px solid var(--border); border-radius: 8px; }
  .chip { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; background: var(--danger-soft); color: var(--danger); padding: 2px 6px; border-radius: 4px; }
  .bar-row { display: grid; grid-template-columns: 120px 1fr 64px; gap: 8px; align-items: center; font-size: 12px; margin: 4px 0; }
  .bar-label { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .bar-track { height: 10px; background: var(--bg); border-radius: 4px; overflow: hidden; border: 1px solid var(--border); }
  .bar-fill { height: 100%; background: var(--accent); border-radius: 3px; }
  svg.hist { width: 100%; height: 150px; display: block; }
  .empty { color: var(--muted); font-size: 12px; padding: 18px 8px; text-align: center; }
  .hint { font-size: 11px; color: var(--muted); margin-top: 4px; }
</style>
</head>
<body>
<header>
  <div>
    <h1 id="title"></h1>
    <div class="meta-line" id="meta-line"></div>
  </div>
  <div class="meta-line" id="backend-line"></div>
</header>
<main>
  <section class="kpis" id="kpis"></section>

  <section class="grid-2">
    <div class="card">
      <h2>2D 嵌入散点浏览器 <span class="tag" id="scatter-tag"></span></h2>
      <div class="controls">
        <label class="ctrl">坐标 <select id="emb-select"></select></label>
        <label class="ctrl">着色 <select id="color-select"></select></label>
        <label class="ctrl">点大小 <select id="size-select"><option value="2">2</option><option value="3" selected>3</option><option value="4.5">4.5</option><option value="6">6</option></select></label>
        <button id="reset-btn" type="button">重置筛选</button>
      </div>
      <div class="canvas-wrap">
        <canvas id="scatter-canvas"></canvas>
        <div id="tooltip"></div>
      </div>
      <div class="legend" id="scatter-legend"></div>
      <div class="hint">点击类别图例可筛选高亮；鼠标悬停查看细胞坐标与属性；选择 gene:&lt;SYMBOL&gt; 可按表达量着色。</div>
    </div>

    <div class="card">
      <h2>obs 分布检查 <span class="tag">分类与数值</span></h2>
      <div class="controls">
        <label class="ctrl">列 <select id="obs-select"></select></label>
      </div>
      <div id="obs-detail"></div>
      <hr style="border:0;border-top:1px solid var(--border);margin:14px 0;">
      <h2>var 覆盖 / 稀疏度直方图 <span class="tag">全量统计</span></h2>
      <div class="controls">
        <label class="ctrl">指标
          <select id="hist-select">
            <option value="gene_detection_rate">基因检出率 (detection rate)</option>
            <option value="gene_sparsity">基因稀疏度 (sparsity)</option>
            <option value="gene_mean">基因均值 log1p(mean)</option>
            <option value="cell_sparsity">细胞稀疏度 (cell sparsity)</option>
          </select>
        </label>
      </div>
      <div id="var-hist-box"></div>
    </div>
  </section>

  <section class="grid-even">
    <div class="card">
      <h2>基因搜索与表达摘要 <span class="tag" id="gene-tag"></span></h2>
      <div class="controls">
        <input type="search" id="gene-search" placeholder="搜索基因名 (如 GENE_0000)..." style="flex:1;min-width:160px;">
        <label class="ctrl"><input type="checkbox" id="gene-scatter-only"> 仅看可着色基因</label>
      </div>
      <div class="table-wrap">
        <table id="gene-table">
          <thead>
            <tr>
              <th data-sort="gene">基因</th>
              <th class="num" data-sort="mean">均值</th>
              <th class="num" data-sort="std">标准差</th>
              <th class="num" data-sort="det_rate">检出率</th>
              <th class="num" data-sort="nnz">非零细胞</th>
              <th>散点</th>
            </tr>
          </thead>
          <tbody></tbody>
        </table>
      </div>
      <div class="hint">点击任意“可着色”基因行即可切换左侧散点图着色。</div>
    </div>

    <div class="card">
      <h2>Panel 缺失基因检查器 <span class="tag" id="panel-tag"></span></h2>
      <div id="panel-summary"></div>
      <div class="controls" style="margin-top:8px;">
        <input type="search" id="missing-search" placeholder="筛选缺失基因..." style="flex:1;min-width:150px;">
        <button id="copy-missing-btn" type="button">复制缺失列表</button>
      </div>
      <div class="chip-list" id="missing-chips"></div>
      <div class="hint" id="panel-hint"></div>
    </div>
  </section>

  <section class="card">
    <h2>Batch / 分组细胞计数表 <span class="tag" id="batch-tag"></span></h2>
    <div class="controls">
      <input type="search" id="batch-search" placeholder="筛选分组..." style="min-width:200px;">
    </div>
    <div class="table-wrap">
      <table id="batch-table">
        <thead>
          <tr>
            <th data-sort="batch">分组</th>
            <th class="num" data-sort="cells">细胞数</th>
            <th class="num" data-sort="fraction">占比</th>
            <th class="num" data-sort="mean_n_genes">均值 n_genes</th>
            <th class="num" data-sort="mean_n_counts">均值 n_counts</th>
          </tr>
        </thead>
        <tbody></tbody>
      </table>
    </div>
  </section>
</main>

<script id="dataset-payload" type="application/json">__PAYLOAD_JSON__</script>
<script>
(function() {
  const DATA = JSON.parse(document.getElementById("dataset-payload").textContent);
  const PALETTE = [
    "#0f766e", "#2563eb", "#d97706", "#dc2626", "#7c3aed",
    "#0891b2", "#65a30d", "#db2777", "#ea580c", "#4f46e5",
    "#059669", "#9333ea", "#0284c7", "#ca8a04", "#e11d48",
    "#475569", "#14b8a6", "#f59e0b", "#6366f1", "#84cc16"
  ];
  const state = {
    emb: DATA.meta.default_embedding,
    color: DATA.meta.default_color,
    pointSize: 3,
    hiddenLevels: new Set(),
    geneSort: { key: "std", dir: -1 },
    batchSort: { key: "cells", dir: -1 },
    screenPts: [],
    transform: null
  };

  const fmtInt = (n) => Number(n).toLocaleString("en-US");
  const fmtPct = (x) => (x == null || isNaN(x)) ? "N/A" : (x * 100).toFixed(2) + "%";
  const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

  document.title = DATA.meta.title;
  document.getElementById("title").textContent = DATA.meta.title;
  document.getElementById("meta-line").textContent = `source=${DATA.meta.source} · generated=${DATA.meta.generated_at}`;
  document.getElementById("backend-line").textContent = `backend=${DATA.meta.backend} · sampled=${fmtInt(DATA.meta.n_sampled)}/${fmtInt(DATA.meta.n_obs)}`;

  const kpis = [
    ["Cells (n_obs)", fmtInt(DATA.meta.n_obs), `采样绘制 ${fmtInt(DATA.meta.n_sampled)}`],
    ["Genes (n_vars)", fmtInt(DATA.meta.n_vars), `表达摘要表 ${fmtInt(DATA.meta.n_genes_table)} 基因`],
    ["Global Sparsity", fmtPct(DATA.meta.sparsity), `非零项 ${fmtInt(DATA.meta.nnz)}`],
    ["Median Counts", DATA.meta.median_counts.toFixed(1), "每细胞总表达中位数"],
    ["Median Genes", DATA.meta.median_genes.toFixed(1), "每细胞检出基因中位数"],
    ["Panel Coverage", DATA.panel.provided ? fmtPct(DATA.panel.coverage) : "未提供",
      DATA.panel.provided ? `${DATA.panel.present}/${DATA.panel.total} (缺 ${DATA.panel.missing})` : "可用 --panel 传入清单"]
  ];
  document.getElementById("kpis").innerHTML = kpis.map(([l, v, s]) =>
    `<div class="kpi"><div class="label">${esc(l)}</div><div class="val">${esc(v)}</div><div class="sub">${esc(s)}</div></div>`
  ).join("");

  // Populate selects
  const embSelect = document.getElementById("emb-select");
  const embKeys = Object.keys(DATA.embeddings);
  if (embKeys.length) {
    embSelect.innerHTML = embKeys.map((k) => `<option value="${esc(k)}">${esc(k)}</option>`).join("");
    embSelect.value = state.emb || embKeys[0];
  } else {
    embSelect.innerHTML = `<option value="">无 2D 嵌入</option>`;
  }

  const colorSelect = document.getElementById("color-select");
  const colorOpts = [];
  for (const c of DATA.cat_cols) colorOpts.push({ v: c, l: `obs: ${c} (分类)` });
  for (const c of DATA.num_cols) colorOpts.push({ v: c, l: `obs: ${c} (数值)` });
  for (const g of Object.keys(DATA.gene_expr)) colorOpts.push({ v: `gene:${g}`, l: `gene: ${g}` });
  colorSelect.innerHTML = colorOpts.map((o) => `<option value="${esc(o.v)}">${esc(o.l)}</option>`).join("");
  if (state.color && colorOpts.some((o) => o.v === state.color)) colorSelect.value = state.color;
  else if (colorOpts.length) state.color = colorOpts[0].v;

  const obsSelect = document.getElementById("obs-select");
  const obsKeys = [...DATA.cat_cols, ...DATA.num_cols];
  obsSelect.innerHTML = obsKeys.map((k) => `<option value="${esc(k)}">${esc(k)}</option>`).join("");
  if (obsKeys.includes(state.color)) obsSelect.value = state.color;

  function rampColor(t) {
    t = Math.max(0, Math.min(1, t));
    const stops = [
      [29, 78, 216],
      [20, 184, 166],
      [250, 204, 21],
      [220, 38, 38]
    ];
    const scaled = t * (stops.length - 1);
    const i = Math.min(stops.length - 2, Math.floor(scaled));
    const f = scaled - i;
    const r = Math.round(stops[i][0] + (stops[i + 1][0] - stops[i][0]) * f);
    const g = Math.round(stops[i][1] + (stops[i + 1][1] - stops[i][1]) * f);
    const b = Math.round(stops[i][2] + (stops[i + 1][2] - stops[i][2]) * f);
    return `rgb(${r},${g},${b})`;
  }

  function getActiveColorSpec() {
    if (!state.color) return null;
    if (state.color.startsWith("gene:")) {
      const g = state.color.slice(5);
      const vals = DATA.gene_expr[g];
      if (!vals) return null;
      return { kind: "numeric", label: g, values: vals };
    }
    const spec = DATA.sampled_obs[state.color];
    if (!spec) return null;
    return { ...spec, label: state.color };
  }

  function drawScatter() {
    const canvas = document.getElementById("scatter-canvas");
    const rect = canvas.getBoundingClientRect();
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.max(100, Math.round(rect.width * dpr));
    canvas.height = Math.max(100, Math.round(rect.height * dpr));
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const w = rect.width, h = rect.height;
    ctx.clearRect(0, 0, w, h);

    const pts = DATA.embeddings[state.emb];
    const legend = document.getElementById("scatter-legend");
    if (!pts || !pts.length) {
      document.getElementById("scatter-tag").textContent = "无坐标数据";
      ctx.fillStyle = "#7c8899";
      ctx.font = "13px sans-serif";
      ctx.textAlign = "center";
      ctx.fillText("输入文件未包含 2D obsm (X_umap / spatial) 坐标", w / 2, h / 2);
      legend.innerHTML = "";
      state.screenPts = [];
      return;
    }

    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const [x, y] of pts) {
      if (x < minX) minX = x;
      if (x > maxX) maxX = x;
      if (y < minY) minY = y;
      if (y > maxY) maxY = y;
    }
    const pad = 26;
    const dx = Math.max(1e-6, maxX - minX);
    const dy = Math.max(1e-6, maxY - minY);
    const scale = Math.min((w - 2 * pad) / dx, (h - 2 * pad) / dy);
    const ox = (w - dx * scale) / 2;
    const oy = (h - dy * scale) / 2;
    state.transform = { minX, maxY, ox, oy, scale };

    const spec = getActiveColorSpec();
    document.getElementById("scatter-tag").textContent = `${state.emb} · ${fmtInt(pts.length)} pts · ${state.color || "uniform"}`;

    let vmin = 0, vmax = 1;
    if (spec && spec.kind === "numeric") {
      vmin = Infinity; vmax = -Infinity;
      for (const v of spec.values) {
        if (v != null && isFinite(v)) {
          if (v < vmin) vmin = v;
          if (v > vmax) vmax = v;
        }
      }
      if (!isFinite(vmin) || vmax <= vmin) { vmin = 0; vmax = vmin + 1; }
    }

    const r = state.pointSize;
    const screenPts = new Array(pts.length);
    for (let i = 0; i < pts.length; i++) {
      const sx = ox + (pts[i][0] - minX) * scale;
      const sy = oy + (maxY - pts[i][1]) * scale;
      screenPts[i] = [sx, sy];
      let fill = "#0f766e";
      let alpha = 0.78;
      if (spec && spec.kind === "categorical") {
        const code = spec.codes[i];
        if (code < 0) {
          fill = "#94a3b8";
          alpha = state.hiddenLevels.has("__other__") ? 0.08 : 0.45;
        } else {
          fill = PALETTE[code % PALETTE.length];
          if (state.hiddenLevels.has(spec.labels[code])) alpha = 0.06;
        }
      } else if (spec && spec.kind === "numeric") {
        const v = spec.values[i];
        if (v == null || !isFinite(v)) { fill = "#94a3b8"; alpha = 0.25; }
        else fill = rampColor((v - vmin) / (vmax - vmin));
      }
      ctx.globalAlpha = alpha;
      ctx.fillStyle = fill;
      ctx.beginPath();
      ctx.arc(sx, sy, r, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.globalAlpha = 1;
    state.screenPts = screenPts;

    if (spec && spec.kind === "categorical") {
      legend.innerHTML = spec.labels.map((lb, idx) => {
        const muted = state.hiddenLevels.has(lb) ? " muted" : "";
        return `<span class="legend-item${muted}" data-level="${esc(lb)}"><span class="swatch" style="background:${PALETTE[idx % PALETTE.length]}"></span>${esc(lb)}</span>`;
      }).join("");
      legend.querySelectorAll(".legend-item").forEach((el) => {
        el.addEventListener("click", () => {
          const lv = el.getAttribute("data-level");
          if (state.hiddenLevels.has(lv)) state.hiddenLevels.delete(lv);
          else state.hiddenLevels.add(lv);
          drawScatter();
        });
      });
    } else if (spec && spec.kind === "numeric") {
      legend.innerHTML = `<span style="font-variant-numeric:tabular-nums;">${esc(spec.label)}: ${vmin.toFixed(2)}</span><span class="colorbar"></span><span style="font-variant-numeric:tabular-nums;">${vmax.toFixed(2)}</span>`;
    } else {
      legend.innerHTML = "";
    }
  }

  // Hover tooltip on scatter canvas
  const canvas = document.getElementById("scatter-canvas");
  const tooltip = document.getElementById("tooltip");
  canvas.addEventListener("mousemove", (ev) => {
    const pts = DATA.embeddings[state.emb];
    if (!pts || !state.screenPts.length) return;
    const rect = canvas.getBoundingClientRect();
    const mx = ev.clientX - rect.left;
    const my = ev.clientY - rect.top;
    let best = -1, bestD2 = 100;
    for (let i = 0; i < state.screenPts.length; i++) {
      const dx = state.screenPts[i][0] - mx;
      const dy = state.screenPts[i][1] - my;
      const d2 = dx * dx + dy * dy;
      if (d2 < bestD2) { bestD2 = d2; best = i; }
    }
    if (best >= 0) {
      const spec = getActiveColorSpec();
      let colorText = "";
      if (spec && spec.kind === "categorical") {
        const c = spec.codes[best];
        colorText = `\n${spec.label}: ${c >= 0 ? spec.labels[c] : "<other>"}`;
      } else if (spec && spec.kind === "numeric") {
        const v = spec.values[best];
        colorText = `\n${spec.label}: ${v == null ? "NA" : v.toFixed(3)}`;
      }
      const bCol = DATA.meta.batch_col;
      let batchText = "";
      if (bCol && DATA.sampled_obs[bCol] && bCol !== state.color) {
        const bc = DATA.sampled_obs[bCol];
        if (bc.kind === "categorical") {
          const code = bc.codes[best];
          batchText = `\n${bCol}: ${code >= 0 ? bc.labels[code] : "<other>"}`;
        }
      }
      tooltip.textContent = `#${best}  (${pts[best][0].toFixed(2)}, ${pts[best][1].toFixed(2)})${colorText}${batchText}`;
      tooltip.style.left = Math.min(rect.width - 190, mx + 12) + "px";
      tooltip.style.top = Math.max(6, my - 10) + "px";
      tooltip.style.display = "block";
    } else {
      tooltip.style.display = "none";
    }
  });
  canvas.addEventListener("mouseleave", () => { tooltip.style.display = "none"; });

  function renderHistSVG(hist, colorVar) {
    if (!hist || !hist.counts || !hist.counts.length) return `<div class="empty">无可用数值</div>`;
    const W = 420, H = 148, pL = 38, pR = 12, pT = 10, pB = 26;
    const maxC = Math.max(1, ...hist.counts);
    const bw = (W - pL - pR) / hist.counts.length;
    const bars = hist.counts.map((c, i) => {
      const bh = (c / maxC) * (H - pT - pB);
      const x = pL + i * bw;
      const y = H - pB - bh;
      const lo = hist.edges[i], hi = hist.edges[i + 1];
      return `<rect x="${(x + 1).toFixed(1)}" y="${y.toFixed(1)}" width="${Math.max(1, bw - 2).toFixed(1)}" height="${bh.toFixed(1)}" fill="${colorVar}" rx="2"><title>[${lo}, ${hi}): ${c}</title></rect>`;
    }).join("");
    const xMin = hist.edges[0], xMax = hist.edges[hist.edges.length - 1];
    return `<svg class="hist" viewBox="0 0 ${W} ${H}">
      <line x1="${pL}" y1="${H - pB}" x2="${W - pR}" y2="${H - pB}" stroke="var(--border)"/>
      <line x1="${pL}" y1="${pT}" x2="${pL}" y2="${H - pB}" stroke="var(--border)"/>
      ${bars}
      <text x="${pL}" y="${H - 8}" font-size="10" fill="var(--muted)">${Number(xMin).toPrecision(3)}</text>
      <text x="${W - pR}" y="${H - 8}" text-anchor="end" font-size="10" fill="var(--muted)">${Number(xMax).toPrecision(3)}</text>
      <text x="${pL - 4}" y="${pT + 9}" text-anchor="end" font-size="10" fill="var(--muted)">${fmtInt(maxC)}</text>
      <text x="${W - pR}" y="${pT + 9}" text-anchor="end" font-size="10" fill="var(--muted)">med=${hist.median != null ? Number(hist.median).toPrecision(3) : "NA"}</text>
    </svg>`;
  }

  function renderObsDetail() {
    const col = obsSelect.value;
    const box = document.getElementById("obs-detail");
    const info = DATA.obs_summaries[col];
    if (!info) { box.innerHTML = `<div class="empty">无 obs 列</div>`; return; }
    if (info.kind === "numeric") {
      box.innerHTML = renderHistSVG(info.hist, "#2563eb") +
        `<div class="hint">min=${info.hist.min} · median=${info.hist.median} · mean=${info.hist.mean} · max=${info.hist.max} · missing=${info.missing}</div>`;
    } else {
      const top = info.levels.slice(0, 10);
      const maxCnt = Math.max(1, ...top.map((x) => x.count));
      box.innerHTML = top.map((lv) =>
        `<div class="bar-row"><span class="bar-label" title="${esc(lv.name)}">${esc(lv.name)}</span>` +
        `<div class="bar-track"><div class="bar-fill" style="width:${(lv.count / maxCnt * 100).toFixed(1)}%"></div></div>` +
        `<span style="text-align:right;font-variant-numeric:tabular-nums;">${fmtInt(lv.count)}</span></div>`
      ).join("") + `<div class="hint">唯一值 ${info.n_unique} · 缺失 ${info.missing}${info.levels.length > 10 ? " (仅展示前 10 项)" : ""}</div>`;
    }
  }

  function renderVarHist() {
    const k = document.getElementById("hist-select").value;
    document.getElementById("var-hist-box").innerHTML = renderHistSVG(DATA.var_hists[k], "var(--accent)");
  }

  function renderGenes() {
    const q = document.getElementById("gene-search").value.trim().toLowerCase();
    const onlySc = document.getElementById("gene-scatter-only").checked;
    let rows = DATA.top_genes.filter((g) => {
      if (onlySc && !g.has_scatter) return false;
      if (q && !g.gene.toLowerCase().includes(q)) return false;
      return true;
    });
    const { key, dir } = state.geneSort;
    rows.sort((a, b) => {
      const av = a[key], bv = b[key];
      if (typeof av === "string") return av.localeCompare(bv) * dir;
      return ((av || 0) - (bv || 0)) * dir;
    });
    document.getElementById("gene-tag").textContent = `${rows.length} / ${DATA.top_genes.length} 基因 · 可着色 ${DATA.meta.n_genes_color}`;
    const tb = document.querySelector("#gene-table tbody");
    tb.innerHTML = rows.slice(0, 200).map((g) =>
      `<tr class="${g.has_scatter ? "clickable" : ""}" data-gene="${esc(g.gene)}" data-can="${g.has_scatter ? 1 : 0}">` +
      `<td><code>${esc(g.gene)}</code></td>` +
      `<td class="num">${g.mean.toFixed(4)}</td>` +
      `<td class="num">${g.std.toFixed(4)}</td>` +
      `<td class="num">${fmtPct(g.det_rate)}</td>` +
      `<td class="num">${fmtInt(g.nnz)}</td>` +
      `<td>${g.has_scatter ? `<span class="pill ok">可着色</span>` : `<span class="pill warn">摘要</span>`}</td></tr>`
    ).join("") || `<tr><td colspan="6" class="empty">无匹配基因</td></tr>`;
    tb.querySelectorAll("tr.clickable").forEach((tr) => {
      tr.addEventListener("click", () => {
        const g = tr.getAttribute("data-gene");
        state.color = `gene:${g}`;
        colorSelect.value = state.color;
        state.hiddenLevels.clear();
        drawScatter();
      });
    });
  }

  function renderPanel() {
    const p = DATA.panel;
    const sum = document.getElementById("panel-summary");
    const chips = document.getElementById("missing-chips");
    const tag = document.getElementById("panel-tag");
    const hint = document.getElementById("panel-hint");
    if (!p.provided) {
      tag.textContent = "未提供 --panel";
      sum.innerHTML = `<div class="empty">传入 <code>--panel &lt;gene_list.txt|csv|json&gt;</code> 可检查参考面板覆盖率与缺失基因。</div>`;
      chips.innerHTML = "";
      hint.textContent = "";
      return;
    }
    const q = document.getElementById("missing-search").value.trim().toLowerCase();
    const miss = p.missing_genes.filter((g) => !q || g.toLowerCase().includes(q));
    tag.textContent = `覆盖 ${fmtPct(p.coverage)}`;
    sum.innerHTML = `<div><span class="pill ok">命中 ${p.present}</span> <span class="pill miss">缺失 ${p.missing}</span> <span class="pill warn">面板总数 ${p.total}</span></div>` +
      (p.case_mismatch && p.case_mismatch.length ? `<div class="hint">检测到 ${p.case_mismatch.length} 个大小写差异匹配（已归入命中）。</div>` : "");
    chips.innerHTML = miss.length ? miss.map((g) => `<span class="chip">${esc(g)}</span>`).join("") : `<div class="empty">无匹配缺失基因</div>`;
    hint.textContent = p.missing_truncated ? `缺失基因超过 2000 个，页面仅显示前 2000 个。` : `共显示 ${miss.length} 个缺失基因。`;
  }

  function renderBatches() {
    const q = document.getElementById("batch-search").value.trim().toLowerCase();
    let rows = DATA.batch_rows.filter((r) => !q || r.batch.toLowerCase().includes(q));
    const { key, dir } = state.batchSort;
    rows.sort((a, b) => {
      const av = a[key], bv = b[key];
      if (typeof av === "string") return av.localeCompare(bv) * dir;
      return ((av || 0) - (bv || 0)) * dir;
    });
    document.getElementById("batch-tag").textContent = `列: ${DATA.meta.batch_col || "N/A"} · ${rows.length} 组`;
    document.querySelector("#batch-table tbody").innerHTML = rows.map((r) =>
      `<tr><td>${esc(r.batch)}</td><td class="num">${fmtInt(r.cells)}</td><td class="num">${fmtPct(r.fraction)}</td>` +
      `<td class="num">${r.mean_n_genes.toFixed(1)}</td><td class="num">${r.mean_n_counts.toFixed(1)}</td></tr>`
    ).join("") || `<tr><td colspan="5" class="empty">无匹配分组</td></tr>`;
  }

  // Events
  embSelect.addEventListener("change", () => { state.emb = embSelect.value; drawScatter(); });
  colorSelect.addEventListener("change", () => { state.color = colorSelect.value; state.hiddenLevels.clear(); drawScatter(); });
  document.getElementById("size-select").addEventListener("change", (e) => { state.pointSize = Number(e.target.value); drawScatter(); });
  document.getElementById("reset-btn").addEventListener("click", () => { state.hiddenLevels.clear(); drawScatter(); });
  obsSelect.addEventListener("change", renderObsDetail);
  document.getElementById("hist-select").addEventListener("change", renderVarHist);
  document.getElementById("gene-search").addEventListener("input", renderGenes);
  document.getElementById("gene-scatter-only").addEventListener("change", renderGenes);
  document.getElementById("missing-search").addEventListener("input", renderPanel);
  document.getElementById("batch-search").addEventListener("input", renderBatches);
  document.getElementById("copy-missing-btn").addEventListener("click", () => {
    const txt = (DATA.panel.missing_genes || []).join("\n");
    if (!txt) return;
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(txt).then(() => alert("已复制缺失基因列表 (" + DATA.panel.missing_genes.length + ")"));
    } else {
      window.prompt("复制缺失基因列表：", txt.slice(0, 1000));
    }
  });

  document.querySelectorAll("#gene-table th[data-sort]").forEach((th) => {
    th.addEventListener("click", () => {
      const k = th.getAttribute("data-sort");
      state.geneSort = { key: k, dir: state.geneSort.key === k ? -state.geneSort.dir : (k === "gene" ? 1 : -1) };
      renderGenes();
    });
  });
  document.querySelectorAll("#batch-table th[data-sort]").forEach((th) => {
    th.addEventListener("click", () => {
      const k = th.getAttribute("data-sort");
      state.batchSort = { key: k, dir: state.batchSort.key === k ? -state.batchSort.dir : (k === "batch" ? 1 : -1) };
      renderBatches();
    });
  });
  window.addEventListener("resize", drawScatter);

  drawScatter();
  renderObsDetail();
  renderVarHist();
  renderGenes();
  renderPanel();
  renderBatches();
})();
</script>
</body>
</html>
"""


def render_html(payload: dict[str, Any]) -> str:
    safe_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return (
        HTML_TEMPLATE.replace("__PAGE_TITLE__", html.escape(payload["meta"]["title"]))
        .replace("__PAYLOAD_JSON__", safe_json)
    )


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Low-memory streaming .h5ad/.npz/.csv profiler to single-file zero-backend HTML web explorer."
    )
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", help="Path to .h5ad, .npz, or .csv/.tsv matrix file (cells x genes).")
    src.add_argument("--demo", action="store_true", help="Generate synthetic single-cell dataset via pure stdlib.")
    p.add_argument("-o", "--output", default="h5ad_explorer.html", help="Output standalone HTML path.")
    p.add_argument("--json-out", default=None, help="Optional path to save compact JSON summary payload.")
    p.add_argument("--obs-csv", default=None, help="Optional cell metadata CSV/TSV when --input is a CSV/TSV matrix.")
    p.add_argument("--panel", default=None, help="Optional reference gene panel (.txt, .csv, .tsv, or .json).")
    p.add_argument("--genes", default=None, help="Comma-separated priority genes to include in scatter coloring.")
    p.add_argument("--embedding", default=None, help="Default obsm embedding key (e.g., X_umap, spatial).")
    p.add_argument("--color-col", default=None, help="Default obs column for scatter coloring.")
    p.add_argument("--batch-col", default=None, help="obs column for batch counts table.")
    p.add_argument("--backend", choices=("auto", "h5py", "anndata"), default="auto", help="Backend for .h5ad files.")
    p.add_argument("--max-points", type=int, default=DEFAULT_MAX_POINTS, help="Max subsampled points for 2D scatter.")
    p.add_argument("--max-genes-color", type=int, default=DEFAULT_MAX_GENES_COLOR, help="Max genes embedded for scatter coloring.")
    p.add_argument("--chunk-size", type=int, default=DEFAULT_CHUNK_SIZE, help="Streaming chunk size (rows/cols).")
    p.add_argument("--seed", type=int, default=42, help="Random seed for subsampling / demo.")
    p.add_argument("--title", default="Single-Cell Matrix Explorer", help="Report HTML title.")
    return p


def main() -> int:
    args = build_arg_parser().parse_args()
    panel_genes = _load_gene_list(args.panel)
    requested_genes = [g.strip() for g in (args.genes or "").split(",") if g.strip()]

    if args.demo:
        payload = _profile_demo(
            max_points=args.max_points,
            max_genes_color=args.max_genes_color,
            seed=args.seed,
            panel_genes=panel_genes,
            requested_genes=requested_genes,
            title=args.title,
        )
    else:
        in_path = Path(args.input)
        if not in_path.exists():
            print(f"[ERROR] Input not found: {in_path}", file=sys.stderr)
            return 2
        ext = in_path.suffix.lower()
        if ext == ".h5ad":
            use_backend = args.backend
            if use_backend == "auto":
                try:
                    import h5py  # noqa: F401
                    import numpy  # noqa: F401
                    use_backend = "h5py"
                except ImportError:
                    try:
                        import anndata  # noqa: F401
                        import numpy  # noqa: F401
                        use_backend = "anndata"
                    except ImportError:
                        print("[ERROR] Reading .h5ad requires h5py+numpy or anndata+numpy. Use .csv or --demo without them.", file=sys.stderr)
                        return 2
            if use_backend == "h5py":
                payload = _profile_h5ad_h5py(
                    in_path,
                    max_points=args.max_points,
                    max_genes_color=args.max_genes_color,
                    chunk_size=args.chunk_size,
                    seed=args.seed,
                    panel_genes=panel_genes,
                    requested_genes=requested_genes,
                    embedding_override=args.embedding,
                    color_col_override=args.color_col,
                    batch_col_override=args.batch_col,
                    title=args.title,
                )
            else:
                payload = _profile_h5ad_anndata(
                    in_path,
                    max_points=args.max_points,
                    max_genes_color=args.max_genes_color,
                    chunk_size=args.chunk_size,
                    seed=args.seed,
                    panel_genes=panel_genes,
                    requested_genes=requested_genes,
                    embedding_override=args.embedding,
                    color_col_override=args.color_col,
                    batch_col_override=args.batch_col,
                    title=args.title,
                )
        elif ext == ".npz":
            try:
                import numpy  # noqa: F401
            except ImportError:
                print("[ERROR] Reading .npz requires numpy.", file=sys.stderr)
                return 2
            payload = _profile_npz(
                in_path,
                max_points=args.max_points,
                max_genes_color=args.max_genes_color,
                chunk_size=args.chunk_size,
                seed=args.seed,
                panel_genes=panel_genes,
                requested_genes=requested_genes,
                embedding_override=args.embedding,
                color_col_override=args.color_col,
                batch_col_override=args.batch_col,
                title=args.title,
            )
        elif ext in (".csv", ".tsv"):
            payload = _profile_csv(
                in_path,
                obs_csv=Path(args.obs_csv) if args.obs_csv else None,
                max_points=args.max_points,
                max_genes_color=args.max_genes_color,
                seed=args.seed,
                panel_genes=panel_genes,
                requested_genes=requested_genes,
                embedding_override=args.embedding,
                color_col_override=args.color_col,
                batch_col_override=args.batch_col,
                title=args.title,
            )
        else:
            print(f"[ERROR] Unsupported file extension: {ext} (expected .h5ad, .npz, .csv, .tsv)", file=sys.stderr)
            return 2

    out_html = Path(args.output)
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(render_html(payload), encoding="utf-8", newline="\n")

    if args.json_out:
        out_json = Path(args.json_out)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    meta = payload["meta"]
    print(
        f"[OK] wrote {out_html} | n_obs={meta['n_obs']} n_vars={meta['n_vars']} "
        f"sparsity={meta['sparsity']:.4f} sampled={meta['n_sampled']} backend={meta['backend']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
