#!/usr/bin/env python3
"""Read-only workspace linter: duplicate IDs, broken links, large files, digests, metadata."""

from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from urllib.parse import unquote

DEFAULT_EXCLUDES = {
    ".git",
    "__pycache__",
    "node_modules",
    ".venv",
    "venv",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
}
LINK_RE = re.compile(r"!?\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})")
INLINE_CODE_RE = re.compile(r"`[^`]*`")
HEX64_RE = re.compile(r"^[0-9a-fA-F]{64}$")
HASH_CHUNK = 1024 * 1024


def parse_frontmatter(text: str) -> tuple[dict[str, str] | None, str]:
    normalized = text.lstrip("\ufeff")
    if not normalized.startswith("---\n"):
        return None, normalized
    end_marker = "\n---\n"
    idx = normalized.find(end_marker, 4)
    if idx == -1:
        return {}, normalized[4:]
    block = normalized[4:idx]
    fields: dict[str, str] = {}
    for line in block.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        if line[0].isspace():
            continue
        key, sep, val = line.partition(":")
        if sep and key.strip():
            cleaned = val.strip().strip('"').strip("'")
            fields[key.strip()] = cleaned
    return fields, normalized[idx + len(end_marker) :]


def strip_fenced_code(text: str) -> str:
    out: list[str] = []
    marker: str | None = None
    length = 0
    for line in text.splitlines():
        m = FENCE_RE.match(line)
        if m:
            tok = m.group(1)
            if marker is None:
                marker, length = tok[0], len(tok)
            elif tok[0] == marker and len(tok) >= length:
                marker, length = None, 0
            out.append("")
            continue
        out.append("" if marker is not None else line)
    return "\n".join(out)


def is_safe_relative(rel_path: str) -> bool:
    if not isinstance(rel_path, str) or not rel_path or "\\" in rel_path:
        return False
    p = Path(rel_path)
    if p.is_absolute() or ":" in rel_path.split("/")[0]:
        return False
    return all(part not in ("", ".", "..") for part in rel_path.split("/"))


def safe_file(root: Path, rel_path: str) -> Path:
    if not is_safe_relative(rel_path):
        raise ValueError(f"unsafe relative path: {rel_path}")
    cur = root
    for part in rel_path.split("/"):
        cur = cur / part
        info = cur.lstat()
        reparse = bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
        if stat.S_ISLNK(info.st_mode) or reparse:
            raise ValueError(f"symlink or reparse point refused: {rel_path}")
    info = cur.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"not a regular file: {rel_path}")
    resolved = cur.resolve(strict=True)
    if not resolved.is_relative_to(root):
        raise ValueError(f"path escapes workspace root: {rel_path}")
    return resolved


