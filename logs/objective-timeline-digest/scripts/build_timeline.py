#!/usr/bin/env python3
"""Build timezone-normalized objective timelines separating event, scored, and observation times."""

from __future__ import annotations

import argparse
from collections import defaultdict
import csv
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any

UNVERIFIED_SOURCES = {"chat", "discord", "slack", "forum_relay", "relay", "rumor", "note", "hearsay"}
OFFSET_RE = re.compile(r"^([+-])(\d{2}):(\d{2})$")


def parse_offset(spec: str) -> tuple[timezone, str]:
    text = spec.strip()
    if text in {"Z", "z", "UTC", "utc"}:
        return timezone.utc, "+00:00"
    match = OFFSET_RE.fullmatch(text)
    if not match:
        raise ValueError(f"invalid --tz-offset '{spec}'; expected Z or +/-HH:MM")
    sign = 1 if match.group(1) == "+" else -1
    hours, minutes = int(match.group(2)), int(match.group(3))
    if hours >= 24 or minutes >= 60:
        raise ValueError(f"--tz-offset out of range: {spec}")
    delta = timedelta(hours=hours, minutes=minutes) * sign
    return timezone(delta), f"{match.group(1)}{hours:02d}:{minutes:02d}"


def parse_aware_ts(value: Any) -> tuple[datetime | None, str | None]:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, None
    if not isinstance(value, str):
        return None, "non_string_timestamp"
    text = value.strip()
    if text.endswith("Z"):
        iso_text = text[:-1] + "+00:00"
    elif re.search(r"[+-]\d{2}:\d{2}$", text):
        hh, mm = map(int, text[-5:].split(":"))
        if hh >= 24 or mm >= 60:
            return None, "offset_out_of_range"
        iso_text = text
    else:
        return None, "missing_timezone_offset"
    try:
        dt = datetime.fromisoformat(iso_text)
    except ValueError:
        return None, "invalid_iso_timestamp"
    if dt.tzinfo is None:
        return None, "missing_timezone_offset"
    return dt.astimezone(timezone.utc), None


def format_dual(dt: datetime | None, local_tz: timezone) -> dict[str, str] | None:
    if dt is None:
        return None
    utc_str = dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    local_str = dt.astimezone(local_tz).isoformat()
    return {"utc": utc_str, "local": local_str}


