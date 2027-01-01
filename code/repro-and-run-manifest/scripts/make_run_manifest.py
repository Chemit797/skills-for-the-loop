#!/usr/bin/env python3
"""Create and verify reproducible run manifests binding code, config, env, and I/O digests."""

from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = "1.0.0"
DEFAULT_CODE_EXTS = {
    ".py",
    ".sh",
    ".ps1",
    ".toml",
    ".yaml",
    ".yml",
    ".json",
    ".cfg",
    ".ini",
    ".r",
    ".jl",
    ".sql",
    ".ipynb",
}
DEFAULT_EXCLUDE_DIRS = {
    ".git",
    "__pycache__",
    ".venv",
    "venv",
    "node_modules",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "dist",
    "build",
}


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(chunk_size)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_manifest_", dir=str(path.parent))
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


def _tree_digest(entries: dict[str, dict[str, Any]]) -> str:
    h = hashlib.sha256()
    for rel in sorted(entries):
        rec = entries[rel]
        line = f"{rel}\t{rec['sha256']}\t{rec['size_bytes']}\n"
        h.update(line.encode("utf-8"))
    return h.hexdigest()


def scan_code_tree(
    code_dir: Path,
    include_exts: set[str] | None,
    exclude_dirs: set[str],
    all_files: bool = False,
) -> tuple[dict[str, dict[str, Any]], str]:
    root = code_dir.resolve()
    files: dict[str, dict[str, Any]] = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in exclude_dirs)
        for fname in sorted(filenames):
            full = Path(dirpath) / fname
            if not all_files and include_exts is not None and full.suffix.lower() not in include_exts:
                continue
            rel = full.relative_to(root).as_posix()
            files[rel] = {
                "sha256": _sha256_file(full),
                "size_bytes": full.stat().st_size,
            }
    return files, _tree_digest(files)


def digest_artifact_path(path: Path, base_dir: Path | None = None) -> dict[str, Any]:
    raw = str(path)
    resolved = path if path.is_absolute() else (base_dir / path if base_dir else path)
    if base_dir is not None:
        try:
            key = resolved.resolve().relative_to(base_dir.resolve()).as_posix()
        except ValueError:
            key = path.name
    else:
        key = Path(raw).as_posix()

    if not resolved.exists():
        return {"key": key, "exists": False, "kind": "missing", "sha256": None, "size_bytes": None}
    if resolved.is_file():
        return {
            "key": key,
            "exists": True,
            "kind": "file",
            "sha256": _sha256_file(resolved),
            "size_bytes": resolved.stat().st_size,
        }
    if resolved.is_dir():
        sub: dict[str, dict[str, Any]] = {}
        total_bytes = 0
        for dirpath, dirnames, filenames in os.walk(resolved):
            dirnames[:] = sorted(dirnames)
            for fname in sorted(filenames):
                full = Path(dirpath) / fname
                rel = full.relative_to(resolved).as_posix()
                sz = full.stat().st_size
                total_bytes += sz
                sub[rel] = {"sha256": _sha256_file(full), "size_bytes": sz}
        return {
            "key": key,
            "exists": True,
            "kind": "dir",
            "sha256": _tree_digest(sub),
            "size_bytes": total_bytes,
            "file_count": len(sub),
        }
    return {"key": key, "exists": False, "kind": "other", "sha256": None, "size_bytes": None}


