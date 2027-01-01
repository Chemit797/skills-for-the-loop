#!/usr/bin/env python3
"""Reconcile raw platform API JSON receipts against summary CSV/JSONL ledgers."""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any

CANONICAL_STATES = (
    "uploaded",
    "launching",
    "published",
    "published_blind",
    "score_visible",
    "cancelled",
    "failed",
    "unknown",
)
STATE_STAGE = {
    "unknown": -1,
    "uploaded": 1,
    "launching": 2,
    "published": 3,
    "published_blind": 3,
    "score_visible": 4,
    "cancelled": 3,
    "failed": 3,
}
TERMINAL_STATES = {"published", "published_blind", "score_visible", "cancelled", "failed"}
DEFAULT_STATUS_MAP = {
    "uploaded": "uploaded",
    "received": "uploaded",
    "created": "uploaded",
    "submitting": "uploaded",
    "launching": "launching",
    "queued": "launching",
    "pending": "launching",
    "running": "launching",
    "processing": "launching",
    "scoring": "launching",
    "published": "published",
    "completed": "published",
    "done": "published",
    "succeeded": "published",
    "published_blind": "published_blind",
    "blind_scored": "published_blind",
    "scored_blind": "published_blind",
    "scored_hidden": "published_blind",
    "score_visible": "score_visible",
    "scored": "score_visible",
    "cancelled": "cancelled",
    "canceled": "cancelled",
    "aborted": "cancelled",
    "failed": "failed",
    "error": "failed",
    "rejected": "failed",
}


def parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    elif re.search(r"[+-]\d{2}:\d{2}$", text):
        hh, mm = map(int, text[-5:].split(":"))
        if hh >= 24 or mm >= 60:
            return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def to_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str) and value.strip():
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def normalize_status(raw_status: Any, blind: bool, score: float | None, status_map: dict[str, str]) -> str:
    key = str(raw_status or "").strip().lower()
    mapped = status_map.get(key, "unknown")
    if mapped == "published" and blind:
        return "published_blind"
    if mapped == "published" and score is not None:
        return "score_visible"
    if mapped == "score_visible" and blind:
        return "published_blind"
    return mapped


def score_exposure(status: str, score: float | None) -> str:
    if status == "published_blind":
        return "hidden"
    if status == "score_visible" or score is not None:
        return "visible"
    return "none"


