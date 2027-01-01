#!/usr/bin/env python3
"""Scan AGENTS.md, CLAUDE.md, RUNBOOK.md, and config files for context bloat and emit a trim plan."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import date
import json
from pathlib import Path
import re
import sys
import tempfile

DEFAULT_DOC_NAMES = ("AGENTS.md", "CLAUDE.md", "RUNBOOK.md")
CONFIG_EXTS = {".toml", ".yaml", ".yml", ".json"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv"}

DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")
TS_RE = re.compile(r"\b20\d{2}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2})?(?:Z|[+-]\d{2}:?\d{2})?\b")
DYNAMIC_RE = re.compile(
    r"(?:\b(?:TODO|FIXME|WIP|ETA|PID|in progress|current status|last updated|as of|currently running|latest score|best score)\b|"
    r"当前状态|目前进度|正在运行|待办|最新成绩|当前最佳|截止时间|暂定运行)",
    re.IGNORECASE,
)
WAIVER_RE = re.compile(
    r"(?:\b(?:waiver|exempt|exemption|bypass|temporary override|temp skip|stale)\b|豁免|临时放行|暂缓检查|临时豁免)",
    re.IGNORECASE,
)
FILLER_RE = re.compile(
    r"(?:\b(?:it is important to note|please keep in mind|as mentioned earlier|in order to ensure that)\b|"
    r"务必牢记|需要注意的是|正如前面提到|为了确保万无一失)",
    re.IGNORECASE,
)
FENCE_RE = re.compile(r"^[ \t]*(`{3,}|~{3,})")


def discover_targets(root: Path, extra_files: list[Path]) -> list[Path]:
    found: dict[Path, Path] = {}
    for p in extra_files:
        rp = p.resolve()
        if rp.is_file():
            found[rp] = rp
    for name in DEFAULT_DOC_NAMES:
        cand = root / name
        if cand.is_file():
            found[cand.resolve()] = cand.resolve()
    for p in sorted(root.iterdir()):
        if p.is_file() and p.suffix.lower() in CONFIG_EXTS and p.stat().st_size <= 2 * 1024 * 1024:
            found[p.resolve()] = p.resolve()
        elif p.is_dir() and p.name == "configs":
            for child in sorted(p.rglob("*")):
                if child.is_file() and child.suffix.lower() in CONFIG_EXTS and child.stat().st_size <= 2 * 1024 * 1024:
                    found[child.resolve()] = child.resolve()
    return sorted(found.values())


def parse_iso_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def scan_file(path: Path, root: Path, max_lines: int, warn_lines: int, max_chars: int, today: date) -> dict:
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        rel = path.name
    raw = path.read_text(encoding="utf-8", errors="replace")
    lines = raw.splitlines()
    line_count = len(lines)
    char_count = len(raw)

    findings: list[dict] = []
    trim_plan = {
        "keep_rules": [],
        "move_to_current": [],
        "move_to_archive": [],
        "condense_in_place": [],
    }

    if line_count > max_lines:
        findings.append({"line": 0, "kind": "line_bloat", "severity": "error", "detail": f"{line_count} lines (> {max_lines})"})
    elif line_count > warn_lines:
        findings.append({"line": 0, "kind": "line_warn", "severity": "warn", "detail": f"{line_count} lines (> {warn_lines})"})

    if char_count > max_chars:
        findings.append({"line": 0, "kind": "char_bloat", "severity": "warn", "detail": f"{char_count} chars (~{char_count // 4} tokens > {max_chars} chars)"})

    bullet_counts: Counter[str] = Counter()
    in_fence = False
    fence_char = ""
    fence_start = 0
    table_run = 0
    para_run = 0
    para_start = 0

    def flush_para(end_line: int) -> None:
        nonlocal para_run, para_start
        if para_run >= 4:
            detail = f"Dense paragraph block ({para_run} lines)"
            findings.append({"line": para_start, "kind": "prose_clutter", "severity": "warn", "detail": detail})
            trim_plan["condense_in_place"].append({"line": para_start, "end_line": end_line, "reason": detail})
        para_run = 0

    for idx, line in enumerate(lines, 1):
        stripped = line.strip()
        fm = FENCE_RE.match(line)
        if fm:
            tok = fm.group(1)
            if not in_fence:
                flush_para(idx - 1)
                in_fence, fence_char, fence_start = True, tok[0], idx
            elif tok[0] == fence_char:
                span = idx - fence_start + 1
                if span >= 35:
                    detail = f"Oversized code block ({span} lines)"
                    findings.append({"line": fence_start, "kind": "oversized_block", "severity": "warn", "detail": detail})
                    trim_plan["condense_in_place"].append({"line": fence_start, "end_line": idx, "reason": detail})
                in_fence = False
            continue
        if in_fence:
            continue

        if stripped.startswith("|") and stripped.endswith("|"):
            table_run += 1
            if table_run == 25:
                detail = "Large inline table (>=25 rows)"
                findings.append({"line": idx - 24, "kind": "oversized_table", "severity": "warn", "detail": detail})
                trim_plan["move_to_archive"].append({"line": idx - 24, "excerpt": stripped[:80], "reason": detail})
        else:
            table_run = 0

        if len(line) > 240:
            findings.append({"line": idx, "kind": "long_line", "severity": "warn", "detail": f"Single line length {len(line)} chars"})
            trim_plan["condense_in_place"].append({"line": idx, "excerpt": stripped[:80], "reason": "single line > 240 chars"})

        if stripped and not stripped.startswith(("#", "-", "*", "|", ">")) and not re.match(r"^\d+\.", stripped):
            if para_run == 0:
                para_start = idx
            para_run += 1
        else:
            flush_para(idx - 1)

        if stripped.startswith(("-", "*")) and len(stripped) > 12:
            bullet_counts[stripped.casefold()] += 1

        # Dynamic status / timestamps / waivers.
        dates = [parse_iso_date(d) for d in DATE_RE.findall(line)]
        valid_dates = [d for d in dates if d is not None]
        has_ts = bool(TS_RE.search(line))
        has_dyn = bool(DYNAMIC_RE.search(line))
        has_waiver = bool(WAIVER_RE.search(line))
        has_filler = bool(FILLER_RE.search(line))

        if has_waiver:
            stale = any(d < today for d in valid_dates)
            kind = "stale_waiver" if stale else "embedded_waiver"
            sev = "error" if stale else "warn"
            detail = f"{'Stale waiver (past date)' if stale else 'Embedded waiver/override'}"
            findings.append({"line": idx, "kind": kind, "severity": sev, "detail": detail, "excerpt": stripped[:100]})
            trim_plan["move_to_archive" if stale else "move_to_current"].append(
                {"line": idx, "excerpt": stripped[:100], "reason": detail}
            )
        elif has_ts or (has_dyn and valid_dates):
            if any(d < today for d in valid_dates) and not has_dyn:
                reason = "Historical timestamped entry"
                findings.append({"line": idx, "kind": "dated_history", "severity": "warn", "detail": reason, "excerpt": stripped[:100]})
                trim_plan["move_to_archive"].append({"line": idx, "excerpt": stripped[:100], "reason": reason})
            else:
                reason = "Embedded dynamic status/timestamp"
                findings.append({"line": idx, "kind": "dynamic_status", "severity": "warn", "detail": reason, "excerpt": stripped[:100]})
                trim_plan["move_to_current"].append({"line": idx, "excerpt": stripped[:100], "reason": reason})
        elif has_dyn:
            reason = "Embedded dynamic status keyword"
            findings.append({"line": idx, "kind": "dynamic_status", "severity": "warn", "detail": reason, "excerpt": stripped[:100]})
            trim_plan["move_to_current"].append({"line": idx, "excerpt": stripped[:100], "reason": reason})
        elif valid_dates and path.name.upper().endswith(".MD"):
            if any(d < today for d in valid_dates):
                reason = "Dated historical reference inside rule doc"
                findings.append({"line": idx, "kind": "dated_history", "severity": "info", "detail": reason, "excerpt": stripped[:100]})
                trim_plan["move_to_archive"].append({"line": idx, "excerpt": stripped[:100], "reason": reason})
        elif stripped.startswith(("## ", "- ")) and len(trim_plan["keep_rules"]) < 5 and path.name.upper().endswith(".MD"):
            if not has_filler and len(stripped) <= 120:
                trim_plan["keep_rules"].append({"line": idx, "excerpt": stripped[:100]})

        if has_filler:
            reason = "Prose filler phrase"
            findings.append({"line": idx, "kind": "prose_clutter", "severity": "info", "detail": reason, "excerpt": stripped[:100]})
            trim_plan["condense_in_place"].append({"line": idx, "excerpt": stripped[:100], "reason": reason})

    flush_para(line_count)
    for bullet, count in bullet_counts.items():
        if count > 1:
            findings.append({"line": 0, "kind": "duplicate_bullet", "severity": "warn", "detail": f"Repeated bullet ({count}x): {bullet[:60]}"})
            trim_plan["condense_in_place"].append({"line": 0, "excerpt": bullet[:60], "reason": f"duplicate bullet ({count}x)"})

    errors = sum(1 for f in findings if f["severity"] == "error")
    warns = sum(1 for f in findings if f["severity"] == "warn")
    return {
        "path": rel,
        "lines": line_count,
        "chars": char_count,
        "bloat": line_count > max_lines or errors > 0,
        "errors": errors,
        "warnings": warns,
        "findings": findings,
        "trim_plan": trim_plan,
    }


def render_markdown(report: dict) -> str:
    lines = [
        f"# Context Bloat Audit ({'BLOAT DETECTED' if report['has_bloat'] else 'OK'})",
        f"- Root: `{report['root']}` | Reference date: `{report['today']}` | Limit: `{report['max_lines']}` lines",
        f"- Files scanned: {len(report['files'])} | Errors: {report['total_errors']} | Warnings: {report['total_warnings']}",
    ]
    for item in report["files"]:
        lines += [
            "",
            f"## `{item['path']}` — {item['lines']} lines / {item['chars']} chars ({item['errors']} err, {item['warnings']} warn)",
        ]
        tp = item["trim_plan"]
        for bucket, label in (
            ("keep_rules", "Keep in rule doc"),
            ("move_to_current", "Move to CURRENT.md"),
            ("move_to_archive", "Move to docs/archive/"),
            ("condense_in_place", "Condense in place"),
        ):
            entries = tp[bucket]
            lines.append(f"- **{label}** ({len(entries)})")
            for e in entries[:5]:
                loc = f"L{e['line']}" if e.get("line") else "file"
                text = e.get("excerpt") or e.get("reason", "")
                lines.append(f"  - {loc}: {text}")
            if len(entries) > 5:
                lines.append(f"  - ... +{len(entries) - 5} more")
    return "\n".join(lines) + "\n"


def run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="context_trim_demo_") as tmp:
        root = Path(tmp)
        agents_lines = [
            "# AGENTS.md",
            "",
            "## Stable Rules",
            "- Keep raw data outside Git.",
            "- Never mix local and official metrics.",
            "",
            "## Status Dump (bad example)",
            "- 当前状态: 2027-01-01 03:30 +08:00 正在运行实验 sweep_v2, latest score 0.812",
            "- Waiver: exempt lint check until 2026-10-01 for quick patch",
            "- 2026-11-15 completed migration note and archived log summary",
            "",
            "It is important to note that prose clutter makes every session pay extra tokens.",
            "This extra paragraph line explains background context that belongs elsewhere.",
            "Another paragraph line repeats intent without giving an actionable command.",
            "A fourth paragraph line pushes this into a dense prose block for detection.",
        ]
        agents_lines += [f"- Filler rule line {i} repeated? no, bloat padding." for i in range(1, 150)]
        (root / "AGENTS.md").write_bytes(("\n".join(agents_lines) + "\n").encode("utf-8"))
        (root / "CLAUDE.md").write_bytes(b"# CLAUDE.md\nFollow AGENTS.md.\n")
        (root / "config.yaml").write_bytes(b"seed: 42\n# TODO: remove temp override 2026-09-01\n")

        today = date(2027, 1, 1)
        targets = discover_targets(root, [])
        results = [scan_file(t, root, max_lines=150, warn_lines=100, max_chars=6000, today=today) for t in targets]
        agents_res = next(r for r in results if r["path"] == "AGENTS.md")
        tp = agents_res["trim_plan"]
        checks = {
            "line_bloat_detected": agents_res["lines"] > 150 and agents_res["bloat"],
            "stale_waiver_detected": any(f["kind"] == "stale_waiver" for f in agents_res["findings"]),
            "move_to_current_nonempty": len(tp["move_to_current"]) > 0,
            "move_to_archive_nonempty": len(tp["move_to_archive"]) > 0,
            "condense_nonempty": len(tp["condense_in_place"]) > 0,
        }
        report = {
            "demo": True,
            "root": str(root),
            "today": today.isoformat(),
            "max_lines": 150,
            "has_bloat": any(r["bloat"] for r in results),
            "total_errors": sum(r["errors"] for r in results),
            "total_warnings": sum(r["warnings"] for r in results),
            "checks": checks,
            "files": results,
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if all(checks.values()) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dir", type=Path, default=Path.cwd(), help="Workspace directory to scan")
    parser.add_argument("--files", nargs="*", type=Path, default=[], help="Extra explicit files to scan")
    parser.add_argument("--max-lines", type=int, default=150, help="Error threshold for line count (default: 150)")
    parser.add_argument("--warn-lines", type=int, default=100, help="Warning threshold for line count (default: 100)")
    parser.add_argument("--max-chars", type=int, default=6000, help="Warning threshold for char count (default: 6000)")
    parser.add_argument("--today", help="Reference date YYYY-MM-DD for stale-waiver detection (default: today)")
    parser.add_argument("--json", action="store_true", help="Emit JSON output")
    parser.add_argument("--out", type=Path, help="Optional file path to write report")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero if bloat or errors are detected")
    parser.add_argument("--demo", action="store_true", help="Run synthetic bloat scan demo in a temp directory")
    args = parser.parse_args()

    try:
        if args.demo:
            return run_demo()
        today = parse_iso_date(args.today) if args.today else date.today()
        if today is None:
            raise ValueError(f"Invalid --today date: {args.today}")
        root = args.dir.resolve()
        targets = discover_targets(root, args.files)
        results = [scan_file(t, root, args.max_lines, args.warn_lines, args.max_chars, today) for t in targets]
        report = {
            "root": str(root),
            "today": today.isoformat(),
            "max_lines": args.max_lines,
            "has_bloat": any(r["bloat"] for r in results),
            "total_errors": sum(r["errors"] for r in results),
            "total_warnings": sum(r["warnings"] for r in results),
            "files": results,
        }
        rendered = json.dumps(report, ensure_ascii=False, indent=2) + "\n" if args.json else render_markdown(report)
        if args.out:
            args.out.resolve().parent.mkdir(parents=True, exist_ok=True)
            args.out.resolve().write_bytes(rendered.encode("utf-8"))
        print(rendered, end="")
        return 1 if (args.strict and report["has_bloat"]) else 0
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