def sha256_file(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as fh:
        while chunk := fh.read(HASH_CHUNK):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def check_manifest(root: Path, manifest_path: Path) -> list[dict]:
    findings: list[dict] = []
    data = json.loads(manifest_path.read_text(encoding="utf-8-sig"))
    rows = data.get("files") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise ValueError("Manifest must be a JSON object with a 'files' array")
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each manifest entry must be an object")
        rel = row.get("path", "")
        expected_sha = row.get("sha256")
        expected_bytes = row.get("bytes")
        if expected_sha is not None and (not isinstance(expected_sha, str) or not HEX64_RE.match(expected_sha)):
            raise ValueError(f"Invalid sha256 for {rel}")
        if expected_bytes is not None and (type(expected_bytes) is not int or expected_bytes < 0):
            raise ValueError(f"Invalid bytes for {rel}")
        try:
            resolved = safe_file(root, rel)
            actual_sha, actual_bytes = sha256_file(resolved)
        except FileNotFoundError:
            findings.append({"path": rel, "status": "missing"})
            continue
        except (OSError, ValueError) as exc:
            findings.append({"path": rel, "status": "unsafe_or_unreadable", "detail": str(exc)})
            continue
        sha_ok = True if expected_sha is None else actual_sha == expected_sha.lower()
        bytes_ok = True if expected_bytes is None else actual_bytes == expected_bytes
        if not (sha_ok and bytes_ok):
            findings.append(
                {
                    "path": rel,
                    "status": "mismatch",
                    "expected_sha256": expected_sha.lower() if expected_sha else None,
                    "actual_sha256": actual_sha,
                    "expected_bytes": expected_bytes,
                    "actual_bytes": actual_bytes,
                }
            )
    return findings


def audit_workspace(
    root: Path,
    max_file_mb: float = 50.0,
    required_fields: list[str] | None = None,
    meta_dirs: list[str] | None = None,
    manifest: Path | None = None,
    excludes: set[str] | None = None,
) -> dict:
    root = root.resolve(strict=True)
    skip = excludes if excludes is not None else set(DEFAULT_EXCLUDES)
    req_fields = [f.strip() for f in (required_fields or ["id", "title"]) if f.strip()]
    strict_dirs = [d.strip("/").replace("\\", "/") for d in (meta_dirs or []) if d.strip()]
    max_bytes = int(max_file_mb * 1024 * 1024)

    id_locations: dict[str, list[str]] = defaultdict(list)
    broken_links: list[dict] = []
    oversized_files: list[dict] = []
    missing_metadata: list[dict] = []
    files_scanned = 0
    md_scanned = 0

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in skip)
        cur_dir = Path(dirpath)
        for name in sorted(filenames):
            fpath = cur_dir / name
            try:
                info = fpath.lstat()
            except OSError:
                continue
            reparse = bool(getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))
            if stat.S_ISLNK(info.st_mode) or reparse or not stat.S_ISREG(info.st_mode):
                continue
            files_scanned += 1
            rel = fpath.relative_to(root).as_posix()
            if info.st_size > max_bytes:
                oversized_files.append({"path": rel, "bytes": info.st_size, "limit_bytes": max_bytes})

            if fpath.suffix.lower() != ".md":
                continue
            md_scanned += 1
            try:
                text = fpath.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue

            fm, body = parse_frontmatter(text)
            in_strict = any(rel == d or rel.startswith(d + "/") for d in strict_dirs)
            if fm is not None:
                doc_id = fm.get("id", "").strip()
                if doc_id:
                    id_locations[doc_id.casefold()].append(rel)
                missing = [k for k in req_fields if not fm.get(k, "").strip()]
                if missing:
                    missing_metadata.append({"path": rel, "missing_fields": missing})
            elif in_strict:
                missing_metadata.append({"path": rel, "missing_fields": list(req_fields), "reason": "no_frontmatter"})

            clean_body = strip_fenced_code(body)
            for lineno, line in enumerate(clean_body.splitlines(), 1):
                no_inline = INLINE_CODE_RE.sub("", line)
                for match in LINK_RE.finditer(no_inline):
                    raw_target = match.group(1).strip().strip("<>")
                    if not raw_target or raw_target.startswith(("#", "http://", "https://", "mailto:", "data:", "tel:")):
                        continue
                    target_part = raw_target.split("#", 1)[0].split("?", 1)[0]
                    if not target_part:
                        continue
                    decoded = unquote(target_part)
                    if Path(decoded).is_absolute():
                        broken_links.append({"source": rel, "line": lineno, "target": raw_target, "reason": "absolute_path"})
                        continue
                    resolved = (fpath.parent / decoded).resolve()
                    if not resolved.is_relative_to(root):
                        broken_links.append({"source": rel, "line": lineno, "target": raw_target, "reason": "escapes_root"})
                    elif not resolved.exists():
                        broken_links.append({"source": rel, "line": lineno, "target": raw_target, "reason": "missing_target"})

    duplicate_ids = [
        {"id_key": key, "paths": paths}
        for key, paths in sorted(id_locations.items())
        if len(paths) > 1
    ]
    digest_mismatches = check_manifest(root, manifest.resolve()) if manifest else []
    total_issues = (
        len(duplicate_ids) + len(broken_links) + len(oversized_files) + len(digest_mismatches) + len(missing_metadata)
    )
    return {
        "root": str(root),
        "files_scanned": files_scanned,
        "markdown_scanned": md_scanned,
        "max_file_mb": max_file_mb,
        "required_fields": req_fields,
        "ok": total_issues == 0,
        "issue_count": total_issues,
        "duplicate_ids": duplicate_ids,
        "broken_links": broken_links,
        "oversized_files": oversized_files,
        "digest_mismatches": digest_mismatches,
        "missing_metadata": missing_metadata,
    }


