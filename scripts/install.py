#!/usr/bin/env python3
"""Install selected skills or modules from skills-for-the-loop into any project."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import sys
from pathlib import Path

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


def extract_summary(skill_md: Path) -> str:
    txt = skill_md.read_text(encoding="utf-8", errors="ignore")
    m = re.match(r"^---\n(.*?)\n---", txt, re.DOTALL)
    if not m:
        return ""
    fm = m.group(1)
    m_desc = re.search(r"^description:\s*(.*)$", fm, re.MULTILINE)
    if not m_desc:
        return ""
    val = m_desc.group(1).strip()
    if val in {">-", "|", ">", "|-"}:
        lines = []
        after = fm[m_desc.end() :].splitlines()
        for line in after:
            if line.startswith("  ") or line.startswith("\t"):
                lines.append(line.strip())
            elif line.strip() == "":
                continue
            else:
                break
        val = " ".join(lines)
    val = val.strip().strip('"').strip("'")
    if len(val) > 72:
        val = val[:69] + "..."
    return val


def discover_skills(repo: Path) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for mod in MODULES:
        mod_dir = repo / mod
        if not mod_dir.is_dir():
            continue
        for child in sorted(mod_dir.iterdir()):
            if child.is_dir() and (child / "SKILL.md").exists():
                found.append(
                    {
                        "module": mod,
                        "name": child.name,
                        "path": str(child),
                        "summary": extract_summary(child / "SKILL.md"),
                    }
                )
    return found


def print_list(skills: list[dict[str, str]]) -> None:
    by_mod: dict[str, list[dict[str, str]]] = {m: [] for m in MODULES}
    for s in skills:
        by_mod[s["module"]].append(s)
    print(f"skills-for-the-loop ({len(skills)} skills across {len(MODULES)} modules)")
    for mod in MODULES:
        items = by_mod[mod]
        print(f"\n{mod}/ ({len(items)})")
        for i, item in enumerate(items):
            branch = "└──" if i == len(items) - 1 else "├──"
            print(f"  {branch} {item['name']}  {item['summary']}")


def ignore_junk(_directory: str, names: list[str]) -> set[str]:
    return {n for n in names if n in {"__pycache__", ".pytest_cache", ".git"} or n.endswith(".pyc")}


def install_one(src: Path, dst: Path, mode: str, force: bool) -> str:
    if dst.exists() or dst.is_symlink():
        if not force:
            return f"SKIP (exists): {dst}"
        if dst.is_symlink() or dst.is_file():
            dst.unlink()
        else:
            shutil.rmtree(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    if mode == "symlink":
        os.symlink(src.resolve(), dst, target_is_directory=True)
        return f"LINK: {src.name} -> {dst}"
    shutil.copytree(src, dst, ignore=ignore_junk)
    return f"COPY: {src.name} -> {dst}"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="List or install standalone skills from skills-for-the-loop."
    )
    parser.add_argument("--list", action="store_true", help="List all 10 modules and skills.")
    parser.add_argument(
        "--module",
        action="append",
        default=[],
        help="Install all skills in module (repeatable).",
    )
    parser.add_argument(
        "--skill",
        action="append",
        default=[],
        help="Install specific skill by name (repeatable).",
    )
    parser.add_argument("--all", action="store_true", help="Install every skill in the library.")
    parser.add_argument(
        "--target",
        type=Path,
        default=Path("./.agents/skills"),
        help="Destination skills directory (default: ./.agents/skills).",
    )
    parser.add_argument(
        "--mode",
        choices=["copy", "symlink"],
        default="copy",
        help="Install mode: copy (default) or symlink.",
    )
    parser.add_argument("--force", action="store_true", help="Overwrite existing destination dirs.")
    parser.add_argument("--dry-run", action="store_true", help="Print actions without writing.")
    args = parser.parse_args()

    repo = Path(__file__).resolve().parent.parent
    skills = discover_skills(repo)
    by_name = {s["name"]: s for s in skills}

    if args.list or not (args.module or args.skill or args.all):
        print_list(skills)
        return 0

    selected: list[dict[str, str]] = []
    seen: set[str] = set()

    if args.all:
        for s in skills:
            if s["name"] not in seen:
                selected.append(s)
                seen.add(s["name"])

    for mod in args.module:
        if mod not in MODULES:
            print(f"ERROR: unknown module '{mod}'. Valid: {', '.join(MODULES)}", file=sys.stderr)
            return 2
        for s in skills:
            if s["module"] == mod and s["name"] not in seen:
                selected.append(s)
                seen.add(s["name"])

    for name in args.skill:
        if name not in by_name:
            print(f"ERROR: unknown skill '{name}'. Run with --list to see names.", file=sys.stderr)
            return 2
        if name not in seen:
            selected.append(by_name[name])
            seen.add(name)

    target = args.target.resolve()
    for s in selected:
        src = Path(s["path"])
        dst = target / s["name"]
        if args.dry_run:
            print(f"DRY-RUN {args.mode.upper()}: {s['module']}/{s['name']} -> {dst}")
        else:
            print(install_one(src, dst, args.mode, args.force))

    print(f"Done: {len(selected)} skill(s) processed -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
