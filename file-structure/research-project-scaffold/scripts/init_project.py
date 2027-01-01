#!/usr/bin/env python3
"""Scaffold a clean research project directory in minimal, competition, or paper profile."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile

PROFILES: dict[str, list[str]] = {
    "minimal": [
        "src",
        "configs",
        "data/raw",
        "data/processed",
        "runs",
        "notes",
    ],
    "competition": [
        "src/features",
        "src/models",
        "src/eval",
        "configs",
        "data/raw",
        "data/processed",
        "experiments",
        "runs",
        "submissions/local",
        "submissions/official",
        "handoffs",
        "notes",
        "docs/solutions",
    ],
    "paper": [
        "src",
        "configs",
        "data/raw",
        "data/processed",
        "experiments",
        "runs",
        "notebooks",
        "figures",
        "tables",
        "paper/sections",
        "paper/refs",
        "repro",
        "notes",
        "docs/solutions",
    ],
}

GITIGNORE_TEMPLATE = """# Raw & derived data
data/raw/*
data/processed/*
!data/raw/.gitkeep
!data/processed/.gitkeep
*.h5
*.h5ad
*.parquet
*.feather
*.npy
*.npz
*.csv.gz
*.tsv.gz
*.zip
*.tar
*.tar.gz
*.tgz

# Model weights & checkpoints
*.pt
*.pth
*.ckpt
*.safetensors
*.onnx
*.bin
*.pkl
*.joblib

# Runs, logs & experiment trackers
runs/*
!runs/.gitkeep
wandb/
mlruns/
lightning_logs/
tensorboard/
*.log

# Caches, environments & local secrets
__pycache__/
*.py[cod]
.pytest_cache/
.mypy_cache/
.ruff_cache/
.ipynb_checkpoints/
.venv/
venv/
.env
.env.*
.DS_Store
Thumbs.db
"""

AGENTS_TEMPLATES: dict[str, str] = {
    "minimal": """# AGENTS.md — {name}

Keep this file under 100 lines. Put volatile status and timestamps in `CURRENT.md`.

## Layout
- `src/`: reusable code only (no raw data dumps).
- `configs/`: versioned experiment configs.
- `data/raw/`: read-only raw inputs (ignored by Git).
- `data/processed/`: reproducible derived datasets (ignored by Git).
- `runs/`: training outputs and logs (ignored by Git).
- `notes/`: short dated memos and decision links.

## Working Rules
- Treat raw inputs as immutable; write derived artifacts to `data/processed/` or `runs/`.
- Pin seeds, config path, and command receipt for every reported metric.
- Never commit raw data, weights, caches, secrets, or machine-specific paths.
- Keep one accountable owner per shared output directory or ledger.
- Run `<TEST_CMD>` before reporting code changes complete.
""",
    "competition": """# AGENTS.md — {name}

Keep this file under 100 lines. Put volatile status, scores, and deadlines in `CURRENT.md`.

## Layout
- `src/features/`, `src/models/`, `src/eval/`: modular pipeline code.
- `configs/`: frozen YAML/JSON experiment specs.
- `data/raw/`, `data/processed/`: raw (read-only) and derived data (Git-ignored).
- `experiments/`: append-only experiment notes and lineage ledger.
- `runs/`: checkpoints and logs (Git-ignored).
- `submissions/local/`: local dry-run artifacts.
- `submissions/official/`: official upload receipts and hashes (never overwrite).
- `handoffs/`: bounded 1-page session handoffs with live SHA-256.
- `docs/solutions/`: atomic knowledge cards for bugs and negative results.

## Working Rules
- Never compare or subtract metrics across `local`, `official`, and `external` scopes.
- Separate candidate generation, local evaluation, and official upload approval.
- Record every submission attempt with exact file digest and platform receipt.
- Never commit raw data, weights, caches, secrets, or machine-specific paths.
- Assign one writer/closer per shared ledger or experiment ID.
- Run `<TEST_CMD>` and `<EVAL_CMD>` before handing off a change.
""",
    "paper": """# AGENTS.md — {name}

Keep this file under 100 lines. Put volatile drafting status and deadlines in `CURRENT.md`.

## Layout
- `src/`, `configs/`: reproducible training and analysis code/configs.
- `data/raw/`, `data/processed/`: raw (read-only) and derived data (Git-ignored).
- `experiments/`: append-only run metadata and lineage ledger.
- `runs/`: checkpoints and logs (Git-ignored).
- `notebooks/`: exploratory notebooks (export final logic into `src/`).
- `figures/`, `tables/`: generated outputs tied to scripts and run IDs.
- `paper/sections/`, `paper/refs/`: manuscript source and bibliography.
- `repro/`: exact reproduction scripts and environment locks.
- `docs/solutions/`: atomic cards for bugs, reversals, and failed ablations.

## Working Rules
- Every claim, table cell, and figure must trace to a script, config, and run ID.
- Do not overwrite raw outputs; keep negative and null ablations recorded.
- Never commit raw data, weights, caches, secrets, or machine-specific paths.
- Separate exploratory notes in `notes/` from verified results in `repro/`.
- Run `<TEST_CMD>` before committing pipeline or plotting scripts.
""",
}

README_TEMPLATE = """# {name}

Profile: `{profile}`

## Placement Conventions
- Raw data (read-only, Git-ignored): `data/raw/` (or external `<DATA_DIR>`)
- Run logs & checkpoints (Git-ignored): `runs/`
- Stable agent rules: `AGENTS.md` (< 100 lines)
- Volatile status: `CURRENT.md`

## Quick Start
1. Place or symlink datasets outside Git (`<DATA_DIR>` -> `data/raw/`).
2. Copy configs into `configs/` and run `<MODEL_CMD>`.
3. Record verified outcomes and move dynamic progress into `CURRENT.md`.
"""

CURRENT_TEMPLATE = """# CURRENT.md

Volatile working state (safe to overwrite). Do not copy this into `AGENTS.md`.

- Active focus: <task>
- Owner: <owner>
- Latest verified run: <run_id or none>
- Next single action: <command or check>
"""


def scaffold(target: Path, profile: str, name: str, dry_run: bool = False, force: bool = False) -> dict:
    if profile not in PROFILES:
        raise ValueError(f"Unknown profile '{profile}', expected one of {sorted(PROFILES)}")
    dirs = PROFILES[profile]
    files = {
        ".gitignore": GITIGNORE_TEMPLATE,
        "AGENTS.md": AGENTS_TEMPLATES[profile].format(name=name),
        "README.md": README_TEMPLATE.format(name=name, profile=profile),
        "CURRENT.md": CURRENT_TEMPLATE,
    }
    agents_lines = len(files["AGENTS.md"].splitlines())
    if agents_lines >= 100:
        raise ValueError(f"AGENTS.md template exceeded 100 lines ({agents_lines})")

    created_dirs: list[str] = []
    created_files: list[str] = []
    skipped_files: list[str] = []

    if not dry_run:
        target.mkdir(parents=True, exist_ok=True)
    for rel_dir in dirs:
        dpath = target / rel_dir
        if not dpath.exists():
            created_dirs.append(rel_dir)
            if not dry_run:
                dpath.mkdir(parents=True, exist_ok=True)
        keep = dpath / ".gitkeep"
        if not keep.exists():
            if not dry_run:
                keep.write_bytes(b"")

    for rel_file, content in files.items():
        fpath = target / rel_file
        if fpath.exists() and not force:
            skipped_files.append(rel_file)
            continue
        created_files.append(rel_file)
        if not dry_run:
            fpath.write_bytes(content.encode("utf-8"))

    return {
        "target": str(target),
        "profile": profile,
        "dry_run": dry_run,
        "agents_lines": agents_lines,
        "created_dirs": created_dirs,
        "created_files": created_files,
        "skipped_files": skipped_files,
    }


def run_demo(target: Path | None, profile: str) -> int:
    with tempfile.TemporaryDirectory(prefix="scaffold_demo_") as tmp:
        dest = target.resolve() if target else Path(tmp) / f"demo-{profile}"
        res = scaffold(dest, profile=profile, name=f"demo-{profile}", dry_run=False, force=True)
        agents_text = (dest / "AGENTS.md").read_text(encoding="utf-8")
        gitignore_text = (dest / ".gitignore").read_text(encoding="utf-8")
        checks = {
            "agents_under_100_lines": len(agents_text.splitlines()) < 100,
            "gitignore_excludes_data_raw": "data/raw/*" in gitignore_text,
            "gitignore_excludes_weights": "*.pt" in gitignore_text and "*.safetensors" in gitignore_text,
            "gitignore_excludes_logs": "runs/*" in gitignore_text and "*.log" in gitignore_text,
        }
        print(json.dumps({"demo": True, "scaffold": res, "checks": checks}, ensure_ascii=False, indent=2))
        return 0 if all(checks.values()) else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, help="Project directory to scaffold")
    parser.add_argument("--profile", choices=sorted(PROFILES), default="minimal", help="Directory profile")
    parser.add_argument("--name", default="<PROJECT_NAME>", help="Project name for templates")
    parser.add_argument("--dry-run", action="store_true", help="Report planned directories/files without writing")
    parser.add_argument("--force", action="store_true", help="Overwrite existing template files")
    parser.add_argument("--demo", action="store_true", help="Scaffold and verify a demo project in a temp dir")
    args = parser.parse_args()

    try:
        if args.demo:
            return run_demo(args.target, args.profile)
        if not args.target:
            parser.error("Provide --target <DIR> or --demo")
        res = scaffold(args.target.resolve(), profile=args.profile, name=args.name, dry_run=args.dry_run, force=args.force)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