def probe_git(code_dir: Path) -> dict[str, Any]:
    if shutil.which("git") is None:
        return {"in_git_repo": False, "reason": "git_not_installed"}

    def _run(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(code_dir),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=10,
        )

    try:
        top = _run(["rev-parse", "--is-inside-work-tree"])
        if top.returncode != 0 or top.stdout.strip() != "true":
            return {"in_git_repo": False, "reason": "not_a_git_repo"}
        commit = _run(["rev-parse", "HEAD"]).stdout.strip() or None
        branch = _run(["rev-parse", "--abbrev-ref", "HEAD"]).stdout.strip() or None
        status = _run(["status", "--porcelain"])
        lines = [ln for ln in status.stdout.splitlines() if ln.strip()]
        staged = sum(1 for ln in lines if len(ln) >= 2 and ln[0] not in (" ", "?"))
        unstaged = sum(1 for ln in lines if len(ln) >= 2 and ln[1] not in (" ", "?"))
        untracked = sum(1 for ln in lines if ln.startswith("??"))
        diff_stat = _run(["diff", "--stat"]).stdout.strip()
        return {
            "in_git_repo": True,
            "commit": commit,
            "branch": branch,
            "is_dirty": bool(lines),
            "staged_count": staged,
            "unstaged_count": unstaged,
            "untracked_count": untracked,
            "status_sha256": hashlib.sha256(status.stdout.encode("utf-8")).hexdigest(),
            "diff_stat_summary": diff_stat[:1000],
        }
    except Exception as exc:
        return {"in_git_repo": False, "reason": f"git_probe_error:{type(exc).__name__}"}


