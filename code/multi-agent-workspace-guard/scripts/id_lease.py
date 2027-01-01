#!/usr/bin/env python3
"""Atomic multi-agent workspace guard using Python stdlib lock & temp-file swaps.

Provides:
  - reserve       : atomic experiment ID reservation with collision detection
  - acquire       : file/directory edit lease with TTL expiry & overlap detection
  - release       : owner-checked lease release (audited --force override)
  - status        : read-only status inspection
  - closeout-lock : single-closer lock per scope
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import sys
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

SCHEMA_VERSION = "1.0.0"
MAX_EVENTS = 500


def _now_ts() -> float:
    return time.time()


def _iso_utc(ts: float | None = None) -> str:
    return datetime.fromtimestamp(ts if ts is not None else _now_ts(), tz=timezone.utc).isoformat().replace("+00:00", "Z")


def _default_state() -> dict[str, Any]:
    return {
        "schema_version": SCHEMA_VERSION,
        "updated_at_utc": _iso_utc(),
        "counters": {},
        "reservations": {},
        "leases": {},
        "closeout_locks": {},
        "events": [],
    }


def _append_event(state: dict[str, Any], event_type: str, owner: str | None, **details: Any) -> None:
    events = state.setdefault("events", [])
    entry = {"at_utc": _iso_utc(), "event": event_type, "owner": owner, **details}
    events.append(entry)
    if len(events) > MAX_EVENTS:
        del events[: len(events) - MAX_EVENTS]


def _normalize_lease_path(raw_path: str, root: Path | None = None) -> str:
    p = Path(raw_path)
    if root is not None:
        root_res = root.resolve()
        full = (root_res / p).resolve() if not p.is_absolute() else p.resolve()
        try:
            rel = full.relative_to(root_res).as_posix()
        except ValueError:
            rel = full.as_posix()
    else:
        rel = raw_path.replace("\\", "/")
    norm = posixpath.normpath(rel).lstrip("./")
    if norm == "" or norm == ".":
        return "."
    return norm.rstrip("/")


def _paths_overlap(a: str, b: str) -> bool:
    if a == "." or b == ".":
        return True
    if a == b:
        return True
    return a.startswith(b + "/") or b.startswith(a + "/")


class LockTimeoutError(RuntimeError):
    """Raised when the advisory lock file cannot be acquired within timeout."""


@contextmanager
def _state_lock(state_path: Path, timeout: float = 10.0, stale_seconds: float = 60.0) -> Iterator[None]:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    lock_path = state_path.with_name(state_path.name + ".lock")
    token = f"{os.getpid()}:{uuid.uuid4().hex}"
    deadline = time.monotonic() + timeout
    acquired = False

    while not acquired:
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            try:
                os.write(fd, f"{token}\n".encode("utf-8"))
            finally:
                os.close(fd)
            acquired = True
        except FileExistsError:
            try:
                age = time.time() - lock_path.stat().st_mtime
                if age > stale_seconds:
                    # Only remove clearly stale lock file after configured grace period.
                    lock_path.unlink(missing_ok=True)
                    continue
            except OSError:
                pass
            if time.monotonic() >= deadline:
                raise LockTimeoutError(f"Timed out acquiring lock: {lock_path}")
            time.sleep(0.02)

    try:
        yield
    finally:
        try:
            if lock_path.exists() and token in lock_path.read_text(encoding="utf-8", errors="replace"):
                lock_path.unlink(missing_ok=True)
        except OSError:
            pass


def _load_state(state_path: Path) -> dict[str, Any]:
    if not state_path.exists():
        return _default_state()
    data = json.loads(state_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or "reservations" not in data or "leases" not in data:
        raise ValueError("Corrupt guard state JSON")
    return data


def _save_state_atomic(state_path: Path, state: dict[str, Any]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state["updated_at_utc"] = _iso_utc()
    payload = json.dumps(state, ensure_ascii=False, indent=2) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_guard_", dir=str(state_path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, state_path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def _expire_leases(state: dict[str, Any], now: float) -> None:
    leases = state.setdefault("leases", {})
    expired_keys = [k for k, v in leases.items() if float(v.get("expires_at_ts", 0)) <= now]
    for k in expired_keys:
        rec = leases.pop(k)
        _append_event(state, "lease_expired", rec.get("owner"), path=k)


def _next_available_id(state: dict[str, Any], prefix: str, width: int) -> str:
    counters = state.setdefault("counters", {})
    reservations = state.setdefault("reservations", {})
    n = int(counters.get(prefix, 0)) + 1
    while f"{prefix}{n:0{width}d}" in reservations:
        n += 1
    return f"{prefix}{n:0{width}d}"


def cmd_reserve(
    state_path: Path,
    prefix: str,
    owner: str,
    requested_id: str | None = None,
    purpose: str = "",
    width: int = 3,
    reassign_from: str | None = None,
    lock_timeout: float = 10.0,
    stale_lock_seconds: float = 60.0,
) -> tuple[int, dict[str, Any]]:
    with _state_lock(state_path, timeout=lock_timeout, stale_seconds=stale_lock_seconds):
        state = _load_state(state_path)
        reservations = state.setdefault("reservations", {})
        if requested_id:
            if requested_id in reservations:
                suggestion = _next_available_id(state, prefix=prefix, width=width)
                return (
                    1,
                    {
                        "status": "CONFLICT",
                        "requested_id": requested_id,
                        "holder": reservations[requested_id],
                        "suggested_next_id": suggestion,
                    },
                )
            exp_id = requested_id
        else:
            exp_id = _next_available_id(state, prefix=prefix, width=width)
            state.setdefault("counters", {})[prefix] = int(exp_id[len(prefix) :])

        # Advance counter if requested_id matches prefix + digits
        if requested_id and requested_id.startswith(prefix):
            tail = requested_id[len(prefix) :]
            if tail.isdigit():
                cur = int(state.setdefault("counters", {}).get(prefix, 0))
                if int(tail) > cur:
                    state["counters"][prefix] = int(tail)

        record = {
            "id": exp_id,
            "prefix": prefix,
            "owner": owner,
            "purpose": purpose,
            "reserved_at_utc": _iso_utc(),
            "reassign_from": reassign_from,
        }
        reservations[exp_id] = record
        _append_event(state, "id_reserved", owner, id=exp_id, purpose=purpose, reassign_from=reassign_from)
        _save_state_atomic(state_path, state)
        return 0, {"status": "RESERVED", "reservation": record}


def cmd_acquire(
    state_path: Path,
    paths: list[str],
    owner: str,
    ttl: int = 1800,
    root: Path | None = None,
    note: str = "",
    renew: bool = False,
    lock_timeout: float = 10.0,
    stale_lock_seconds: float = 60.0,
) -> tuple[int, dict[str, Any]]:
    if ttl <= 0:
        return 2, {"status": "ERROR", "error": "--ttl must be > 0"}
    norm_paths = sorted({_normalize_lease_path(p, root=root) for p in paths})
    with _state_lock(state_path, timeout=lock_timeout, stale_seconds=stale_lock_seconds):
        now = _now_ts()
        state = _load_state(state_path)
        _expire_leases(state, now)
        leases = state.setdefault("leases", {})

        conflicts: list[dict[str, Any]] = []
        for target in norm_paths:
            for existing_path, existing in leases.items():
                if _paths_overlap(target, existing_path):
                    if existing.get("owner") == owner and renew and target == existing_path:
                        continue
                    conflicts.append(
                        {
                            "requested_path": target,
                            "conflicting_path": existing_path,
                            "holder": existing.get("owner"),
                            "remaining_seconds": max(0, int(float(existing["expires_at_ts"]) - now)),
                        }
                    )
        if conflicts:
            _save_state_atomic(state_path, state)
            return 1, {"status": "CONFLICT", "conflicts": conflicts}

        acquired: list[dict[str, Any]] = []
        expires_ts = now + ttl
        for target in norm_paths:
            rec = {
                "path": target,
                "owner": owner,
                "note": note,
                "acquired_at_utc": _iso_utc(now),
                "expires_at_ts": expires_ts,
                "expires_at_utc": _iso_utc(expires_ts),
                "ttl_seconds": ttl,
            }
            leases[target] = rec
            acquired.append(rec)
            _append_event(state, "lease_acquired", owner, path=target, ttl_seconds=ttl, note=note)

        _save_state_atomic(state_path, state)
        return 0, {"status": "ACQUIRED", "leases": acquired}


def cmd_release(
    state_path: Path,
    paths: list[str],
    owner: str,
    root: Path | None = None,
    force: bool = False,
    reason: str = "",
    lock_timeout: float = 10.0,
    stale_lock_seconds: float = 60.0,
) -> tuple[int, dict[str, Any]]:
    if force and not reason.strip():
        return 2, {"status": "ERROR", "error": "--force requires a non-empty --reason for audit trail"}
    norm_paths = sorted({_normalize_lease_path(p, root=root) for p in paths})
    with _state_lock(state_path, timeout=lock_timeout, stale_seconds=stale_lock_seconds):
        now = _now_ts()
        state = _load_state(state_path)
        _expire_leases(state, now)
        leases = state.setdefault("leases", {})

        denied: list[dict[str, Any]] = []
        for target in norm_paths:
            rec = leases.get(target)
            if rec and rec.get("owner") != owner and not force:
                denied.append({"path": target, "holder": rec.get("owner")})
        if denied:
            return 1, {"status": "DENIED", "denied": denied}

        released: list[str] = []
        missing: list[str] = []
        for target in norm_paths:
            rec = leases.pop(target, None)
            if rec:
                released.append(target)
                _append_event(
                    state,
                    "lease_force_released" if (force and rec.get("owner") != owner) else "lease_released",
                    owner,
                    path=target,
                    previous_owner=rec.get("owner"),
                    reason=reason or None,
                )
            else:
                missing.append(target)

        _save_state_atomic(state_path, state)
        return 0, {"status": "RELEASED", "released": released, "not_held": missing}


def cmd_closeout_lock(
    state_path: Path,
    action: str,
    scope: str,
    owner: str | None = None,
    ttl: int = 3600,
    force: bool = False,
    reason: str = "",
    lock_timeout: float = 10.0,
    stale_lock_seconds: float = 60.0,
) -> tuple[int, dict[str, Any]]:
    if action == "status":
        state = _load_state(state_path)
        now = _now_ts()
        cur = state.get("closeout_locks", {}).get(scope)
        active = cur if (cur and float(cur.get("expires_at_ts", 0)) > now) else None
        return 0, {"status": "OK", "scope": scope, "active_lock": active}

    if not owner:
        return 2, {"status": "ERROR", "error": "--owner is required for acquire/release"}
    if force and not reason.strip():
        return 2, {"status": "ERROR", "error": "--force requires a non-empty --reason"}

    with _state_lock(state_path, timeout=lock_timeout, stale_seconds=stale_lock_seconds):
        now = _now_ts()
        state = _load_state(state_path)
        locks = state.setdefault("closeout_locks", {})
        cur = locks.get(scope)
        if cur and float(cur.get("expires_at_ts", 0)) <= now:
            _append_event(state, "closeout_lock_expired", cur.get("owner"), scope=scope)
            locks.pop(scope, None)
            cur = None

        if action == "acquire":
            if cur and cur.get("owner") != owner and not force:
                return (
                    1,
                    {
                        "status": "LOCKED",
                        "scope": scope,
                        "holder": cur,
                        "remaining_seconds": max(0, int(float(cur["expires_at_ts"]) - now)),
                    },
                )
            exp = now + ttl
            rec = {
                "scope": scope,
                "owner": owner,
                "acquired_at_utc": _iso_utc(now),
                "expires_at_ts": exp,
                "expires_at_utc": _iso_utc(exp),
                "ttl_seconds": ttl,
            }
            locks[scope] = rec
            _append_event(state, "closeout_lock_acquired", owner, scope=scope, forced=bool(force), reason=reason or None)
            _save_state_atomic(state_path, state)
            return 0, {"status": "ACQUIRED", "lock": rec}

        if action == "release":
            if cur and cur.get("owner") != owner and not force:
                return 1, {"status": "DENIED", "scope": scope, "holder": cur}
            removed = locks.pop(scope, None)
            _append_event(
                state,
                "closeout_lock_released",
                owner,
                scope=scope,
                previous_owner=removed.get("owner") if removed else None,
                reason=reason or None,
            )
            _save_state_atomic(state_path, state)
            return 0, {"status": "RELEASED", "scope": scope, "was_held": removed is not None}

    return 2, {"status": "ERROR", "error": f"Unknown action: {action}"}


def cmd_status(state_path: Path) -> tuple[int, dict[str, Any]]:
    state = _load_state(state_path)
    now = _now_ts()
    active_leases = {}
    expired_leases = {}
    for k, v in state.get("leases", {}).items():
        if float(v.get("expires_at_ts", 0)) > now:
            copy = dict(v)
            copy["remaining_seconds"] = max(0, int(float(v["expires_at_ts"]) - now))
            active_leases[k] = copy
        else:
            expired_leases[k] = v
    active_closeouts = {
        k: v for k, v in state.get("closeout_locks", {}).items() if float(v.get("expires_at_ts", 0)) > now
    }
    return (
        0,
        {
            "status": "OK",
            "state_exists": state_path.exists(),
            "checked_at_utc": _iso_utc(now),
            "reservations_count": len(state.get("reservations", {})),
            "reservations": state.get("reservations", {}),
            "active_leases": active_leases,
            "expired_leases_pending_cleanup": expired_leases,
            "active_closeout_locks": active_closeouts,
            "recent_events": state.get("events", [])[-15:],
        },
    )


def _run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="guard_demo_") as tmp:
        root = Path(tmp)
        state_path = root / "guard_state.json"

        # 1. Concurrent ID reservation produces zero collisions
        results: list[str] = []
        errors: list[str] = []

        def _worker(idx: int) -> None:
            rc, payload = cmd_reserve(state_path, prefix="EXP", owner=f"agent-{idx}", purpose="parallel_test")
            if rc != 0:
                errors.append(str(payload))
            else:
                results.append(payload["reservation"]["id"])

        threads = [threading.Thread(target=_worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert not errors and len(set(results)) == 6

        # 2. Explicit collision rejection & audited reassignment
        rc_col, payload_col = cmd_reserve(state_path, prefix="EXP", requested_id="EXP001", owner="agent-x")
        assert rc_col == 1 and payload_col["status"] == "CONFLICT"
        rc_re, payload_re = cmd_reserve(
            state_path,
            prefix="EXP",
            requested_id="EXP010",
            owner="agent-x",
            reassign_from="EXP001",
        )
        assert rc_re == 0 and payload_re["reservation"]["reassign_from"] == "EXP001"

        # 3. Overlapping directory vs file lease conflict + owner check + release
        rc_l1, _ = cmd_acquire(state_path, ["src"], owner="agent-a", ttl=60, root=root)
        rc_l2, conflict = cmd_acquire(state_path, ["src/train.py"], owner="agent-b", ttl=60, root=root)
        assert rc_l1 == 0 and rc_l2 == 1 and conflict["status"] == "CONFLICT"
        rc_deny, _ = cmd_release(state_path, ["src"], owner="agent-b", root=root)
        assert rc_deny == 1
        rc_rel, _ = cmd_release(state_path, ["src"], owner="agent-a", root=root)
        assert rc_rel == 0

        # 4. Single-closer closeout-lock exclusivity
        rc_c1, _ = cmd_closeout_lock(state_path, "acquire", scope="batch-1", owner="closer-a", ttl=120)
        rc_c2, _ = cmd_closeout_lock(state_path, "acquire", scope="batch-1", owner="closer-b", ttl=120)
        rc_c3, _ = cmd_closeout_lock(state_path, "release", scope="batch-1", owner="closer-a")
        assert rc_c1 == 0 and rc_c2 == 1 and rc_c3 == 0

        _, summary = cmd_status(state_path)
        print(
            json.dumps(
                {
                    "demo": "ok",
                    "concurrent_ids": sorted(results),
                    "collision_detected": payload_col,
                    "overlap_conflict_detected": conflict,
                    "status_summary": summary,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Atomic multi-agent ID reservation, TTL edit leases, and single-closer closeout lock."
    )
    parser.add_argument("--demo", action="store_true", help="Run synthetic concurrency and conflict demo")
    sub = parser.add_subparsers(dest="command")

    p_res = sub.add_parser("reserve", help="Atomically reserve a unique experiment ID")
    p_res.add_argument("--state", required=True, help="Shared guard state JSON path")
    p_res.add_argument("--prefix", default="EXP", help="ID prefix (default: EXP)")
    p_res.add_argument("--requested-id", help="Optional explicit ID to claim")
    p_res.add_argument("--owner", required=True, help="Agent or session owner ID")
    p_res.add_argument("--purpose", default="", help="Short description of reservation")
    p_res.add_argument("--width", type=int, default=3, help="Zero-pad width for generated IDs")
    p_res.add_argument("--reassign-from", help="Original colliding ID recorded for audit trail")
    p_res.add_argument("--lock-timeout", type=float, default=10.0)
    p_res.add_argument("--stale-lock-seconds", type=float, default=60.0)

    p_acq = sub.add_parser("acquire", help="Acquire edit lease(s) on file or directory paths")
    p_acq.add_argument("--state", required=True)
    p_acq.add_argument("--root", help="Workspace root for normalizing relative paths")
    p_acq.add_argument("--path", action="append", required=True, help="Path to lease (repeatable)")
    p_acq.add_argument("--owner", required=True)
    p_acq.add_argument("--ttl", type=int, default=1800, help="Lease TTL in seconds (default: 1800)")
    p_acq.add_argument("--note", default="")
    p_acq.add_argument("--renew", action="store_true", help="Allow same owner to renew an existing exact lease")
    p_acq.add_argument("--lock-timeout", type=float, default=10.0)
    p_acq.add_argument("--stale-lock-seconds", type=float, default=60.0)

    p_rel = sub.add_parser("release", help="Release edit lease(s)")
    p_rel.add_argument("--state", required=True)
    p_rel.add_argument("--root", help="Workspace root for normalizing relative paths")
    p_rel.add_argument("--path", action="append", required=True)
    p_rel.add_argument("--owner", required=True)
    p_rel.add_argument("--force", action="store_true", help="Force release another owner's lease (requires --reason)")
    p_rel.add_argument("--reason", default="")
    p_rel.add_argument("--lock-timeout", type=float, default=10.0)
    p_rel.add_argument("--stale-lock-seconds", type=float, default=60.0)

    p_st = sub.add_parser("status", help="Read-only inspection of reservations, leases, and closeout locks")
    p_st.add_argument("--state", required=True)

    p_cl = sub.add_parser("closeout-lock", help="Manage single-closer closeout lock per scope")
    p_cl.add_argument("--state", required=True)
    p_cl.add_argument("--action", choices=("acquire", "release", "status"), default="status")
    p_cl.add_argument("--scope", default="default", help="Batch or release scope name")
    p_cl.add_argument("--owner", help="Owner ID (required for acquire/release)")
    p_cl.add_argument("--ttl", type=int, default=3600)
    p_cl.add_argument("--force", action="store_true")
    p_cl.add_argument("--reason", default="")
    p_cl.add_argument("--lock-timeout", type=float, default=10.0)
    p_cl.add_argument("--stale-lock-seconds", type=float, default=60.0)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.demo:
        return _run_demo()
    if not args.command:
        parser.print_help()
        return 2

    try:
        if args.command == "reserve":
            rc, payload = cmd_reserve(
                state_path=Path(args.state),
                prefix=args.prefix,
                owner=args.owner,
                requested_id=args.requested_id,
                purpose=args.purpose,
                width=args.width,
                reassign_from=args.reassign_from,
                lock_timeout=args.lock_timeout,
                stale_lock_seconds=args.stale_lock_seconds,
            )
        elif args.command == "acquire":
            rc, payload = cmd_acquire(
                state_path=Path(args.state),
                paths=args.path,
                owner=args.owner,
                ttl=args.ttl,
                root=Path(args.root) if args.root else None,
                note=args.note,
                renew=args.renew,
                lock_timeout=args.lock_timeout,
                stale_lock_seconds=args.stale_lock_seconds,
            )
        elif args.command == "release":
            rc, payload = cmd_release(
                state_path=Path(args.state),
                paths=args.path,
                owner=args.owner,
                root=Path(args.root) if args.root else None,
                force=args.force,
                reason=args.reason,
                lock_timeout=args.lock_timeout,
                stale_lock_seconds=args.stale_lock_seconds,
            )
        elif args.command == "status":
            rc, payload = cmd_status(Path(args.state))
        elif args.command == "closeout-lock":
            rc, payload = cmd_closeout_lock(
                state_path=Path(args.state),
                action=args.action,
                scope=args.scope,
                owner=args.owner,
                ttl=args.ttl,
                force=args.force,
                reason=args.reason,
                lock_timeout=args.lock_timeout,
                stale_lock_seconds=args.stale_lock_seconds,
            )
        else:
            return 2
    except (LockTimeoutError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "ERROR", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
