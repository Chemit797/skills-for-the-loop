#!/usr/bin/env python3
"""Pure-stdlib diagnostic SVG + standalone HTML bundle generator (3 evaluation plots)."""
from __future__ import annotations

import argparse
import html
import json
import math
import sys
from pathlib import Path
from typing import Any


def _esc(s: Any) -> str:
    return html.escape(str(s), quote=True)


def _ranks_with_ties(vals: list[float], descending: bool = True) -> list[float]:
    n = len(vals)
    order = sorted(range(n), key=lambda i: -vals[i] if descending else vals[i])
    ranks = [0.0] * n
    i = 0
    while i < n:
        j = i
        while j + 1 < n and vals[order[j + 1]] == vals[order[i]]:
            j += 1
        avg = 0.5 * (i + j) + 1.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def _pearson(a: list[float], b: list[float]) -> float | None:
    n = len(a)
    if n < 2:
        return None
    ma, mb = sum(a) / n, sum(b) / n
    va = sum((x - ma) ** 2 for x in a)
    vb = sum((y - mb) ** 2 for y in b)
    if va <= 1e-18 or vb <= 1e-18:
        return None
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / math.sqrt(va * vb)


def _nice_bounds(vmin: float, vmax: float, pad_frac: float = 0.08) -> tuple[float, float]:
    if not math.isfinite(vmin) or not math.isfinite(vmax):
        return (0.0, 1.0)
    if vmax <= vmin:
        return (vmin - 0.5, vmax + 0.5)
    pad = (vmax - vmin) * pad_frac
    return (vmin - pad, vmax + pad)


