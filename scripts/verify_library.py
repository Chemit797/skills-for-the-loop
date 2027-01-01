#!/usr/bin/env python3
"""Verify structure, frontmatter, LF endings, sanitization, file sizes, and scripts."""

from __future__ import annotations

import argparse
import hashlib
import os
import py_compile
import re
import subprocess
import sys
import tempfile
from pathlib import Path

try:
    import yaml
except ImportError as exc:
    raise SystemExit(f"PyYAML is required for verify_library.py: {exc}")

MODULES = [
    "information",
    "data",
    "logs",
    "memory",
    "analysis",
    "decision",
    "code",
    "evaluation",
    "file-structure",
    "dashboard",
]

ALLOWED_KEYS = {"name", "description", "license", "allowed-tools", "metadata"}
MAX_NAME_LEN = 64
MAX_DESC_LEN = 1024
MAX_FILE_BYTES = 250 * 1024

# Store SHA-256 hashes (not plaintext strings) of local/private markers to block accidental leaks.
BLOCKED_TOKEN_HASHES = {
    "086e7cf86e33b227cd1ad693c11beea7c4e5d539454ccec8c40f2000c0388d96",
    "39f0c35086c5f936598a14b85dfa72aea2a5fe6cab4e4983d4436f6bea1f3235",
    "7f7934932a093778a09ffe4abe549ba5ecf14fbd5ff8cc1ef696cb58036108b7",
    "bdb2a48fde58e02791aab09596fd3f7cfc24c07f306107b2bd2e72ee944dd2c3",
    "4e1eb87134c23794fc339d67f87399a919908f3e5ffc779aee7edac684fb06df",
    "7c67472369fde98691afae4a6717638462237a1a5c2dbaf9862216a3a60a87e6",
    "31008ea8621aafd0a8cbd2b5712c3ca11c84069df81e9a8c43732cd52e29e46c",
}

