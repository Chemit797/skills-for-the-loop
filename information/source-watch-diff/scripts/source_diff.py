#!/usr/bin/env python3
"""Compare ordered repo/URL/leaderboard snapshots by canonical key."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import sys
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

FIELDS = {
    "table",
    "id",
    "source_type",
    "repo",
    "url",
    "entry_key",
    "team",
    "status",
    "missing_item",
    "version",
    "path",
    "sha256",
    "local",
    "tree",
    "registered_path",
    "score",
    "rank",
    "description",
}
STATES = {"listed", "ok", "unreachable", "missing", "unobserved"}
TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content"}
GH_SLUG_RE = re.compile(r"^[A-Za-z0-9-]+/[A-Za-z0-9_.-]+$")
TIMESTAMP_RE = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)")


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def unique_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    require(len(pairs) == len(result), "JSON object contains duplicate keys")
    return result


def is_clean_text(value: Any) -> bool:
    return isinstance(value, str) and value.isprintable() and value.strip() == value and bool(value)


def is_repo_path(value: Any) -> bool:
    return (
        is_clean_text(value)
        and "\\" not in value
        and not re.match(r"^[A-Za-z]:", value)
        and all(part not in ("", ".", "..") for part in value.split("/"))
    )


def is_local_path(name: str) -> bool:
    def reserved(part: str) -> bool:
        if hasattr(os.path, "isreserved"):
            return os.path.isreserved(part)
        return PureWindowsPath(part).is_reserved()

    return (
        is_repo_path(name)
        and not re.search(r'[:*?"<>|]', name)
        and all(not p.endswith((".", " ")) and not reserved(p) for p in name.split("/"))
    )


def safe_file(root: Path, parts: tuple[str, ...] | list[str]) -> Path:
    """Resolve a regular non-symlink file strictly inside root."""
    root_resolved = root.resolve(strict=True)
    require(not root_resolved.anchor.startswith("\\\\"), "local directory required")
    current = root_resolved
    info = None
    for part in parts:
        current = current / part
        info = current.lstat()
        require(
            not stat.S_ISLNK(info.st_mode)
            and not (getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)),
            "refusing symlink or reparse point",
        )
    require(bool(parts) and info is not None and stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "regular file required")
    require(current.resolve(strict=True).is_relative_to(root_resolved), "path escapes root")
    return current


def parse_observed_at(stamp: Any) -> datetime:
    require(is_clean_text(stamp) and bool(TIMESTAMP_RE.fullmatch(stamp)), "observed_at must be ISO-8601 with seconds and timezone")
    if not stamp.endswith("Z"):
        hours, minutes = map(int, stamp[-5:].split(":"))
        require(hours < 24 and minutes < 60, "observed_at timezone offset out of range")
    try:
        return datetime.fromisoformat(stamp)
    except ValueError:
        raise ValueError("observed_at date or time is invalid") from None


def validate_snapshot_obj(data: Any) -> tuple[dict[str, Any], datetime]:
    require(isinstance(data, dict) and set(data) <= {"observed_at", "complete", "rows"}, "invalid snapshot top-level fields")
    require(isinstance(data.get("rows"), list), "missing rows array")
    require("complete" not in data or type(data["complete"]) is bool, "complete must be boolean")
    when = parse_observed_at(data.get("observed_at"))
    return data, when


def load_snapshot(arg: str, base_dir: Path | None) -> tuple[Path, dict[str, Any], datetime]:
    raw_path = Path(arg)
    if base_dir is not None:
        rel = raw_path.as_posix()
        require(is_local_path(rel), "with --base-dir pass a relative snapshot path")
        path = safe_file(base_dir, raw_path.parts)
    else:
        path = raw_path.expanduser().resolve(strict=True)
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode), "snapshot path must be a regular file")
    data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_fields)
    validated, when = validate_snapshot_obj(data)
    return path.parent, validated, when


def verify_local_file(root: Path, name: str, expected: str | None, enabled: bool) -> tuple[str, str | None]:
    if not is_local_path(name):
        return "unsafe", None
    if not enabled:
        return "unchecked", None
    try:
        file = safe_file(root, name.split("/"))
        with file.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
    except ValueError:
        return "unsafe", None
    except (FileNotFoundError, NotADirectoryError):
        return "broken", None
    except (OSError, RuntimeError):
        return "unreadable", None
    if not expected:
        return "no_digest", actual
    return ("verified" if actual == expected else "mismatch"), actual


def normalize_url(url: str) -> str:
    try:
        parsed = urlsplit(url)
        port = parsed.port
        valid = parsed.scheme.lower() in {"http", "https"} and bool(parsed.hostname) and parsed.username is None and "\\" not in url and " " not in url
    except ValueError:
        valid = False
        parsed = None
        port = None
    require(valid and parsed is not None, "requires sanitized HTTP(S) absolute URL")
    scheme = parsed.scheme.lower()
    host = parsed.hostname.lower() if parsed.hostname else ""
    default_port = (scheme == "http" and port == 80) or (scheme == "https" and port == 443)
    netloc = host if (port is None or default_port) else f"{host}:{port}"
    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    query_pairs = sorted((k, v) for k, v in parse_qsl(parsed.query, keep_blank_values=True) if k.lower() not in TRACKING_PARAMS)
    return urlunsplit((scheme, netloc, path, urlencode(query_pairs), ""))


def canonical_source_key(row: dict[str, Any]) -> str | None:
    repo, url, entry_key = row.get("repo"), row.get("url"), row.get("entry_key")
    require(sum(bool(x) for x in (repo, url, entry_key)) <= 1, "choose at most one of repo, url, entry_key")
    if repo:
        require(bool(GH_SLUG_RE.fullmatch(repo)) and is_repo_path(repo), "repo must be owner/repo")
        return f"repo:{repo.lower()}"
    if url:
        return f"url:{normalize_url(url)}"
    if entry_key:
        require(is_clean_text(entry_key), "entry_key must be non-empty string")
        return f"entry:{entry_key.lower()}"
    return None


def parse_row(raw: Any, root: Path, ref: str, verify_local: bool, issues: list[list[Any]]) -> dict[str, Any]:
    require(isinstance(raw, dict) and set(raw) <= FIELDS, "unexpected row fields")
    row = dict(raw)
    if type(row.get("id")) is int:
        row["id"] = str(row["id"])
    for field in set(row) - {"tree", "score", "rank"}:
        require(is_clean_text(row[field]), f"{field} must be non-empty printable string")
    if "score" in row:
        require(isinstance(row["score"], (int, float)) and not isinstance(row["score"], bool), "score must be numeric")
    if "rank" in row:
        require(type(row["rank"]) is int and row["rank"] >= 1, "rank must be positive integer")

    row["ref"] = ref
    row["key"] = canonical_source_key(row)
    status = row.setdefault("status", "listed")
    require(status in STATES, f"unknown status: {status}")
    if status == "missing" and "missing_item" not in row:
        issues.append([ref, "missing_detail"])
    require("missing_item" not in row or status == "missing", "missing_item allowed only when status=missing")
    for field in ("table", "id", "key"):
        if not row.get(field):
            issues.append([ref, f"missing_{field}"])
    for field in ("path", "registered_path"):
        require(field not in row or is_repo_path(row[field]), f"{field} must be clean relative path")
    if "registered_path" in row:
        row["registered_check"] = "unknown"
    if row.get("version", "").lower() in {"head", "main", "master", "latest"}:
        issues.append([ref, "floating_version"])
        row["unfixed"] = row.pop("version")
    if "tree" in row:
        tree = row["tree"]
        require(isinstance(tree, list) and all(map(is_repo_path, tree)) and len(set(tree)) == len(tree), "tree must be unique relative paths")
        require("repo" in row and "version" in row and status == "ok", "tree requires repo, pinned version, and status=ok")
    if {"path", "local", "sha256"} & row.keys():
        for field in ("path", "version", "sha256"):
            if field not in row:
                issues.append([ref, f"missing_{field}"])
        if "sha256" in row:
            if re.fullmatch(r"[0-9a-fA-F]{64}", row["sha256"]):
                row["sha256"] = row["sha256"].lower()
            else:
                issues.append([ref, "invalid_sha256"])
                del row["sha256"]
        if "local" in row:
            check, actual = verify_local_file(root, row["local"], row.get("sha256"), verify_local)
            if check == "unsafe":
                del row["local"]
            row["local_check"] = check
            if actual:
                row["local_sha256"] = actual
            if check not in {"unchecked", "verified", "no_digest"}:
                issues.append([ref, f"local_{check}"])
    return row


def ingest_snapshots(
    raw_inputs: list[tuple[str, Path, dict[str, Any], datetime]],
    verify_local: bool,
    issues: list[list[Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    snapshots: list[dict[str, Any]] = []
    folded_exports: list[dict[str, Any]] = []
    prev_time: datetime | None = None
    at_time: dict[str, dict[str, Any]] = {}

    for index, (label, root, data, when) in enumerate(raw_inputs, 1):
        where = f"input {index} ({label})"
        try:
            require(prev_time is None or when >= prev_time, "snapshots out of chronological order")
            if when != prev_time:
                at_time.clear()
            prev_time = when
            rows, problems, seen = [], [], {}
            for n, raw in enumerate(data["rows"], 1):
                ref = f"{len(snapshots) + 1}.{n}"
                row = parse_row(raw, root, ref, verify_local, problems)
                token = json.dumps(raw, sort_keys=True)
                if token in seen:
                    row["duplicate_of"] = seen[token]
                seen.setdefault(token, ref)
                rows.append(row)

            identity = json.dumps(
                [data, [(r.get("local_check"), r.get("local_sha256")) for r in rows]],
                sort_keys=True,
            )
            if identity in at_time:
                at_time[identity]["inputs"].append(index)
                folded_exports.append(
                    {
                        "input_index": index,
                        "label": label,
                        "observed_at": data["observed_at"],
                        "folded_into_inputs": list(at_time[identity]["inputs"]),
                    }
                )
                continue

            tables = {r.get("table") for r in rows}
            for other in at_time.values():
                require(
                    bool(tables) and bool(other["rows"]) and tables.isdisjoint(r.get("table") for r in other["rows"]),
                    "conflicting exports for same timestamp and table",
                )
            snapshot = {
                "observed_at": data["observed_at"],
                "complete": data.get("complete"),
                "inputs": [index],
                "rows": rows,
            }
            issues.extend(problems)
            snapshots.append(snapshot)
            at_time[identity] = snapshot
        except ValueError as exc:
            raise ValueError(f"{where}: {exc}") from None
    return snapshots, folded_exports


def group_snapshot(snapshot: dict[str, Any], issues: list[list[Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    refs: dict[tuple[str, str], set[str]] = defaultdict(set)
    for row in snapshot["rows"]:
        if row["key"] and "duplicate_of" not in row:
            groups[row["key"]].append(row)
            if "table" in row and "id" in row:
                refs[row["table"], row["id"]].add(row["key"])
    for pair, keys in refs.items():
        if len(keys) > 1:
            issues.append([list(pair), "id_multiple_keys", sorted(keys)])
    return groups


def summarize_rows(rows: list[dict[str, Any]], complete: bool, issues: list[list[Any]]) -> dict[str, Any]:
    if not rows:
        return {"status": ["not_listed" if complete else "unobserved"], "versions": [], "rows": []}
    states = sorted({r["status"] for r in rows})
    versions = sorted({r["version"] for r in rows if r.get("version")})
    refs = [r["ref"] for r in rows]
    if len(set(states) - {"listed"}) > 1:
        issues.append([refs, "status_conflict"])
    if len(versions) > 1:
        issues.append([refs, "multiple_versions"])
    return {"status": states, "versions": versions, "rows": refs}


def build_inventory(
    scans: list[dict[str, list[dict[str, Any]]]],
    issues: list[list[Any]],
) -> tuple[set[tuple[str, str]], dict[tuple[int, str, str, str], str], dict[tuple[str, str], set[str]], dict[str, Any]]:
    trees: dict[tuple[str, str], set[str]] = {}
    buckets: dict[tuple[str, str, str], list[tuple[int, dict[str, Any]]]] = defaultdict(list)
    names: dict[tuple[str, str, str], set[str]] = defaultdict(set)
    bad: set[tuple[str, str]] = set()
    for i, scan in enumerate(scans):
        for key, rows in scan.items():
            for row in rows:
                version = row.get("version")
                if not version:
                    continue
                if "tree" in row:
                    paths = set(row.pop("tree"))
                    row["tree_size"] = len(paths)
                    previous = trees.setdefault((key, version), paths)
                    if previous != paths:
                        bad.add((key, version))
                        issues.append([row["ref"], "tree_conflict"])
                if row.get("path"):
                    path = row["path"]
                    names[key, version, path.split("/")[-1]].add(path)
                    buckets[key, version, path].append((i, row))
    for (key, version, path), pairs in buckets.items():
        if (key, version) in trees and path not in trees[key, version]:
            issues.append([[r["ref"] for _, r in pairs], "receipt_outside_tree"])
            bad.add((key, version))

    receipts: dict[tuple[int, str, str, str], str] = {}
    repeated: list[dict[str, Any]] = []
    by_hash: dict[str, set[str]] = defaultdict(set)
    for (key, version, path), pairs in sorted(buckets.items()):
        hashes = {r["sha256"] for _, r in pairs if "sha256" in r}
        if len(hashes) > 1:
            issues.append([[r["ref"] for _, r in pairs], "digest_conflict"])
            continue
        if (key, version) in bad:
            continue
        eligible = [
            (i, r)
            for i, r in pairs
            if r.get("sha256")
            and r["status"] in {"ok", "listed"}
            and r.get("local_check") not in {"mismatch", "unsafe", "broken", "unreadable"}
        ]
        if not eligible:
            continue
        digest = eligible[0][1]["sha256"]
        by_hash[digest].add(key)
        if len(eligible) > 1:
            repeated.append(
                {
                    "rows": [r["ref"] for _, r in eligible],
                    "all_verified": all(r.get("local_check") == "verified" for _, r in eligible),
                }
            )
        for i, _ in eligible:
            receipts[i, key, version, path] = digest
    same_name = [{"key": k, "version": v, "paths": sorted(paths)} for (k, v, _), paths in sorted(names.items()) if len(paths) > 1]
    cross_key = [{"sha256": h, "keys": sorted(keys)} for h, keys in sorted(by_hash.items()) if len(keys) > 1]
    return bad, receipts, trees, {"same_receipt": repeated, "same_name": same_name, "same_hash_other_keys": cross_key}


def observed_tree(rows: list[dict[str, Any]], bad: set[tuple[str, str]]) -> dict[str, Any] | None:
    candidates = [r for r in rows if "tree_size" in r]
    if not candidates:
        return None
    first = candidates[0]
    if (first["key"], first["version"]) in bad or any(
        r["status"] not in {"ok", "listed"} or r.get("version", first["version"]) != first["version"] for r in rows
    ):
        return None
    return first


def find_changed_digests(
    history: dict[str, list[dict[str, Any]]],
    receipts: dict[tuple[int, str, str, str], str],
    bad: set[tuple[str, str]],
    last_idx: int,
) -> list[dict[str, Any]]:
    changed: list[dict[str, Any]] = []
    for (i, key, old_ver, path), h1 in sorted(receipts.items()):
        if i != 0 or (key, old_ver) in bad:
            continue
        start, end = history[key][0], history[key][-1]
        if any(len(s.get("versions", [])) != 1 or (set(s["status"]) - {"listed", "ok"}) for s in (start, end)):
            continue
        new_ver = end["versions"][0]
        h2 = receipts.get((last_idx, key, new_ver, path))
        if h2 and h1 != h2 and (key, new_ver) not in bad:
            changed.append({"key": key, "path": path, "versions": [old_ver, new_ver], "sha256": [h1, h2]})
    return changed


def compare_tree(
    key: str,
    scans: list[dict[str, list[dict[str, Any]]]],
    bad: set[tuple[str, str]],
    receipts: dict[tuple[int, str, str, str], str],
    trees: dict[tuple[str, str], set[str]],
    simultaneous: bool,
) -> dict[str, Any]:
    old, new = (observed_tree(scan[key], bad) for scan in (scans[0], scans[-1]))
    if not old or not new:
        return {"state": "incomparable"}
    a, b = old["version"], new["version"]
    if a == b:
        return {"state": "same_version", "version": a}
    left, right = trees[key, a], trees[key, b]
    removed, added = left - right, right - left
    target: dict[str, list[str]] = defaultdict(list)
    last = len(scans) - 1
    for path in sorted(added):
        digest = receipts.get((last, key, b, path))
        if digest:
            target[digest].append(path)
    move_candidates = []
    for path in sorted(removed):
        digest = receipts.get((0, key, a, path))
        if digest in target and not simultaneous:
            move_candidates.append({"old": path, "possible": target[digest], "sha256": digest})
    return {
        "state": "distinct_versions",
        "versions": [a, b],
        "only_before": sorted(removed),
        "only_after": sorted(added),
        "move_candidates": move_candidates,
    }


def compare_leaderboard_fields(first_rows: list[dict[str, Any]], last_rows: list[dict[str, Any]]) -> dict[str, Any] | None:
    if len(first_rows) != 1 or len(last_rows) != 1:
        return None
    a, b = first_rows[0], last_rows[0]
    if a["status"] not in {"ok", "listed"} or b["status"] not in {"ok", "listed"}:
        return None
    deltas: dict[str, list[Any]] = {}
    for field in ("score", "rank", "description", "version"):
        if a.get(field) != b.get(field) and (field in a or field in b):
            deltas[field] = [a.get(field), b.get(field)]
    return deltas or None


def run_compare(
    raw_inputs: list[tuple[str, Path, dict[str, Any], datetime]],
    verify_local: bool = False,
) -> dict[str, Any]:
    issues: list[list[Any]] = []
    snapshots, folded_exports = ingest_snapshots(raw_inputs, verify_local, issues)
    scans = [group_snapshot(s, issues) for s in snapshots]
    covered = [bool(s["complete"]) and all(r["key"] for r in s["rows"]) for s in snapshots]
    bad, receipts, trees, evidence = build_inventory(scans, issues)

    history: dict[str, list[dict[str, Any]]] = {}
    for key in sorted(set().union(*scans)):
        history[key] = []
        for s, scan, complete in zip(snapshots, scans, covered):
            rows = scan.get(key, [])
            history[key].append({"observed_at": s["observed_at"], **summarize_rows(rows, complete, issues)})
            tree = observed_tree(rows, bad)
            for row in rows:
                if "registered_path" in row:
                    row["registered_check"] = (
                        "unknown" if not tree else ("present" if row["registered_path"] in trees[key, tree["version"]] else "absent")
                    )

    comparison = None
    if len(scans) > 1:
        left_keys, right_keys = set(scans[0].keys()), set(scans[-1].keys())
        both = sorted(left_keys & right_keys)
        simultaneous = datetime.fromisoformat(snapshots[0]["observed_at"]) == datetime.fromisoformat(snapshots[-1]["observed_at"])
        changed_digest = find_changed_digests(history, receipts, bad, len(scans) - 1)
        tree_diffs = {k: compare_tree(k, scans, bad, receipts, trees, simultaneous) for k in both}

        genuine_changes: list[dict[str, Any]] = []
        transient_states: list[dict[str, Any]] = []
        field_deltas: dict[str, dict[str, Any]] = {}
        for k in both:
            start_states = set(history[k][0]["status"])
            end_states = set(history[k][-1]["status"])
            if (start_states | end_states) - {"ok", "listed"}:
                transient_states.append({"key": k, "before": sorted(start_states), "after": sorted(end_states)})
                continue
            delta = compare_leaderboard_fields(scans[0][k], scans[-1][k])
            if delta:
                field_deltas[k] = delta
            td = tree_diffs[k]
            if td["state"] == "distinct_versions" or delta or any(c["key"] == k for c in changed_digest):
                genuine_changes.append(
                    {
                        "key": k,
                        "tree_state": td["state"],
                        "field_deltas": delta,
                    }
                )

        only_before = sorted(left_keys - right_keys)
        only_after = sorted(right_keys - left_keys)
        intra_dups = [
            {"snapshot_index": si, "ref": r["ref"], "duplicate_of": r["duplicate_of"]}
            for si, snap in enumerate(snapshots, 1)
            for r in snap["rows"]
            if "duplicate_of" in r
        ]
        comparison = {
            "both": both,
            "only_before": only_before,
            "only_after": only_after,
            "before_complete": covered[0],
            "after_complete": covered[-1],
            "newly_listed_classification": "confirmed_new" if covered[0] else "newly_observed_incomplete",
            "absent_after_classification": "removed_from_complete" if covered[-1] else "unobserved_in_incomplete",
            "simultaneous": simultaneous,
            "genuine_changes": genuine_changes,
            "changed_digest": changed_digest,
            "field_deltas": field_deltas,
            "transient_or_uncomparable": transient_states,
            "duplicate_exports": {"folded_snapshots": folded_exports, "intra_snapshot_rows": intra_dups},
            "trees": tree_diffs,
        }

    return {
        "comparison": comparison,
        "issues": issues,
        "history": history,
        **evidence,
        "snapshots": snapshots,
    }


def render_markdown(result: dict[str, Any]) -> str:
    comp = result["comparison"]
    lines = [
        "# 来源快照增量对比报告",
        "",
        f"- 快照数: {len(result['snapshots'])} | 完整性问题数: {len(result['issues'])}",
    ]
    if comp:
        lines.extend(
            [
                f"- 实质变更: {len(comp['genuine_changes'])} | 内容摘要变更: {len(comp['changed_digest'])}",
                f"- 瞬时不可达/异常状态: {len(comp['transient_or_uncomparable'])}",
                f"- 折叠重复导出: {len(comp['duplicate_exports']['folded_snapshots'])} | 快照内重复行: {len(comp['duplicate_exports']['intra_snapshot_rows'])}",
                f"- 新出现 ({comp['newly_listed_classification']}): {len(comp['only_after'])} | 后快照缺席 ({comp['absent_after_classification']}): {len(comp['only_before'])}",
                "",
                "## 实质变更",
                "",
            ]
        )
        if comp["genuine_changes"]:
            for item in comp["genuine_changes"]:
                lines.append(f"- `{item['key']}` (tree={item['tree_state']}, deltas={json.dumps(item['field_deltas'], ensure_ascii=False)})")
        else:
            lines.append("- 无")
        lines.extend(["", "## 瞬时状态（不计为删除或更新）", ""])
        if comp["transient_or_uncomparable"]:
            for item in comp["transient_or_uncomparable"]:
                lines.append(f"- `{item['key']}`: {item['before']} -> {item['after']}")
        else:
            lines.append("- 无")
        lines.extend(["", f"## 新出现项 ({comp['newly_listed_classification']})", ""])
        lines.extend([f"- `{k}`" for k in comp["only_after"]] or ["- 无"])
    if result["issues"]:
        lines.extend(["", "## 完整性问题", ""])
        lines.extend([f"- `{json.dumps(x, ensure_ascii=False)}`" for x in result["issues"]])
    return "\n".join(lines) + "\n"


def demo_inputs() -> list[tuple[str, Path, dict[str, Any], datetime]]:
    h1 = "1" * 64
    h2 = "2" * 64
    h3 = "3" * 64
    snap1 = {
        "observed_at": "2026-06-10T08:00:00Z",
        "complete": True,
        "rows": [
            {
                "table": "repos",
                "id": "r1",
                "repo": "org-a/solver",
                "status": "ok",
                "version": "1111111",
                "path": "src/model.py",
                "sha256": h1,
                "tree": ["README.md", "src/model.py"],
            },
            {
                "table": "repos",
                "id": "r2",
                "repo": "org-b/flaky-repo",
                "status": "ok",
                "version": "2222222",
            },
            {
                "table": "board",
                "id": "b1",
                "entry_key": "team-alpha",
                "status": "ok",
                "score": 0.401,
                "rank": 15,
                "description": "baseline",
            },
        ],
    }
    snap1_dup = json.loads(json.dumps(snap1))
    snap2 = {
        "observed_at": "2026-06-12T08:00:00Z",
        "complete": True,
        "rows": [
            {
                "table": "repos",
                "id": "r1",
                "repo": "org-a/solver",
                "status": "ok",
                "version": "3333333",
                "path": "src/model.py",
                "sha256": h2,
                "tree": ["README.md", "src/model.py", "src/calib.py"],
            },
            {
                "table": "repos",
                "id": "r2",
                "repo": "org-b/flaky-repo",
                "status": "unreachable",
            },
            {
                "table": "board",
                "id": "b1",
                "entry_key": "team-alpha",
                "status": "ok",
                "score": 0.428,
                "rank": 9,
                "description": "added calibration",
            },
            {
                "table": "urls",
                "id": "u1",
                "url": "https://notes.example.org/new-post?utm_source=feed",
                "status": "listed",
                "sha256": h3,
                "version": "v1",
                "path": "index.html",
            },
        ],
    }
    cwd = Path.cwd()
    return [
        ("demo_t1.json", cwd, snap1, parse_observed_at(snap1["observed_at"])),
        ("demo_t1_duplicate.json", cwd, snap1_dup, parse_observed_at(snap1_dup["observed_at"])),
        ("demo_t2.json", cwd, snap2, parse_observed_at(snap2["observed_at"])),
    ]


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("snapshots", nargs="*", help="One or more snapshot JSON paths in chronological order.")
    parser.add_argument("--base-dir", type=Path, help="Anchor snapshot paths inside this directory (rejects symlinks/traversal).")
    parser.add_argument("--verify-local", action="store_true", help="Verify SHA-256 of local artifact copies referenced by rows.")
    parser.add_argument("--format", choices=("json", "markdown"), default="json", help="Output format (default: json).")
    parser.add_argument("--output", type=Path, help="Optional file path to write output.")
    parser.add_argument("--demo", action="store_true", help="Run built-in synthetic multi-snapshot demo.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        if args.demo:
            raw_inputs = demo_inputs()
        else:
            require(bool(args.snapshots), "provide one or more snapshot JSON paths or --demo")
            base = args.base_dir.expanduser().resolve(strict=True) if args.base_dir else None
            raw_inputs = []
            for snap in args.snapshots:
                root, data, when = load_snapshot(snap, base)
                raw_inputs.append((snap, root, data, when))
        result = run_compare(raw_inputs, verify_local=args.verify_local)
    except (OSError, UnicodeError, json.JSONDecodeError, RecursionError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    rendered = json.dumps(result, indent=2, ensure_ascii=False) + "\n" if args.format == "json" else render_markdown(result)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(rendered.encode("utf-8"))
    else:
        sys.stdout.write(rendered)
    return int(bool(result["issues"]))


if __name__ == "__main__":
    sys.exit(main())
