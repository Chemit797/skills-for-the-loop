#!/usr/bin/env python3
"""Read-only repository onboarding scanner.

Maps directory layout, Python/CLI entrypoints, dependency manifests,
duplicate basenames, likely archive/dead scripts, and static safety cautions
without importing or executing target code.
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

DEFAULT_SKIP_DIRS = {
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "env",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".tox",
    "dist",
    "build",
    ".eggs",
    ".idea",
    ".vscode",
}

ARCHIVE_DIR_NAMES = {
    "archive",
    "archived",
    "old",
    "backup",
    "backups",
    "deprecated",
    "legacy",
    "tmp",
    "temp",
    "unused",
    "bak",
    "scrap",
    "obsolete",
}

ARCHIVE_FILE_RE = re.compile(
    r"(?:_old|_bak|_backup|_deprecated|_legacy|_copy|_tmp|^old_|^tmp_|^bak_|^copy_of_|\.\d{8}\.)",
    re.IGNORECASE,
)

MANIFEST_EXACT = {
    "pyproject.toml",
    "setup.py",
    "setup.cfg",
    "pipfile",
    "pipfile.lock",
    "poetry.lock",
    "uv.lock",
    "makefile",
    "gnumakefile",
    "dockerfile",
    "package.json",
    "cargo.toml",
    "cmakelists.txt",
}

MANIFEST_RE = re.compile(
    r"^(?:requirements[\w.-]*\.txt|environment[\w.-]*\.ya?ml|docker-compose[\w.-]*\.ya?ml|readme[\w.-]*)$",
    re.IGNORECASE,
)

MAKE_TARGET_RE = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)\s*:(?!=)")
PYPROJECT_SCRIPT_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)\s*=\s*['\"]([^'\"]+)['\"]")

SAFETY_PATTERNS = [
    ("shell_true", re.compile(r"shell\s*=\s*True")),
    ("destructive_delete", re.compile(r"(?:shutil\.rmtree|os\.remove|os\.unlink|rm\s+-rf)")),
    ("network_download", re.compile(r"(?:urllib\.request|requests\.(?:get|post)|httpx\.|curl\s+|wget\s+)")),
    ("dynamic_exec", re.compile(r"\b(?:eval|exec)\s*\(")),
]


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_scan_", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _parse_pyproject_scripts(path: Path) -> list[dict[str, str]]:
    text = path.read_text(encoding="utf-8", errors="replace")
    scripts: list[dict[str, str]] = []
    try:
        import tomllib  # type: ignore[import-not-found]

        data = tomllib.loads(text)
        proj_scripts = data.get("project", {}).get("scripts", {})
        if isinstance(proj_scripts, dict):
            for name, target in proj_scripts.items():
                scripts.append({"name": str(name), "target": str(target), "source": "project.scripts"})
        poetry_scripts = data.get("tool", {}).get("poetry", {}).get("scripts", {})
        if isinstance(poetry_scripts, dict):
            for name, target in poetry_scripts.items():
                scripts.append({"name": str(name), "target": str(target), "source": "tool.poetry.scripts"})
        return scripts
    except Exception:
        # Lightweight fallback for Python 3.10 or partially malformed TOML
        section = ""
        for raw_line in text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("[") and line.endswith("]"):
                section = line[1:-1].strip()
                continue
            if section in {"project.scripts", "tool.poetry.scripts"}:
                m = PYPROJECT_SCRIPT_RE.match(line)
                if m:
                    scripts.append({"name": m.group(1), "target": m.group(2), "source": section})
        return scripts


def _parse_makefile_targets(path: Path) -> list[str]:
    targets: list[str] = []
    seen: set[str] = set()
    for raw_line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if raw_line.startswith(("\t", " ", "#")):
            continue
        m = MAKE_TARGET_RE.match(raw_line)
        if m:
            name = m.group(1)
            if name not in seen and not name.startswith("."):
                seen.add(name)
                targets.append(name)
    return targets


def _analyze_python_ast(path: Path, rel: str) -> dict[str, Any]:
    text = path.read_text(encoding="utf-8", errors="replace")
    signals: set[str] = set()
    imports: set[str] = set()
    parse_error: str | None = None

    try:
        tree = ast.parse(text, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    imports.add(alias.name.split(".")[0])
            elif isinstance(node, ast.ImportFrom) and node.module:
                imports.add(node.module.split(".")[0])
            elif isinstance(node, ast.If):
                test = node.test
                if (
                    isinstance(test, ast.Compare)
                    and isinstance(test.left, ast.Name)
                    and test.left.id == "__name__"
                    and len(test.comparators) == 1
                    and isinstance(test.comparators[0], ast.Constant)
                    and test.comparators[0].value == "__main__"
                ):
                    signals.add("__main__")
            elif isinstance(node, ast.Attribute):
                if node.attr == "ArgumentParser":
                    signals.add("argparse")
                elif node.attr == "Typer":
                    signals.add("typer")
                elif node.attr in {"command", "group"} and isinstance(node.value, ast.Name) and node.value.id == "click":
                    signals.add("click")
                elif node.attr == "argv" and isinstance(node.value, ast.Name) and node.value.id == "sys":
                    signals.add("sys.argv")
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    if node.func.id == "ArgumentParser":
                        signals.add("argparse")
                    elif node.func.id == "Typer":
                        signals.add("typer")
                elif (
                    isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "fire"
                    and node.func.attr == "Fire"
                ):
                    signals.add("fire")
    except SyntaxError as exc:
        parse_error = f"SyntaxError line {exc.lineno}: {exc.msg}"

    for lib in ("argparse", "click", "typer", "fire"):
        if lib in imports and lib in {"click", "typer", "fire"}:
            signals.add(lib)

    safety: list[str] = []
    for label, pattern in SAFETY_PATTERNS:
        if pattern.search(text):
            safety.append(label)

    return {
        "signals": sorted(signals),
        "safety_flags": sorted(safety),
        "parse_error": parse_error,
    }


def _is_archive_candidate(rel_parts: tuple[str, ...], filename: str) -> str | None:
    for part in rel_parts[:-1]:
        if part.lower() in ARCHIVE_DIR_NAMES:
            return f"archive_dir:{part}"
    if filename.lower().endswith((".bak", ".orig", ".old")):
        return "backup_extension"
    if ARCHIVE_FILE_RE.search(filename):
        return "backup_or_old_name"
    return None


def scan_repository(
    root: Path,
    max_depth: int = 4,
    max_files: int = 2000,
    include_hidden: bool = False,
) -> dict[str, Any]:
    root = root.resolve()
    layout_counts: dict[str, int] = defaultdict(int)
    top_level: list[str] = []
    manifests: list[dict[str, Any]] = []
    entrypoints: list[dict[str, Any]] = []
    makefile_targets: dict[str, list[str]] = {}
    likely_archive: list[dict[str, str]] = []
    safety_flags: list[dict[str, Any]] = []
    basename_map: dict[str, list[str]] = defaultdict(list)

    file_count = 0
    truncated = False

    for item in sorted(root.iterdir(), key=lambda p: p.name.lower()):
        if not include_hidden and item.name.startswith("."):
            continue
        if item.name in DEFAULT_SKIP_DIRS:
            continue
        suffix = "/" if item.is_dir() else ""
        top_level.append(item.name + suffix)

    for dirpath, dirnames, filenames in os.walk(root):
        rel_dir = Path(dirpath).relative_to(root)
        depth = 0 if rel_dir == Path(".") else len(rel_dir.parts)

        filtered_dirs = []
        for d in sorted(dirnames):
            if d in DEFAULT_SKIP_DIRS:
                continue
            if not include_hidden and d.startswith("."):
                continue
            if depth >= max_depth:
                continue
            filtered_dirs.append(d)
        dirnames[:] = filtered_dirs

        for fname in sorted(filenames):
            if not include_hidden and fname.startswith("."):
                continue
            file_count += 1
            if file_count > max_files:
                truncated = True
                break

            full = Path(dirpath) / fname
            rel_path = full.relative_to(root)
            rel = rel_path.as_posix()
            lower_name = fname.lower()

            bucket = rel_path.parts[0] if len(rel_path.parts) > 1 else "."
            layout_counts[bucket] += 1

            archive_reason = _is_archive_candidate(rel_path.parts, fname)
            if archive_reason:
                likely_archive.append({"path": rel, "reason": archive_reason})

            if fname.endswith((".py", ".sh", ".ps1", ".r", ".R", ".jl")):
                basename_map[fname].append(rel)

            if lower_name in MANIFEST_EXACT or MANIFEST_RE.match(fname):
                entry: dict[str, Any] = {"path": rel, "kind": lower_name}
                if lower_name == "pyproject.toml":
                    scripts = _parse_pyproject_scripts(full)
                    if scripts:
                        entry["scripts"] = scripts
                        for sc in scripts:
                            entrypoints.append(
                                {
                                    "path": rel,
                                    "kind": "pyproject_script",
                                    "name": sc["name"],
                                    "target": sc["target"],
                                    "signals": [sc["source"]],
                                    "in_archive_location": archive_reason is not None,
                                }
                            )
                elif lower_name in {"makefile", "gnumakefile"}:
                    targets = _parse_makefile_targets(full)
                    makefile_targets[rel] = targets
                    entry["targets"] = targets[:40]
                manifests.append(entry)

            if fname.endswith(".py"):
                info = _analyze_python_ast(full, rel)
                if info["signals"] or fname == "__main__.py":
                    sigs = list(info["signals"])
                    if fname == "__main__.py" and "__main__.py" not in sigs:
                        sigs.append("__main__.py")
                    entrypoints.append(
                        {
                            "path": rel,
                            "kind": "python",
                            "signals": sigs,
                            "in_archive_location": archive_reason is not None,
                            "parse_error": info["parse_error"],
                        }
                    )
                if info["safety_flags"]:
                    safety_flags.append({"path": rel, "flags": info["safety_flags"]})

        if truncated:
            break

    duplicate_basenames = {
        name: sorted(paths) for name, paths in sorted(basename_map.items()) if len(paths) > 1
    }

    suggested_readonly = [
        "Inspect manifests first (pyproject.toml / requirements*.txt / environment*.yml) before installing anything.",
        "Review safety_flags and any Makefile targets before executing commands.",
        "Resolve duplicate_basenames by always invoking explicit relative paths.",
    ]

    suggested_smoke: list[str] = []
    active_py_entries = [
        e for e in entrypoints if e["kind"] == "python" and not e.get("in_archive_location")
    ]
    for entry in active_py_entries[:5]:
        if any(s in entry["signals"] for s in ("argparse", "click", "typer", "fire")):
            suggested_smoke.append(f"python -X utf8 -B {entry['path']} --help")
        else:
            suggested_smoke.append(f"python -X utf8 -B -m py_compile {entry['path']}")
    if not suggested_smoke:
        suggested_smoke.append("No active CLI entrypoints detected; review top-level scripts and README first.")

    return {
        "root_name": root.name,
        "scanned_files": min(file_count, max_files),
        "truncated": truncated,
        "max_depth": max_depth,
        "layout": {
            "top_level": top_level,
            "file_counts_by_dir": dict(sorted(layout_counts.items())),
        },
        "manifests": manifests,
        "entrypoints": entrypoints,
        "makefile_targets": makefile_targets,
        "duplicate_basenames": duplicate_basenames,
        "likely_archive_or_dead": likely_archive,
        "safety_flags": safety_flags,
        "suggested_readonly_steps": suggested_readonly,
        "suggested_smoke_commands": suggested_smoke,
    }


def format_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Repo Scan: {report['root_name']}",
        "",
        f"- scanned_files: `{report['scanned_files']}` (truncated=`{report['truncated']}`)",
        f"- top_level: {', '.join(f'`{x}`' for x in report['layout']['top_level']) or '(empty)'}",
        "",
        "## Manifests",
    ]
    if report["manifests"]:
        for m in report["manifests"]:
            lines.append(f"- `{m['path']}` ({m['kind']})")
    else:
        lines.append("- (none)")

    lines.extend(["", "## Entrypoints"])
    if report["entrypoints"]:
        for ep in report["entrypoints"]:
            flag = " [ARCHIVE_LOC]" if ep.get("in_archive_location") else ""
            sigs = ", ".join(ep.get("signals", []))
            extra = f" -> `{ep['name']}={ep['target']}`" if ep.get("name") else ""
            lines.append(f"- `{ep['path']}` ({sigs}){extra}{flag}")
    else:
        lines.append("- (none)")

    lines.extend(["", "## Duplicate Basenames"])
    if report["duplicate_basenames"]:
        for name, paths in report["duplicate_basenames"].items():
            lines.append(f"- `{name}`: {', '.join(f'`{p}`' for p in paths)}")
    else:
        lines.append("- (none)")

    lines.extend(["", "## Likely Archive or Dead Scripts"])
    if report["likely_archive_or_dead"]:
        for item in report["likely_archive_or_dead"]:
            lines.append(f"- `{item['path']}` ({item['reason']})")
    else:
        lines.append("- (none)")

    lines.extend(["", "## Static Safety Flags"])
    if report["safety_flags"]:
        for sf in report["safety_flags"]:
            lines.append(f"- `{sf['path']}`: {', '.join(sf['flags'])}")
    else:
        lines.append("- (none)")

    lines.extend(["", "## Suggested Smoke Checks"])
    for cmd in report["suggested_smoke_commands"]:
        lines.append(f"- `{cmd}`")

    return "\n".join(lines) + "\n"


def _run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="scan_demo_") as tmp:
        repo = Path(tmp) / "sample_research_repo"
        (repo / "src").mkdir(parents=True)
        (repo / "archive").mkdir(parents=True)

        (repo / "pyproject.toml").write_text(
            '[project]\nname = "demo-proj"\nversion = "0.1.0"\n\n[project.scripts]\ndemo-run = "src.train:main"\n',
            encoding="utf-8",
            newline="\n",
        )
        (repo / "requirements.txt").write_text("numpy>=1.26\n", encoding="utf-8", newline="\n")
        (repo / "Makefile").write_text(
            ".PHONY: smoke\nsmoke:\n\tpython -m py_compile src/train.py\n",
            encoding="utf-8",
            newline="\n",
        )
        (repo / "src" / "train.py").write_text(
            "import argparse\n\ndef main():\n    p = argparse.ArgumentParser()\n    p.parse_args()\n\nif __name__ == '__main__':\n    main()\n",
            encoding="utf-8",
            newline="\n",
        )
        (repo / "src" / "cli_tool.py").write_text(
            "import typer\napp = typer.Typer()\n",
            encoding="utf-8",
            newline="\n",
        )
        (repo / "archive" / "train.py").write_text(
            "import shutil\nshutil.rmtree('/tmp/nonexistent')\n",
            encoding="utf-8",
            newline="\n",
        )
        (repo / "src" / "eval_old.py").write_text("print('legacy')\n", encoding="utf-8", newline="\n")

        report = scan_repository(repo)
        assert report["makefile_targets"].get("Makefile") == ["smoke"]
        assert "train.py" in report["duplicate_basenames"]
        assert any(item["path"] == "src/eval_old.py" for item in report["likely_archive_or_dead"])
        assert any(item["path"] == "archive/train.py" for item in report["safety_flags"])
        print(json.dumps({"demo": "ok", "report": report}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Read-only static scanner for unfamiliar research/baseline repositories."
    )
    parser.add_argument("root", nargs="?", default=".", help="Repository root directory to scan (default: .)")
    parser.add_argument("--max-depth", type=int, default=4, help="Maximum directory traversal depth (default: 4)")
    parser.add_argument("--max-files", type=int, default=2000, help="Maximum files to inspect (default: 2000)")
    parser.add_argument("--include-hidden", action="store_true", help="Include dotfiles and hidden directories")
    parser.add_argument("--format", choices=("json", "markdown"), default="json", help="Output format")
    parser.add_argument("--output", help="Optional output file path (written atomically with LF)")
    parser.add_argument("--demo", action="store_true", help="Run self-contained synthetic repository demo")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.demo:
        return _run_demo()

    root = Path(args.root)
    if not root.exists() or not root.is_dir():
        print(json.dumps({"error": f"Directory not found: {args.root}"}), file=sys.stderr)
        return 2
    if args.max_depth < 0 or args.max_files < 1:
        print(json.dumps({"error": "--max-depth must be >= 0 and --max-files >= 1"}), file=sys.stderr)
        return 2

    report = scan_repository(
        root=root,
        max_depth=args.max_depth,
        max_files=args.max_files,
        include_hidden=args.include_hidden,
    )
    rendered = format_markdown(report) if args.format == "markdown" else json.dumps(report, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        _atomic_write_text(Path(args.output), rendered)
        print(json.dumps({"status": "ok", "output": str(args.output), "scanned_files": report["scanned_files"]}))
    else:
        sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
