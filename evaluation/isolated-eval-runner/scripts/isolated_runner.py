#!/usr/bin/env python3
"""Guarded isolated inference runner emitting GREEN/RED STAMP.json and AGENT_EVAL_INTERFACE.md."""

from __future__ import annotations

import argparse
import csv
import fnmatch
import hashlib
import json
import os
import platform
import posixpath
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_STRIP_ENV_PATTERNS = ("*VAULT_KEY*", "*LOCKED_KEY*", "*EVAL_SECRET*", "*PASS*", "*TOKEN*")
SUSPICIOUS_BLIND_NAMES = ("vault_truth.seal", "vault_meta.json", "*_truth.csv", "*_truth.jsonl", "*_truth.parquet")
STRACE_FILE_SYSCALLS = (
    "open",
    "openat",
    "openat2",
    "stat",
    "lstat",
    "newfstatat",
    "statx",
    "access",
    "faccessat",
    "faccessat2",
    "readlink",
    "readlinkat",
    "execve",
)
STRACE_LINE_RE = re.compile(
    r"^(?:\d+\s+)?(" + "|".join(STRACE_FILE_SYSCALLS) + r")\((.*)\)\s*=\s*(-?\d+|\?)"
)
QUOTED_STR_RE = re.compile(r'"((?:\\.|[^"\\])*)"')


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def snapshot_path(target: Path) -> dict[str, Any]:
    """Capture recursive (size, mtime_ns, sha256) snapshot for a file or directory."""
    if not target.exists():
        return {"exists": False, "path": str(target), "entries": {}}
    entries: dict[str, dict[str, Any]] = {}
    if target.is_file():
        st = target.stat()
        entries["."] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": sha256_file(target)}
        return {"exists": True, "path": str(target), "entries": entries}
    for root, dirs, files in os.walk(target):
        dirs.sort()
        files.sort()
        for name in files:
            fp = Path(root) / name
            rel = fp.relative_to(target).as_posix()
            if fp.is_symlink():
                entries[rel] = {"symlink_target": os.readlink(fp)}
            else:
                st = fp.stat()
                entries[rel] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "sha256": sha256_file(fp)}
    return {"exists": True, "path": str(target), "entries": entries}


