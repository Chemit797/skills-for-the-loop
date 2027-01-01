#!/usr/bin/env python3
"""Read-only long-job survivor probe and shard integrity recovery planner.

Never trusts stale cached 'running' text, validates live PID identity safely,
inventories intact vs missing/corrupt shards by size and SHA-256, records explicit
stop_origin, and emits an incremental resume manifest for missing/corrupt shards.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STOP_ORIGINS = (
    "human_stop",
    "agent_stop",
    "resource_wait",
    "expired_auth",
    "dead_controller",
    "crashed",
    "unknown",
)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(dt: datetime | None = None) -> str:
    return (dt or _utc_now()).isoformat().replace("+00:00", "Z")


def _parse_iso_utc(text: str | None) -> datetime | None:
    if not text:
        return None
    normalized = text.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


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
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_recovery_", dir=str(path.parent))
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


def probe_pid(
    pid: int | None,
    expect_argv: str | None = None,
    expect_start_ticks: int | None = None,
) -> dict[str, Any]:
    if pid is None:
        return {
            "pid": None,
            "status": "not_provided",
            "alive": None,
            "probe_method": "none",
            "probe_confidence": "unverifiable",
        }
    if pid <= 0:
        return {
            "pid": pid,
            "status": "invalid_pid",
            "alive": False,
            "probe_method": "validation",
            "probe_confidence": "verified_identity",
        }

    # Linux /proc path (highest identity fidelity when available)
    proc_dir = Path(f"/proc/{pid}")
    if os.name != "nt" and Path("/proc").is_dir():
        if not proc_dir.exists():
            return {
                "pid": pid,
                "status": "not_running",
                "alive": False,
                "probe_method": "linux_proc",
                "probe_confidence": "verified_identity",
            }
        try:
            stat_text = (proc_dir / "stat").read_text(encoding="utf-8", errors="replace")
            rparen = stat_text.rfind(")")
            fields = stat_text[rparen + 2 :].split()
            state = fields[0] if fields else "?"
            start_ticks = int(fields[19]) if len(fields) > 19 else None
            cmdline_raw = (proc_dir / "cmdline").read_bytes()
            cmdline = cmdline_raw.replace(b"\x00", b" ").decode("utf-8", errors="replace").strip()
            if state == "Z":
                return {
                    "pid": pid,
                    "status": "not_running_zombie",
                    "alive": False,
                    "start_ticks": start_ticks,
                    "probe_method": "linux_proc",
                    "probe_confidence": "verified_identity",
                }
            mismatches: list[str] = []
            if expect_start_ticks is not None and start_ticks != expect_start_ticks:
                mismatches.append(f"start_ticks_mismatch:{start_ticks}!={expect_start_ticks}")
            if expect_argv and expect_argv not in cmdline:
                mismatches.append("argv_mismatch")
            if mismatches:
                return {
                    "pid": pid,
                    "status": "pid_reused_mismatch",
                    "alive": False,
                    "start_ticks": start_ticks,
                    "mismatches": mismatches,
                    "probe_method": "linux_proc",
                    "probe_confidence": "verified_identity",
                }
            confidence = (
                "verified_identity"
                if (expect_argv is not None or expect_start_ticks is not None)
                else "pid_alive_unverified_identity"
            )
            return {
                "pid": pid,
                "status": "alive",
                "alive": True,
                "state": state,
                "start_ticks": start_ticks,
                "probe_method": "linux_proc",
                "probe_confidence": confidence,
            }
        except OSError:
            return {
                "pid": pid,
                "status": "unverifiable",
                "alive": None,
                "probe_method": "linux_proc",
                "probe_confidence": "unverifiable",
            }

    # Windows read-only tasklist check
    if os.name == "nt":
        try:
            proc = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
            )
            lines = [ln.strip() for ln in proc.stdout.splitlines() if ln.strip()]
            found = any(f'"{pid}"' in ln for ln in lines)
            if not found:
                return {
                    "pid": pid,
                    "status": "not_running",
                    "alive": False,
                    "probe_method": "windows_tasklist",
                    "probe_confidence": "verified_identity",
                }
            return {
                "pid": pid,
                "status": "alive",
                "alive": True,
                "probe_method": "windows_tasklist",
                "probe_confidence": "pid_alive_unverified_identity",
                "note": "tasklist does not verify start_ticks or full argv; confirm before respawn",
            }
        except Exception as exc:
            return {
                "pid": pid,
                "status": "unverifiable",
                "alive": None,
                "probe_method": "windows_tasklist",
                "probe_confidence": "unverifiable",
                "error": type(exc).__name__,
            }

    # Generic POSIX fallback
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return {
            "pid": pid,
            "status": "not_running",
            "alive": False,
            "probe_method": "posix_kill0",
            "probe_confidence": "verified_identity",
        }
    except PermissionError:
        return {
            "pid": pid,
            "status": "alive_permission_denied",
            "alive": True,
            "probe_method": "posix_kill0",
            "probe_confidence": "pid_alive_unverified_identity",
        }
    return {
        "pid": pid,
        "status": "alive",
        "alive": True,
        "probe_method": "posix_kill0",
        "probe_confidence": "pid_alive_unverified_identity",
    }


def _load_expected_shards(manifest_path: Path) -> tuple[str | None, list[dict[str, Any]]]:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return None, data
    if isinstance(data, dict) and isinstance(data.get("shards"), list):
        return data.get("job_id"), data["shards"]
    raise ValueError("Expected manifest must be a list of shards or a dict with 'shards' list")


def inspect_shards(
    shards: list[dict[str, Any]],
    output_dir: Path | None,
    min_size: int = 1,
    require_sha256: bool = False,
    no_hash: bool = False,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], dict[str, int]]:
    results: list[dict[str, Any]] = []
    preserved: list[dict[str, Any]] = []
    to_rerun: list[dict[str, Any]] = []
    counts: dict[str, int] = {}

    for spec in shards:
        shard_id = str(spec["id"])
        raw_path = Path(spec["path"])
        resolved = raw_path if raw_path.is_absolute() or output_dir is None else output_dir / raw_path
        expected_size = spec.get("expected_size")
        expected_sha = spec.get("expected_sha256")
        shard_min_size = int(spec.get("min_size", min_size))

        rec: dict[str, Any] = {
            "id": shard_id,
            "path": raw_path.as_posix(),
            "expected_size": expected_size,
            "expected_sha256": expected_sha,
            "actual_size": None,
            "actual_sha256": None,
            "status": "unknown",
            "resume_needed": True,
        }

        if not resolved.exists():
            rec["status"] = "missing"
        elif not resolved.is_file():
            rec["status"] = "error"
            rec["reason"] = "not_a_regular_file"
        else:
            try:
                sz = resolved.stat().st_size
                rec["actual_size"] = sz
                if expected_size is not None and sz != int(expected_size):
                    rec["status"] = "corrupt_size"
                    rec["reason"] = f"size_mismatch:{sz}!={expected_size}"
                elif expected_size is None and sz < shard_min_size:
                    rec["status"] = "corrupt_size"
                    rec["reason"] = f"below_min_size:{sz}<{shard_min_size}"
                elif no_hash:
                    rec["status"] = "size_only_unhashed"
                    rec["resume_needed"] = False
                else:
                    actual_sha = _sha256_file(resolved)
                    rec["actual_sha256"] = actual_sha
                    if expected_sha:
                        if actual_sha.lower() == str(expected_sha).lower():
                            rec["status"] = "intact"
                            rec["resume_needed"] = False
                        else:
                            rec["status"] = "corrupt_sha256"
                            rec["reason"] = "sha256_mismatch"
                    elif require_sha256:
                        rec["status"] = "corrupt_sha256"
                        rec["reason"] = "missing_expected_sha256"
                    else:
                        rec["status"] = "intact_no_expected_digest"
                        rec["resume_needed"] = False
            except OSError as exc:
                rec["status"] = "error"
                rec["reason"] = f"io_error:{type(exc).__name__}"

        status = rec["status"]
        counts[status] = counts.get(status, 0) + 1
        results.append(rec)
        if rec["resume_needed"]:
            to_rerun.append({"id": shard_id, "path": raw_path.as_posix(), "prior_status": status})
        else:
            preserved.append(
                {
                    "id": shard_id,
                    "path": raw_path.as_posix(),
                    "size_bytes": rec["actual_size"],
                    "sha256": rec["actual_sha256"],
                    "status": status,
                }
            )

    return results, preserved, to_rerun, dict(sorted(counts.items()))


def evaluate_recovery(
    job_id: str | None,
    shards: list[dict[str, Any]],
    output_dir: Path | None,
    state: dict[str, Any],
    pid_override: int | None,
    expect_argv: str | None,
    expect_start_ticks: int | None,
    stop_origin_cli: str | None,
    stop_note: str | None,
    min_size: int,
    require_sha256: bool,
    no_hash: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    now = _utc_now()
    warnings: list[str] = []

    cached_status = state.get("status")
    pid = pid_override if pid_override is not None else state.get("pid")
    if isinstance(pid, str) and pid.isdigit():
        pid = int(pid)
    argv_check = expect_argv or state.get("argv_contains")
    ticks_check = expect_start_ticks if expect_start_ticks is not None else state.get("start_ticks")

    live = probe_pid(pid=pid, expect_argv=argv_check, expect_start_ticks=ticks_check)

    if cached_status and str(cached_status).lower() in {"running", "active", "in_progress", "resource_wait"}:
        if live["alive"] is False:
            warnings.append(
                f"cached_state='{cached_status}' is stale: live probe returned '{live['status']}'"
            )
        elif live["alive"] is None:
            warnings.append(
                f"cached_state='{cached_status}' is unverified: do not assume active or dead without live proof"
            )

    auth_expires_raw = state.get("auth_expires_at")
    auth_expired = False
    if auth_expires_raw:
        try:
            exp_dt = _parse_iso_utc(str(auth_expires_raw))
            if exp_dt and now >= exp_dt:
                auth_expired = True
                warnings.append(f"authorization_expired_at={auth_expires_raw}")
        except ValueError:
            warnings.append(f"unparseable_auth_expires_at={auth_expires_raw}")

    if no_hash:
        warnings.append("no_hash_enabled: shard bytes were not SHA-256 verified")

    if stop_origin_cli:
        stop_origin = stop_origin_cli
        stop_origin_source = "explicit_cli"
    elif state.get("stop_origin") in STOP_ORIGINS:
        stop_origin = state["stop_origin"]
        stop_origin_source = "state_file_record"
    elif auth_expired:
        stop_origin = "expired_auth"
        stop_origin_source = "inferred_from_auth_expiry"
    elif live["status"] in {"not_running", "not_running_zombie", "pid_reused_mismatch"}:
        stop_origin = "dead_controller"
        stop_origin_source = "inferred_from_probe"
    else:
        stop_origin = "unknown"
        stop_origin_source = "unspecified"

    results, preserved, to_rerun, counts = inspect_shards(
        shards=shards,
        output_dir=output_dir,
        min_size=min_size,
        require_sha256=require_sha256,
        no_hash=no_hash,
    )

    action_needed = bool(to_rerun) or auth_expired or (live["status"] == "unverifiable" and cached_status is not None)
    overall_status = "RESUME_REQUIRED" if to_rerun else ("REVIEW_REQUIRED" if action_needed else "COMPLETE")

    observed_at = _iso_utc(now)
    report = {
        "job_id": job_id or state.get("job_id"),
        "observed_at_utc": observed_at,
        "status": overall_status,
        "cached_state": cached_status,
        "live_probe": live,
        "stop_origin": stop_origin,
        "stop_origin_source": stop_origin_source,
        "stop_note": stop_note or state.get("stop_note"),
        "auth_expired": auth_expired,
        "total_shards": len(shards),
        "counts": counts,
        "preserved_count": len(preserved),
        "rerun_count": len(to_rerun),
        "warnings": warnings,
        "shards": results,
    }
    resume_manifest = {
        "job_id": report["job_id"],
        "generated_at_utc": observed_at,
        "stop_origin": stop_origin,
        "stop_origin_source": stop_origin_source,
        "auth_expired": auth_expired,
        "live_probe_status": live["status"],
        "live_probe_confidence": live["probe_confidence"],
        "safe_to_resume_without_kill": live["alive"] is False,
        "preserved_shards": preserved,
        "shards_to_rerun": to_rerun,
        "warnings": warnings,
    }
    return report, resume_manifest


def _run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="recovery_demo_") as tmp:
        root = Path(tmp)
        out = root / "shards"
        out.mkdir()

        s0 = out / "shard_00.json"
        s0.write_text('{"ok": true, "n": 100}\n', encoding="utf-8", newline="\n")
        s1 = out / "shard_01.json"
        s1.write_text('{"ok": true, "n": 200}\n', encoding="utf-8", newline="\n")
        s2 = out / "shard_02.json"
        s2.write_text("", encoding="utf-8", newline="\n")  # truncated 0-byte
        s3 = out / "shard_03.json"
        s3.write_text('{"corrupt": true}\n', encoding="utf-8", newline="\n")  # wrong SHA

        expected = {
            "job_id": "demo_batch_01",
            "shards": [
                {"id": "00", "path": "shard_00.json", "expected_size": s0.stat().st_size, "expected_sha256": _sha256_file(s0)},
                {"id": "01", "path": "shard_01.json", "expected_size": s1.stat().st_size, "expected_sha256": _sha256_file(s1)},
                {"id": "02", "path": "shard_02.json", "min_size": 10},
                {"id": "03", "path": "shard_03.json", "expected_size": s3.stat().st_size, "expected_sha256": "0" * 64},
                {"id": "04", "path": "shard_04.json", "min_size": 10},  # missing
            ],
        }
        state = {
            "job_id": "demo_batch_01",
            "status": "running",  # stale cached claim
            "pid": 99999999,
            "auth_expires_at": "2020-01-01T00:00:00Z",
        }
        report, resume = evaluate_recovery(
            job_id=expected["job_id"],
            shards=expected["shards"],
            output_dir=out,
            state=state,
            pid_override=None,
            expect_argv="worker.py",
            expect_start_ticks=None,
            stop_origin_cli="crashed",
            stop_note="demo stale running check",
            min_size=1,
            require_sha256=False,
            no_hash=False,
        )
        assert report["status"] == "RESUME_REQUIRED"
        assert report["preserved_count"] == 2
        assert [x["id"] for x in resume["shards_to_rerun"]] == ["02", "03", "04"]
        assert report["auth_expired"] is True
        assert report["stop_origin"] == "crashed"
        print(json.dumps({"demo": "ok", "report": report, "resume_manifest": resume}, ensure_ascii=False, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Safely probe job liveness, audit shard outputs by size/SHA-256, and emit an incremental resume manifest."
    )
    parser.add_argument("--expected-manifest", help="JSON listing expected shards (list or {'shards': [...]})")
    parser.add_argument("--output-dir", help="Base directory for relative shard paths")
    parser.add_argument("--state-file", help="Optional cached state JSON containing status/pid/auth_expires_at")
    parser.add_argument("--pid", type=int, help="Explicit PID override to probe read-only")
    parser.add_argument("--expect-argv", help="Substring expected in live process cmdline (Linux /proc)")
    parser.add_argument("--expect-start-ticks", type=int, help="Expected Linux /proc/<pid>/stat start ticks")
    parser.add_argument("--stop-origin", choices=STOP_ORIGINS, help="Explicit interruption origin")
    parser.add_argument("--stop-note", help="Short human/agent context for the interruption")
    parser.add_argument("--min-size", type=int, default=1, help="Minimum valid bytes when expected_size is omitted")
    parser.add_argument("--require-sha256", action="store_true", help="Treat shards lacking expected_sha256 as corrupt")
    parser.add_argument("--no-hash", action="store_true", help="Skip SHA-256 hashing (marks size_only_unhashed)")
    parser.add_argument("--resume-manifest-out", help="Write incremental resume manifest JSON atomically")
    parser.add_argument("--report-out", help="Write full recovery report JSON atomically")
    parser.add_argument("--demo", action="store_true", help="Run synthetic recovery and stale-running demo")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.demo:
        return _run_demo()
    if not args.expected_manifest:
        parser.print_help()
        return 2

    mpath = Path(args.expected_manifest)
    if not mpath.is_file():
        print(json.dumps({"error": f"Expected manifest not found: {mpath}"}), file=sys.stderr)
        return 2
    try:
        job_id, shards = _load_expected_shards(mpath)
        state = json.loads(Path(args.state_file).read_text(encoding="utf-8")) if args.state_file else {}
    except Exception as exc:
        print(json.dumps({"error": f"Failed reading input JSON: {exc}"}), file=sys.stderr)
        return 2

    output_dir = Path(args.output_dir) if args.output_dir else None
    report, resume_manifest = evaluate_recovery(
        job_id=job_id,
        shards=shards,
        output_dir=output_dir,
        state=state,
        pid_override=args.pid,
        expect_argv=args.expect_argv,
        expect_start_ticks=args.expect_start_ticks,
        stop_origin_cli=args.stop_origin,
        stop_note=args.stop_note,
        min_size=args.min_size,
        require_sha256=args.require_sha256,
        no_hash=args.no_hash,
    )

    if args.report_out:
        _atomic_write_json(Path(args.report_out), report)
    if args.resume_manifest_out:
        _atomic_write_json(Path(args.resume_manifest_out), resume_manifest)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "COMPLETE" else 1


if __name__ == "__main__":
    raise SystemExit(main())