def load_records(path: Path) -> list[dict[str, Any]]:
    if not path.is_file():
        raise ValueError(f"input file not found: {path}")
    if path.suffix.lower() == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            return [dict(row) for row in csv.DictReader(fh)]
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return []
    if path.suffix.lower() == ".jsonl":
        out = []
        for idx, line in enumerate(raw.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError(f"{path}:{idx} expected JSON object")
            out.append(obj)
        return out
    parsed = json.loads(raw)
    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    if isinstance(parsed, dict):
        for key in ("events", "rows", "items", "records", "receipts"):
            if isinstance(parsed.get(key), list):
                return [x for x in parsed[key] if isinstance(x, dict)]
        raise ValueError(f"{path} JSON object must contain events/rows/items/records/receipts")
    raise ValueError(f"{path} unsupported JSON structure")


def is_verified_record(rec: dict[str, Any]) -> tuple[bool, str | None]:
    source_kind = str(rec.get("source_kind") or "artifact").strip().lower()
    if source_kind in UNVERIFIED_SOURCES:
        return False, f"unverified_source_kind:{source_kind}"
    if "verified" in rec:
        val = rec["verified"]
        if val is False or (isinstance(val, str) and val.strip().lower() in {"false", "0", "no"}):
            return False, "verified_flag_false"
    evidence_ref = str(rec.get("evidence_ref") or rec.get("receipt_path") or rec.get("artifact_ref") or "").strip()
    if not evidence_ref:
        return False, "missing_evidence_ref"
    return True, None


def build_timeline(
    records: list[dict[str, Any]],
    local_tz: timezone,
    local_label: str,
    window_start: str | None = None,
    window_end: str | None = None,
    include_unverified: bool = False,
) -> dict[str, Any]:
    timeline: list[dict[str, Any]] = []
    excluded_unverified: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []

    for idx, rec in enumerate(records, 1):
        event_id = str(rec.get("id") or rec.get("entry_id") or f"evt-{idx}").strip()
        summary = str(rec.get("summary") or rec.get("title") or "").strip()
        source_kind = str(rec.get("source_kind") or "artifact").strip().lower()
        event_type = str(rec.get("event_type") or "artifact").strip().lower()
        evidence_ref = str(rec.get("evidence_ref") or rec.get("receipt_path") or rec.get("artifact_ref") or "").strip()

        verified, reject_reason = is_verified_record(rec)
        if not verified and not include_unverified:
            excluded_unverified.append(
                {
                    "id": event_id,
                    "source_kind": source_kind,
                    "reason": reject_reason,
                    "summary": summary,
                }
            )
            continue

        ev_dt, ev_err = parse_aware_ts(rec.get("event_time"))
        sc_dt, sc_err = parse_aware_ts(rec.get("scored_time"))
        ob_dt, ob_err = parse_aware_ts(rec.get("first_observed_time"))

        for field, err in (("event_time", ev_err), ("scored_time", sc_err), ("first_observed_time", ob_err)):
            if err:
                anomalies.append({"id": event_id, "kind": f"{field}_{err}", "value": rec.get(field)})

        anchor_dt = ev_dt or ob_dt or sc_dt
        if anchor_dt is None:
            anomalies.append({"id": event_id, "kind": "no_valid_timestamp", "value": None})
            continue

        local_anchor_date = anchor_dt.astimezone(local_tz).date().isoformat()
        if window_start and local_anchor_date < window_start:
            continue
        if window_end and local_anchor_date > window_end:
            continue

        score_lag_min = None
        if ev_dt and sc_dt:
            score_lag_min = round((sc_dt - ev_dt).total_seconds() / 60.0, 2)
            if score_lag_min < 0:
                anomalies.append({"id": event_id, "kind": "scored_before_event", "value": score_lag_min})

        observe_lag_min = None
        if ev_dt and ob_dt:
            observe_lag_min = round((ob_dt - ev_dt).total_seconds() / 60.0, 2)
            if observe_lag_min < 0:
                anomalies.append({"id": event_id, "kind": "observed_before_event", "value": observe_lag_min})

        timeline.append(
            {
                "id": event_id,
                "event_type": event_type,
                "source_kind": source_kind,
                "evidence_ref": evidence_ref or None,
                "verified": verified,
                "summary": summary,
                "event_time": format_dual(ev_dt, local_tz),
                "scored_time": format_dual(sc_dt, local_tz),
                "first_observed_time": format_dual(ob_dt, local_tz),
                "score_lag_minutes": score_lag_min,
                "observe_lag_minutes": observe_lag_min,
                "event_local_date": ev_dt.astimezone(local_tz).date().isoformat() if ev_dt else None,
                "scored_local_date": sc_dt.astimezone(local_tz).date().isoformat() if sc_dt else None,
                "observed_local_date": ob_dt.astimezone(local_tz).date().isoformat() if ob_dt else None,
                "_sort_key": anchor_dt,
            }
        )

    timeline.sort(key=lambda x: (x["_sort_key"], x["id"]))
    for row in timeline:
        row.pop("_sort_key", None)

    daily: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"events": [], "scored_ids": [], "observed_ids": [], "event_types": defaultdict(int)}
    )
    weekly: dict[str, dict[str, Any]] = defaultdict(
        lambda: {"events": [], "scored_ids": [], "observed_ids": [], "event_types": defaultdict(int)}
    )

    def iso_week(date_str: str) -> str:
        y, w, _ = datetime.fromisoformat(date_str).isocalendar()
        return f"{y}-W{w:02d}"

    for row in timeline:
        if row["event_local_date"]:
            d_key = row["event_local_date"]
            daily[d_key]["events"].append(row["id"])
            daily[d_key]["event_types"][row["event_type"]] += 1
            w_key = iso_week(d_key)
            weekly[w_key]["events"].append(row["id"])
            weekly[w_key]["event_types"][row["event_type"]] += 1
        if row["scored_local_date"]:
            d_key = row["scored_local_date"]
            daily[d_key]["scored_ids"].append(row["id"])
            weekly[iso_week(d_key)]["scored_ids"].append(row["id"])
        if row["observed_local_date"]:
            d_key = row["observed_local_date"]
            daily[d_key]["observed_ids"].append(row["id"])
            weekly[iso_week(d_key)]["observed_ids"].append(row["id"])

    def finalize_buckets(raw_map: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for bucket in sorted(raw_map):
            val = raw_map[bucket]
            out.append(
                {
                    "bucket": bucket,
                    "event_count": len(val["events"]),
                    "scored_count": len(val["scored_ids"]),
                    "observed_count": len(val["observed_ids"]),
                    "event_types": dict(sorted(val["event_types"].items())),
                    "event_ids": val["events"],
                    "scored_ids": val["scored_ids"],
                    "observed_ids": val["observed_ids"],
                }
            )
        return out

    return {
        "meta": {
            "local_tz_offset": local_label,
            "input_records": len(records),
            "timeline_events": len(timeline),
            "excluded_unverified_count": len(excluded_unverified),
            "anomaly_count": len(anomalies),
            "include_unverified": include_unverified,
        },
        "timeline": timeline,
        "daily_digest": finalize_buckets(daily),
        "weekly_digest": finalize_buckets(weekly),
        "anomalies": anomalies,
        "excluded_unverified": excluded_unverified,
    }


def render_markdown(report: dict[str, Any], granularity: str) -> str:
    m = report["meta"]
    lines = [
        "# 客观时间线与进展摘要",
        "",
        f"- 时区口径: `UTC` + `{m['local_tz_offset']}`",
        f"- 输入记录: {m['input_records']} | 入链客观事件: {m['timeline_events']} | 排除未核实项: {m['excluded_unverified_count']} | 时间异常: {m['anomaly_count']}",
        "",
        "## 事件明细（三时间戳分离）",
        "",
        "| ID | 类型 | event_time (UTC / Local) | scored_time (UTC / Local) | first_observed_time (UTC / Local) | 证据引用 | 摘要 |",
        "|---|---|---|---|---|---|---|",
    ]
    def fmt(cell: dict[str, str] | None) -> str:
        return f"{cell['utc']} / {cell['local']}" if cell else "-"

    for row in report["timeline"]:
        lines.append(
            f"| `{row['id']}` | {row['event_type']} | {fmt(row['event_time'])} | {fmt(row['scored_time'])} "
            f"| {fmt(row['first_observed_time'])} | `{row['evidence_ref'] or '-'}` | {row['summary']} |"
        )

    if granularity in {"daily", "both"}:
        lines.extend(["", f"## 日摘要（按 `{m['local_tz_offset']}` 本地日分桶）", "", "| 日期 | 发生(event) | 出分(scored) | 首见(observed) | 事件ID |", "|---|---:|---:|---:|---|"])
        for b in report["daily_digest"]:
            lines.append(f"| {b['bucket']} | {b['event_count']} | {b['scored_count']} | {b['observed_count']} | {', '.join(b['event_ids']) or '-'} |")

    if granularity in {"weekly", "both"}:
        lines.extend(["", f"## 周摘要（按 ISO 周 / `{m['local_tz_offset']}`）", "", "| 周次 | 发生(event) | 出分(scored) | 首见(observed) | 事件ID |", "|---|---:|---:|---:|---|"])
        for b in report["weekly_digest"]:
            lines.append(f"| {b['bucket']} | {b['event_count']} | {b['scored_count']} | {b['observed_count']} | {', '.join(b['event_ids']) or '-'} |")

    if report["anomalies"]:
        lines.extend(["", "## 时间异常", ""])
        for a in report["anomalies"]:
            lines.append(f"- `{a['id']}`: `{a['kind']}` ({a['value']})")

    if report["excluded_unverified"]:
        lines.extend(["", "## 已隔离的未核实/闲聊声明（未计入正文摘要）", ""])
        for x in report["excluded_unverified"]:
            lines.append(f"- `{x['id']}` ({x['source_kind']}, `{x['reason']}`): {x['summary']}")
    return "\n".join(lines) + "\n"


def demo_data() -> list[dict[str, Any]]:
    return [
        {
            "id": "sub-101",
            "event_type": "submission",
            "source_kind": "receipt",
            "evidence_ref": "receipts/sub-101.json",
            "verified": True,
            "event_time": "2026-06-10T22:30:00Z",
            "scored_time": "2026-06-11T01:15:00Z",
            "first_observed_time": "2026-06-11T01:20:00Z",
            "summary": "Val submission uploaded (crosses UTC/local midnight)",
        },
        {
            "id": "art-202",
            "event_type": "commit",
            "source_kind": "artifact",
            "evidence_ref": "git:abc1234",
            "verified": True,
            "event_time": "2026-06-11T10:00:00+02:00",
            "first_observed_time": "2026-06-11T08:05:00Z",
            "summary": "Frozen evaluation script tagged",
        },
        {
            "id": "sub-102",
            "event_type": "submission",
            "source_kind": "receipt",
            "evidence_ref": "receipts/sub-102.json",
            "verified": True,
            "event_time": "2026-06-14T20:00:00Z",
            "scored_time": "2026-06-14T19:50:00Z",
            "first_observed_time": "2026-06-14T20:10:00Z",
            "summary": "Blind entry with clock-skew anomaly example",
        },
        {
            "id": "chat-01",
            "event_type": "claim",
            "source_kind": "discord",
            "verified": False,
            "event_time": "2026-06-12T03:00:00Z",
            "summary": "Unverified chat claim about rumored deadline shift",
        },
        {
            "id": "note-02",
            "event_type": "note",
            "source_kind": "artifact",
            "evidence_ref": "",
            "event_time": "2026-06-12T09:00:00Z",
            "summary": "Note missing evidence_ref (excluded by default)",
        },
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--input", type=Path, help="Input JSON/JSONL/CSV event records.")
    parser.add_argument("--tz-offset", default="+08:00", help="Local timezone offset (Z or +/-HH:MM, default: +08:00).")
    parser.add_argument("--granularity", choices=("daily", "weekly", "both"), default="both", help="Digest bucket granularity.")
    parser.add_argument("--window-start", help="Optional inclusive local start date YYYY-MM-DD.")
    parser.add_argument("--window-end", help="Optional inclusive local end date YYYY-MM-DD.")
    parser.add_argument("--include-unverified", action="store_true", help="Include unverified rows in timeline (flagged).")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="Output format.")
    parser.add_argument("--output", type=Path, help="Optional output file path.")
    parser.add_argument("--demo", action="store_true", help="Run built-in synthetic timeline demo.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        local_tz, local_label = parse_offset(args.tz_offset)
        if args.demo:
            records = demo_data()
        else:
            if not args.input:
                raise ValueError("provide --input <path> or --demo")
            records = load_records(args.input)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report = build_timeline(
        records,
        local_tz,
        local_label,
        window_start=args.window_start,
        window_end=args.window_end,
        include_unverified=args.include_unverified,
    )
    rendered = (
        json.dumps(report, indent=2, ensure_ascii=False) + "\n"
        if args.format == "json"
        else render_markdown(report, args.granularity)
    )
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(rendered.encode("utf-8"))
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
