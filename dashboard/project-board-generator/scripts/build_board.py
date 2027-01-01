#!/usr/bin/env python3
"""Generalized standalone offline HTML project board generator for Markdown + JSON records."""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

DEFAULT_REQUIRED = ("id", "round", "status", "owner", "date", "title")
SKIP_DIRS = {".git", "__pycache__", ".venv", "node_modules"}
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _strip_quotes(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def _parse_refs(val: Any) -> list[str]:
    if val is None:
        return []
    if isinstance(val, list):
        out = []
        for x in val:
            out.extend(_parse_refs(x))
        return out
    s = str(val).strip()
    if not s:
        return []
    if s.startswith("[") and s.endswith("]"):
        inner = s[1:-1].strip()
        if not inner:
            return []
        return [_strip_quotes(p) for p in re.split(r"[,;\s]+", inner) if _strip_quotes(p)]
    return [_strip_quotes(p) for p in re.split(r"[,;\s]+", s) if _strip_quotes(p)]


def _parse_frontmatter(text: str) -> tuple[dict[str, Any] | None, str]:
    normalized = text.lstrip("\ufeff").replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        return None, normalized
    fm_block, sep, body = normalized[4:].partition("\n---")
    if not sep:
        return None, normalized
    # Consume optional trailing newline after closing ---
    if body.startswith("\n"):
        body = body[1:]
    meta: dict[str, Any] = {}
    current_list_key: str | None = None
    for raw_line in fm_block.splitlines():
        line = raw_line.rstrip()
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if re.match(r"^\s*-\s+", line) and current_list_key:
            item = _strip_quotes(re.sub(r"^\s*-\s+", "", line))
            if isinstance(meta.get(current_list_key), list):
                meta[current_list_key].append(item)
            else:
                meta[current_list_key] = [item]
            continue
        current_list_key = None
        if ":" not in line:
            continue
        key, _, raw_val = line.partition(":")
        k = key.strip()
        v = raw_val.strip()
        if v == "":
            meta[k] = []
            current_list_key = k
        elif v.startswith("[") and v.endswith("]"):
            inner = v[1:-1].strip()
            meta[k] = [_strip_quotes(p) for p in inner.split(",") if _strip_quotes(p)] if inner else []
        else:
            meta[k] = _strip_quotes(v)
    return meta, body.strip()


def _normalize_record(
    raw: dict[str, Any],
    *,
    rel_path: str,
    source_type: str,
    body: str,
    required_fields: tuple[str, ...],
) -> dict[str, Any]:
    rec_id = str(raw.get("id", "")).strip()
    round_val = str(raw.get("round", "")).strip()
    status_val = str(raw.get("status", raw.get("state", ""))).strip()
    owner_val = str(raw.get("owner", "")).strip()
    date_val = str(raw.get("date", "")).strip()
    title_val = str(raw.get("title", "")).strip()
    refs = _parse_refs(raw.get("refs"))

    issues: list[str] = []
    field_map = {
        "id": rec_id,
        "round": round_val,
        "status": status_val,
        "owner": owner_val,
        "date": date_val,
        "title": title_val,
    }
    for req in required_fields:
        val = field_map.get(req, str(raw.get(req, "")).strip())
        if not val:
            issues.append(f"missing:{req}")
    if date_val:
        try:
            if DATE_RE.match(date_val):
                dt.date.fromisoformat(date_val)
            else:
                dt.datetime.fromisoformat(date_val.replace("Z", "+00:00"))
        except ValueError:
            issues.append(f"invalid_date:{date_val}")

    extras = {
        str(k): v
        for k, v in raw.items()
        if str(k) not in {"id", "round", "status", "state", "owner", "date", "title", "refs", "body", "summary"}
        and v not in ("", None, [])
    }
    snippet = body.strip() or str(raw.get("summary", raw.get("body", ""))).strip()
    snippet = snippet[:600]

    return {
        "id": rec_id,
        "round": round_val or "<unassigned>",
        "status": status_val or "<missing>",
        "owner": owner_val or "<unassigned>",
        "date": date_val or "",
        "title": title_val or Path(rel_path).stem,
        "refs": refs,
        "source_type": source_type,
        "path": rel_path,
        "snippet": snippet,
        "extras": extras,
        "issues": issues,
        "on_hold": len(issues) > 0,
        "broken_refs": [],
        "backlinks": [],
    }


def collect_records(
    root: Path,
    *,
    required_fields: tuple[str, ...],
    max_depth: int,
    include_json: bool,
    skip_md_without_fm: bool,
) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    skipped_files = 0
    parse_errors: list[dict[str, str]] = []

    for p in sorted(root.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root)
        if any(part in SKIP_DIRS for part in rel.parts):
            continue
        if len(rel.parts) - 1 > max_depth:
            continue
        rel_posix = rel.as_posix()
        ext = p.suffix.lower()

        if ext == ".md":
            try:
                text = p.read_text(encoding="utf-8-sig")
                meta, body = _parse_frontmatter(text)
                if meta is None:
                    if skip_md_without_fm:
                        skipped_files += 1
                        continue
                    meta = {}
                rec = _normalize_record(
                    meta,
                    rel_path=rel_posix,
                    source_type="markdown",
                    body=body,
                    required_fields=required_fields,
                )
                if not rec["id"]:
                    rec["id"] = f"__anon__{rel_posix}"
                    if "missing:id" not in rec["issues"]:
                        rec["issues"].append("missing:id")
                        rec["on_hold"] = True
                records.append(rec)
            except Exception as exc:
                parse_errors.append({"path": rel_posix, "error": str(exc)})
        elif include_json and ext == ".json":
            try:
                obj = json.loads(p.read_text(encoding="utf-8-sig"))
                items: list[dict[str, Any]] = []
                if isinstance(obj, list):
                    items = [x for x in obj if isinstance(x, dict)]
                elif isinstance(obj, dict):
                    for key in ("records", "items", "entries", "tasks"):
                        if isinstance(obj.get(key), list) and all(isinstance(x, dict) for x in obj[key]):
                            items = obj[key]
                            break
                    else:
                        if any(k in obj for k in ("id", "title", "status", "round")):
                            items = [obj]
                        else:
                            skipped_files += 1
                            continue
                for idx, it in enumerate(items):
                    rec = _normalize_record(
                        it,
                        rel_path=f"{rel_posix}#{idx}" if len(items) > 1 else rel_posix,
                        source_type="json",
                        body="",
                        required_fields=required_fields,
                    )
                    if not rec["id"]:
                        rec["id"] = f"__anon__{rel_posix}#{idx}"
                        if "missing:id" not in rec["issues"]:
                            rec["issues"].append("missing:id")
                            rec["on_hold"] = True
                    records.append(rec)
            except Exception as exc:
                parse_errors.append({"path": rel_posix, "error": str(exc)})

    # Duplicate ID check
    id_counts = Counter(r["id"] for r in records if not r["id"].startswith("__anon__"))
    for r in records:
        if id_counts.get(r["id"], 0) > 1:
            r["issues"].append(f"duplicate_id:{r['id']}")
            r["on_hold"] = True

    # Reference resolution and backlinks
    id_set = {r["id"] for r in records if not r["id"].startswith("__anon__")}
    backlinks: dict[str, list[str]] = defaultdict(list)
    total_broken_refs = 0
    for r in records:
        broken = []
        for ref in r["refs"]:
            if ref in id_set:
                backlinks[ref].append(r["id"])
            else:
                broken.append(ref)
        r["broken_refs"] = broken
        if broken:
            total_broken_refs += len(broken)
            r["issues"].append(f"unresolved_refs:{','.join(broken[:5])}")

    for r in records:
        r["backlinks"] = sorted(set(backlinks.get(r["id"], [])))

    # Sort newest date first, then round, then id
    records.sort(key=lambda r: (r["date"] or "0000-00-00", r["round"], r["id"]), reverse=True)

    status_counts = dict(Counter(r["status"] for r in records).most_common())
    round_counts = dict(sorted(Counter(r["round"] for r in records).items()))
    owner_counts = dict(Counter(r["owner"] for r in records).most_common())
    on_hold_count = sum(1 for r in records if r["on_hold"])

    return {
        "meta": {
            "root_name": root.name,
            "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "required_fields": list(required_fields),
            "n_records": len(records),
            "n_on_hold": on_hold_count,
            "n_broken_refs": total_broken_refs,
            "n_rounds": len(round_counts),
            "skipped_files": skipped_files,
            "parse_errors": len(parse_errors),
        },
        "facets": {
            "statuses": status_counts,
            "rounds": round_counts,
            "owners": owner_counts,
        },
        "records": records,
        "parse_errors": parse_errors,
    }


HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__PAGE_TITLE__</title>
<style>
  :root {
    --bg: #f5f7fa;
    --surface: #ffffff;
    --ink: #17202e;
    --muted: #5a6678;
    --border: #dde3ec;
    --accent: #1d4ed8;
    --accent-soft: #e8efff;
    --ok: #0f766e;
    --ok-soft: #e6f4f2;
    --warn: #b45309;
    --warn-soft: #fef3c7;
    --danger: #b91c1c;
    --danger-soft: #fee2e2;
  }
  @media (prefers-color-scheme: dark) {
    :root {
      --bg: #0e131b;
      --surface: #161d29;
      --ink: #e5ecf4;
      --muted: #93a1b5;
      --border: #283446;
      --accent: #60a5fa;
      --accent-soft: #172c4a;
      --ok: #2dd4bf;
      --ok-soft: #113434;
      --warn: #fbbf24;
      --warn-soft: #3a2b10;
      --danger: #f87171;
      --danger-soft: #3f171a;
    }
  }
  * { box-sizing: border-box; }
  body { margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--ink); line-height: 1.45; }
  header { background: var(--surface); border-bottom: 1px solid var(--border); padding: 16px 24px; display: flex; flex-wrap: wrap; justify-content: space-between; gap: 10px; align-items: baseline; }
  header h1 { margin: 0; font-size: 20px; font-weight: 700; }
  .mono { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12px; color: var(--muted); }
  main { max-width: 1420px; margin: 0 auto; padding: 18px 20px 36px; display: grid; gap: 14px; }
  .kpis { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 10px; }
  .kpi { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 11px 14px; }
  .kpi .lbl { font-size: 11px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
  .kpi .val { font-size: 21px; font-weight: 700; font-variant-numeric: tabular-nums; margin-top: 2px; }
  .kpi.alert .val { color: var(--warn); }
  .toolbar { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 11px 14px; display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  input, select, button { font: inherit; font-size: 12px; color: var(--ink); background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 5px 9px; }
  button { cursor: pointer; background: var(--surface); }
  button.active, button:hover { border-color: var(--accent); color: var(--accent); }
  .workspace { display: grid; grid-template-columns: minmax(0, 1fr) 340px; gap: 14px; align-items: start; }
  @media (max-width: 1000px) { .workspace { grid-template-columns: 1fr; } }
  .panel { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 12px 14px; min-width: 0; }
  table { width: 100%; border-collapse: collapse; font-size: 12px; }
  th, td { padding: 7px 8px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }
  th { color: var(--muted); font-weight: 600; white-space: nowrap; }
  tr.rec-row { cursor: pointer; }
  tr.rec-row:hover { background: var(--accent-soft); }
  tr.rec-row.selected { background: var(--accent-soft); outline: 1px solid var(--accent); }
  tr.rec-row.hold { background: color-mix(in srgb, var(--warn-soft) 55%, transparent); }
  .badge { display: inline-block; padding: 1px 6px; border-radius: 999px; font-size: 11px; font-weight: 600; margin: 1px 2px 1px 0; }
  .b-ok { background: var(--ok-soft); color: var(--ok); }
  .b-warn { background: var(--warn-soft); color: var(--warn); }
  .b-err { background: var(--danger-soft); color: var(--danger); }
  .b-info { background: var(--accent-soft); color: var(--accent); }
  a.ref-link { display: inline-block; font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 11px; color: var(--accent); text-decoration: none; background: var(--accent-soft); padding: 1px 5px; border-radius: 4px; margin: 1px 3px 1px 0; cursor: pointer; }
  a.ref-link.broken { color: var(--danger); background: var(--danger-soft); }
  .kanban { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 10px; }
  .kcol { background: var(--bg); border: 1px solid var(--border); border-radius: 8px; padding: 8px; }
  .kcol h3 { margin: 0 0 8px; font-size: 12px; color: var(--muted); display: flex; justify-content: space-between; }
  .kcard { background: var(--surface); border: 1px solid var(--border); border-radius: 7px; padding: 8px 9px; margin-bottom: 8px; cursor: pointer; font-size: 12px; }
  .kcard.hold { border-left: 3px solid var(--warn); }
  .kcard.selected { border-color: var(--accent); box-shadow: 0 0 0 1px var(--accent); }
  .kcard .title { font-weight: 600; margin: 3px 0; }
  .detail h2 { margin: 0 0 6px; font-size: 15px; }
  .kv { display: grid; grid-template-columns: 78px 1fr; gap: 4px 8px; font-size: 12px; margin: 10px 0; }
  .kv .k { color: var(--muted); }
  pre.snippet { background: var(--bg); border: 1px solid var(--border); border-radius: 6px; padding: 8px; font-size: 11px; white-space: pre-wrap; max-height: 220px; overflow-y: auto; margin: 8px 0 0; }
  .empty { color: var(--muted); font-size: 12px; padding: 20px 8px; text-align: center; }
  .table-wrap { overflow-x: auto; }
</style>
</head>
<body>
<header>
  <div>
    <h1 id="title"></h1>
    <div class="mono" id="subtitle"></div>
  </div>
  <div class="mono" id="req-line"></div>
</header>
<main>
  <section class="kpis" id="kpis"></section>
  <section class="toolbar">
    <input type="search" id="q" placeholder="搜索 ID / 标题 / 负责人 / 内容..." style="flex:1;min-width:200px;">
    <select id="f-round"><option value="">全部轮次 (round)</option></select>
    <select id="f-status"><option value="">全部状态 (status)</option></select>
    <select id="f-owner"><option value="">全部负责人 (owner)</option></select>
    <label style="font-size:12px;display:inline-flex;align-items:center;gap:4px;"><input type="checkbox" id="f-hold"> 仅看挂起 (on-hold)</label>
    <button id="v-table" class="active" type="button">列表视图</button>
    <button id="v-kanban" type="button">状态看板</button>
  </section>
  <section class="workspace">
    <div class="panel" id="main-view"></div>
    <aside class="panel detail" id="detail-panel"><div class="empty">点击任意记录查看引用关系、正文摘要与挂起原因。</div></aside>
  </section>
</main>
<script id="board-payload" type="application/json">__PAYLOAD_JSON__</script>
<script>
(function() {
  const DATA = JSON.parse(document.getElementById("board-payload").textContent);
  const state = { view: "table", selectedId: null };
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));

  document.title = DATA.meta.title || `Project Board · ${DATA.meta.root_name}`;
  document.getElementById("title").textContent = DATA.meta.title || `项目看板 · ${DATA.meta.root_name}`;
  document.getElementById("subtitle").textContent = `root=${DATA.meta.root_name} · generated=${DATA.meta.generated_at}`;
  document.getElementById("req-line").textContent = `required=${DATA.meta.required_fields.join(",")}`;

  const kpis = [
    ["总记录", DATA.meta.n_records, ""],
    ["轮次 (rounds)", DATA.meta.n_rounds, ""],
    ["挂起 (on-hold)", DATA.meta.n_on_hold, DATA.meta.n_on_hold > 0 ? "alert" : ""],
    ["断链引用 (broken refs)", DATA.meta.n_broken_refs, DATA.meta.n_broken_refs > 0 ? "alert" : ""],
    ["解析错误", DATA.meta.parse_errors, DATA.meta.parse_errors > 0 ? "alert" : ""]
  ];
  document.getElementById("kpis").innerHTML = kpis.map(([l, v, cls]) =>
    `<div class="kpi ${cls}"><div class="lbl">${esc(l)}</div><div class="val">${v}</div></div>`
  ).join("");

  function fillSelect(id, mapObj) {
    const el = document.getElementById(id);
    for (const [k, cnt] of Object.entries(mapObj)) {
      const opt = document.createElement("option");
      opt.value = k;
      opt.textContent = `${k} (${cnt})`;
      el.appendChild(opt);
    }
  }
  fillSelect("f-round", DATA.facets.rounds);
  fillSelect("f-status", DATA.facets.statuses);
  fillSelect("f-owner", DATA.facets.owners);

  const byId = new Map(DATA.records.map((r) => [r.id, r]));

  function getFiltered() {
    const q = document.getElementById("q").value.trim().toLowerCase();
    const fr = document.getElementById("f-round").value;
    const fs = document.getElementById("f-status").value;
    const fo = document.getElementById("f-owner").value;
    const fh = document.getElementById("f-hold").checked;
    return DATA.records.filter((r) => {
      if (fr && r.round !== fr) return false;
      if (fs && r.status !== fs) return false;
      if (fo && r.owner !== fo) return false;
      if (fh && !r.on_hold) return false;
      if (q) {
        const hay = `${r.id} ${r.title} ${r.owner} ${r.round} ${r.status} ${r.path} ${r.refs.join(" ")} ${r.snippet}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderRefs(r) {
    if (!r.refs || !r.refs.length) return `<span class="mono">-</span>`;
    const broken = new Set(r.broken_refs || []);
    return r.refs.map((ref) =>
      broken.has(ref)
        ? `<a class="ref-link broken" title="未解析引用">${esc(ref)}!</a>`
        : `<a class="ref-link" data-jump="${esc(ref)}">${esc(ref)}</a>`
    ).join("");
  }

  function statusBadge(r) {
    const s = (r.status || "").toLowerCase();
    if (r.on_hold) return `<span class="badge b-warn">ON-HOLD</span> <span class="badge b-info">${esc(r.status)}</span>`;
    if (s.includes("done") || s.includes("pass") || s.includes("完成") || s.includes("结清")) return `<span class="badge b-ok">${esc(r.status)}</span>`;
    if (s.includes("fail") || s.includes("block") || s.includes("阻塞")) return `<span class="badge b-err">${esc(r.status)}</span>`;
    return `<span class="badge b-info">${esc(r.status)}</span>`;
  }

  function selectRecord(id) {
    state.selectedId = id;
    render();
    renderDetail();
  }

  function renderDetail() {
    const box = document.getElementById("detail-panel");
    const r = byId.get(state.selectedId);
    if (!r) { box.innerHTML = `<div class="empty">点击任意记录查看引用关系、正文摘要与挂起原因。</div>`; return; }
    const extrasHtml = Object.entries(r.extras || {}).map(([k, v]) =>
      `<div class="k">${esc(k)}</div><div>${esc(typeof v === "object" ? JSON.stringify(v) : v)}</div>`
    ).join("");
    const issueHtml = r.issues && r.issues.length
      ? `<div style="margin:8px 0;">${r.issues.map((x) => `<span class="badge ${x.startsWith("unresolved") ? "b-err" : "b-warn"}">${esc(x)}</span>`).join("")}</div>`
      : `<div style="margin:8px 0;"><span class="badge b-ok">字段完整</span></div>`;
    const backHtml = r.backlinks && r.backlinks.length
      ? r.backlinks.map((id) => `<a class="ref-link" data-jump="${esc(id)}">${esc(id)}</a>`).join("")
      : `<span class="mono">无</span>`;
    box.innerHTML = `
      <div class="mono">${esc(r.id)} · ${esc(r.source_type)}</div>
      <h2>${esc(r.title)}</h2>
      ${issueHtml}
      <div class="kv">
        <div class="k">round</div><div>${esc(r.round)}</div>
        <div class="k">status</div><div>${esc(r.status)}</div>
        <div class="k">owner</div><div>${esc(r.owner)}</div>
        <div class="k">date</div><div>${esc(r.date || "-")}</div>
        <div class="k">path</div><div class="mono" style="word-break:break-all;">${esc(r.path)}</div>
        <div class="k">refs</div><div>${renderRefs(r)}</div>
        <div class="k">被引用</div><div>${backHtml}</div>
        ${extrasHtml}
      </div>
      ${r.snippet ? `<div class="mono">摘要 / 正文预览</div><pre class="snippet">${esc(r.snippet)}</pre>` : ""}
    `;
    box.querySelectorAll("a[data-jump]").forEach((a) => {
      a.addEventListener("click", (ev) => {
        ev.preventDefault();
        selectRecord(a.getAttribute("data-jump"));
      });
    });
  }

  function render() {
    const rows = getFiltered();
    const host = document.getElementById("main-view");
    if (!rows.length) { host.innerHTML = `<div class="empty">当前筛选条件下无记录。</div>`; return; }

    if (state.view === "table") {
      host.innerHTML = `<div class="table-wrap"><table><thead><tr>
        <th>ID</th><th>轮次</th><th>状态</th><th>标题</th><th>负责人</th><th>日期</th><th>引用 (refs)</th>
      </tr></thead><tbody>` + rows.map((r) => `
        <tr class="rec-row ${r.on_hold ? "hold" : ""} ${r.id === state.selectedId ? "selected" : ""}" data-id="${esc(r.id)}">
          <td class="mono">${esc(r.id.startsWith("__anon__") ? "<missing>" : r.id)}</td>
          <td>${esc(r.round)}</td>
          <td>${statusBadge(r)}</td>
          <td>${esc(r.title)}${r.broken_refs.length ? ` <span class="badge b-err">断链×${r.broken_refs.length}</span>` : ""}</td>
          <td>${esc(r.owner)}</td>
          <td class="mono">${esc(r.date || "-")}</td>
          <td>${renderRefs(r)}</td>
        </tr>`).join("") + `</tbody></table></div>`;
    } else {
      const groups = new Map();
      for (const r of rows) {
        const g = r.on_hold ? "ON-HOLD (缺字段/重复ID)" : r.status;
        if (!groups.has(g)) groups.set(g, []);
        groups.get(g).push(r);
      }
      host.innerHTML = `<div class="kanban">` + [...groups.entries()].map(([g, list]) => `
        <div class="kcol"><h3><span>${esc(g)}</span><span>${list.length}</span></h3>` +
        list.map((r) => `
          <div class="kcard ${r.on_hold ? "hold" : ""} ${r.id === state.selectedId ? "selected" : ""}" data-id="${esc(r.id)}">
            <div class="mono">${esc(r.round)} · ${esc(r.id.startsWith("__anon__") ? "<missing>" : r.id)}</div>
            <div class="title">${esc(r.title)}</div>
            <div class="mono">${esc(r.owner)} · ${esc(r.date || "-")}</div>
          </div>`).join("") + `</div>`).join("") + `</div>`;
    }

    host.querySelectorAll("[data-id]").forEach((el) => {
      el.addEventListener("click", (ev) => {
        if (ev.target.closest("a[data-jump]")) return;
        selectRecord(el.getAttribute("data-id"));
      });
    });
    host.querySelectorAll("a[data-jump]").forEach((a) => {
      a.addEventListener("click", (ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        selectRecord(a.getAttribute("data-jump"));
      });
    });
  }

  for (const id of ["q", "f-round", "f-status", "f-owner", "f-hold"]) {
    document.getElementById(id).addEventListener("input", render);
    document.getElementById(id).addEventListener("change", render);
  }
  document.getElementById("v-table").addEventListener("click", () => {
    state.view = "table";
    document.getElementById("v-table").classList.add("active");
    document.getElementById("v-kanban").classList.remove("active");
    render();
  });
  document.getElementById("v-kanban").addEventListener("click", () => {
    state.view = "kanban";
    document.getElementById("v-kanban").classList.add("active");
    document.getElementById("v-table").classList.remove("active");
    render();
  });

  if (DATA.records.length) state.selectedId = DATA.records[0].id;
  render();
  renderDetail();
})();
</script>
</body>
</html>
"""


def render_html(payload: dict[str, Any], title: str) -> str:
    payload = dict(payload)
    payload["meta"] = dict(payload["meta"], title=title)
    safe_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return HTML_TEMPLATE.replace("__PAGE_TITLE__", html.escape(title)).replace("__PAYLOAD_JSON__", safe_json)


def _write_demo_dir(demo_root: Path) -> None:
    (demo_root / "notes").mkdir(parents=True, exist_ok=True)
    (demo_root / "records").mkdir(parents=True, exist_ok=True)
    (demo_root / "notes" / "N01.md").write_text(
        "---\n"
        "id: N01\nround: R01\nstatus: done\nowner: member_a\ndate: 2026-03-01\n"
        "title: Baseline protocol check\nrefs: []\n---\n"
        "Confirmed raw counts integrity and established reference split.\n",
        encoding="utf-8",
        newline="\n",
    )
    (demo_root / "notes" / "N02.md").write_text(
        "---\n"
        "id: N02\nround: R01\nstatus: running\nowner: member_b\ndate: 2026-03-02\n"
        "title: Feature scaling ablation\nrefs: [N01]\n---\n"
        "Testing log1p normalization against raw baseline on fixed validation fold.\n",
        encoding="utf-8",
        newline="\n",
    )
    (demo_root / "notes" / "N03.md").write_text(
        "---\n"
        "id: N03\nround: R02\nstatus: review\nowner: member_a\ndate: 2026-03-04\n"
        "title: External benchmark comparison\nrefs:\n  - N01\n  - MISSING_99\n---\n"
        "Draft summary referencing an external unlogged artifact MISSING_99.\n",
        encoding="utf-8",
        newline="\n",
    )
    (demo_root / "notes" / "N04_incomplete.md").write_text(
        "---\n"
        "id: N04\nround: R02\nstatus: draft\ntitle: Missing owner and date note\n---\n"
        "This record intentionally omits owner and date so it triggers on-hold.\n",
        encoding="utf-8",
        newline="\n",
    )
    (demo_root / "records" / "experiments.json").write_text(
        json.dumps(
            {
                "records": [
                    {
                        "id": "EXP_01",
                        "round": "R01",
                        "status": "done",
                        "owner": "member_b",
                        "date": "2026-03-02",
                        "title": "Linear ridge baseline",
                        "refs": ["N01"],
                        "metric": 0.612,
                    },
                    {
                        "id": "EXP_02",
                        "round": "R02",
                        "status": "blocked",
                        "owner": "member_a",
                        "date": "2026-03-05",
                        "title": "Nonlinear encoder run",
                        "refs": ["EXP_01", "N02"],
                        "metric": 0.648,
                    },
                ]
            },
            indent=2,
        )
        + "\n",
        encoding="utf-8",
        newline="\n",
    )


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Build standalone offline HTML project board from Markdown frontmatter and JSON records.")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", help="Project directory to scan.")
    src.add_argument("--demo", action="store_true", help="Run on a temporary synthetic project directory.")
    p.add_argument("-o", "--output", default="board.html", help="Output standalone HTML path.")
    p.add_argument("--json-out", default=None, help="Optional JSON index output path.")
    p.add_argument("--title", default="Project Research Board", help="Board HTML title.")
    p.add_argument(
        "--required-fields",
        default=",".join(DEFAULT_REQUIRED),
        help="Comma-separated required fields (missing triggers on-hold flag).",
    )
    p.add_argument("--max-depth", type=int, default=6, help="Max directory recursion depth.")
    p.add_argument("--no-json", action="store_true", help="Scan Markdown frontmatter only (skip JSON files).")
    p.add_argument("--include-plain-md", action="store_true", help="Include Markdown files without YAML frontmatter as on-hold rows.")
    return p


def main() -> int:
    args = build_arg_parser().parse_args()
    req = tuple(x.strip() for x in args.required_fields.split(",") if x.strip()) or DEFAULT_REQUIRED

    if args.demo:
        with tempfile.TemporaryDirectory(prefix="board_demo_") as tmp:
            demo_root = Path(tmp) / "demo_project"
            _write_demo_dir(demo_root)
            payload = collect_records(
                demo_root,
                required_fields=req,
                max_depth=args.max_depth,
                include_json=not args.no_json,
                skip_md_without_fm=not args.include_plain_md,
            )
    else:
        root = Path(args.input)
        if not root.is_dir():
            print(f"[ERROR] Directory not found: {root}", file=sys.stderr)
            return 2
        payload = collect_records(
            root,
            required_fields=req,
            max_depth=args.max_depth,
            include_json=not args.no_json,
            skip_md_without_fm=not args.include_plain_md,
        )

    out_html = Path(args.output)
    out_html.parent.mkdir(parents=True, exist_ok=True)
    out_html.write_text(render_html(payload, args.title), encoding="utf-8", newline="\n")

    if args.json_out:
        out_json = Path(args.json_out)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")

    m = payload["meta"]
    print(f"[OK] wrote {out_html} | records={m['n_records']} on_hold={m['n_on_hold']} broken_refs={m['n_broken_refs']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