def load_json_or_jsonl(path: Path) -> list[dict[str, Any]]:
    text = path.read_text(encoding="utf-8-sig").strip()
    if not text:
        return []
    if path.suffix.lower() == ".jsonl":
        items = []
        for idx, line in enumerate(text.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError(f"{path}:{idx} expected JSON object")
            items.append(obj)
        return items
    parsed = json.loads(text)
    if isinstance(parsed, dict):
        for key in ("receipts", "entries", "rows", "items", "records"):
            if isinstance(parsed.get(key), list):
                return [x for x in parsed[key] if isinstance(x, dict)]
        return [parsed]
    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    raise ValueError(f"{path} unsupported JSON format")


def load_receipts(paths: list[Path]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for path in paths:
        if path.is_dir():
            for child in sorted(path.iterdir()):
                if child.is_file() and child.suffix.lower() in {".json", ".jsonl"}:
                    for obj in load_json_or_jsonl(child):
                        obj.setdefault("_source_file", str(child.name))
                        records.append(obj)
        elif path.is_file():
            for obj in load_json_or_jsonl(path):
                obj.setdefault("_source_file", str(path.name))
                records.append(obj)
        else:
            raise ValueError(f"receipt path not found: {path}")
    return records


def load_ledger(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise ValueError(f"ledger path not found: {path}")
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            return [dict(row) for row in csv.DictReader(fh)]
    return load_json_or_jsonl(path)


def reconcile(
    raw_receipts: list[dict[str, Any]],
    ledger_rows: list[dict[str, Any]],
    status_map: dict[str, str],
    score_tol: float = 1e-9,
) -> dict[str, Any]:
    receipt_history: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in raw_receipts:
        entry_id = str(rec.get("entry_id") or rec.get("id") or "").strip()
        if not entry_id:
            continue
        raw_status = rec.get("status")
        blind = bool(rec.get("blind") or rec.get("score_hidden") or str(rec.get("visibility", "")).lower() == "hidden")
        score = to_float(rec.get("official_score") if "official_score" in rec else rec.get("score"))
        status = normalize_status(raw_status, blind, score, status_map)
        retrieved = parse_iso(rec.get("retrieved_at") or rec.get("observed_at") or rec.get("updated_at"))
        receipt_history[entry_id].append(
            {
                "entry_id": entry_id,
                "team": rec.get("team") or "",
                "panel": rec.get("panel") or rec.get("phase") or "",
                "raw_status": str(raw_status or ""),
                "status": status,
                "is_terminal": status in TERMINAL_STATES,
                "score_exposure": score_exposure(status, score),
                "official_score": score,
                "package_sha256": str(rec.get("package_sha256") or "").strip().lower() or None,
                "retrieved_at_dt": retrieved,
                "retrieved_at": retrieved.isoformat() if retrieved else None,
                "source_file": rec.get("_source_file") or "",
            }
        )

    official_table: list[dict[str, Any]] = []
    official_by_id: dict[str, dict[str, Any]] = {}
    for entry_id, snaps in sorted(receipt_history.items()):
        ordered = sorted(snaps, key=lambda x: (x["retrieved_at_dt"] is not None, x["retrieved_at_dt"] or datetime.min.replace(tzinfo=timezone.utc)))
        latest = dict(ordered[-1])
        latest.pop("retrieved_at_dt", None)
        latest["snapshot_count"] = len(ordered)
        latest["status_trail"] = [s["status"] for s in ordered]
        official_table.append(latest)
        official_by_id[entry_id] = latest

    local_table: list[dict[str, Any]] = []
    ledger_official_by_id: dict[str, dict[str, Any]] = {}
    discrepancies: list[dict[str, Any]] = []

    for row_idx, row in enumerate(ledger_rows, 1):
        scope = str(row.get("scope") or "").strip().lower()
        local_score = to_float(row.get("local_score"))
        off_score = to_float(row.get("official_score"))
        entry_id = str(row.get("entry_id") or row.get("id") or "").strip()
        run_id = str(row.get("run_id") or f"row-{row_idx}").strip()

        if local_score is not None and off_score is not None and scope not in {"local", "official"}:
            discrepancies.append(
                {
                    "kind": "scope_contamination",
                    "entry_id": entry_id or run_id,
                    "detail": "ledger row contains both local_score and official_score without explicit scope",
                }
            )

        if scope == "local" or (local_score is not None and off_score is None and scope != "official"):
            local_table.append(
                {
                    "run_id": run_id,
                    "entry_id": entry_id or None,
                    "label": row.get("label") or row.get("model") or "",
                    "local_score": local_score,
                    "metric": row.get("metric") or "",
                    "status": str(row.get("status") or "").strip().lower() or "local_done",
                    "updated_at": row.get("updated_at") or "",
                }
            )
            continue

        if not entry_id:
            discrepancies.append({"kind": "missing_entry_id", "entry_id": run_id, "detail": "official ledger row lacks entry_id"})
            continue

        raw_status = row.get("status")
        blind = str(row.get("blind", "")).strip().lower() in {"true", "1", "yes"} or str(raw_status or "").lower() == "published_blind"
        norm_status = normalize_status(raw_status, blind, off_score, status_map)
        upd_dt = parse_iso(row.get("updated_at") or row.get("cached_at"))
        ledger_entry = {
            "entry_id": entry_id,
            "raw_status": str(raw_status or ""),
            "status": norm_status,
            "official_score": off_score,
            "package_sha256": str(row.get("package_sha256") or "").strip().lower() or None,
            "updated_at": upd_dt.isoformat() if upd_dt else None,
            "updated_at_dt": upd_dt,
            "row_index": row_idx,
        }
        if entry_id in ledger_official_by_id:
            discrepancies.append(
                {"kind": "duplicate_ledger_entry", "entry_id": entry_id, "detail": f"entry appears multiple times in ledger (row {row_idx})"}
            )
        ledger_official_by_id[entry_id] = ledger_entry

    # Compare official raw receipts vs official ledger rows.
    for entry_id, raw in official_by_id.items():
        if raw["status"] == "published_blind" and raw["official_score"] is not None:
            discrepancies.append(
                {"kind": "blind_score_unexpected", "entry_id": entry_id, "detail": "published_blind receipt contains numeric score"}
            )
        if raw["status"] == "score_visible" and raw["official_score"] is None:
            discrepancies.append(
                {"kind": "visible_score_missing", "entry_id": entry_id, "detail": "score_visible receipt lacks numeric score"}
            )

        led = ledger_official_by_id.get(entry_id)
        if led is None:
            kind = "out_of_ledger_scored" if raw["status"] in {"score_visible", "published_blind", "published"} else "out_of_ledger_entry"
            discrepancies.append(
                {
                    "kind": kind,
                    "entry_id": entry_id,
                    "detail": f"raw status={raw['status']} score={raw['official_score']} missing from official ledger",
                }
            )
            continue

        if led["status"] != raw["status"]:
            if STATE_STAGE[led["status"]] < STATE_STAGE[raw["status"]]:
                kind = "stale_cached_state"
            else:
                kind = "status_conflict"
            discrepancies.append(
                {
                    "kind": kind,
                    "entry_id": entry_id,
                    "detail": f"ledger status={led['status']} vs raw status={raw['status']}",
                }
            )
        if raw["official_score"] is not None and led["official_score"] is None:
            discrepancies.append(
                {"kind": "stale_cached_state", "entry_id": entry_id, "detail": f"raw has official_score={raw['official_score']}, ledger is blank"}
            )
        elif raw["official_score"] is not None and led["official_score"] is not None:
            if abs(raw["official_score"] - led["official_score"]) > score_tol:
                discrepancies.append(
                    {
                        "kind": "score_mismatch",
                        "entry_id": entry_id,
                        "detail": f"ledger official_score={led['official_score']} vs raw={raw['official_score']}",
                    }
                )
        if raw["package_sha256"] and led["package_sha256"] and raw["package_sha256"] != led["package_sha256"]:
            discrepancies.append(
                {
                    "kind": "digest_mismatch",
                    "entry_id": entry_id,
                    "detail": f"ledger sha256={led['package_sha256'][:12]} vs raw={raw['package_sha256'][:12]}",
                }
            )

    for entry_id in sorted(set(ledger_official_by_id) - set(official_by_id)):
        discrepancies.append(
            {"kind": "ledger_without_receipt", "entry_id": entry_id, "detail": "official ledger row has no backing raw API receipt"}
        )

    status_counts = {s: 0 for s in CANONICAL_STATES}
    for row in official_table:
        status_counts[row["status"]] += 1

    kind_counts: dict[str, int] = defaultdict(int)
    for d in discrepancies:
        kind_counts[d["kind"]] += 1

    return {
        "summary": {
            "official_receipts_raw": len(raw_receipts),
            "official_entries_unique": len(official_table),
            "local_proxy_runs": len(local_table),
            "official_status_counts": {k: v for k, v in status_counts.items() if v > 0},
            "discrepancy_count": len(discrepancies),
            "discrepancies_by_kind": dict(sorted(kind_counts.items())),
        },
        "official_table": official_table,
        "local_proxy_table": local_table,
        "discrepancies": discrepancies,
    }


def render_markdown(report: dict[str, Any]) -> str:
    s = report["summary"]
    lines = [
        "# 平台回执与台账对账报告",
        "",
        f"- 官方唯一条目: {s['official_entries_unique']} (原始回执 {s['official_receipts_raw']} 条)",
        f"- 本地代理记录: {s['local_proxy_runs']} (与官方表严格隔离)",
        f"- 官方状态分布: `{json.dumps(s['official_status_counts'], ensure_ascii=False)}`",
        f"- 差异总数: {s['discrepancy_count']} | `{json.dumps(s['discrepancies_by_kind'], ensure_ascii=False)}`",
        "",
        "## 表 1：官方回执真相表（仅来自原始回执）",
        "",
        "| entry_id | panel | 状态 | 终态 | 分数可见性 | 官方分 | 快照数 | 状态轨迹 |",
        "|---|---|---|---|---|---:|---:|---|",
    ]
    for r in report["official_table"]:
        sc = f"{r['official_score']:.4f}" if r["official_score"] is not None else "-"
        trail = " -> ".join(r["status_trail"])
        lines.append(
            f"| `{r['entry_id']}` | {r['panel'] or '-'} | `{r['status']}` | {str(r['is_terminal']).lower()} "
            f"| {r['score_exposure']} | {sc} | {r['snapshot_count']} | {trail} |"
        )

    lines.extend(
        [
            "",
            "## 表 2：本地代理实验表（不可与官方表混排）",
            "",
            "| run_id | 模型/标签 | 指标 | 本地代理分 | 状态 |",
            "|---|---|---|---:|---|",
        ]
    )
    if report["local_proxy_table"]:
        for r in report["local_proxy_table"]:
            sc = f"{r['local_score']:.4f}" if r["local_score"] is not None else "-"
            lines.append(f"| `{r['run_id']}` | {r['label'] or '-'} | {r['metric'] or '-'} | {sc} | `{r['status']}` |")
    else:
        lines.append("| - | - | - | - | 无本地记录 |")

    lines.extend(["", "## 表 3：对账差异", "", "| 类型 | entry_id | 说明 |", "|---|---|---|"])
    if report["discrepancies"]:
        for d in report["discrepancies"]:
            lines.append(f"| `{d['kind']}` | `{d['entry_id']}` | {d['detail']} |")
    else:
        lines.append("| - | - | 无差异 |")
    return "\n".join(lines) + "\n"


def demo_data() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    receipts = [
        {"entry_id": "sub-01", "panel": "val", "status": "uploaded", "retrieved_at": "2026-06-10T01:00:00Z", "package_sha256": "aaaa1111"},
        {"entry_id": "sub-02", "panel": "val", "status": "queued", "retrieved_at": "2026-06-10T02:00:00Z", "package_sha256": "bbbb2222"},
        {"entry_id": "sub-03", "panel": "val", "status": "processing", "retrieved_at": "2026-06-10T03:00:00Z", "package_sha256": "cccc3333"},
        {"entry_id": "sub-03", "panel": "val", "status": "scored", "score": 0.4215, "retrieved_at": "2026-06-10T05:00:00Z", "package_sha256": "cccc3333"},
        {"entry_id": "sub-04", "panel": "val", "status": "published", "retrieved_at": "2026-06-10T06:00:00Z", "package_sha256": "dddd4444"},
        {"entry_id": "sub-05", "panel": "final", "status": "completed", "blind": True, "retrieved_at": "2026-06-11T04:00:00Z", "package_sha256": "eeee5555"},
        {"entry_id": "sub-06", "panel": "val", "status": "cancelled", "retrieved_at": "2026-06-11T05:00:00Z", "package_sha256": "ffff6666"},
        {"entry_id": "sub-07", "panel": "val", "status": "failed", "retrieved_at": "2026-06-11T06:00:00Z", "package_sha256": "00007777"},
        {"entry_id": "sub-08", "panel": "val", "status": "scored", "score": 0.4490, "retrieved_at": "2026-06-11T07:00:00Z", "package_sha256": "88889999"},
    ]
    ledger = [
        {"scope": "official", "entry_id": "sub-01", "status": "uploaded", "package_sha256": "aaaa1111"},
        {"scope": "official", "entry_id": "sub-02", "status": "launching", "package_sha256": "bbbb2222"},
        {"scope": "official", "entry_id": "sub-03", "status": "launching", "package_sha256": "cccc3333"},
        {"scope": "official", "entry_id": "sub-04", "status": "published", "package_sha256": "dddd4444"},
        {"scope": "official", "entry_id": "sub-05", "status": "published_blind", "package_sha256": "eeee5555"},
        {"scope": "official", "entry_id": "sub-06", "status": "cancelled", "package_sha256": "ffff6666"},
        {"scope": "official", "entry_id": "sub-07", "status": "failed", "package_sha256": "00007777"},
        {"scope": "official", "entry_id": "sub-99", "status": "score_visible", "official_score": 0.5000},
        {"scope": "local", "run_id": "exp-14", "label": "ridge-v2", "metric": "cv_mean", "local_score": 0.4612, "status": "local_done"},
    ]
    return receipts, ledger


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--receipts", action="append", type=Path, help="Raw receipt JSON/JSONL file or directory (repeatable).")
    parser.add_argument("--ledger", type=Path, help="Summary CSV/JSONL/JSON ledger path.")
    parser.add_argument("--status-map", type=Path, help="Optional JSON dict mapping custom raw statuses to canonical enums.")
    parser.add_argument("--score-tol", type=float, default=1e-9, help="Tolerance for floating-point official score comparison.")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="Output format.")
    parser.add_argument("--output", type=Path, help="Optional output file path.")
    parser.add_argument("--strict", action="store_true", help="Exit with code 1 when any discrepancy is found.")
    parser.add_argument("--demo", action="store_true", help="Run built-in synthetic reconciliation demo.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    status_map = dict(DEFAULT_STATUS_MAP)
    try:
        if args.status_map:
            custom = json.loads(args.status_map.read_text(encoding="utf-8-sig"))
            if not isinstance(custom, dict):
                raise ValueError("--status-map must contain a JSON object")
            for k, v in custom.items():
                if v not in CANONICAL_STATES:
                    raise ValueError(f"invalid canonical status in --status-map: {v}")
                status_map[str(k).strip().lower()] = str(v)
        if args.demo:
            raw_receipts, ledger_rows = demo_data()
        else:
            if not args.receipts or not args.ledger:
                raise ValueError("provide --receipts and --ledger, or use --demo")
            raw_receipts = load_receipts(args.receipts)
            ledger_rows = load_ledger(args.ledger)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = reconcile(raw_receipts, ledger_rows, status_map, score_tol=args.score_tol)
    rendered = json.dumps(report, indent=2, ensure_ascii=False) + "\n" if args.format == "json" else render_markdown(report)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(rendered.encode("utf-8"))
    else:
        sys.stdout.write(rendered)
    if args.strict and report["summary"]["discrepancy_count"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
