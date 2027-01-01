#!/usr/bin/env python3
"""Generate and verify a bounded 1-page cross-session/cross-model handoff manifest."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import stat
import sys
import tempfile

STOP_REASONS = {
    "quota_exhausted",
    "session_limit",
    "owner_switch",
    "user_stop",
    "waiting_resource",
    "milestone_pause",
    "other",
}
MAX_MARKDOWN_LINES = 120
DEFAULT_MAX_TRANSCRIPT_LINES = 200
DEFAULT_MAX_TRANSCRIPT_BYTES = 65536
HASH_CHUNK = 1024 * 1024


def require(cond: bool, msg: str) -> None:
    if not cond:
        raise ValueError(msg)


def parse_tz_timestamp(value: str, field: str) -> datetime:
    require(isinstance(value, str) and value.strip(), f"{field} must be an ISO-8601 string with timezone")
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError as exc:
        raise ValueError(f"{field} is not valid ISO-8601: {value}") from exc
    require(dt.tzinfo is not None and dt.utcoffset() is not None, f"{field} must include explicit timezone offset or Z")
    return dt


def is_safe_relative(rel_path: str) -> bool:
    if not isinstance(rel_path, str) or not rel_path or "\\" in rel_path:
        return False
    p = Path(rel_path)
    if p.is_absolute() or ":" in rel_path.split("/")[0]:
        return False
    parts = rel_path.split("/")
    return all(part not in ("", ".", "..") for part in parts)


def safe_resolve_file(root: Path, rel_path: str) -> Path:
    require(is_safe_relative(rel_path), f"Artifact path must be safe relative POSIX path: {rel_path}")
    root_resolved = root.resolve(strict=True)
    cur = root_resolved
    for part in rel_path.split("/"):
        cur = cur / part
        info = cur.lstat()
        reparse = bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
        require(not stat.S_ISLNK(info.st_mode) and not reparse, f"Refusing symlink/reparse point: {rel_path}")
    info = cur.lstat()
    require(stat.S_ISREG(info.st_mode), f"Not a regular file: {rel_path}")
    resolved = cur.resolve(strict=True)
    require(resolved.is_relative_to(root_resolved), f"Path escapes root: {rel_path}")
    return resolved


def sha256_and_size(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        while chunk := fh.read(HASH_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def count_lines_bounded(path: Path, max_lines: int) -> int:
    count = 0
    with path.open("rb") as fh:
        for _ in fh:
            count += 1
            if count > max_lines:
                return count
    return count


def one_line(value: object) -> str:
    return re.sub(r"\s+", " ", str(value)).strip()


def esc_md(value: object) -> str:
    return one_line(value).replace("|", "\\|").replace("<", "&lt;").replace(">", "&gt;")


def build_manifest(
    spec: dict,
    root: Path,
    max_transcript_lines: int = DEFAULT_MAX_TRANSCRIPT_LINES,
    max_transcript_bytes: int = DEFAULT_MAX_TRANSCRIPT_BYTES,
) -> dict:
    require(isinstance(spec, dict), "Spec must be a JSON object")
    for forbidden in ("raw_transcript", "transcript_dump", "full_chat_log"):
        if forbidden in spec and spec[forbidden]:
            text = str(spec[forbidden])
            lines = text.splitlines()
            if len(lines) > max_transcript_lines or len(text.encode("utf-8")) > max_transcript_bytes:
                raise ValueError(f"Refusing embedded {forbidden}: exceeds bounded handoff cap")

    handoff_id = one_line(spec.get("handoff_id", ""))
    require(bool(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:-]*", handoff_id)), "Invalid or missing handoff_id")
    owner = one_line(spec.get("owner", ""))
    require(bool(owner), "Missing single owner")
    receiver = one_line(spec.get("receiver", "next-session"))
    stop_reason = spec.get("stop_reason", "other")
    require(stop_reason in STOP_REASONS, f"stop_reason must be one of {sorted(STOP_REASONS)}")
    goal = one_line(spec.get("goal", ""))
    require(bool(goal), "Missing goal")

    created_raw = spec.get("created_at") or datetime.now(timezone.utc).isoformat(timespec="seconds")
    created_dt = parse_tz_timestamp(created_raw, "created_at")
    expires_raw = spec.get("expires_at")
    require(bool(expires_raw), "Missing expires_at (timezone-aware ISO-8601)")
    expires_dt = parse_tz_timestamp(expires_raw, "expires_at")
    require(expires_dt > created_dt, "expires_at must be later than created_at")

    next_raw = spec.get("next_action")
    if isinstance(next_raw, str):
        next_action = {"action": one_line(next_raw), "done_when": one_line(spec.get("done_when", ""))}
    elif isinstance(next_raw, dict):
        next_action = {
            "action": one_line(next_raw.get("action", "")),
            "done_when": one_line(next_raw.get("done_when", "")),
        }
    else:
        raise ValueError("next_action must be a single string or {action, done_when} object")
    require(bool(next_action["action"]), "next_action.action must be non-empty")

    decisions = []
    raw_decisions = spec.get("active_decisions", [])
    require(isinstance(raw_decisions, list), "active_decisions must be a list")
    for idx, item in enumerate(raw_decisions, 1):
        require(isinstance(item, dict), f"active_decisions[{idx}] must be an object")
        did = one_line(item.get("id", f"D{idx}"))
        summary = one_line(item.get("summary", ""))
        authority = one_line(item.get("authority", ""))
        scope = one_line(item.get("scope", "general"))
        require(bool(summary) and bool(authority), f"Decision {did} requires summary and authority")
        decisions.append({"id": did, "summary": summary, "authority": authority, "scope": scope})

    artifacts = []
    raw_artifacts = spec.get("artifacts", [])
    require(isinstance(raw_artifacts, list), "artifacts must be a list")
    seen_paths: set[str] = set()
    for idx, item in enumerate(raw_artifacts, 1):
        require(isinstance(item, dict), f"artifacts[{idx}] must be an object")
        rel = item.get("path", "")
        kind = one_line(item.get("kind", "artifact"))
        role = one_line(item.get("role", ""))
        require(is_safe_relative(rel), f"Invalid artifact path: {rel}")
        require(rel.casefold() not in seen_paths, f"Duplicate artifact path: {rel}")
        seen_paths.add(rel.casefold())

        resolved = safe_resolve_file(root, rel)
        digest, size = sha256_and_size(resolved)
        if kind == "transcript" or resolved.suffix.lower() in {".jsonl", ".log"} and kind != "ledger":
            lines = count_lines_bounded(resolved, max_transcript_lines)
            if kind == "transcript" and (lines > max_transcript_lines or size > max_transcript_bytes):
                raise ValueError(
                    f"Refusing raw transcript dump '{rel}': >{max_transcript_lines} lines or >{max_transcript_bytes} bytes. "
                    "Summarize decisions and point to exact line ranges instead."
                )
        artifacts.append(
            {
                "path": rel,
                "kind": kind,
                "role": role,
                "bytes": size,
                "sha256": digest,
            }
        )

    verified = []
    for idx, item in enumerate(spec.get("verified_checks", []), 1):
        require(isinstance(item, dict), f"verified_checks[{idx}] must be an object")
        check = one_line(item.get("check", ""))
        evidence = one_line(item.get("evidence", ""))
        require(bool(check) and bool(evidence), f"verified_checks[{idx}] requires check and evidence")
        verified.append({"check": check, "evidence": evidence})

    unverified = []
    for idx, item in enumerate(spec.get("unverified_checks", []), 1):
        require(isinstance(item, dict), f"unverified_checks[{idx}] must be an object")
        check = one_line(item.get("check", ""))
        reason = one_line(item.get("reason", ""))
        require(bool(check) and bool(reason), f"unverified_checks[{idx}] requires check and reason")
        unverified.append({"check": check, "reason": reason})

    constraints = [one_line(c) for c in spec.get("constraints", []) if one_line(c)]
    return {
        "schema_version": 1,
        "handoff_id": handoff_id,
        "created_at": created_dt.isoformat(timespec="seconds"),
        "expires_at": expires_dt.isoformat(timespec="seconds"),
        "timezone": str(expires_dt.tzinfo),
        "owner": owner,
        "receiver": receiver,
        "stop_reason": stop_reason,
        "goal": goal,
        "active_decisions": decisions,
        "artifacts": artifacts,
        "verified_checks": verified,
        "unverified_checks": unverified,
        "constraints": constraints,
        "next_action": next_action,
    }


def render_markdown(manifest: dict) -> str:
    lines = [
        f"# Handoff: {esc_md(manifest['handoff_id'])}",
        "",
        f"- **Owner**: {esc_md(manifest['owner'])} -> **Receiver**: {esc_md(manifest['receiver'])}",
        f"- **Stop Reason**: `{manifest['stop_reason']}`",
        f"- **Created**: `{manifest['created_at']}` | **Expires**: `{manifest['expires_at']}` (`{manifest['timezone']}`)",
        f"- **Goal**: {esc_md(manifest['goal'])}",
        "",
        "## Single Next Action",
        f"- **Action**: {esc_md(manifest['next_action']['action'])}",
    ]
    if manifest["next_action"]["done_when"]:
        lines.append(f"- **Done When**: {esc_md(manifest['next_action']['done_when'])}")

    lines += ["", "## Active Decisions"]
    if manifest["active_decisions"]:
        lines += ["| ID | Scope | Decision | Authority |", "| --- | --- | --- | --- |"]
        for d in manifest["active_decisions"]:
            lines.append(
                f"| `{esc_md(d['id'])}` | {esc_md(d['scope'])} | {esc_md(d['summary'])} | {esc_md(d['authority'])} |"
            )
    else:
        lines.append("- None recorded.")

    lines += ["", "## Artifacts (Live SHA-256)"]
    if manifest["artifacts"]:
        lines += ["| Path | Kind | Bytes | SHA-256 | Role |", "| --- | --- | ---: | --- | --- |"]
        for a in manifest["artifacts"]:
            short = a["sha256"][:16]
            lines.append(
                f"| `{esc_md(a['path'])}` | {esc_md(a['kind'])} | {a['bytes']} | `{short}` | {esc_md(a['role'])} |"
            )
    else:
        lines.append("- None attached.")

    lines += ["", "## Verified Checks"]
    if manifest["verified_checks"]:
        for item in manifest["verified_checks"]:
            lines.append(f"- [x] {esc_md(item['check'])} — evidence: {esc_md(item['evidence'])}")
    else:
        lines.append("- None.")

    lines += ["", "## Unverified / Pending"]
    if manifest["unverified_checks"]:
        for item in manifest["unverified_checks"]:
            lines.append(f"- [ ] {esc_md(item['check'])} — {esc_md(item['reason'])}")
    else:
        lines.append("- None.")

    if manifest["constraints"]:
        lines += ["", "## Hard Boundaries"]
        for c in manifest["constraints"]:
            lines.append(f"- {esc_md(c)}")

    if len(lines) > MAX_MARKDOWN_LINES:
        raise ValueError(
            f"Rendered HANDOFF.md has {len(lines)} lines (> {MAX_MARKDOWN_LINES}). "
            "Prune items and move details into linked files."
        )
    return "\n".join(lines) + "\n"


def verify_manifest(manifest_path: Path, root: Path, now: datetime | None = None) -> dict:
    doc = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    expires_dt = parse_tz_timestamp(doc.get("expires_at", ""), "expires_at")
    ref_now = now or datetime.now(timezone.utc)
    expired = ref_now >= expires_dt

    results = []
    ok = not expired
    for item in doc.get("artifacts", []):
        rel = item.get("path", "")
        expected_sha = item.get("sha256", "")
        expected_bytes = item.get("bytes")
        try:
            resolved = safe_resolve_file(root, rel)
            actual_sha, actual_bytes = sha256_and_size(resolved)
            matched = actual_sha == expected_sha and (expected_bytes is None or actual_bytes == expected_bytes)
            status = "match" if matched else "mismatch"
        except FileNotFoundError:
            actual_sha, actual_bytes, status = None, None, "missing"
        except (OSError, ValueError):
            actual_sha, actual_bytes, status = None, None, "unsafe_or_unreadable"
        if status != "match":
            ok = False
        results.append(
            {
                "path": rel,
                "status": status,
                "expected_sha256": expected_sha,
                "actual_sha256": actual_sha,
                "expected_bytes": expected_bytes,
                "actual_bytes": actual_bytes,
            }
        )
    return {
        "handoff_id": doc.get("handoff_id"),
        "expired": expired,
        "expires_at": doc.get("expires_at"),
        "checked_at": ref_now.isoformat(timespec="seconds"),
        "ok": ok,
        "artifacts": results,
    }


def write_outputs(out_dir: Path, manifest: dict, markdown: str) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    md_path = out_dir / "HANDOFF.md"
    json_path = out_dir / "handoff_manifest.json"
    md_path.write_bytes(markdown.encode("utf-8"))
    json_path.write_bytes((json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
    return md_path, json_path


def run_demo(out_dir: Path | None) -> int:
    with tempfile.TemporaryDirectory(prefix="handoff_demo_") as tmp:
        root = Path(tmp)
        (root / "notes").mkdir()
        (root / "results").mkdir()
        (root / "notes" / "decision.md").write_bytes(b"# Decision D1\nFreeze baseline config before sweep.\n")
        (root / "results" / "metrics.json").write_bytes(b'{"scope": "local", "f1": 0.842}\n')
        spec = {
            "handoff_id": "handoff-demo-001",
            "created_at": "2027-01-01T10:00:00+08:00",
            "expires_at": "2027-01-02T10:00:00+08:00",
            "owner": "owner-a",
            "receiver": "owner-b",
            "stop_reason": "quota_exhausted",
            "goal": "Continue baseline ablation after provider quota switch",
            "active_decisions": [
                {
                    "id": "D1",
                    "scope": "local",
                    "summary": "Keep baseline preprocessing frozen during lr sweep",
                    "authority": "project-owner",
                }
            ],
            "artifacts": [
                {"path": "notes/decision.md", "kind": "note", "role": "active policy"},
                {"path": "results/metrics.json", "kind": "metrics", "role": "baseline reference"},
            ],
            "verified_checks": [
                {"check": "Baseline local eval completed", "evidence": "results/metrics.json (f1=0.842)"}
            ],
            "unverified_checks": [
                {"check": "Remote GPU job status", "reason": "SSH check skipped during quota switch"}
            ],
            "constraints": ["Do not rerun baseline before checking results/metrics.json digest"],
            "next_action": {
                "action": "Verify remote job status, then launch lr=3e-4 ablation",
                "done_when": "Ablation metrics JSON saved with matching local protocol",
            },
        }
        manifest = build_manifest(spec, root)
        md = render_markdown(manifest)
        target = out_dir if out_dir else root / "handoff"
        md_path, json_path = write_outputs(target, manifest, md)
        check = verify_manifest(json_path, root, now=parse_tz_timestamp("2027-01-01T12:00:00+08:00", "now"))
        print(
            json.dumps(
                {
                    "demo": True,
                    "markdown_path": str(md_path),
                    "manifest_path": str(json_path),
                    "markdown_lines": len(md.splitlines()),
                    "verify_ok": check["ok"],
                    "artifacts_hashed": len(manifest["artifacts"]),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if check["ok"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec", type=Path, help="Input JSON handoff spec")
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="Project root for relative artifact paths")
    parser.add_argument("--out-dir", type=Path, help="Output directory for HANDOFF.md and handoff_manifest.json")
    parser.add_argument("--verify", type=Path, help="Verify an existing handoff_manifest.json against live files")
    parser.add_argument("--max-transcript-lines", type=int, default=DEFAULT_MAX_TRANSCRIPT_LINES)
    parser.add_argument("--max-transcript-bytes", type=int, default=DEFAULT_MAX_TRANSCRIPT_BYTES)
    parser.add_argument("--demo", action="store_true", help="Run a self-contained synthetic demo in a temp directory")
    args = parser.parse_args()

    try:
        if args.demo:
            return run_demo(args.out_dir)
        if args.verify:
            result = verify_manifest(args.verify.resolve(), args.root.resolve())
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0 if result["ok"] else 1
        if not args.spec or not args.out_dir:
            parser.error("Provide --spec and --out-dir, or --verify, or --demo")
        spec = json.loads(args.spec.read_text(encoding="utf-8-sig"))
        manifest = build_manifest(
            spec,
            args.root.resolve(),
            max_transcript_lines=args.max_transcript_lines,
            max_transcript_bytes=args.max_transcript_bytes,
        )
        md = render_markdown(manifest)
        md_path, json_path = write_outputs(args.out_dir.resolve(), manifest, md)
        print(
            json.dumps(
                {
                    "ok": True,
                    "markdown_path": str(md_path),
                    "manifest_path": str(json_path),
                    "markdown_lines": len(md.splitlines()),
                    "artifacts_hashed": len(manifest["artifacts"]),
                },
                ensure_ascii=False,
            )
        )
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