def _hex_lerp(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> str:
    t = max(0.0, min(1.0, t))
    r = round(c1[0] + (c2[0] - c1[0]) * t)
    g = round(c1[1] + (c2[1] - c1[1]) * t)
    b = round(c1[2] + (c2[2] - c1[2]) * t)
    return f"rgb({r},{g},{b})"


def _diverging_color(signed_norm: float) -> str:
    """Colorblind-safe diverging ramp: blue (negative) -> white (0) -> vermilion (positive)."""
    t = max(-1.0, min(1.0, signed_norm))
    if t < 0:
        return _hex_lerp((248, 250, 252), (37, 99, 235), -t)
    return _hex_lerp((248, 250, 252), (217, 72, 15), t)


def build_rank_svg(items: list[dict[str, Any]], top_k: int = 3, higher_is_better: bool = True) -> tuple[str, dict[str, Any]]:
    W, H = 680, 400
    pL, pR, pT, pB = 64, 150, 48, 56
    pw, ph = W - pL - pR, H - pT - pB

    xs = [float(d["local_score"]) for d in items]
    ys = [float(d["official_score"]) for d in items]
    pr = _pearson(xs, ys)
    r_loc = _ranks_with_ties(xs, descending=higher_is_better)
    r_off = _ranks_with_ties(ys, descending=higher_is_better)
    sr = _pearson(r_loc, r_off)

    k = min(top_k, len(items))
    loc_topk = {i for i in range(len(items)) if r_loc[i] <= k}
    off_topk = {i for i in range(len(items)) if r_off[i] <= k}
    topk_overlap = len(loc_topk & off_topk)

    # Identify pairwise top-k inversions (one in top-k, ordering flipped between local and official)
    inversion_pairs: list[tuple[int, int]] = []
    for i in range(len(items)):
        for j in range(i + 1, len(items)):
            if not ({i, j} & (loc_topk | off_topk)):
                continue
            dl = r_loc[i] - r_loc[j]
            do = r_off[i] - r_off[j]
            if dl * do < 0:
                inversion_pairs.append((i, j))

    x0, x1 = _nice_bounds(min(xs), max(xs))
    y0, y1 = _nice_bounds(min(ys), max(ys))
    tx = lambda x: pL + (x - x0) / (x1 - x0) * pw
    ty = lambda y: pT + (y1 - y) / (y1 - y0) * ph

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" style="font-family:-apple-system,Segoe UI,PingFang SC,sans-serif;background:#ffffff;">',
        f'<text x="{pL}" y="24" font-size="14" font-weight="700" fill="#17202e">Local vs Official 排名相关性与 Top-{k} 倒挂诊断</text>',
        f'<text x="{pL}" y="40" font-size="11" fill="#5a6678">Spearman ρ = {sr:.3f} · Pearson r = {pr:.3f} · Top-{k} 重合 {topk_overlap}/{k} · 倒挂对 {len(inversion_pairs)}</text>'
        if (sr is not None and pr is not None)
        else f'<text x="{pL}" y="40" font-size="11" fill="#5a6678">样本量不足以计算相关性</text>',
        f'<rect x="{pL}" y="{pT}" width="{pw}" height="{ph}" fill="#f8fafc" stroke="#cbd5e1"/>',
    ]

    # Grid & ticks
    for t in range(5):
        frac = t / 4.0
        xv = x0 + frac * (x1 - x0)
        yv = y0 + frac * (y1 - y0)
        gx, gy = tx(xv), ty(yv)
        parts.append(f'<line x1="{gx:.1f}" y1="{pT}" x2="{gx:.1f}" y2="{pT+ph}" stroke="#e2e8f0" stroke-dasharray="2,3"/>')
        parts.append(f'<line x1="{pL}" y1="{gy:.1f}" x2="{pL+pw}" y2="{gy:.1f}" stroke="#e2e8f0" stroke-dasharray="2,3"/>')
        parts.append(f'<text x="{gx:.1f}" y="{pT+ph+16}" text-anchor="middle" font-size="10" fill="#475569">{xv:.3f}</text>')
        parts.append(f'<text x="{pL-8}" y="{gy+3:.1f}" text-anchor="end" font-size="10" fill="#475569">{yv:.3f}</text>')

    # Diagonal trend guide
    parts.append(f'<line x1="{pL}" y1="{pT+ph}" x2="{pL+pw}" y2="{pT}" stroke="#94a3b8" stroke-dasharray="5,4" stroke-width="1"/>')

    # Draw dashed inversion connectors first (underneath dots)
    for i, j in inversion_pairs[:16]:
        parts.append(
            f'<line x1="{tx(xs[i]):.1f}" y1="{ty(ys[i]):.1f}" x2="{tx(xs[j]):.1f}" y2="{ty(ys[j]):.1f}" '
            f'stroke="#dc2626" stroke-width="1.2" stroke-dasharray="4,3" opacity="0.6"/>'
        )

    # Points
    inverted_nodes = {idx for pair in inversion_pairs for idx in pair}
    for i, d in enumerate(items):
        px, py = tx(xs[i]), ty(ys[i])
        in_both = (i in loc_topk) and (i in off_topk)
        in_one = (i in loc_topk) ^ (i in off_topk)
        if in_one:
            fill, rad = "#dc2626", 6.5
        elif in_both:
            fill, rad = "#0f766e", 6.5
        elif i in inverted_nodes:
            fill, rad = "#d97706", 5.5
        else:
            fill, rad = "#2563eb", 5.0
        tip = f"{d['id']} | local={xs[i]:.4f} (#{int(r_loc[i])}) | official={ys[i]:.4f} (#{int(r_off[i])})"
        parts.append(
            f'<circle class="pt" cx="{px:.1f}" cy="{py:.1f}" r="{rad}" fill="{fill}" stroke="#ffffff" stroke-width="1.2" data-tip="{_esc(tip)}">'
            f'<title>{_esc(tip)}</title></circle>'
        )
        parts.append(f'<text x="{px+8:.1f}" y="{py+3:.1f}" font-size="10" fill="#1e293b">{_esc(d["id"])}</text>')

    parts.append(f'<text x="{pL+pw/2:.1f}" y="{H-14}" text-anchor="middle" font-size="11" fill="#334155">Local Score (本地评估)</text>')
    parts.append(f'<text x="16" y="{pT+ph/2:.1f}" text-anchor="middle" font-size="11" fill="#334155" transform="rotate(-90 16 {pT+ph/2:.1f})">Official Score (官方评估)</text>')

    # Legend
    lx = pL + pw + 16
    legend = [
        ("#0f766e", f"双方 Top-{k}"),
        ("#dc2626", f"Top-{k} 错配"),
        ("#d97706", "参与倒挂"),
        ("#2563eb", "常规样本"),
    ]
    for idx, (col, lbl) in enumerate(legend):
        ly = pT + 18 + idx * 22
        parts.append(f'<circle cx="{lx}" cy="{ly-3}" r="5" fill="{col}"/>')
        parts.append(f'<text x="{lx+10}" y="{ly+1}" font-size="11" fill="#334155">{_esc(lbl)}</text>')
    parts.append(f'<line x1="{lx-5}" y1="{pT+112}" x2="{lx+10}" y2="{pT+112}" stroke="#dc2626" stroke-dasharray="4,3"/>')
    parts.append(f'<text x="{lx+14}" y="{pT+116}" font-size="10" fill="#64748b">倒挂连线</text>')
    parts.append("</svg>")

    stats = {
        "n_candidates": len(items),
        "spearman": round(sr, 4) if sr is not None else None,
        "pearson": round(pr, 4) if pr is not None else None,
        "top_k": k,
        "topk_overlap": topk_overlap,
        "n_inversion_pairs": len(inversion_pairs),
    }
    return "\n".join(parts) + "\n", stats


