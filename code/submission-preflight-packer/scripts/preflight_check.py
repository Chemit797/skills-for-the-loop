#!/usr/bin/env python3
"""Submission preflight validator and independent backup/restore verifier.

Subcommands:
  check          : validate CSV/TSV/JSONL/JSON schema, row count, required cols,
                   ID exact order & uniqueness, NaN/Inf/empty checks, optional
                   truth_read=false & auth receipt binding, and SHA-256 manifest.
  verify-restore : verify an isolated restored copy or safely extracted archive
                   member against a manifest/primary SHA-256, rejecting hard links.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import os
import shutil
import sys
import tarfile
import tempfile
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BAD_STRINGS = {"nan", "+nan", "-nan", "inf", "+inf", "-inf", "infinity", "+infinity", "-infinity", "null", "none"}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso_utc(dt: datetime | None = None) -> str:
    return (dt or _utc_now()).isoformat().replace("+00:00", "Z")


def _parse_iso_utc(text: str) -> datetime:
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
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp_preflight_", dir=str(path.parent))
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


def _detect_format(path: Path, explicit: str) -> str:
    if explicit != "auto":
        return explicit
    ext = path.suffix.lower()
    if ext == ".csv":
        return "csv"
    if ext in {".tsv", ".tab"}:
        return "tsv"
    if ext in {".jsonl", ".ndjson"}:
        return "jsonl"
    if ext == ".json":
        return "json"
    return "binary"


def _load_expected_ids(path: Path, id_col: str | None) -> list[str]:
    ext = path.suffix.lower()
    if ext == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, list):
            raise ValueError("Expected IDs JSON must be a list")
        return [str(x) for x in data]
    if ext in {".csv", ".tsv"}:
        delim = "\t" if ext == ".tsv" else ","
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delim)
            if not reader.fieldnames:
                raise ValueError("Expected IDs table has no header")
            col = id_col if (id_col and id_col in reader.fieldnames) else reader.fieldnames[0]
            return [str(row[col]) for row in reader]
    return [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]


def _iter_records(path: Path, fmt: str) -> tuple[list[str], list[dict[str, Any]]]:
    if fmt in {"csv", "tsv"}:
        delim = "\t" if fmt == "tsv" else ","
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delim)
            if not reader.fieldnames:
                raise ValueError("Table file has no header row")
            cols = [c for c in reader.fieldnames if c is not None]
            rows: list[dict[str, Any]] = []
            for row in reader:
                if None in row:
                    raise ValueError("Ragged row with extra columns detected")
                rows.append(row)
            return cols, rows

    if fmt == "jsonl":
        rows = []
        col_set: set[str] = set()
        col_order: list[str] = []
        with path.open("r", encoding="utf-8") as fh:
            for idx, raw in enumerate(fh, start=1):
                line = raw.strip()
                if not line:
                    continue
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    raise ValueError(f"JSONL line {idx} is not an object")
                for k in obj:
                    if k not in col_set:
                        col_set.add(k)
                        col_order.append(k)
                rows.append(obj)
        return col_order, rows

    if fmt == "json":
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            if not all(isinstance(item, dict) for item in data):
                raise ValueError("JSON array entries must be objects")
            col_order = []
            col_set = set()
            for item in data:
                for k in item:
                    if k not in col_set:
                        col_set.add(k)
                        col_order.append(k)
            return col_order, data
        if isinstance(data, dict):
            return list(data.keys()), [data]
        raise ValueError("JSON artifact must be an object or array of objects")

    raise ValueError(f"Unsupported format: {fmt}")


def _is_bad_value(val: Any, is_numeric: bool) -> str | None:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        if math.isnan(val):
            return "nan"
        if math.isinf(val):
            return "inf"
        return None
    if isinstance(val, str):
        stripped = val.strip()
        if stripped == "":
            return "empty"
        low = stripped.lower()
        if low in BAD_STRINGS:
            return low
        if is_numeric:
            try:
                num = float(stripped)
            except ValueError:
                return "non_numeric"
            if math.isnan(num):
                return "nan"
            if math.isinf(num):
                return "inf"
    return None


def _check_receipts(
    artifact_sha: str,
    receipt_path: Path | None,
    require_truth_read_false: bool,
    keep_gates_separate: bool,
    auth_path: Path | None,
    expected_action: str | None,
    errors: list[str],
    warnings: list[str],
) -> dict[str, Any]:
    gates: dict[str, Any] = {
        "truth_read_boundary": "not_checked",
        "receipt_digest_binding": "not_checked",
        "scientific_verdict": None,
        "delivery_status": None,
        "submission_authorized": None,
    }
    if receipt_path is not None:
        rec = json.loads(receipt_path.read_text(encoding="utf-8"))
        gates["scientific_verdict"] = rec.get("scientific_verdict")
        gates["delivery_status"] = rec.get("delivery_status")
        gates["submission_authorized"] = rec.get("submission_authorized")

        if require_truth_read_false:
            if rec.get("truth_read") is False:
                gates["truth_read_boundary"] = "PASS"
            else:
                gates["truth_read_boundary"] = "FAIL"
                errors.append("receipt missing explicit boolean truth_read=false")

        rec_sha = rec.get("artifact_sha256") or rec.get("sha256")
        if rec_sha is not None:
            if str(rec_sha).lower() == artifact_sha.lower():
                gates["receipt_digest_binding"] = "PASS"
            else:
                gates["receipt_digest_binding"] = "FAIL"
                errors.append(f"receipt sha256 mismatch: {rec_sha} != {artifact_sha}")
        else:
            warnings.append("receipt has no artifact_sha256/sha256 binding field")

        if keep_gates_separate:
            required_gate_keys = ("scientific_verdict", "delivery_status", "submission_authorized")
            missing_gates = [k for k in required_gate_keys if k not in rec]
            if missing_gates:
                errors.append(f"receipt missing separate gate field(s): {missing_gates}")
    elif require_truth_read_false or keep_gates_separate:
        errors.append("--require-truth-read-false/--keep-gates-separate requires --receipt")

    if auth_path is not None:
        auth = json.loads(auth_path.read_text(encoding="utf-8"))
        auth_sha = auth.get("artifact_sha256") or auth.get("sha256")
        if not auth_sha or str(auth_sha).lower() != artifact_sha.lower():
            errors.append("auth receipt missing or mismatched artifact_sha256")
        if expected_action and auth.get("action") != expected_action:
            errors.append(f"auth action mismatch: {auth.get('action')} != {expected_action}")
        expires_at = auth.get("expires_at")
        if not expires_at:
            errors.append("auth receipt missing expires_at")
        else:
            exp_dt = _parse_iso_utc(str(expires_at))
            if _utc_now() >= exp_dt:
                errors.append(f"auth receipt expired at {expires_at}")
        gates["auth_checked"] = True
        gates["auth_expires_at"] = expires_at
    else:
        gates["auth_checked"] = False

    return gates


def run_check(
    artifact: Path,
    fmt_arg: str = "auto",
    required_cols: list[str] | None = None,
    id_col: str | None = None,
    expected_ids_path: Path | None = None,
    expected_id_col: str | None = None,
    expected_rows: int | None = None,
    numeric_cols: list[str] | None = None,
    allow_empty_cols: list[str] | None = None,
    max_bad_ratio: float = 0.0,
    hash_only: bool = False,
    receipt_path: Path | None = None,
    require_truth_read_false: bool = False,
    keep_gates_separate: bool = False,
    auth_path: Path | None = None,
    expected_action: str | None = None,
) -> dict[str, Any]:
    if not artifact.is_file():
        raise FileNotFoundError(f"Artifact not found: {artifact}")

    size_bytes = artifact.stat().st_size
    artifact_sha = _sha256_file(artifact)
    fmt = _detect_format(artifact, fmt_arg)
    errors: list[str] = []
    warnings: list[str] = []
    checks: dict[str, Any] = {}
    row_count: int | None = None
    cols: list[str] = []
    schema_status = "PASS"

    if size_bytes == 0:
        errors.append("artifact file is empty (0 bytes)")
        schema_status = "FAIL"
    elif fmt == "binary":
        schema_status = "unverified_binary"
        if not hash_only:
            errors.append("binary artifact schema cannot be verified with stdlib only (pass --hash-only for digest-only check)")
        else:
            warnings.append("hash_only enabled for binary artifact; schema not inspected")
    else:
        cols, rows = _iter_records(artifact, fmt)
        row_count = len(rows)
        checks["columns"] = cols

        if expected_rows is not None and row_count != expected_rows:
            errors.append(f"row count mismatch: got {row_count}, expected {expected_rows}")

        req_cols = required_cols or []
        missing_cols = [c for c in req_cols if c not in cols]
        if missing_cols:
            errors.append(f"missing required column(s): {missing_cols}")

        if id_col:
            if id_col not in cols:
                errors.append(f"id_col '{id_col}' not found in columns")
            else:
                ids = [str(r.get(id_col, "")) for r in rows]
                if any(i.strip() == "" for i in ids):
                    errors.append("blank ID detected")
                if len(set(ids)) != len(ids):
                    errors.append(f"duplicate IDs detected: {len(ids) - len(set(ids))} duplicates")
                if expected_ids_path is not None:
                    expected_ids = _load_expected_ids(expected_ids_path, id_col=expected_id_col or id_col)
                    if ids != expected_ids:
                        if set(ids) == set(expected_ids) and len(ids) == len(expected_ids):
                            errors.append("ID order mismatch against expected_ids")
                        else:
                            errors.append(
                                f"ID set/count mismatch: got {len(ids)}, expected {len(expected_ids)}"
                            )
                    else:
                        checks["id_exact_order"] = "PASS"

        num_set = set(numeric_cols or [])
        allow_empty = set(allow_empty_cols or [])
        bad_cells = 0
        total_cells = 0
        bad_examples: list[dict[str, Any]] = []
        for r_idx, row in enumerate(rows):
            for col in cols:
                total_cells += 1
                val = row.get(col)
                if col in allow_empty and (val is None or (isinstance(val, str) and val.strip() == "")):
                    continue
                reason = _is_bad_value(val, is_numeric=(col in num_set))
                if reason is not None:
                    bad_cells += 1
                    if len(bad_examples) < 10:
                        bad_examples.append({"row": r_idx, "col": col, "reason": reason})

        bad_ratio = (bad_cells / total_cells) if total_cells > 0 else 0.0
        checks["bad_cell_count"] = bad_cells
        checks["bad_cell_ratio"] = round(bad_ratio, 8)
        if bad_examples:
            checks["bad_cell_examples"] = bad_examples
        if bad_ratio > max_bad_ratio or (max_bad_ratio == 0.0 and bad_cells > 0):
            errors.append(f"invalid/NaN/Inf/empty values detected: {bad_cells} cells (ratio={bad_ratio:.6f})")

        if errors:
            schema_status = "FAIL"

    gates = _check_receipts(
        artifact_sha=artifact_sha,
        receipt_path=receipt_path,
        require_truth_read_false=require_truth_read_false,
        keep_gates_separate=keep_gates_separate,
        auth_path=auth_path,
        expected_action=expected_action,
        errors=errors,
        warnings=warnings,
    )

    return {
        "status": "PASS" if not errors else "FAIL",
        "checked_at_utc": _iso_utc(),
        "artifact_name": artifact.name,
        "format": fmt,
        "size_bytes": size_bytes,
        "artifact_sha256": artifact_sha,
        "row_count": row_count,
        "schema_status": schema_status,
        "checks": checks,
        "gates": gates,
        "errors": errors,
        "warnings": warnings,
    }


def _safe_extract_member(archive_path: Path, member: str | None, dest_dir: Path) -> tuple[Path, str]:
    lower = archive_path.name.lower()
    if lower.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            names = [n for n in zf.namelist() if not n.endswith("/")]
            chosen = member or (names[0] if len(names) == 1 else None)
            if not chosen or chosen not in names:
                raise ValueError(f"Specify valid --archive-member; available={names[:10]}")
            target = (dest_dir / chosen).resolve()
            if not str(target).startswith(str(dest_dir.resolve()) + os.sep):
                raise ValueError(f"Unsafe zip member path rejected: {chosen}")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zf.open(chosen, "r") as src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            return target, chosen

    if lower.endswith((".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tar.xz")):
        with tarfile.open(archive_path, "r:*") as tf:
            members = [m for m in tf.getmembers() if m.isfile()]
            names = [m.name for m in members]
            chosen = member or (names[0] if len(names) == 1 else None)
            if not chosen or chosen not in names:
                raise ValueError(f"Specify valid --archive-member; available={names[:10]}")
            mobj = tf.getmember(chosen)
            if mobj.name.startswith("/") or ".." in Path(mobj.name).parts:
                raise ValueError(f"Unsafe tar member path rejected: {mobj.name}")
            target = (dest_dir / mobj.name).resolve()
            if not str(target).startswith(str(dest_dir.resolve()) + os.sep):
                raise ValueError(f"Unsafe tar member path rejected: {mobj.name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            src = tf.extractfile(mobj)
            if src is None:
                raise ValueError(f"Could not extract tar member: {chosen}")
            with src, target.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            return target, chosen

    raise ValueError(f"Unsupported archive format: {archive_path.name}")


def run_verify_restore(
    manifest_path: Path | None,
    primary_path: Path | None,
    restored_path: Path | None,
    archive_path: Path | None,
    archive_member: str | None,
    nlink_only_claim: bool = False,
) -> dict[str, Any]:
    warnings: list[str] = []
    if nlink_only_claim:
        return {
            "status": "FAIL_NOT_INDEPENDENT_BACKUP",
            "verified_at_utc": _iso_utc(),
            "restore_verified": False,
            "reason": "hardlink_or_nlink_only_claim_is_not_independent_backup",
        }

    expected_sha: str | None = None
    expected_size: int | None = None
    if manifest_path:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        expected_sha = manifest.get("artifact_sha256") or manifest.get("sha256")
        expected_size = manifest.get("size_bytes")
    if primary_path and primary_path.is_file():
        if expected_sha is None:
            expected_sha = _sha256_file(primary_path)
        if expected_size is None:
            expected_size = primary_path.stat().st_size

    if not expected_sha:
        raise ValueError("Provide --manifest with artifact_sha256/sha256 or an existing --primary file")

    same_file_or_hardlink = False
    same_device_warning = False
    archive_member_verified: str | None = None
    primary_nlink: int | None = None

    def _inspect_candidate(candidate: Path, from_archive: bool) -> dict[str, Any]:
        nonlocal same_file_or_hardlink, same_device_warning, primary_nlink
        if not candidate.is_file():
            raise FileNotFoundError(f"Restored file not found: {candidate}")
        cand_stat = candidate.stat()
        cand_sha = _sha256_file(candidate)
        cand_size = cand_stat.st_size

        if primary_path and primary_path.is_file() and not from_archive:
            prim_stat = primary_path.stat()
            primary_nlink = prim_stat.st_nlink
            if (prim_stat.st_dev, prim_stat.st_ino) == (cand_stat.st_dev, cand_stat.st_ino):
                same_file_or_hardlink = True
                return {
                    "status": "FAIL_NOT_INDEPENDENT_BACKUP",
                    "verified_at_utc": _iso_utc(),
                    "restore_verified": False,
                    "reason": "hardlink_or_same_file_is_not_independent_backup",
                    "primary_nlink": primary_nlink,
                    "same_file_or_hardlink": True,
                }
            if prim_stat.st_dev == cand_stat.st_dev:
                same_device_warning = True
                warnings.append("restored copy shares filesystem/device with primary; prefer off-device backup")

        if expected_sha.lower() != cand_sha.lower():
            return {
                "status": "FAIL_DIGEST_MISMATCH",
                "verified_at_utc": _iso_utc(),
                "restore_verified": False,
                "expected_sha256": expected_sha,
                "restored_sha256": cand_sha,
                "expected_size": expected_size,
                "restored_size": cand_size,
            }
        if expected_size is not None and int(expected_size) != cand_size:
            return {
                "status": "FAIL_SIZE_MISMATCH",
                "verified_at_utc": _iso_utc(),
                "restore_verified": False,
                "expected_size": expected_size,
                "restored_size": cand_size,
            }
        return {
            "status": "PASS",
            "verified_at_utc": _iso_utc(),
            "restore_verified": True,
            "expected_sha256": expected_sha,
            "restored_sha256": cand_sha,
            "restored_size": cand_size,
            "primary_nlink": primary_nlink,
            "same_file_or_hardlink": same_file_or_hardlink,
            "same_device_warning": same_device_warning,
            "archive_member_verified": archive_member_verified,
            "warnings": warnings,
        }

    if archive_path:
        if primary_path and primary_path.is_file():
            pstat = primary_path.stat()
            astat = archive_path.stat()
            if pstat.st_dev == astat.st_dev:
                same_device_warning = True
                warnings.append("archive shares filesystem/device with primary; prefer off-device backup")
        with tempfile.TemporaryDirectory(prefix="restore_extract_") as tmp_dir:
            extracted, chosen = _safe_extract_member(archive_path, archive_member, Path(tmp_dir))
            archive_member_verified = chosen
            return _inspect_candidate(extracted, from_archive=True)

    if restored_path:
        return _inspect_candidate(restored_path, from_archive=False)

    raise ValueError("Provide either --restored or --archive")


def _run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="preflight_demo_") as tmp:
        root = Path(tmp)
        good_csv = root / "pred_good.csv"
        good_csv.write_text("id,score\nA,0.81\nB,0.42\nC,0.95\n", encoding="utf-8", newline="\n")
        ids_txt = root / "expected_ids.txt"
        ids_txt.write_text("A\nB\nC\n", encoding="utf-8", newline="\n")

        good_sha = _sha256_file(good_csv)
        receipt = root / "validation_receipt.json"
        receipt.write_text(
            json.dumps(
                {
                    "truth_read": False,
                    "artifact_sha256": good_sha,
                    "scientific_verdict": "exploratory_only",
                    "delivery_status": "ready",
                    "submission_authorized": True,
                }
            ),
            encoding="utf-8",
            newline="\n",
        )
        auth = root / "auth.json"
        auth.write_text(
            json.dumps(
                {
                    "artifact_sha256": good_sha,
                    "action": "submit_candidate",
                    "expires_at": "2099-01-01T00:00:00Z",
                }
            ),
            encoding="utf-8",
            newline="\n",
        )
        ok_report = run_check(
            artifact=good_csv,
            required_cols=["id", "score"],
            id_col="id",
            expected_ids_path=ids_txt,
            expected_rows=3,
            numeric_cols=["score"],
            receipt_path=receipt,
            require_truth_read_false=True,
            keep_gates_separate=True,
            auth_path=auth,
            expected_action="submit_candidate",
        )
        assert ok_report["status"] == "PASS"

        manifest_path = root / "manifest.json"
        _atomic_write_json(manifest_path, ok_report)

        # Bad CSV: NaN + wrong ID order
        bad_csv = root / "pred_bad.csv"
        bad_csv.write_text("id,score\nB,NaN\nA,inf\nC,0.1\n", encoding="utf-8", newline="\n")
        bad_report = run_check(
            artifact=bad_csv,
            required_cols=["id", "score"],
            id_col="id",
            expected_ids_path=ids_txt,
            numeric_cols=["score"],
        )
        assert bad_report["status"] == "FAIL"

        # Hard-link rejection
        hardlink = root / "pred_hardlink.csv"
        os.link(good_csv, hardlink)
        hl_report = run_verify_restore(
            manifest_path=manifest_path,
            primary_path=good_csv,
            restored_path=hardlink,
            archive_path=None,
            archive_member=None,
        )
        assert hl_report["status"] == "FAIL_NOT_INDEPENDENT_BACKUP"

        # Safe zip extraction restore verification
        backup_zip = root / "backup.zip"
        with zipfile.ZipFile(backup_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(good_csv, arcname="pred_good.csv")
        zip_report = run_verify_restore(
            manifest_path=manifest_path,
            primary_path=good_csv,
            restored_path=None,
            archive_path=backup_zip,
            archive_member="pred_good.csv",
        )
        assert zip_report["status"] == "PASS" and zip_report["restore_verified"] is True

        print(
            json.dumps(
                {
                    "demo": "ok",
                    "valid_preflight": ok_report["status"],
                    "bad_preflight_errors": bad_report["errors"],
                    "hardlink_restore": hl_report["status"],
                    "zip_restore": zip_report,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Submission preflight validator and independent backup/restore verifier."
    )
    parser.add_argument("--demo", action="store_true", help="Run synthetic preflight and restore verification demo")
    sub = parser.add_subparsers(dest="command")

    p_chk = sub.add_parser("check", help="Validate candidate submission artifact and optional receipts")
    p_chk.add_argument("--artifact", required=True, help="Candidate artifact path")
    p_chk.add_argument("--format", choices=("auto", "csv", "tsv", "jsonl", "json"), default="auto")
    p_chk.add_argument("--required-cols", default="", help="Comma-separated required columns/keys")
    p_chk.add_argument("--id-col", help="ID column/key name")
    p_chk.add_argument("--expected-ids", help="File with expected IDs in exact order (txt/json/csv/tsv)")
    p_chk.add_argument("--expected-id-col", help="Column name if --expected-ids is CSV/TSV")
    p_chk.add_argument("--expected-rows", type=int, help="Exact expected row count")
    p_chk.add_argument("--numeric-cols", default="", help="Comma-separated numeric columns to validate strictly")
    p_chk.add_argument("--allow-empty-cols", default="", help="Comma-separated columns permitted to be empty")
    p_chk.add_argument("--max-bad-ratio", type=float, default=0.0, help="Maximum allowed bad/NaN/Inf/empty cell ratio")
    p_chk.add_argument("--hash-only", action="store_true", help="Allow binary artifacts with digest check only")
    p_chk.add_argument("--receipt", help="Optional validation receipt JSON")
    p_chk.add_argument("--require-truth-read-false", action="store_true")
    p_chk.add_argument("--keep-gates-separate", action="store_true")
    p_chk.add_argument("--require-auth", help="Optional scoped authorization JSON")
    p_chk.add_argument("--expected-action", help="Expected action string in --require-auth receipt")
    p_chk.add_argument("--manifest-out", help="Write preflight manifest JSON atomically")

    p_res = sub.add_parser("verify-restore", help="Verify restored copy or archive member vs manifest digest")
    p_res.add_argument("--manifest", help="Saved preflight manifest JSON")
    p_res.add_argument("--primary", help="Primary artifact path (used to detect hard-links/same-inode)")
    p_res.add_argument("--restored", help="Isolated restored copy path")
    p_res.add_argument("--archive", help="Zip or tar archive to safely extract into a temp dir and verify")
    p_res.add_argument("--archive-member", help="Member path inside --archive")
    p_res.add_argument("--nlink-only-claim", action="store_true", help="Explicitly test/reject hard-link-only claim")
    p_res.add_argument("--receipt-out", help="Write restore verification receipt JSON atomically")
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
        if args.command == "check":
            req_cols = [c.strip() for c in args.required_cols.split(",") if c.strip()]
            num_cols = [c.strip() for c in args.numeric_cols.split(",") if c.strip()]
            allow_empty = [c.strip() for c in args.allow_empty_cols.split(",") if c.strip()]
            report = run_check(
                artifact=Path(args.artifact),
                fmt_arg=args.format,
                required_cols=req_cols,
                id_col=args.id_col,
                expected_ids_path=Path(args.expected_ids) if args.expected_ids else None,
                expected_id_col=args.expected_id_col,
                expected_rows=args.expected_rows,
                numeric_cols=num_cols,
                allow_empty_cols=allow_empty,
                max_bad_ratio=args.max_bad_ratio,
                hash_only=args.hash_only,
                receipt_path=Path(args.receipt) if args.receipt else None,
                require_truth_read_false=args.require_truth_read_false,
                keep_gates_separate=args.keep_gates_separate,
                auth_path=Path(args.require_auth) if args.require_auth else None,
                expected_action=args.expected_action,
            )
            if args.manifest_out:
                _atomic_write_json(Path(args.manifest_out), report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report["status"] == "PASS" else 1

        if args.command == "verify-restore":
            report = run_verify_restore(
                manifest_path=Path(args.manifest) if args.manifest else None,
                primary_path=Path(args.primary) if args.primary else None,
                restored_path=Path(args.restored) if args.restored else None,
                archive_path=Path(args.archive) if args.archive else None,
                archive_member=args.archive_member,
                nlink_only_claim=args.nlink_only_claim,
            )
            if args.receipt_out:
                _atomic_write_json(Path(args.receipt_out), report)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if report["status"] == "PASS" else 1
    except (FileNotFoundError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"status": "ERROR", "error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