def collect_environment(packages: list[str]) -> dict[str, Any]:
    pkg_versions: dict[str, str | None] = {}
    for pkg in packages:
        name = pkg.strip()
        if not name:
            continue
        try:
            pkg_versions[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            pkg_versions[name] = None
    return {
        "python_version": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "platform": platform.system(),
        "platform_release": platform.release(),
        "machine": platform.machine(),
        "packages": pkg_versions,
    }


def _parse_kv_list(items: list[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in items:
        if "=" not in item:
            raise ValueError(f"Expected key=value, got: {item}")
        k, v = item.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def create_manifest(
    run_id: str,
    code_dir: Path,
    include_exts: set[str] | None,
    exclude_dirs: set[str],
    all_files: bool,
    configs: list[str],
    seed: str | None,
    command: str | None,
    inputs: list[str],
    outputs: list[str],
    meta_items: list[str],
    packages: list[str],
    no_git: bool,
    base_dir: Path | None,
) -> dict[str, Any]:
    if not code_dir.exists() or not code_dir.is_dir():
        raise FileNotFoundError(f"code_dir not found: {code_dir}")

    code_files, code_tree_sha = scan_code_tree(code_dir, include_exts, exclude_dirs, all_files=all_files)
    config_records: list[dict[str, Any]] = []
    for cfg in configs:
        p = Path(cfg)
        resolved = p if p.is_absolute() else (base_dir / p if base_dir else p)
        if resolved.exists() and resolved.is_file():
            config_records.append(
                {
                    "kind": "file",
                    "key": p.as_posix(),
                    "sha256": _sha256_file(resolved),
                    "size_bytes": resolved.stat().st_size,
                }
            )
        else:
            config_records.append(
                {
                    "kind": "inline",
                    "key": cfg,
                    "sha256": hashlib.sha256(cfg.encode("utf-8")).hexdigest(),
                }
            )

    input_records = [digest_artifact_path(Path(x), base_dir=base_dir) for x in inputs]
    output_records = [digest_artifact_path(Path(x), base_dir=base_dir) for x in outputs]

    return {
        "schema_version": SCHEMA_VERSION,
        "run_id": run_id,
        "created_at_utc": _utc_now(),
        "code_scan": {
            "all_files": all_files,
            "include_exts": sorted(include_exts) if (include_exts and not all_files) else None,
            "exclude_dirs": sorted(exclude_dirs),
            "file_count": len(code_files),
        },
        "code_tree_sha256": code_tree_sha,
        "code_files": code_files,
        "git": {"in_git_repo": False, "reason": "skipped"} if no_git else probe_git(code_dir),
        "environment": collect_environment(packages),
        "seed": seed,
        "command": command,
        "configs": config_records,
        "inputs": input_records,
        "outputs": output_records,
        "meta": _parse_kv_list(meta_items),
    }


def _verify_artifacts(records: list[dict[str, Any]], base_dir: Path) -> list[dict[str, Any]]:
    drifts: list[dict[str, Any]] = []
    for rec in records:
        key = rec["key"]
        current = digest_artifact_path(Path(key), base_dir=base_dir)
        if rec.get("exists") != current.get("exists") or rec.get("sha256") != current.get("sha256"):
            drifts.append(
                {
                    "key": key,
                    "expected_sha256": rec.get("sha256"),
                    "actual_sha256": current.get("sha256"),
                    "expected_exists": rec.get("exists"),
                    "actual_exists": current.get("exists"),
                }
            )
    return drifts


def verify_manifest(
    manifest: dict[str, Any],
    code_dir: Path,
    base_dir: Path,
    skip_code: bool = False,
    skip_inputs: bool = False,
    skip_outputs: bool = False,
    skip_git: bool = False,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "run_id": manifest.get("run_id"),
        "verified_at_utc": _utc_now(),
        "status": "MATCH",
        "code": {"status": "skipped"},
        "configs": {"status": "MATCH", "drift": []},
        "inputs": {"status": "skipped"},
        "outputs": {"status": "skipped"},
        "git": {"status": "skipped"},
    }
    has_drift = False

    if not skip_code:
        scan_cfg = manifest.get("code_scan", {})
        exts = set(scan_cfg["include_exts"]) if scan_cfg.get("include_exts") else None
        excludes = set(scan_cfg.get("exclude_dirs", DEFAULT_EXCLUDE_DIRS))
        all_files = bool(scan_cfg.get("all_files", False))
        cur_files, cur_tree = scan_code_tree(code_dir, exts, excludes, all_files=all_files)
        expected_files: dict[str, dict[str, Any]] = manifest.get("code_files", {})
        modified = sorted(
            k for k in (set(cur_files) & set(expected_files)) if cur_files[k]["sha256"] != expected_files[k]["sha256"]
        )
        added = sorted(set(cur_files) - set(expected_files))
        deleted = sorted(set(expected_files) - set(cur_files))
        tree_mismatch = cur_tree != manifest.get("code_tree_sha256")
        if tree_mismatch or modified or added or deleted:
            has_drift = True
            report["code"] = {
                "status": "DRIFT",
                "expected_tree_sha256": manifest.get("code_tree_sha256"),
                "actual_tree_sha256": cur_tree,
                "modified": modified,
                "added": added,
                "deleted": deleted,
            }
        else:
            report["code"] = {"status": "MATCH", "tree_sha256": cur_tree, "file_count": len(cur_files)}

    cfg_drift: list[dict[str, Any]] = []
    for cfg in manifest.get("configs", []):
        if cfg.get("kind") != "file":
            continue
        p = Path(cfg["key"])
        resolved = p if p.is_absolute() else base_dir / p
        actual_sha = _sha256_file(resolved) if resolved.is_file() else None
        if actual_sha != cfg.get("sha256"):
            cfg_drift.append({"key": cfg["key"], "expected_sha256": cfg.get("sha256"), "actual_sha256": actual_sha})
    if cfg_drift:
        has_drift = True
        report["configs"] = {"status": "DRIFT", "drift": cfg_drift}

    if not skip_inputs:
        in_drift = _verify_artifacts(manifest.get("inputs", []), base_dir=base_dir)
        if in_drift:
            has_drift = True
            report["inputs"] = {"status": "DRIFT", "drift": in_drift}
        else:
            report["inputs"] = {"status": "MATCH", "count": len(manifest.get("inputs", []))}

    if not skip_outputs:
        out_drift = _verify_artifacts(manifest.get("outputs", []), base_dir=base_dir)
        if out_drift:
            has_drift = True
            report["outputs"] = {"status": "DRIFT", "drift": out_drift}
        else:
            report["outputs"] = {"status": "MATCH", "count": len(manifest.get("outputs", []))}

    if not skip_git:
        old_git = manifest.get("git", {})
        if old_git.get("in_git_repo"):
            cur_git = probe_git(code_dir)
            commit_changed = cur_git.get("commit") != old_git.get("commit")
            dirty_changed = cur_git.get("status_sha256") != old_git.get("status_sha256")
            if commit_changed or dirty_changed:
                has_drift = True
                report["git"] = {
                    "status": "DRIFT",
                    "expected_commit": old_git.get("commit"),
                    "actual_commit": cur_git.get("commit"),
                    "expected_dirty": old_git.get("is_dirty"),
                    "actual_dirty": cur_git.get("is_dirty"),
                }
            else:
                report["git"] = {"status": "MATCH", "commit": cur_git.get("commit")}
        else:
            report["git"] = {"status": "not_applicable", "reason": old_git.get("reason")}

    if has_drift:
        report["status"] = "DRIFT"
    return report


def _run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="manifest_demo_") as tmp:
        root = Path(tmp)
        code = root / "code"
        (code / "pkg_a").mkdir(parents=True)
        (code / "pkg_b").mkdir(parents=True)
        (root / "data").mkdir()
        (root / "out").mkdir()

        (code / "pkg_a" / "run.py").write_text("VALUE = 1\n", encoding="utf-8", newline="\n")
        (code / "pkg_b" / "run.py").write_text("VALUE = 2\n", encoding="utf-8", newline="\n")
        cfg = root / "config.yaml"
        cfg.write_text("lr: 0.001\n", encoding="utf-8", newline="\n")
        inp = root / "data" / "input.csv"
        inp.write_text("id,x\n1,10\n", encoding="utf-8", newline="\n")
        out = root / "out" / "pred.csv"
        out.write_text("id,y\n1,0.5\n", encoding="utf-8", newline="\n")

        manifest = create_manifest(
            run_id="demo_run_001",
            code_dir=code,
            include_exts=DEFAULT_CODE_EXTS,
            exclude_dirs=DEFAULT_EXCLUDE_DIRS,
            all_files=False,
            configs=["config.yaml"],
            seed="42",
            command="python pkg_a/run.py --config config.yaml",
            inputs=["data/input.csv"],
            outputs=["out/pred.csv"],
            meta_items=["decision_scope=baseline_check"],
            packages=["jsonschema"],
            no_git=True,
            base_dir=root,
        )
        mpath = root / "manifest.json"
        _atomic_write_json(mpath, manifest)

        loaded = json.loads(mpath.read_text(encoding="utf-8"))
        clean = verify_manifest(loaded, code_dir=code, base_dir=root, skip_git=True)
        assert clean["status"] == "MATCH"
        assert "pkg_a/run.py" in loaded["code_files"] and "pkg_b/run.py" in loaded["code_files"]

        (code / "pkg_b" / "run.py").write_text("VALUE = 999\n", encoding="utf-8", newline="\n")
        out.write_text("id,y\n1,0.9\n", encoding="utf-8", newline="\n")
        drifted = verify_manifest(loaded, code_dir=code, base_dir=root, skip_git=True)
        assert drifted["status"] == "DRIFT"
        assert drifted["code"]["modified"] == ["pkg_b/run.py"]
        assert drifted["outputs"]["status"] == "DRIFT"

        print(json.dumps({"demo": "ok", "clean_check": clean, "drift_check": drifted}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bind run artifacts to code-tree SHA-256, git state, config/seed, environment, and I/O digests."
    )
    parser.add_argument("--demo", action="store_true", help="Run synthetic create/verify/drift demo")
    sub = parser.add_subparsers(dest="command")

    p_create = sub.add_parser("create", help="Create a reproducible run manifest JSON")
    p_create.add_argument("--run-id", required=True, help="Unique run identifier")
    p_create.add_argument("--code-dir", default=".", help="Code directory to hash recursively")
    p_create.add_argument("--base-dir", default=".", help="Base directory for relative config/input/output paths")
    p_create.add_argument("--include-ext", help="Comma-separated file extensions (e.g. .py,.yaml)")
    p_create.add_argument("--exclude-dirs", help="Comma-separated directory names to skip")
    p_create.add_argument("--all-files", action="store_true", help="Hash all non-excluded files under --code-dir")
    p_create.add_argument("--config", action="append", default=[], help="Config file path or inline key=val (repeatable)")
    p_create.add_argument("--seed", help="Random seed value")
    p_create.add_argument("--command", dest="run_command", help="Command string recorded verbatim (not executed)")
    p_create.add_argument("--input", action="append", default=[], help="Input file or directory path (repeatable)")
    p_create.add_argument("--output", action="append", default=[], help="Output file or directory path (repeatable)")
    p_create.add_argument("--meta", action="append", default=[], help="Metadata key=value (repeatable)")
    p_create.add_argument("--packages", default="", help="Comma-separated package names to capture versions")
    p_create.add_argument("--no-git", action="store_true", help="Skip git repository probe")
    p_create.add_argument("--manifest-out", required=True, help="Destination JSON path")

    p_verify = sub.add_parser("verify", help="Verify current files against a saved run manifest")
    p_verify.add_argument("--manifest", required=True, help="Path to saved manifest JSON")
    p_verify.add_argument("--code-dir", default=".", help="Code directory to verify")
    p_verify.add_argument("--base-dir", default=".", help="Base directory for relative config/input/output paths")
    p_verify.add_argument("--skip-code", action="store_true", help="Skip code tree check")
    p_verify.add_argument("--skip-inputs", action="store_true", help="Skip input artifact check")
    p_verify.add_argument("--skip-outputs", action="store_true", help="Skip output artifact check")
    p_verify.add_argument("--skip-git", action="store_true", help="Skip git commit/dirty check")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.demo:
        return _run_demo()
    if not args.command:
        parser.print_help()
        return 2

    if args.command == "create":
        exts = (
            {("." + e.strip().lstrip(".")).lower() for e in args.include_ext.split(",") if e.strip()}
            if args.include_ext
            else set(DEFAULT_CODE_EXTS)
        )
        excludes = (
            {d.strip() for d in args.exclude_dirs.split(",") if d.strip()}
            if args.exclude_dirs
            else set(DEFAULT_EXCLUDE_DIRS)
        )
        pkgs = [p.strip() for p in args.packages.split(",") if p.strip()]
        try:
            manifest = create_manifest(
                run_id=args.run_id,
                code_dir=Path(args.code_dir),
                include_exts=exts,
                exclude_dirs=excludes,
                all_files=args.all_files,
                configs=args.config,
                seed=args.seed,
                command=args.run_command,
                inputs=args.input,
                outputs=args.output,
                meta_items=args.meta,
                packages=pkgs,
                no_git=args.no_git,
                base_dir=Path(args.base_dir),
            )
            _atomic_write_json(Path(args.manifest_out), manifest)
        except (FileNotFoundError, ValueError) as exc:
            print(json.dumps({"error": str(exc)}), file=sys.stderr)
            return 2
        print(
            json.dumps(
                {
                    "status": "CREATED",
                    "run_id": manifest["run_id"],
                    "code_tree_sha256": manifest["code_tree_sha256"],
                    "manifest_out": str(args.manifest_out),
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.command == "verify":
        mpath = Path(args.manifest)
        code_dir = Path(args.code_dir)
        if not mpath.is_file() or not code_dir.is_dir():
            print(json.dumps({"error": "manifest file or code_dir not found"}), file=sys.stderr)
            return 2
        try:
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
        except Exception as exc:
            print(json.dumps({"error": f"Invalid manifest JSON: {exc}"}), file=sys.stderr)
            return 2
        report = verify_manifest(
            manifest=manifest,
            code_dir=code_dir,
            base_dir=Path(args.base_dir),
            skip_code=args.skip_code,
            skip_inputs=args.skip_inputs,
            skip_outputs=args.skip_outputs,
            skip_git=args.skip_git,
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["status"] == "MATCH" else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