def build_heatmap_svg(dm: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    datasets: list[str] = list(dm["datasets"])
    metrics: list[str] = list(dm["metrics"])
    values: list[list[float | None]] = dm["values"]
    higher: list[bool] = list(dm.get("higher_is_better") or [True] * len(metrics))

    cell_w, cell_h = 92, 40
    pL, pT, pR, pB = 148, 72, 40, 56
    W = pL + cell_w * len(metrics) + pR
    H = pT + cell_h * len(datasets) + pB

    # Scale each metric column symmetrically by its max abs delta (so heterogeneous units compare cleanly)
    col_abs = []
    for j in range(len(metrics)):
        vals = [abs(float(values[i][j])) for i in range(len(datasets)) if values[i][j] is not None]
        col_abs.append(max(vals) if vals and max(vals) > 0 else 1.0)

    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" style="font-family:-apple-system,Segoe UI,PingFang SC,sans-serif;background:#ffffff;">',
        '<defs><pattern id="naHatch" width="8" height="8" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<rect width="8" height="8" fill="#f1f5f9"/><line x1="0" y1="0" x2="0" y2="8" stroke="#cbd5e1" stroke-width="2"/></pattern></defs>',
        f'<text x="{pL}" y="24" font-size="14" font-weight="700" fill="#17202e">多数据集 × 多指标差值热图（方向对齐：暖色=变好，冷色=变差）</text>',
        f'<text x="{pL}" y="42" font-size="11" fill="#5a6678">按列对称归一化色阶；箭头标注原始指标优劣方向（↑越高越好，↓越低越好）</text>',
    ]

    for j, mname in enumerate(metrics):
        cx = pL + j * cell_w + cell_w / 2
        arrow = "↑" if higher[j] else "↓"
        parts.append(f'<text x="{cx:.1f}" y="{pT-10}" text-anchor="middle" font-size="11" font-weight="600" fill="#334155">{_esc(mname)} {arrow}</text>')

    improved = degraded = missing = 0
    for i, dname in enumerate(datasets):
        ry = pT + i * cell_h
        parts.append(f'<text x="{pL-10}" y="{ry + cell_h/2 + 4:.1f}" text-anchor="end" font-size="11" font-weight="600" fill="#334155">{_esc(dname)}</text>')
        for j in range(len(metrics)):
            rx = pL + j * cell_w
            v = values[i][j]
            if v is None:
                missing += 1
                parts.append(f'<rect x="{rx}" y="{ry}" width="{cell_w-2}" height="{cell_h-2}" rx="3" fill="url(#naHatch)" stroke="#cbd5e1"/>')
                parts.append(f'<text x="{rx+cell_w/2-1:.1f}" y="{ry+cell_h/2+4:.1f}" text-anchor="middle" font-size="11" fill="#64748b">N/A</text>')
            else:
                fv = float(v)
                signed = fv if higher[j] else -fv
                if signed > 0:
                    improved += 1
                elif signed < 0:
                    degraded += 1
                norm = signed / col_abs[j]
                bg = _diverging_color(norm)
                fg = "#ffffff" if abs(norm) > 0.62 else "#0f172a"
                tip = f"{dname} | {metrics[j]} | Δ={fv:+.4f} ({'improved' if signed > 0 else 'degraded' if signed < 0 else 'flat'})"
                parts.append(
                    f'<rect class="pt" x="{rx}" y="{ry}" width="{cell_w-2}" height="{cell_h-2}" rx="3" fill="{bg}" stroke="#e2e8f0" data-tip="{_esc(tip)}">'
                    f'<title>{_esc(tip)}</title></rect>'
                )
                parts.append(f'<text x="{rx+cell_w/2-1:.1f}" y="{ry+cell_h/2+4:.1f}" text-anchor="middle" font-size="11" font-weight="600" fill="{fg}">{fv:+.3f}</text>')

    # Colorbar
    by = H - 28
    bx = pL
    bw = min(240, cell_w * len(metrics))
    steps = 20
    for s in range(steps):
        frac = -1.0 + 2.0 * s / (steps - 1)
        parts.append(f'<rect x="{bx + s*(bw/steps):.1f}" y="{by}" width="{bw/steps+0.6:.1f}" height="10" fill="{_diverging_color(frac)}"/>')
    parts.append(f'<text x="{bx-6}" y="{by+9}" text-anchor="end" font-size="10" fill="#475569">变差</text>')
    parts.append(f'<text x="{bx+bw+6}" y="{by+9}" font-size="10" fill="#475569">变好</text>')
    parts.append("</svg>")

    return "\n".join(parts) + "\n", {"improved_cells": improved, "degraded_cells": degraded, "missing_cells": missing}