def format_text(report: dict) -> str:
    lines = [
        f"# Workspace Lint Audit ({'PASS' if report['ok'] else 'ISSUES FOUND'})",
        f"- Root: `{report['root']}`",
        f"- Scanned: {report['files_scanned']} files ({report['markdown_scanned']} markdown)",
        f"- Total issues: {report['issue_count']}",
    ]
    sections = [
        ("Duplicate IDs", report["duplicate_ids"]),
        ("Broken Relative Links", report["broken_links"]),
        ("Oversized Files", report["oversized_files"]),
        ("Protected-File Digest Mismatches", report["digest_mismatches"]),
        ("Missing Required Metadata", report["missing_metadata"]),
    ]
    for title, items in sections:
        lines += ["", f"## {title} ({len(items)})"]
        if not items:
            lines.append("- None")
        else:
            for item in items:
                lines.append(f"- {json.dumps(item, ensure_ascii=False)}")
    return "\n".join(lines) + "\n"


def run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="workspace_lint_demo_") as tmp:
        root = Path(tmp)
        (root / "notes").mkdir()
        (root / "notes" / "a.md").write_bytes(b"---\nid: N-001\ntitle: Note A\n---\nSee [missing](gone.md).\n")
        (root / "notes" / "b.md").write_bytes(b"---\nid: n-001\ntitle: Note B\n---\nDuplicate ID sample.\n")
        (root / "notes" / "c.md").write_bytes(b"---\nid: N-002\n---\nMissing title sample.\n")
        (root / "big.bin").write_bytes(b"x" * 2048)
        protected = root / "frozen.json"
        protected.write_bytes(b'{"v": 2}\n')
        old_sha = hashlib.sha256(b'{"v": 1}\n').hexdigest()
        manifest = root / "protected_manifest.json"
        manifest.write_bytes(
            json.dumps({"files": [{"path": "frozen.json", "sha256": old_sha}]}).encode("utf-8")
        )
        report = audit_workspace(root, max_file_mb=0.001, required_fields=["id", "title"], manifest=manifest)
        detected = {
            "duplicate_ids": len(report["duplicate_ids"]) == 1,
            "broken_links": len(report["broken_links"]) == 1,
            "oversized_files": len(report["oversized_files"]) == 1,
            "digest_mismatches": len(report["digest_mismatches"]) == 1,
            "missing_metadata": len(report["missing_metadata"]) == 1,
        }
        print(json.dumps({"demo": True, "all_detectors_triggered": all(detected.values()), "detected": detected, "report": report}, ensure_ascii=False, indent=2))
        return 0 if all(detected.values()) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, help="Workspace root directory to audit")
    parser.add_argument("--max-file-mb", type=float, default=50.0, help="Size threshold in MB (default: 50)")
    parser.add_argument("--required-fields", default="id,title", help="Comma-separated required frontmatter keys")
    parser.add_argument("--meta-dirs", default="", help="Comma-separated subdirs requiring frontmatter on all .md")
    parser.add_argument("--manifest", type=Path, help="Optional JSON manifest of protected file SHA-256 digests")
    parser.add_argument("--exclude", default="", help="Extra comma-separated directory names to skip")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--demo", action="store_true", help="Run synthetic demo proving all 5 detectors")
    args = parser.parse_args()

    try:
        if args.demo:
            return run_demo()
        root = (args.root or Path.cwd()).resolve()
        excludes = set(DEFAULT_EXCLUDES) | {x.strip() for x in args.exclude.split(",") if x.strip()}
        req = [x.strip() for x in args.required_fields.split(",") if x.strip()]
        meta_dirs = [x.strip() for x in args.meta_dirs.split(",") if x.strip()]
        report = audit_workspace(
            root=root,
            max_file_mb=args.max_file_mb,
            required_fields=req,
            meta_dirs=meta_dirs,
            manifest=args.manifest,
            excludes=excludes,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2) if args.json else format_text(report), end="" if not args.json else "\n")
        return 0 if report["ok"] else 1
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
