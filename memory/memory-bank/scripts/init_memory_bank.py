#!/usr/bin/env python3
"""Initialize and check a lightweight Markdown Memory Bank (zero database)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile

TEMPLATES: dict[str, str] = {
    "projectBrief.md": """# Project Brief: {project_name}

## Objective
- <one-sentence research or engineering goal>

## Scope
- In scope: <core deliverables, evaluation protocol, constraints>
- Out of scope: <explicit non-goals>

## Primary Metrics & Ground Truth
- Local metric(s): <metric name, direction, split>
- External/official source: <receipt or ledger path, separate from local>

## Key Constraints
- Compute/time budget: <budget>
- Protected assets: <read-only data or frozen baselines>
""",
    "activeContext.md": """# Active Context

## Current Focus
- <single active milestone or hypothesis>

## Recent Verified Changes
- <YYYY-MM-DD>: <verified change + evidence path>

## Open Blockers / Unverified Items
- <item requiring check or human decision>

## Immediate Next Step
- Owner: <owner>
- Action: <single concrete next command or check>
- Done when: <observable exit condition>
""",
    "decisionLog.md": """# Decision Log

Append-only record of material choices. Mark superseded rows rather than deleting them.

| ID | Date | Decision | Authority | Evidence | Status |
| --- | --- | --- | --- | --- | --- |
| D001 | <YYYY-MM-DD> | <short decision statement> | <who approved> | <path or ref> | active |
""",
    "progress.md": """# Progress

## Completed (with evidence)
- [ ] <milestone> — evidence: <path or receipt>

## In Progress
- <task> (owner: <owner>, started: <YYYY-MM-DD>)

## Pending / Queued
- <next milestone>

## Known Issues & Risks
- <risk + mitigation or owner>
""",
    "systemPatterns.md": """# System Patterns

## Repository & Data Layout
- Code: `<src/>`
- Configs: `<configs/>`
- Raw data (read-only, ignored by Git): `<DATA_DIR>`
- Experiment outputs/logs: `<runs/>`

## Reusable Commands
- Test / lint: `<TEST_CMD>`
- Train / run: `<MODEL_CMD>`
- Evaluate: `<EVAL_CMD>`

## Conventions & Hard Rules
- Never mix local, official, and external metrics in the same delta.
- Record every decision with its authority and source artifact.
- Archive solved pitfalls as atomic cards instead of bloating this file.
""",
}

REQUIRED_FILES = tuple(TEMPLATES.keys())


def init_bank(target: Path, project_name: str, force: bool = False) -> dict:
    target.mkdir(parents=True, exist_ok=True)
    created: list[str] = []
    skipped: list[str] = []
    for filename, content in TEMPLATES.items():
        path = target / filename
        if path.exists() and not force:
            skipped.append(filename)
            continue
        rendered = content.format(project_name=project_name)
        path.write_bytes(rendered.encode("utf-8"))
        created.append(filename)
    return {
        "action": "init",
        "target": str(target),
        "created": created,
        "skipped": skipped,
        "files_total": len(REQUIRED_FILES),
    }


def check_bank(target: Path) -> dict:
    missing: list[str] = []
    empty: list[str] = []
    crlf: list[str] = []
    line_counts: dict[str, int] = {}
    for filename in REQUIRED_FILES:
        path = target / filename
        if not path.is_file():
            missing.append(filename)
            continue
        raw = path.read_bytes()
        if b"\r\n" in raw:
            crlf.append(filename)
        text = raw.decode("utf-8")
        if not text.strip():
            empty.append(filename)
        line_counts[filename] = len(text.splitlines())
    ok = not missing and not empty and not crlf
    return {
        "action": "check",
        "target": str(target),
        "ok": ok,
        "missing": missing,
        "empty": empty,
        "crlf": crlf,
        "line_counts": line_counts,
    }


def run_demo(target: Path | None) -> int:
    with tempfile.TemporaryDirectory(prefix="memory_bank_demo_") as tmp:
        dest = target.resolve() if target else Path(tmp) / "memory-bank"
        init_res = init_bank(dest, project_name="demo-research-project", force=True)
        chk_res = check_bank(dest)
        print(json.dumps({"demo": True, "init": init_res, "check": chk_res}, ensure_ascii=False, indent=2))
        return 0 if chk_res["ok"] else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, help="Target directory for the 5 Memory Bank files")
    parser.add_argument("--project-name", default="<PROJECT_NAME>", help="Project title for projectBrief.md")
    parser.add_argument("--force", action="store_true", help="Overwrite existing Memory Bank files")
    parser.add_argument("--check", action="store_true", help="Verify all 5 files exist, are non-empty, and use LF")
    parser.add_argument("--demo", action="store_true", help="Create and verify a demo Memory Bank in a temp dir")
    args = parser.parse_args()

    try:
        if args.demo:
            return run_demo(args.target)
        target = (args.target or Path.cwd() / "memory-bank").resolve()
        if args.check:
            res = check_bank(target)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res["ok"] else 1
        res = init_bank(target, project_name=args.project_name, force=args.force)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