def build_waterfall_svg(ab: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    base_label = str(ab.get("base_label", "Parent"))
    base_val = float(ab["base_value"])
    steps: list[dict[str, Any]] = list(ab["steps"])
    final_label = str(ab.get("final_label", "Final"))
    higher_is_better = bool(ab.get("higher_is_better", True))

    bars: list[dict[str, Any]] = [{"label": base_label, "start": 0.0, "end": base_val, "delta": base_val, "kind": "total"}]
    cur = base_val
    for st in steps:
        d = float(st["delta"])
        nxt = cur + d
        bars.append({"label": str(st["label"]), "start": cur, "end": nxt, "delta": d, "kind": "step"})
        cur = nxt
    bars.append({"label": final_label, "start": 0.0, "end": cur, "delta": cur, "kind": "total"})

    vals = [0.0, base_val, cur] + [b["start"] for b in bars] + [b["end"] for b in bars]
    y0, y1 = _nice_bounds(min(vals), max(vals), pad_frac=0.14)
    n = len(bars)
    bar_slot = 92
    pL, pR, pT, pB = 64, 30, 52, 76
    W = max(620, pL + pR + bar_slot * n)
    H = 380
    pw, ph = W - pL - pR, H - pT - pB
    ty = lambda v: pT + (y1 - v) / (y1 - y0) * ph

    net_delta = cur - base_val
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" style="font-family:-apple-system,Segoe UI,PingFang SC,sans-serif;background:#ffffff;">',
        f'<text x="{pL}" y="24" font-size="14" font-weight="700" fill="#17202e">父子消融瀑布图（Parent → Child Ablation Waterfall）</text>',
        f'<text x="{pL}" y="41" font-size="11" fill="#5a6678">基线 {base_val:.4f} → 最终 {cur:.4f} · 净变化 Δ={net_delta:+.4f}</text>',
        f'<rect x="{pL}" y="{pT}" width="{pw}" height="{ph}" fill="#f8fafc" stroke="#cbd5e1"/>',
    ]

    for t in range(5):
        yv = y0 + (t / 4.0) * (y1 - y0)
        gy = ty(yv)
        parts.append(f'<line x1="{pL}" y1="{gy:.1f}" x2="{pL+pw}" y2="{gy:.1f}" stroke="#e2e8f0" stroke-dasharray="2,3"/>')
        parts.append(f'<text x="{pL-8}" y="{gy+3:.1f}" text-anchor="end" font-size="10" fill="#475569">{yv:.3f}</text>')

    bw = min(56, bar_slot * 0.62)
    for i, b in enumerate(bars):
        cx = pL + i * bar_slot + bar_slot / 2
        x = cx - bw / 2
        yt = min(ty(b["start"]), ty(b["end"]))
        yb = max(ty(b["start"]), ty(b["end"]))
        bh = max(2.0, yb - yt)
        if b["kind"] == "total":
            fill = "#334155" if i == 0 else "#0f766e"
            val_txt = f"{b['end']:.3f}"
        else:
            is_good = (b["delta"] >= 0) if higher_is_better else (b["delta"] <= 0)
            fill = "#0f766e" if is_good else "#dc2626"
            val_txt = f"{b['delta']:+.3f}"
        tip = f"{b['label']} | delta={b['delta']:+.4f} | cumulative={b['end']:.4f}"
        parts.append(
            f'<rect class="pt" x="{x:.1f}" y="{yt:.1f}" width="{bw:.1f}" height="{bh:.1f}" rx="3" fill="{fill}" data-tip="{_esc(tip)}">'
            f'<title>{_esc(tip)}</title></rect>'
        )
        txt_y = yt - 6 if b["end"] >= b["start"] else yb + 13
        parts.append(f'<text x="{cx:.1f}" y="{txt_y:.1f}" text-anchor="middle" font-size="10" font-weight="600" fill="#1e293b">{val_txt}</text>')
        if i + 1 < n:
            conn_y = ty(b["end"])
            next_cx = pL + (i + 1) * bar_slot + bar_slot / 2
            parts.append(
                f'<line x1="{x+bw:.1f}" y1="{conn_y:.1f}" x2="{next_cx-bw/2:.1f}" y2="{conn_y:.1f}" '
                f'stroke="#94a3b8" stroke-dasharray="3,2" stroke-width="1"/>'
            )
        lbl = b["label"]
        if len(lbl) > 14:
            parts.append(f'<text x="{cx:.1f}" y="{pT+ph+16}" text-anchor="middle" font-size="10" fill="#334155">{_esc(lbl[:14])}</text>')
            parts.append(f'<text x="{cx:.1f}" y="{pT+ph+29}" text-anchor="middle" font-size="10" fill="#334155">{_esc(lbl[14:28])}</text>')
        else:
            parts.append(f'<text x="{cx:.1f}" y="{pT+ph+18}" text-anchor="middle" font-size="10" fill="#334155">{_esc(lbl)}</text>')

    parts.append("</svg>")
    return "\n".join(parts) + "\n", {"base_value": base_val, "final_value": round(cur, 4), "net_delta": round(net_delta, 4)}