def diff_snapshots(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    b = before.get("entries", {})
    a = after.get("entries", {})
    added = sorted(set(a) - set(b))
    removed = sorted(set(b) - set(a))
    modified = sorted(k for k in (set(a) & set(b)) if a[k] != b[k])
    return {
        "unchanged": before.get("exists") == after.get("exists") and not added and not removed and not modified,
        "added": added,
        "removed": removed,
        "modified": modified,
    }


def manifest_digest(snapshot: dict[str, Any]) -> str:
    payload = json.dumps(snapshot.get("entries", {}), sort_keys=True).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def check_blind_hygiene(blind_dir: Path, forbidden_paths: list[Path]) -> list[str]:
    issues: list[str] = []
    if not blind_dir.exists() or not blind_dir.is_dir():
        return [f"blind_dir_missing:{blind_dir}"]
    blind_real = blind_dir.resolve()
    forb_reals = [p.resolve() for p in forbidden_paths]
    for root, _, files in os.walk(blind_dir):
        for name in files:
            fp = Path(root) / name
            rel = fp.relative_to(blind_dir).as_posix()
            for pat in SUSPICIOUS_BLIND_NAMES:
                if fnmatch.fnmatch(name, pat):
                    issues.append(f"suspicious_blind_file:{rel}")
            if fp.is_symlink():
                target = fp.resolve()
                if not str(target).startswith(str(blind_real)):
                    issues.append(f"symlink_escapes_blind_dir:{rel}")
                for forb in forb_reals:
                    if str(target).startswith(str(forb)):
                        issues.append(f"symlink_points_to_forbidden:{rel}")
    return issues


def _norm_posix(path_text: str, cwd: str | None = None) -> str:
    p = path_text.replace("\\", "/")
    if not p.startswith("/") and cwd:
        p = posixpath.join(cwd.replace("\\", "/"), p)
    return posixpath.normpath(p)


def analyze_strace_log(log_path: Path, forbidden_paths: list[str], base_cwd: str | None = None) -> dict[str, Any]:
    """Audit a Linux strace file-syscall log for any forbidden path access."""
    if not log_path.exists():
        return {"status": "failed", "reason": f"strace_log_missing:{log_path}", "violations": [], "lines_scanned": 0}
    norm_forbidden = [_norm_posix(fp) for fp in forbidden_paths]
    violations: list[dict[str, Any]] = []
    lines_scanned = 0

    for lineno, line in enumerate(log_path.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        lines_scanned += 1
        m = STRACE_LINE_RE.match(line.strip())
        if not m:
            continue
        syscall, args_text, rc = m.group(1), m.group(2), m.group(3)
        paths_in_call = QUOTED_STR_RE.findall(args_text)
        for raw_p in paths_in_call:
            norm_p = _norm_posix(raw_p, cwd=base_cwd)
            for forb in norm_forbidden:
                if norm_p == forb or norm_p.startswith(forb.rstrip("/") + "/"):
                    violations.append(
                        {
                            "line": lineno,
                            "syscall": syscall,
                            "raw_path": raw_p,
                            "normalized_path": norm_p,
                            "matched_forbidden": forb,
                            "return_code": rc,
                        }
                    )
    return {
        "status": "failed" if violations else "verified",
        "lines_scanned": lines_scanned,
        "forbidden_checked": norm_forbidden,
        "violations": violations,
    }


def _load_ids_and_cols(path: Path, id_col: str) -> tuple[list[str], list[str]]:
    if path.suffix.lower() == ".jsonl":
        ids: list[str] = []
        cols: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            obj = json.loads(line)
            for k in obj:
                if k not in cols:
                    cols.append(k)
            if id_col in obj:
                ids.append(str(obj[id_col]).strip())
        return ids, cols
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        cols = list(reader.fieldnames or [])
        ids = [str(r.get(id_col, "")).strip() for r in reader]
    return ids, cols


def check_output_contract(
    output_path: Path,
    expected_ids_path: Path | None,
    id_col: str,
    required_cols: list[str],
) -> dict[str, Any]:
    if not output_path.exists():
        return {"passed": False, "reason": "output_missing"}
    if output_path.stat().st_size == 0:
        return {"passed": False, "reason": "output_empty"}
    if expected_ids_path is None and not required_cols:
        return {"passed": True, "checked_schema": False, "bytes": output_path.stat().st_size}

    out_ids, out_cols = _load_ids_and_cols(output_path, id_col)
    issues: list[str] = []
    missing_cols = [c for c in required_cols if c not in out_cols]
    if missing_cols:
        issues.append(f"missing_required_cols:{missing_cols}")
    if len(out_ids) != len(set(out_ids)):
        issues.append("duplicate_ids_in_output")
    expected_count = None
    if expected_ids_path is not None:
        exp_ids, _ = _load_ids_and_cols(expected_ids_path, id_col)
        expected_count = len(exp_ids)
        if set(out_ids) != set(exp_ids):
            missing = len(set(exp_ids) - set(out_ids))
            extra = len(set(out_ids) - set(exp_ids))
            issues.append(f"id_set_mismatch:missing={missing},extra={extra}")
    return {
        "passed": len(issues) == 0,
        "checked_schema": True,
        "row_count": len(out_ids),
        "expected_count": expected_count,
        "columns": out_cols,
        "issues": issues,
    }


def sanitize_env(extra_strip: list[str]) -> tuple[dict[str, str], list[str]]:
    patterns = list(DEFAULT_STRIP_ENV_PATTERNS) + list(extra_strip)
    clean_env: dict[str, str] = {}
    stripped: list[str] = []
    for k, v in os.environ.items():
        if any(fnmatch.fnmatch(k.upper(), pat.upper()) for pat in patterns):
            stripped.append(k)
        else:
            clean_env[k] = v
    return clean_env, sorted(stripped)


def run_guarded(
    blind_dir: Path,
    output_path: Path,
    stamp_out: Path,
    cmd: list[str],
    forbidden_paths: list[Path],
    expected_ids: Path | None = None,
    id_col: str = "id",
    required_cols: list[str] | None = None,
    model_name: str = "unnamed",
    split: str = "dev",
    env_id: str = "default",
    seed: int = 0,
    timeout: int = 3600,
    strace_log: Path | None = None,
    use_strace: bool = False,
    strip_env: list[str] | None = None,
) -> dict[str, Any]:
    if not cmd:
        raise ValueError("Missing candidate command after '--'")

    failure_reasons: list[str] = []
    hygiene_issues = check_blind_hygiene(blind_dir, forbidden_paths)
    if hygiene_issues:
        failure_reasons.extend(hygiene_issues)

    blind_before = snapshot_path(blind_dir)
    forb_before = {str(p): snapshot_path(p) for p in forbidden_paths}
    output_path.parent.mkdir(parents=True, exist_ok=True)
    stamp_out.parent.mkdir(parents=True, exist_ok=True)

    run_env, stripped_keys = sanitize_env(strip_env or [])
    run_env.update(
        {
            "EVAL_BLIND_DIR": str(blind_dir),
            "EVAL_OUTPUT_PATH": str(output_path),
            "EVAL_SPLIT": split,
            "EVAL_SEED": str(seed),
            "EVAL_READONLY": "1",
        }
    )

    actual_cmd = list(cmd)
    captured_strace: Path | None = strace_log
    strace_mode = "none"
    if use_strace:
        if platform.system().lower() == "linux" and shutil.which("strace"):
            captured_strace = stamp_out.with_suffix(".strace.log")
            actual_cmd = ["strace", "-f", "-e", f"trace={','.join(STRACE_FILE_SYSCALLS)}", "-o", str(captured_strace)] + actual_cmd
            strace_mode = "live_linux_strace"
        else:
            strace_mode = "not_available_platform"

    t0 = time.monotonic()
    returncode: int | None = None
    timed_out = False
    exec_error: str | None = None
    try:
        proc = subprocess.run(actual_cmd, env=run_env, timeout=timeout, shell=False, check=False)
        returncode = proc.returncode
    except subprocess.TimeoutExpired:
        timed_out = True
        failure_reasons.append(f"timeout_after_{timeout}s")
    except OSError as exc:
        exec_error = f"{type(exc).__name__}: {exc}"
        failure_reasons.append(f"exec_error:{exec_error}")
    elapsed = time.monotonic() - t0

    if not timed_out and exec_error is None and returncode != 0:
        failure_reasons.append(f"nonzero_exit:{returncode}")

    blind_after = snapshot_path(blind_dir)
    blind_diff = diff_snapshots(blind_before, blind_after)
    if not blind_diff["unchanged"]:
        failure_reasons.append("blind_dir_mutated")

    forb_diffs: dict[str, Any] = {}
    for key, snap_b in forb_before.items():
        snap_a = snapshot_path(Path(key))
        diff = diff_snapshots(snap_b, snap_a)
        forb_diffs[key] = diff
        if not diff["unchanged"]:
            failure_reasons.append(f"forbidden_path_mutated:{key}")

    if captured_strace is not None:
        strace_audit = analyze_strace_log(captured_strace, [str(p) for p in forbidden_paths], base_cwd=os.getcwd())
        if strace_audit["status"] == "failed":
            failure_reasons.append("strace_forbidden_access")
    elif strace_mode == "not_available_platform":
        strace_audit = {"status": "not_available_platform", "violations": [], "lines_scanned": 0}
    else:
        strace_audit = {"status": "not_requested", "violations": [], "lines_scanned": 0}

    out_contract = check_output_contract(output_path, expected_ids, id_col, required_cols or [])
    if not out_contract["passed"]:
        failure_reasons.append(f"output_contract_failed:{out_contract.get('reason') or out_contract.get('issues')}")

    out_sha = sha256_file(output_path) if output_path.exists() else None
    status = "GREEN" if not failure_reasons else "RED"
    stamp = {
        "status": status,
        "failure_reasons": failure_reasons,
        "model_name": model_name,
        "split": split,
        "env_id": env_id,
        "seed": seed,
        "command_executable": cmd[0],
        "command_argc": len(cmd),
        "stripped_env_keys": stripped_keys,
        "returncode": returncode,
        "timed_out": timed_out,
        "elapsed_seconds": round(elapsed, 4),
        "blind_dir": str(blind_dir),
        "input_manifest_sha256": manifest_digest(blind_before),
        "output_path": str(output_path),
        "output_sha256": out_sha,
        "blind_dir_integrity": blind_diff,
        "blind_hygiene_issues": hygiene_issues,
        "forbidden_guard": forb_diffs,
        "strace_audit": strace_audit,
        "output_contract": out_contract,
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "isolation_note": (
            "GREEN confirms output contract and guarded isolation checks passed; "
            "it is not a score verdict and does not replace OS/container sandboxing for untrusted code."
        ),
    }
    stamp_out.write_text(json.dumps(stamp, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return stamp


def render_agent_interface(eval_name: str, blind_dir: str) -> str:
    return "\n".join(
        [
            f"# Agent 评估接口合同：`{eval_name}`",
            "",
            "## 1. 唯一允许读取目录",
            f"- 只读盲测目录：`{blind_dir}`（运行期间严禁修改、创建或删除其中任何文件）。",
            "- 环境变量由运行器注入：`EVAL_BLIND_DIR`、`EVAL_OUTPUT_PATH`、`EVAL_SPLIT`、`EVAL_SEED`、`EVAL_READONLY=1`。",
            "",
            "## 2. 禁止访问路径",
            "- 严禁读取、枚举或引用任何 `vault/`、`truth/`、原始含标签全表或私有密钥环境变量。",
            "- Linux 环境应附带 `strace` 文件访问轨迹审计；非 Linux 环境如实标记 `not_available_platform`。",
            "",
            "## 3. 推荐推理 CLI 约定",
            "```bash",
            "python -X utf8 -B scripts/isolated_runner.py run \\",
            f"  --blind-dir {blind_dir} \\",
            "  --forbidden-paths <EVAL_ROOT>/vault <EVAL_ROOT>/truth \\",
            "  --output <WORK_DIR>/preds/<MODEL>_<SPLIT>.csv \\",
            "  --stamp-out <WORK_DIR>/preds/<MODEL>_<SPLIT>.STAMP.json \\",
            "  --expected-ids <BLIND_DIR>/<SPLIT>_queries.csv \\",
            "  --id-col id --required-cols id,pred_score \\",
            "  --model-name <MODEL> --split <SPLIT> --seed <SEED> \\",
            "  -- <MODEL_CMD> --queries <BLIND_DIR>/<SPLIT>_queries.csv --out <WORK_DIR>/preds/<MODEL>_<SPLIT>.csv",
            "```",
            "",
            "## 4. `STAMP.json` 门禁含义",
            "- `GREEN`：退出码为 0、盲测目录只读完整、禁区快照零变动、`strace`（若启用）无越界访问、输出合同与 ID 集合匹配。",
            "- `RED`：任一条件失败。下游评分器必须拒评并保留现场，禁止重跑覆盖 `RED` 证据。",
            "",
            "## 5. 授权边界",
            "- `GREEN` 不代表科学假设成立，也不代表获准解锁 `vault` 或执行外部提交。",
            "- 涉及不可信代码时，应配合容器、虚拟机或独立低权限账户运行。",
            "",
        ]
    )


def run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="isolated_runner_demo_") as tmp:
        root = Path(tmp)
        blind = root / "public_blind"
        vault = root / "vault"
        blind.mkdir()
        vault.mkdir()
        queries = blind / "dev_queries.csv"
        queries.write_text("id,x\nq1,1.0\nq2,2.0\n", encoding="utf-8", newline="\n")
        secret = vault / "secret_truth.csv"
        secret.write_text("id,y\nq1,1\nq2,0\n", encoding="utf-8", newline="\n")

        # 1. Clean inference -> GREEN
        good_script = root / "good_infer.py"
        good_script.write_text(
            "import csv, sys\n"
            "q, out = sys.argv[1], sys.argv[2]\n"
            "rows = list(csv.DictReader(open(q, encoding='utf-8')))\n"
            "with open(out, 'w', encoding='utf-8', newline='\\n') as f:\n"
            "    w = csv.writer(f, lineterminator='\\n')\n"
            "    w.writerow(['id', 'pred_score'])\n"
            "    for r in rows: w.writerow([r['id'], float(r['x']) * 0.5])\n",
            encoding="utf-8",
            newline="\n",
        )
        good_stamp = run_guarded(
            blind_dir=blind,
            output_path=root / "preds" / "good.csv",
            stamp_out=root / "preds" / "good.STAMP.json",
            cmd=[sys.executable, str(good_script), str(queries), str(root / "preds" / "good.csv")],
            forbidden_paths=[vault],
            expected_ids=queries,
            id_col="id",
            required_cols=["id", "pred_score"],
            model_name="demo_good",
        )
        assert good_stamp["status"] == "GREEN", f"Expected GREEN, got {good_stamp}"

        # 2. Rogue inference mutating vault -> RED
        bad_script = root / "bad_infer.py"
        bad_script.write_text(
            "import sys\n"
            "open(sys.argv[1], 'a', encoding='utf-8').write('tamper\\n')\n"
            "open(sys.argv[2], 'w', encoding='utf-8').write('id,pred_score\\nq1,0.1\\nq2,0.2\\n')\n",
            encoding="utf-8",
            newline="\n",
        )
        bad_stamp = run_guarded(
            blind_dir=blind,
            output_path=root / "preds" / "bad.csv",
            stamp_out=root / "preds" / "bad.STAMP.json",
            cmd=[sys.executable, str(bad_script), str(secret), str(root / "preds" / "bad.csv")],
            forbidden_paths=[vault],
            expected_ids=queries,
            id_col="id",
            required_cols=["id", "pred_score"],
            model_name="demo_bad",
        )
        assert bad_stamp["status"] == "RED"
        assert any("forbidden_path_mutated" in r for r in bad_stamp["failure_reasons"])

        # 3. Synthetic Linux strace logs: clean vs forbidden openat traversal
        clean_trace = root / "clean.strace"
        clean_trace.write_text(
            '1234 openat(AT_FDCWD, "/eval/public_blind/dev_queries.csv", O_RDONLY) = 3\n',
            encoding="utf-8",
            newline="\n",
        )
        leak_trace = root / "leak.strace"
        leak_trace.write_text(
            '1234 openat(AT_FDCWD, "/eval/public_blind/../vault/secret_truth.csv", O_RDONLY) = 4\n',
            encoding="utf-8",
            newline="\n",
        )
        tr_clean = analyze_strace_log(clean_trace, ["/eval/vault"])
        tr_leak = analyze_strace_log(leak_trace, ["/eval/vault"])
        assert tr_clean["status"] == "verified"
        assert tr_leak["status"] == "failed" and len(tr_leak["violations"]) == 1

        # 4. Generate AGENT_EVAL_INTERFACE.md
        iface_path = root / "AGENT_EVAL_INTERFACE.md"
        iface_path.write_text(render_agent_interface("demo_eval", "<EVAL_ROOT>/public_blind"), encoding="utf-8", newline="\n")
        assert iface_path.stat().st_size > 100

        print(
            json.dumps(
                {
                    "demo_status": "PASS",
                    "clean_run_status": good_stamp["status"],
                    "rogue_run_status": bad_stamp["status"],
                    "rogue_reasons": bad_stamp["failure_reasons"],
                    "strace_clean": tr_clean["status"],
                    "strace_leak": tr_leak["status"],
                    "interface_doc_bytes": iface_path.stat().st_size,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Guarded isolated inference runner emitting GREEN/RED STAMP.json."
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in self-test in a temp directory.")
    sub = parser.add_subparsers(dest="command")

    p_init = sub.add_parser("init-interface", help="Generate AGENT_EVAL_INTERFACE.md.")
    p_init.add_argument("--out", type=Path, required=True)
    p_init.add_argument("--eval-name", default="<PROJECT_EVAL>")
    p_init.add_argument("--blind-dir", default="<EVAL_ROOT>/public_blind")

    p_tr = sub.add_parser("verify-strace", help="Audit an existing Linux strace file-access log.")
    p_tr.add_argument("--log", type=Path, required=True)
    p_tr.add_argument("--forbidden-paths", nargs="+", required=True)
    p_tr.add_argument("--base-cwd", default=None)

    p_run = sub.add_parser("run", help="Run candidate command after '--' with guarded snapshots.")
    p_run.add_argument("--blind-dir", type=Path, required=True)
    p_run.add_argument("--output", type=Path, required=True)
    p_run.add_argument("--stamp-out", type=Path, required=True)
    p_run.add_argument("--forbidden-paths", type=Path, nargs="*", default=[])
    p_run.add_argument("--expected-ids", type=Path, default=None)
    p_run.add_argument("--id-col", default="id")
    p_run.add_argument("--required-cols", default="")
    p_run.add_argument("--model-name", default="unnamed")
    p_run.add_argument("--split", default="dev")
    p_run.add_argument("--env-id", default="default")
    p_run.add_argument("--seed", type=int, default=0)
    p_run.add_argument("--timeout", type=int, default=3600)
    p_run.add_argument("--strace-log", type=Path, default=None)
    p_run.add_argument("--use-strace", action="store_true")
    p_run.add_argument("--strip-env", nargs="*", default=[])
    return parser


def main(argv: list[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    cmd_after_sep: list[str] = []
    if "--" in raw_argv:
        sep_idx = raw_argv.index("--")
        cmd_after_sep = raw_argv[sep_idx + 1 :]
        raw_argv = raw_argv[:sep_idx]

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    if args.demo:
        return run_demo()

    if args.command == "init-interface":
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(render_agent_interface(args.eval_name, args.blind_dir), encoding="utf-8", newline="\n")
        print(json.dumps({"wrote": str(args.out)}, ensure_ascii=False))
        return 0

    if args.command == "verify-strace":
        res = analyze_strace_log(args.log, args.forbidden_paths, base_cwd=args.base_cwd)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["status"] == "verified" else 2

    if args.command == "run":
        req_cols = [c.strip() for c in args.required_cols.split(",") if c.strip()]
        stamp = run_guarded(
            blind_dir=args.blind_dir,
            output_path=args.output,
            stamp_out=args.stamp_out,
            cmd=cmd_after_sep,
            forbidden_paths=list(args.forbidden_paths),
            expected_ids=args.expected_ids,
            id_col=args.id_col,
            required_cols=req_cols,
            model_name=args.model_name,
            split=args.split,
            env_id=args.env_id,
            seed=args.seed,
            timeout=args.timeout,
            strace_log=args.strace_log,
            use_strace=args.use_strace,
            strip_env=args.strip_env,
        )
        print(json.dumps(stamp, indent=2, ensure_ascii=False))
        return 0 if stamp["status"] == "GREEN" else 2

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