CANDIDATE_TOKEN_RES = [
    ("win_drive_path2", re.compile(r"[A-Za-z]:[/\\]{1,2}[^/\\\s\"'`,;)]+[/\\]{1,2}[^/\\\s\"'`,;)]+")),
    ("win_drive_path1", re.compile(r"[A-Za-z]:[/\\]{1,2}[^/\\\s\"'`,;)]+")),
    ("posix_home_path", re.compile(r"/home/[A-Za-z0-9_.-]+")),
    ("ident", re.compile(r"\b[A-Za-z0-9_.-]{5,}\b")),
    ("ipv4", re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")),
]

SECRET_RES = [
    ("api_secret", re.compile(r"\bsk-[A-Za-z0-9]{15,}\b")),
]

TEXT_EXTS = {
    ".md",
    ".py",
    ".yaml",
    ".yml",
    ".json",
    ".jsonl",
    ".toml",
    ".txt",
    ".sh",
    ".ps1",
    ".csv",
    ".tsv",
    ".html",
    ".css",
    ".js",
    ".tex",
    ".sty",
    ".cfg",
    ".ini",
    ".bib",
}


def load_extra_blocklist() -> list[re.Pattern[str]]:
    raw = os.environ.get("VERIFY_EXTRA_BLOCKLIST", "").strip()
    if not raw:
        return []
    return [re.compile(re.escape(p.strip()), re.IGNORECASE) for p in raw.split(",") if p.strip()]


def validate_skill_md(skill_dir: Path) -> list[str]:
    errors: list[str] = []
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        return ["missing SKILL.md"]

    raw = skill_md.read_bytes()
    if b"\r\n" in raw:
        errors.append("CRLF line endings found in SKILL.md (must be LF)")

    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        return [f"SKILL.md is not valid UTF-8: {exc}"]

    if not content.startswith("---\n"):
        return errors + ["no valid YAML frontmatter header starting with ---\\n"]

    match = re.match(r"^---\n(.*?)\n---", content, re.DOTALL)
    if not match:
        return errors + ["unterminated YAML frontmatter"]

    try:
        fm = yaml.safe_load(match.group(1))
    except yaml.YAMLError as exc:
        return errors + [f"invalid YAML frontmatter: {exc}"]

    if not isinstance(fm, dict):
        return errors + ["frontmatter must be a YAML mapping"]

    extra = set(fm.keys()) - ALLOWED_KEYS
    if extra:
        errors.append(
            f"unexpected frontmatter keys {sorted(extra)}; allowed: {sorted(ALLOWED_KEYS)}"
        )

    name = fm.get("name")
    if not isinstance(name, str) or not name.strip():
        errors.append("missing or invalid 'name' in frontmatter")
    else:
        name = name.strip()
        if not re.match(r"^[a-z0-9-]+$", name):
            errors.append(f"name '{name}' must be lowercase hyphen-case")
        if name.startswith("-") or name.endswith("-") or "--" in name:
            errors.append(f"name '{name}' cannot start/end with '-' or contain '--'")
        if len(name) > MAX_NAME_LEN:
            errors.append(f"name '{name}' exceeds {MAX_NAME_LEN} chars")
        if name != skill_dir.name:
            errors.append(f"name '{name}' != directory name '{skill_dir.name}'")

    desc = fm.get("description")
    if not isinstance(desc, str) or not desc.strip():
        errors.append("missing or invalid 'description' in frontmatter")
    else:
        desc_s = desc.strip()
        if desc_s.startswith("[TODO:"):
            errors.append("description contains [TODO: placeholder")
        if "<" in desc_s or ">" in desc_s:
            errors.append("description cannot contain '<' or '>'")
        if len(desc_s) > MAX_DESC_LEN:
            errors.append(f"description length {len(desc_s)} exceeds {MAX_DESC_LEN}")

    body = content[match.end() :]
    if "allowed-tools" in fm:
        at = fm["allowed-tools"]
        if not isinstance(at, str) or "," in at or "mcp__" in at:
            errors.append(
                f"allowed-tools must be a space-delimited portable string without commas or mcp__ prefixes (got {at!r})"
            )

    if "metadata" in fm:
        meta = fm["metadata"]
        if not isinstance(meta, dict):
            errors.append(f"metadata must be a mapping of string->string (got {type(meta).__name__})")
        else:
            bad_meta = [
                f"{k}={type(v).__name__}"
                for k, v in meta.items()
                if not isinstance(k, str) or not isinstance(v, str)
            ]
            if bad_meta:
                errors.append(
                    f"metadata values must all be strings per agentskills.io spec: {', '.join(bad_meta)}"
                )

    md_link_re = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
    skill_root = skill_dir.resolve()
    for md_file in sorted(skill_dir.rglob("*.md")):
        md_txt = md_file.read_text(encoding="utf-8", errors="ignore").replace("\r\n", "\n")
        # Strip fenced code blocks and inline backtick spans so illustrative examples are ignored.
        stripped = re.sub(r"```.*?```", "", md_txt, flags=re.DOTALL)
        stripped = re.sub(r"`[^`\n]*`", "", stripped)
        for target in md_link_re.findall(stripped):
            t = target.strip().split("#")[0].split("?")[0].strip("<>")
            if not t or t.startswith(("http://", "https://", "mailto:", "#")):
                continue
            if any(ch in t for ch in ("<", ">", "{", "}", "*", "$", "【", "】")):
                continue
            resolved = (md_file.parent / t).resolve()
            rel_md = md_file.relative_to(skill_dir).as_posix()
            if not resolved.is_relative_to(skill_root):
                errors.append(f"{rel_md}: markdown link escapes skill root: '{t}'")
            elif not resolved.exists():
                errors.append(f"{rel_md}: broken markdown link: '{t}'")

    fence_char = None
    fence_len = 0
    for lineno, line in enumerate(body.splitlines(), start=1):
        fence = re.match(r"^[ \t]*(?:(?:[-+*]|\d+[.)])[ \t]+)?(`{3,}|~{3,})(.*)$", line)
        if fence:
            marker = fence.group(1)
            if fence_char is None:
                fence_marker = marker[0]
                fence_char = fence_marker
                fence_len = len(marker)
            elif marker[0] == fence_char and len(marker) >= fence_len and not fence.group(2).strip():
                fence_char = None
                fence_len = 0
            continue
        if fence_char is None and re.fullmatch(r"[ ]{0,3}\[TODO:[^\n]*\][ \t]*", line):
            errors.append(f"unfinished [TODO:] placeholder near body line {lineno}")

    return errors


def check_text_leaks(rel: str, txt: str, extra_res: list[re.Pattern[str]]) -> list[str]:
    issues: list[str] = []
    for label, pattern in SECRET_RES:
        if pattern.search(txt):
            issues.append(f"{rel}: leak pattern '{label}'")
    for pattern in extra_res:
        if pattern.search(txt):
            issues.append(f"{rel}: matched VERIFY_EXTRA_BLOCKLIST entry")
    for label, pattern in CANDIDATE_TOKEN_RES:
        for m in pattern.finditer(txt):
            tok = m.group(0).lower()
            h = hashlib.sha256(tok.encode("utf-8")).hexdigest()
            if h in BLOCKED_TOKEN_HASHES:
                issues.append(f"{rel}: blocked private token ({label})")
                break
    return issues


def scan_leaks_and_sizes(repo: Path, skip_help_check: bool = False) -> tuple[list[str], list[str], int, int]:
    leak_errors: list[str] = []
    size_errors: list[str] = []
    compiled_count = 0
    help_checked = 0
    extra_res = load_extra_blocklist()

    with tempfile.TemporaryDirectory(prefix="skills_pyc_") as tmpdir:
        tmp_path = Path(tmpdir)
        for root, dirs, files in os.walk(repo):
            dirs[:] = [d for d in dirs if d not in {".git", "__pycache__", ".pytest_cache", "node_modules"}]
            root_path = Path(root)
            for fname in files:
                fp = root_path / fname
                rel = fp.relative_to(repo).as_posix()

                sz = fp.stat().st_size
                if sz > MAX_FILE_BYTES:
                    size_errors.append(f"{rel} ({sz / 1024:.1f} KB > {MAX_FILE_BYTES / 1024:.0f} KB)")

                if fp.suffix.lower() in TEXT_EXTS:
                    try:
                        txt = fp.read_text(encoding="utf-8", errors="ignore")
                    except OSError:
                        continue
                    leak_errors.extend(check_text_leaks(rel, txt, extra_res))

                if fp.suffix == ".py":
                    try:
                        cfile = tmp_path / (hashlib.sha1(rel.encode("utf-8")).hexdigest() + ".pyc")
                        py_compile.compile(str(fp), cfile=str(cfile), doraise=True)
                        compiled_count += 1
                    except py_compile.PyCompileError as exc:
                        leak_errors.append(f"{rel}: py_compile failed: {exc.msg}")
                        continue

                    if skip_help_check or rel == "scripts/verify_library.py":
                        continue

                    in_scripts = "scripts" in fp.relative_to(repo).parts
                    if in_scripts and not fname.startswith("test_") and fname != "__init__.py":
                        txt = fp.read_text(encoding="utf-8", errors="ignore")
                        has_cli = (
                            'if __name__ == "__main__"' in txt
                            or "if __name__ == '__main__'" in txt
                        ) and ("argparse" in txt or "OptionParser" in txt or "ArgumentParser" in txt)
                        if has_cli:
                            try:
                                env = os.environ.copy()
                                env["PYTHONIOENCODING"] = "utf-8"
                                proc = subprocess.run(
                                    [sys.executable, "-X", "utf8", "-B", str(fp), "--help"],
                                    capture_output=True,
                                    text=True,
                                    encoding="utf-8",
                                    errors="replace",
                                    timeout=15,
                                    cwd=str(fp.parent),
                                    env=env,
                                )
                                help_checked += 1
                                if proc.returncode != 0:
                                    snippet = (proc.stderr or proc.stdout).strip().splitlines()[:3]
                                    leak_errors.append(
                                        f"{rel}: --help exited {proc.returncode}: {' | '.join(snippet)}"
                                    )
                            except subprocess.TimeoutExpired:
                                leak_errors.append(f"{rel}: --help timed out (>15s)")
                            except OSError as exc:
                                leak_errors.append(f"{rel}: --help failed to spawn: {exc}")

    return leak_errors, size_errors, compiled_count, help_checked


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate the 10-module skills-for-the-loop library.")
    parser.add_argument(
        "--repo",
        type=Path,
        default=Path(__file__).resolve().parent.parent,
        help="Path to skills-for-the-loop repository root (default: parent of scripts/).",
    )
    parser.add_argument(
        "--skip-help",
        action="store_true",
        help="Skip running --help smoke tests on CLI scripts.",
    )
    args = parser.parse_args()
    repo = args.repo.resolve()

    total_skills = 0
    skill_errors: list[str] = []
    module_counts: dict[str, int] = {}
    seen_names: dict[str, str] = {}

    for mod in MODULES:
        mod_dir = repo / mod
        count = 0
        if mod_dir.is_dir():
            for child in sorted(mod_dir.iterdir()):
                if not child.is_dir() or child.name.startswith(".") or child.name == "__pycache__":
                    continue
                if (child / "SKILL.md").exists():
                    count += 1
                    total_skills += 1
                    rel = f"{mod}/{child.name}"
                    if child.name in seen_names:
                        skill_errors.append(
                            f"{rel}: duplicate skill name also found in {seen_names[child.name]}"
                        )
                    else:
                        seen_names[child.name] = rel
                    for err in validate_skill_md(child):
                        skill_errors.append(f"{rel}: {err}")
        module_counts[mod] = count

    code_errors, size_errors, compiled_count, help_checked = scan_leaks_and_sizes(
        repo, skip_help_check=args.skip_help
    )

    print("=== Module Summary ===")
    for mod in MODULES:
        print(f"  {mod:<16} {module_counts[mod]:>2} skills")
    print(f"  {'TOTAL':<16} {total_skills:>2} skills")
    print(f"  py_compile OK: {compiled_count} | --help OK/checked: {help_checked}")

    all_errors = skill_errors + code_errors + size_errors
    if all_errors:
        print(f"\nFAIL ({len(all_errors)} issue(s)):")
        for e in all_errors:
            print(f"  - {e}")
        return 1

    print("\nPASS: 0 validation issues, 0 leaks, 0 oversized files.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