def _demo_payload() -> dict[str, Any]:
    return {
        "title": "Evaluation Diagnostic Bundle (Demo)",
        "top_k": 3,
        "higher_is_better": True,
        "rank_comparison": [
            {"id": "M01", "local_score": 0.612, "official_score": 0.598},
            {"id": "M02", "local_score": 0.648, "official_score": 0.610},
            {"id": "M03", "local_score": 0.661, "official_score": 0.654},
            {"id": "M04", "local_score": 0.684, "official_score": 0.629},  # local #1, official #4 (top-k inversion!)
            {"id": "M05", "local_score": 0.672, "official_score": 0.671},
            {"id": "M06", "local_score": 0.640, "official_score": 0.662},  # local #4, official #2
            {"id": "M07", "local_score": 0.595, "official_score": 0.583},
        ],
        "delta_matrix": {
            "datasets": ["dataset_A", "dataset_B", "dataset_C", "dataset_D"],
            "metrics": ["metric_1", "metric_2", "error_l1", "rank_rho"],
            "higher_is_better": [True, True, False, True],
            "values": [
                [0.032, 0.018, -0.024, 0.041],
                [0.015, -0.009, -0.011, 0.022],
                [-0.006, 0.027, 0.018, None],
                [0.044, 0.011, -0.031, 0.019],
            ],
        },
        "ablation": {
            "base_label": "Parent v1",
            "base_value": 0.610,
            "higher_is_better": True,
            "steps": [
                {"label": "+feature_norm", "delta": 0.024},
                {"label": "+loss_weight", "delta": 0.019},
                {"label": "+aug_noise", "delta": -0.012},
                {"label": "+mask_fix", "delta": 0.031},
                {"label": "+ensemble", "delta": 0.011},
            ],
            "final_label": "Child v2",
        },
    }


