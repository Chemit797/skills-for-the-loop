#!/usr/bin/env python3
"""Triage multi-source intelligence candidates into a deduplicated reading queue."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sys
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
    "ref",
}
GH_URL_RE = re.compile(
    r"^(?:https?://(?:www\.)?github\.com/|git@github\.com:)([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git)?(?:[/?#].*)?$",
    re.IGNORECASE,
)
GH_SLUG_RE = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9_.-]+$")
URL_IN_TEXT_RE = re.compile(r"https?://\S+", re.IGNORECASE)
RUMOR_HINTS = ("听说", "传闻", "转述", "据称", "unverified", "secondhand", "rumor", "screenshot missing")
METHOD_HINTS = ("method", "recipe", "pipeline", "model", "baseline", "loss", "ensemble", "cv", "ablation", "blog")


def parse_iso(value: str | None) -> datetime | None:
    if not value or not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        text = f"{text}T00:00:00+00:00"
    elif text.endswith("Z"):
        text = text[:-1] + "+00:00"
    elif re.search(r"[+-]\d{2}:\d{2}$", text):
        hh, mm = map(int, text[-5:].split(":"))
        if hh >= 24 or mm >= 60:
            return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_url(raw_url: str) -> str:
    text = raw_url.strip()
    gh_match = GH_URL_RE.match(text)
    if gh_match:
        owner, repo = gh_match.group(1).lower(), gh_match.group(2).lower()
        return f"gh:{owner}/{repo}"
    parsed = urlsplit(text)
    scheme = parsed.scheme.lower()
    if scheme not in {"http", "https"} or not parsed.hostname:
        return f"raw:{text.lower()}"
    host = parsed.hostname.lower()
    try:
        port = parsed.port
    except ValueError:
        port = None
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    netloc = host if (port is None or default_port) else f"{host}:{port}"
    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    query_pairs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in TRACKING_PARAMS
    ]
    query_pairs.sort()
    query = urlencode(query_pairs)
    return f"url:{urlunsplit((scheme, netloc, path, query, ''))}"


def canonical_key(item: dict[str, Any]) -> tuple[str, str]:
    repo = item.get("repo")
    if isinstance(repo, str) and repo.strip():
        slug = repo.strip()
        if GH_URL_RE.match(slug):
            key = normalize_url(slug)
            return key, f"https://github.com/{key[3:]}"
        if GH_SLUG_RE.match(slug):
            lowered = slug.lower()
            return f"gh:{lowered}", f"https://github.com/{lowered}"
    url = item.get("url")
    if isinstance(url, str) and url.strip():
        key = normalize_url(url)
        clean_url = f"https://github.com/{key[3:]}" if key.startswith("gh:") else url.strip()
        return key, clean_url
    source_type = str(item.get("source_type") or "unknown").strip().lower()
    identifier = str(item.get("id") or item.get("team") or item.get("title") or "unnamed").strip().lower()
    identifier = re.sub(r"\s+", "-", identifier)
    return f"{source_type}:{identifier}", ""


def load_records(path: Path) -> list[dict[str, Any]]:
    raw = path.read_text(encoding="utf-8-sig").strip()
    if not raw:
        return []
    if path.suffix.lower() == ".jsonl":
        records = []
        for lineno, line in enumerate(raw.splitlines(), 1):
            line = line.strip()
            if not line:
                continue
            obj = json.loads(line)
            if not isinstance(obj, dict):
                raise ValueError(f"{path}:{lineno} expected JSON object")
            records.append(obj)
        return records
    parsed = json.loads(raw)
    if isinstance(parsed, list):
        return [x for x in parsed if isinstance(x, dict)]
    if isinstance(parsed, dict):
        for key in ("items", "sources", "rows", "records", "queue"):
            if isinstance(parsed.get(key), list):
                return [x for x in parsed[key] if isinstance(x, dict)]
        raise ValueError(f"{path} JSON object must contain items/sources/rows/records/queue list")
    raise ValueError(f"{path} unsupported JSON structure")


def load_manifest(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    mapping: dict[str, dict[str, Any]] = {}
    for rec in load_records(path):
        key = rec.get("canonical_key")
        if not isinstance(key, str) or not key.strip():
            key, _ = canonical_key(rec)
        mapping[key] = rec
    return mapping


def evidence_rank(tier: str) -> int:
    order = {
        "official": 5,
        "primary": 4,
        "verified": 4,
        "author_verbatim": 3,
        "author_report": 3,
        "secondary": 2,
        "relay": 1,
        "rumor": 0,
        "unverified": 0,
    }
    return order.get(tier.lower(), 1)


def is_opaque_description(desc: str) -> bool:
    stripped = desc.strip()
    if not stripped:
        return True
    if URL_IN_TEXT_RE.search(stripped):
        return False
    lowered = stripped.lower()
    if any(hint in lowered for hint in METHOD_HINTS):
        return False
    return len(stripped) <= 12


def merge_group(key: str, url: str, group: list[dict[str, Any]]) -> dict[str, Any]:
    channels = sorted({str(r.get("channel") or r.get("source_type") or "unknown").lower() for r in group})
    aliases = sorted(
        {
            str(v)
            for r in group
            for v in (r.get("url"), r.get("repo"), r.get("id"))
            if isinstance(v, str) and v.strip()
        }
    )
    source_type = next(
        (str(r.get("source_type")).lower() for r in group if r.get("source_type")),
        "repo" if key.startswith("gh:") else "web",
    )
    titles = [str(r["title"]).strip() for r in group if isinstance(r.get("title"), str) and r["title"].strip()]
    descs = [
        str(r.get("description") or r.get("excerpt") or "").strip()
        for r in group
        if str(r.get("description") or r.get("excerpt") or "").strip()
    ]
    tags = sorted(
        {
            str(t).strip().lower()
            for r in group
            for t in (r.get("tags") or [])
            if isinstance(t, str) and t.strip()
        }
    )
    commits = [str(r["head_commit"]).strip().lower() for r in group if r.get("head_commit")]
    digests = [str(r["content_hash"]).strip().lower() for r in group if r.get("content_hash")]
    timestamps = [
        dt
        for r in group
        for field in ("last_commit_at", "updated_at", "posted_at", "published_at")
        if (dt := parse_iso(r.get(field))) is not None
    ]
    created_dts = [
        dt
        for r in group
        for field in ("created_at", "first_seen_at")
        if (dt := parse_iso(r.get(field))) is not None
    ]
    tiers = [str(r.get("evidence_tier") or "secondary").lower() for r in group]
    best_tier = max(tiers, key=evidence_rank)
    has_screenshot = any(r.get("has_screenshot") is True for r in group)
    missing_screenshot = any(r.get("has_screenshot") is False for r in group)
    verbatim = any(r.get("verbatim") is True for r in group)
    explicit_non_verbatim = all(r.get("verbatim") is False for r in group if "verbatim" in r) and any(
        "verbatim" in r for r in group
    )
    file_counts = [int(r["file_count"]) for r in group if isinstance(r.get("file_count"), int)]
    readme_sizes = [int(r["readme_bytes"]) for r in group if isinstance(r.get("readme_bytes"), int)]
    tasks = sorted({str(r["task"]).strip().lower() for r in group if isinstance(r.get("task"), str) and r["task"].strip()})
    has_code_vals = [r["has_code"] for r in group if isinstance(r.get("has_code"), bool)]
    is_fork = any(r.get("is_fork") is True for r in group)
    fork_parent = next((str(r["fork_of"]).strip() for r in group if isinstance(r.get("fork_of"), str) and r["fork_of"].strip()), None)
    notes = [str(r["notes"]).strip() for r in group if isinstance(r.get("notes"), str) and r["notes"].strip()]
    best_score = max(
        (float(r["reported_score"]) for r in group if isinstance(r.get("reported_score"), (int, float))),
        default=None,
    )
    score_scope = next((str(r["score_scope"]).strip().lower() for r in group if r.get("score_scope")), None)
    return {
        "canonical_key": key,
        "url": url,
        "source_type": source_type,
        "title": max(titles, key=len) if titles else key,
        "description": max(descs, key=len) if descs else "",
        "tags": tags,
        "channels": channels,
        "aliases": aliases,
        "duplicate_count": max(0, len(group) - 1),
        "head_commit": commits[0] if commits else None,
        "content_hash": digests[0] if digests else None,
        "latest_activity_dt": max(timestamps) if timestamps else None,
        "earliest_created_dt": min(created_dts) if created_dts else None,
        "evidence_tier": best_tier,
        "has_screenshot": has_screenshot,
        "missing_screenshot": missing_screenshot,
        "verbatim": verbatim,
        "explicit_non_verbatim": explicit_non_verbatim,
        "file_count": max(file_counts) if file_counts else None,
        "readme_bytes": max(readme_sizes) if readme_sizes else None,
        "has_code": any(has_code_vals) if has_code_vals else None,
        "is_fork": is_fork,
        "fork_parent_hint": normalize_url(fork_parent) if fork_parent and GH_URL_RE.match(fork_parent) else (
            f"gh:{fork_parent.lower()}" if fork_parent and GH_SLUG_RE.match(fork_parent) else fork_parent
        ),
        "tasks": tasks,
        "reported_score": best_score,
        "score_scope": score_scope,
        "notes": " | ".join(dict.fromkeys(notes)),
    }


def detect_same_commit_forks(items: list[dict[str, Any]]) -> dict[str, str]:
    by_commit: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        if item["source_type"] == "repo" and item["head_commit"] and len(item["head_commit"]) >= 7:
            by_commit[item["head_commit"]].append(item)
    fork_map: dict[str, str] = {}
    for _, group in by_commit.items():
        if len(group) < 2:
            continue
        def root_sort(x: dict[str, Any]) -> tuple[int, float, str]:
            created = x["earliest_created_dt"].timestamp() if x["earliest_created_dt"] else float("inf")
            return (1 if x["is_fork"] else 0, created, x["canonical_key"])

        ordered = sorted(group, key=root_sort)
        root_key = ordered[0]["canonical_key"]
        for dup in ordered[1:]:
            fork_map[dup["canonical_key"]] = root_key
    for item in items:
        if item["canonical_key"] not in fork_map and item["fork_parent_hint"]:
            parent = item["fork_parent_hint"]
            if any(other["canonical_key"] == parent for other in items):
                # Only auto-flag if commits match or commit is unknown.
                parent_item = next(other for other in items if other["canonical_key"] == parent)
                if not item["head_commit"] or item["head_commit"] == parent_item["head_commit"]:
                    fork_map[item["canonical_key"]] = parent
    return fork_map


def triage_candidates(
    records: list[dict[str, Any]],
    manifest: dict[str, dict[str, Any]],
    as_of: datetime,
    stale_days: int,
    target_task: str | None,
    keywords: list[str],
) -> dict[str, Any]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    key_urls: dict[str, str] = {}
    for rec in records:
        key, clean_url = canonical_key(rec)
        grouped[key].append(rec)
        if clean_url and key not in key_urls:
            key_urls[key] = clean_url

    items = [merge_group(key, key_urls.get(key, ""), grp) for key, grp in sorted(grouped.items())]
    fork_map = detect_same_commit_forks(items)
    target_task_norm = target_task.strip().lower() if target_task else None
    kw_norm = [k.strip().lower() for k in keywords if k.strip()]

    queue: list[dict[str, Any]] = []
    for item in items:
        flags: list[str] = []
        reasons: list[str] = []
        score = 50

        stype = item["source_type"]
        if stype in {"official", "docs", "release"}:
            score += 25
            reasons.append("official_or_release")
        elif stype == "repo":
            score += 15
        elif stype == "blog":
            score += 12
        elif stype == "leaderboard":
            score += 10
        elif stype in {"forum", "discord", "chat"}:
            score += 5

        if item["duplicate_count"] > 0:
            flags.append("merged_duplicates")
            reasons.append(f"deduped_{item['duplicate_count'] + 1}_records")

        fork_of = fork_map.get(item["canonical_key"])
        if fork_of:
            flags.append("same_commit_fork")
            score -= 55
            reasons.append(f"fork_of:{fork_of}")

        is_empty = False
        if stype == "repo":
            if item["file_count"] is not None and item["file_count"] <= 3 and (item["has_code"] is not True):
                is_empty = True
            elif item["has_code"] is False and (item["readme_bytes"] is None or item["readme_bytes"] < 200):
                is_empty = True
        if is_empty:
            flags.append("empty_shell")
            score -= 45
            reasons.append("minimal_or_no_code")

        latest_dt = item["latest_activity_dt"]
        age_days = round((as_of - latest_dt).total_seconds() / 86400.0, 1) if latest_dt else None
        if age_days is not None and age_days > stale_days:
            flags.append("stale")
            score -= 25
            reasons.append(f"inactive_{age_days}d")

        haystack = " ".join([item["canonical_key"], item["title"], item["description"], " ".join(item["tags"]), item["notes"]]).lower()
        unrelated = False
        if target_task_norm and item["tasks"] and target_task_norm not in item["tasks"]:
            unrelated = True
            reasons.append(f"task_mismatch:{','.join(item['tasks'])}")
        elif kw_norm and stype == "repo" and not any(kw in haystack for kw in kw_norm):
            unrelated = True
            reasons.append("no_target_keyword_match")
        if unrelated:
            flags.append("unrelated_task")
            score -= 60

        if stype == "leaderboard":
            if is_opaque_description(item["description"]):
                flags.append("opaque_leaderboard_desc")
                score -= 20
                reasons.append("empty_or_short_description")
            else:
                score += 10
                reasons.append("nonempty_method_description")
                if URL_IN_TEXT_RE.search(item["description"]):
                    score += 8
                    reasons.append("links_external_recipe")

        if stype in {"forum", "discord", "chat"}:
            if item["evidence_tier"] in {"relay", "rumor", "unverified"} or item["explicit_non_verbatim"] or (
                item["missing_screenshot"] and not item["verbatim"]
            ) or any(h in haystack for h in RUMOR_HINTS):
                flags.append("secondhand_unverified")
                score -= 25
                reasons.append("needs_primary_verification")
            elif item["verbatim"] or item["evidence_tier"] in {"official", "primary", "author_verbatim"}:
                score += 10
                reasons.append("verbatim_primary_post")

        if item["reported_score"] is not None:
            score += 6
            reasons.append(f"score_scope:{item['score_scope'] or 'unspecified'}")

        manifest_state = "no_manifest"
        if manifest:
            old = manifest.get(item["canonical_key"])
            if old is None:
                manifest_state = "new"
                score += 15
                reasons.append("new_since_manifest")
            else:
                old_commit = str(old.get("head_commit") or "").strip().lower() or None
                old_hash = str(old.get("content_hash") or "").strip().lower() or None
                old_dt = parse_iso(old.get("last_commit_at") or old.get("updated_at") or old.get("posted_at"))
                changed = (
                    (item["head_commit"] and old_commit and item["head_commit"] != old_commit)
                    or (item["content_hash"] and old_hash and item["content_hash"] != old_hash)
                    or (latest_dt and old_dt and latest_dt > old_dt)
                )
                if changed:
                    manifest_state = "updated"
                    score += 18
                    reasons.append("updated_since_manifest")
                else:
                    manifest_state = "unchanged"
                    score -= 30
                    reasons.append("unchanged_since_manifest")

        if "unrelated_task" in flags or "same_commit_fork" in flags or ("empty_shell" in flags and item["reported_score"] is None):
            priority = "skip"
            next_action = "record_reason_and_skip"
        elif manifest_state == "unchanged":
            priority = "P3"
            next_action = "keep_watch_only"
        elif score >= 80:
            priority = "P0"
            next_action = "inspect_primary_and_send_to_research_roundup"
        elif score >= 60:
            priority = "P1"
            next_action = "read_and_verify_claims"
        elif score >= 35:
            priority = "P2"
            next_action = "skim_or_hold"
        else:
            priority = "P3"
            next_action = "low_signal_archive"

        queue.append(
            {
                "priority": priority,
                "score": score,
                "canonical_key": item["canonical_key"],
                "source_type": stype,
                "title": item["title"],
                "url": item["url"],
                "channels": item["channels"],
                "aliases": item["aliases"],
                "duplicate_count": item["duplicate_count"],
                "evidence_tier": item["evidence_tier"],
                "manifest_state": manifest_state,
                "head_commit": item["head_commit"],
                "fork_of": fork_of,
                "latest_activity_utc": latest_dt.isoformat() if latest_dt else None,
                "age_days": age_days,
                "reported_score": item["reported_score"],
                "score_scope": item["score_scope"],
                "status_flags": flags,
                "reasons": reasons,
                "next_action": next_action,
            }
        )

    prio_order = {"P0": 0, "P1": 1, "P2": 2, "P3": 3, "skip": 4}
    queue.sort(key=lambda x: (prio_order[x["priority"]], -x["score"], x["canonical_key"]))

    flag_counts: dict[str, int] = defaultdict(int)
    prio_counts: dict[str, int] = defaultdict(int)
    for row in queue:
        prio_counts[row["priority"]] += 1
        for fl in row["status_flags"]:
            flag_counts[fl] += 1

    return {
        "meta": {
            "generated_as_of_utc": as_of.isoformat(),
            "stale_days": stale_days,
            "target_task": target_task,
            "keywords": kw_norm,
            "raw_records": len(records),
            "unique_sources": len(queue),
            "duplicates_merged": len(records) - len(queue),
            "manifest_loaded": bool(manifest),
        },
        "summary": {
            "by_priority": dict(sorted(prio_counts.items(), key=lambda kv: prio_order[kv[0]])),
            "by_flag": dict(sorted(flag_counts.items())),
        },
        "queue": queue,
    }


def render_markdown(report: dict[str, Any]) -> str:
    meta = report["meta"]
    summary = report["summary"]
    lines = [
        "# 多源情报分诊队列",
        "",
        f"- 基准时间 (UTC): `{meta['generated_as_of_utc']}`",
        f"- 原始记录: {meta['raw_records']} | 去重后: {meta['unique_sources']} | 合并重复: {meta['duplicates_merged']} | 陈旧阈值: {meta['stale_days']} 天",
        f"- 优先级统计: `{json.dumps(summary['by_priority'], ensure_ascii=False)}`",
        f"- 异常/过滤标记: `{json.dumps(summary['by_flag'], ensure_ascii=False)}`",
        "",
        "| 优先级 | 分数 | 规范键 | 类型 | 证据等级 | 清单状态 | 标记 | 下一步 |",
        "|---|---:|---|---|---|---|---|---|",
    ]
    for row in report["queue"]:
        flags = ", ".join(row["status_flags"]) if row["status_flags"] else "-"
        lines.append(
            f"| {row['priority']} | {row['score']} | `{row['canonical_key']}` | {row['source_type']} "
            f"| {row['evidence_tier']} | {row['manifest_state']} | {flags} | {row['next_action']} |"
        )
    skipped = [r for r in report["queue"] if r["priority"] == "skip"]
    if skipped:
        lines.extend(["", "## 已折叠 / 跳过项", ""])
        for row in skipped:
            lines.append(f"- `{row['canonical_key']}`: {', '.join(row['reasons'])}")
    return "\n".join(lines) + "\n"


def demo_data() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], datetime]:
    as_of = datetime(2026, 6, 15, 0, 0, tzinfo=timezone.utc)
    records = [
        {
            "source_type": "official",
            "channel": "docs",
            "url": "https://bench.example.org/rules?utm_source=digest",
            "title": "Benchmark 2026 Final Phase Rules",
            "evidence_tier": "official",
            "updated_at": "2026-06-12T10:00:00Z",
            "task": "bench-alpha",
            "tags": ["rules", "deadline", "alpha"],
        },
        {
            "source_type": "repo",
            "channel": "github",
            "repo": "org-a/alpha-solver",
            "title": "Alpha Solver Pipeline",
            "description": "Benchmark alpha solver with ablation logs and calibration.",
            "evidence_tier": "author_verbatim",
            "head_commit": "a1b2c3d4e5f6",
            "created_at": "2026-05-01T00:00:00Z",
            "last_commit_at": "2026-06-13T18:00:00Z",
            "file_count": 28,
            "readme_bytes": 4200,
            "has_code": True,
            "reported_score": 0.412,
            "score_scope": "local",
            "task": "bench-alpha",
            "tags": ["alpha", "baseline"],
        },
        {
            "source_type": "repo",
            "channel": "report",
            "url": "https://github.com/Org-A/Alpha-Solver.git?utm_medium=chat",
            "title": "Alpha Solver (duplicate link)",
            "evidence_tier": "secondary",
            "head_commit": "a1b2c3d4e5f6",
            "last_commit_at": "2026-06-13T18:00:00Z",
            "task": "bench-alpha",
        },
        {
            "source_type": "repo",
            "channel": "github",
            "repo": "mirror-user/alpha-fork",
            "title": "Fork mirror of solver",
            "description": "Alpha solver copy.",
            "head_commit": "a1b2c3d4e5f6",
            "created_at": "2026-05-20T00:00:00Z",
            "last_commit_at": "2026-06-13T18:00:00Z",
            "file_count": 28,
            "readme_bytes": 4200,
            "has_code": True,
            "is_fork": True,
            "task": "bench-alpha",
        },
        {
            "source_type": "repo",
            "channel": "github",
            "repo": "user-b/empty-placeholder",
            "title": "Alpha placeholder repo",
            "description": "Coming soon for bench-alpha.",
            "head_commit": "001122334455",
            "last_commit_at": "2026-06-10T00:00:00Z",
            "file_count": 2,
            "readme_bytes": 80,
            "has_code": False,
            "task": "bench-alpha",
        },
        {
            "source_type": "repo",
            "channel": "github",
            "repo": "user-c/old-2025-method",
            "title": "Old alpha baseline 2025",
            "description": "Legacy alpha baseline.",
            "head_commit": "deadbeef1234",
            "last_commit_at": "2025-09-01T00:00:00Z",
            "file_count": 15,
            "readme_bytes": 1800,
            "has_code": True,
            "task": "bench-alpha",
        },
        {
            "source_type": "repo",
            "channel": "github",
            "repo": "user-d/other-contest-kit",
            "title": "Gamma Challenge Toolkit",
            "description": "Helper scripts for an unrelated competition.",
            "head_commit": "998877665544",
            "last_commit_at": "2026-06-14T00:00:00Z",
            "file_count": 12,
            "has_code": True,
            "task": "bench-gamma",
        },
        {
            "source_type": "leaderboard",
            "channel": "portal",
            "id": "team-delta",
            "title": "Team Delta",
            "description": "Full calibration recipe at https://notes.example.org/delta",
            "evidence_tier": "author_report",
            "updated_at": "2026-06-14T06:00:00Z",
            "reported_score": 0.455,
            "score_scope": "official_val",
            "task": "bench-alpha",
        },
        {
            "source_type": "leaderboard",
            "channel": "portal",
            "id": "team-echo",
            "title": "Team Echo",
            "description": "v102",
            "evidence_tier": "primary",
            "updated_at": "2026-06-14T04:00:00Z",
            "reported_score": 0.431,
            "score_scope": "official_val",
            "task": "bench-alpha",
        },
        {
            "source_type": "blog",
            "channel": "web",
            "url": "https://notes.example.org/delta/",
            "title": "Team Delta Postmortem",
            "description": "Residual scaling ablation and variance diagnostics.",
            "evidence_tier": "author_verbatim",
            "published_at": "2026-06-11T12:00:00Z",
            "task": "bench-alpha",
        },
        {
            "source_type": "forum",
            "channel": "discord",
            "id": "msg-1024",
            "title": "Relay summary about score jump",
            "description": "据说某队只交 5 次就到高分，截图缺失。",
            "evidence_tier": "rumor",
            "verbatim": False,
            "has_screenshot": False,
            "posted_at": "2026-06-13T09:00:00Z",
            "task": "bench-alpha",
        },
    ]
    manifest = {
        "gh:org-a/alpha-solver": {"head_commit": "000011112222", "last_commit_at": "2026-06-01T00:00:00Z"},
        "url:https://notes.example.org/delta": {"updated_at": "2026-06-11T12:00:00Z"},
    }
    return records, manifest, as_of


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--input", type=Path, help="Input JSON or JSONL file of candidate sources.")
    parser.add_argument("--manifest", type=Path, help="Optional previous manifest JSON/JSONL.")
    parser.add_argument("--target-task", help="Canonical task/competition identifier to detect mismatches.")
    parser.add_argument("--target-keywords", default="", help="Comma-separated keywords for repo relevance check.")
    parser.add_argument("--stale-days", type=int, default=45, help="Age threshold in days to mark stale sources.")
    parser.add_argument("--as-of", help="Reference ISO-8601 date/time for staleness checks (default: UTC now).")
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown", help="Primary stdout format.")
    parser.add_argument("--output", type=Path, help="Optional path to write the primary output.")
    parser.add_argument("--output-json", type=Path, help="Optional path to also write the JSON queue for research-roundup.")
    parser.add_argument("--demo", action="store_true", help="Run built-in synthetic demo dataset.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    if args.demo:
        records, manifest, as_of = demo_data()
        target_task = args.target_task or "bench-alpha"
        keywords = [k for k in args.target_keywords.split(",") if k.strip()] or ["alpha", "bench"]
    else:
        if not args.input:
            print("error: provide --input <path> or --demo", file=sys.stderr)
            return 2
        if not args.input.exists():
            print(f"error: input file not found: {args.input}", file=sys.stderr)
            return 2
        as_of = parse_iso(args.as_of) if args.as_of else datetime.now(timezone.utc)
        if as_of is None:
            print(f"error: invalid --as-of timestamp: {args.as_of}", file=sys.stderr)
            return 2
        try:
            records = load_records(args.input)
            manifest = load_manifest(args.manifest)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        target_task = args.target_task
        keywords = [k for k in args.target_keywords.split(",") if k.strip()]

    report = triage_candidates(records, manifest, as_of, args.stale_days, target_task, keywords)
    json_text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    rendered = json_text if args.format == "json" else render_markdown(report)

    if args.output_json:
        args.output_json.parent.mkdir(parents=True, exist_ok=True)
        args.output_json.write_bytes(json_text.encode("utf-8"))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(rendered.encode("utf-8"))
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main())