def _render_html_bundle(title: str, svgs: list[tuple[str, str]], summary: dict[str, Any]) -> str:
    cards = "\n".join(
        f'<section class="card"><h2>{_esc(name)}</h2><div class="svg-wrap">{svg}</div></section>'
        for name, svg in svgs
    )
    summary_json = html.escape(json.dumps(summary, ensure_ascii=False, indent=2))
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_esc(title)}</title>
<style>
  body {{ margin:0; font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC",sans-serif; background:#f4f6f9; color:#17202e; }}
  header {{ background:#ffffff; border-bottom:1px solid #dde3ec; padding:16px 24px; }}
  header h1 {{ margin:0; font-size:20px; }}
  main {{ max-width:1100px; margin:0 auto; padding:18px 20px 36px; display:grid; gap:16px; }}
  .card {{ background:#ffffff; border:1px solid #dde3ec; border-radius:10px; padding:14px 16px; box-shadow:0 1px 3px rgba(15,23,42,.05); }}
  .card h2 {{ margin:0 0 8px; font-size:14px; color:#334155; }}
  .svg-wrap {{ overflow-x:auto; }}
  pre {{ margin:0; background:#f8fafc; border:1px solid #e2e8f0; border-radius:8px; padding:10px; font-size:12px; overflow-x:auto; }}
  #tip {{ position:fixed; pointer-events:none; display:none; z-index:99; background:rgba(15,23,42,.92); color:#f8fafc; padding:5px 8px; border-radius:6px; font-size:11px; font-family:ui-monospace,Consolas,monospace; }}
</style>
</head>
<body>
<header><h1>{_esc(title)}</h1></header>
<main>
  {cards}
  <section class="card"><h2>摘要指标 (JSON)</h2><pre>{summary_json}</pre></section>
</main>
<div id="tip"></div>
<script>
(function() {{
  const tip = document.getElementById("tip");
  document.addEventListener("mousemove", (ev) => {{
    const el = ev.target.closest(".pt");
    if (!el || !el.dataset.tip) {{ tip.style.display = "none"; return; }}
    tip.textContent = el.dataset.tip;
    tip.style.left = (ev.clientX + 12) + "px";
    tip.style.top = (ev.clientY - 12) + "px";
    tip.style.display = "block";
  }});
}})();
</script>
</body>
</html>
"""


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Generate diagnostic SVG plots and offline HTML bundle (zero heavy deps).")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", help="JSON file with rank_comparison, delta_matrix, and/or ablation sections.")
    src.add_argument("--demo", action="store_true", help="Generate demo diagnostic SVGs and HTML bundle.")
    p.add_argument("--out-dir", default="diagnostics_out", help="Output directory for SVGs and diagnostics.html.")
    p.add_argument("--top-k", type=int, default=None, help="Override top-k threshold for rank inversion plot.")
    p.add_argument("--title", default=None, help="Override HTML bundle title.")
    return p


def main() -> int:
    args = build_arg_parser().parse_args()
    if args.demo:
        data = _demo_payload()
    else:
        p = Path(args.input)
        if not p.exists():
            print(f"[ERROR] Input not found: {p}", file=sys.stderr)
            return 2
        data = json.loads(p.read_text(encoding="utf-8-sig"))

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    title = args.title or str(data.get("title", "Evaluation Diagnostics"))
    top_k = args.top_k if args.top_k is not None else int(data.get("top_k", 3))
    higher = bool(data.get("higher_is_better", True))

    svgs: list[tuple[str, str]] = []
    summary: dict[str, Any] = {}

    if data.get("rank_comparison"):
        svg, st = build_rank_svg(data["rank_comparison"], top_k=top_k, higher_is_better=higher)
        (out_dir / "rank_correlation.svg").write_text(svg, encoding="utf-8", newline="\n")
        svgs.append(("1. Local vs Official 排名相关性与 Top-k 倒挂", svg))
        summary["rank_comparison"] = st

    if data.get("delta_matrix"):
        svg, st = build_heatmap_svg(data["delta_matrix"])
        (out_dir / "delta_heatmap.svg").write_text(svg, encoding="utf-8", newline="\n")
        svgs.append(("2. 多数据集 × 多指标差值热图", svg))
        summary["delta_matrix"] = st

    if data.get("ablation"):
        svg, st = build_waterfall_svg(data["ablation"])
        (out_dir / "ablation_waterfall.svg").write_text(svg, encoding="utf-8", newline="\n")
        svgs.append(("3. 父子消融瀑布图", svg))
        summary["ablation"] = st

    if not svgs:
        print("[ERROR] Input JSON contains none of: rank_comparison, delta_matrix, ablation.", file=sys.stderr)
        return 2

    html_out = out_dir / "diagnostics.html"
    html_out.write_text(_render_html_bundle(title, svgs, summary), encoding="utf-8", newline="\n")
    print(f"[OK] wrote {len(svgs)} SVGs + {html_out} | summary={json.dumps(summary, ensure_ascii=False)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
