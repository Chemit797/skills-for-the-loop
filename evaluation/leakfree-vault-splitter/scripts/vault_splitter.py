#!/usr/bin/env python3
"""Lineage-aware splitter producing public_blind tables, sealed vault, 12 audits, and non-mutating admission."""

from __future__ import annotations

import argparse
import base64
import csv
import hashlib
import hmac
import json
import os
import secrets
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SPLIT_ORDER = ("train", "dev", "ood_diag", "vault")
PROTECTED_SPLITS = ("dev", "ood_diag", "vault")
PBKDF2_ITERS = 120_000


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_rows(path: Path) -> tuple[list[dict[str, str]], list[str]]:
    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        rows: list[dict[str, str]] = []
        cols: list[str] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            obj = json.loads(line)
            row = {str(k): ("" if v is None else str(v)) for k, v in obj.items()}
            rows.append(row)
            for k in row:
                if k not in cols:
                    cols.append(k)
        return rows, cols
    with path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        cols = list(reader.fieldnames or [])
        rows = [{k: ("" if v is None else str(v)) for k, v in r.items()} for r in reader]
    return rows, cols


def write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n", extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(r, ensure_ascii=False, sort_keys=True) for r in rows]
    path.write_text("\n".join(lines) + ("\n" if lines else ""), encoding="utf-8", newline="\n")


def parse_parents(raw: str) -> list[str]:
    if not raw:
        return []
    tokens: list[str] = []
    for part in raw.replace(",", ";").split(";"):
        tok = part.strip()
        if tok:
            tokens.append(tok)
    return tokens


def _derive_keys(passphrase: str, salt: bytes) -> tuple[bytes, bytes, bytes]:
    dk = hashlib.pbkdf2_hmac("sha256", passphrase.encode("utf-8"), salt, PBKDF2_ITERS, dklen=96)
    return dk[:32], dk[32:64], dk[64:96]  # enc_key, mac_key, auth_hash


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(enc_key, nonce + counter.to_bytes(8, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def seal_vault(plaintext: bytes, passphrase: str | None) -> tuple[bytes, dict[str, Any]]:
    """Seal vault bytes with HMAC-SHA256 CTR (if passphrase set) or checksum-only seal."""
    salt = secrets.token_bytes(16)
    plain_sha = sha256_bytes(plaintext)
    if passphrase:
        enc_key, mac_key, auth_hash = _derive_keys(passphrase, salt)
        nonce = secrets.token_bytes(16)
        ks = _keystream(enc_key, nonce, len(plaintext))
        ct = bytes(a ^ b for a, b in zip(plaintext, ks))
        tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
        blob = b"VSEAL1" + nonce + tag + ct
        meta = {
            "cipher_mode": "hmac_sha256_ctr",
            "passphrase_salt_b64": base64.b64encode(salt).decode("ascii"),
            "passphrase_hash_hex": auth_hash.hex(),
            "pbkdf2_iterations": PBKDF2_ITERS,
            "plaintext_sha256": plain_sha,
            "ciphertext_sha256": sha256_bytes(blob),
            "sealed_bytes": len(blob),
        }
        return blob, meta
    meta = {
        "cipher_mode": "checksum_sealed",
        "passphrase_salt_b64": None,
        "passphrase_hash_hex": None,
        "pbkdf2_iterations": None,
        "plaintext_sha256": plain_sha,
        "ciphertext_sha256": plain_sha,
        "sealed_bytes": len(plaintext),
        "security_note": "No passphrase supplied; checksum-sealed record_only mode.",
    }
    return plaintext, meta


def verify_vault_seal(blob: bytes, meta: dict[str, Any], passphrase: str | None = None) -> tuple[bool, str]:
    if sha256_bytes(blob) != meta.get("ciphertext_sha256"):
        return False, "ciphertext_sha256_mismatch"
    mode = meta.get("cipher_mode")
    if mode == "checksum_sealed":
        return sha256_bytes(blob) == meta.get("plaintext_sha256"), "checksum_verified"
    if mode == "hmac_sha256_ctr":
        if not blob.startswith(b"VSEAL1") or len(blob) < 6 + 16 + 32:
            return False, "invalid_seal_header"
        if passphrase is None:
            return True, "ciphertext_hash_verified_locked"
        salt = base64.b64decode(meta["passphrase_salt_b64"])
        enc_key, mac_key, auth_hash = _derive_keys(passphrase, salt)
        if not hmac.compare_digest(auth_hash.hex(), meta["passphrase_hash_hex"]):
            return False, "wrong_passphrase"
        nonce = blob[6:22]
        tag = blob[22:54]
        ct = blob[54:]
        calc_tag = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
        if not hmac.compare_digest(tag, calc_tag):
            return False, "hmac_verification_failed"
        ks = _keystream(enc_key, nonce, len(ct))
        pt = bytes(a ^ b for a, b in zip(ct, ks))
        if sha256_bytes(pt) != meta["plaintext_sha256"]:
            return False, "plaintext_sha256_mismatch"
        return True, "decrypted_and_authenticated"
    return False, f"unknown_cipher_mode:{mode}"


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        if x not in self.parent:
            self.parent[x] = x
            return x
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra < rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


def stable_unit_float(key: str, seed: int) -> float:
    h = hashlib.sha256(f"{seed}:{key}".encode("utf-8")).digest()
    return int.from_bytes(h[:8], "big") / float(1 << 64)


def run_split(args: argparse.Namespace) -> dict[str, Any]:
    rows, cols = load_rows(args.input)
    if not rows:
        raise ValueError("Input dataset is empty")

    id_col = args.id_col
    entity_col = args.entity_col
    group_col = args.group_col
    study_col = args.study_col
    parent_col = args.parent_col
    label_cols = [c.strip() for c in args.label_cols.split(",") if c.strip()]
    private_cols = [c.strip() for c in (args.private_cols or "").split(",") if c.strip()]
    ood_studies = {s.strip() for s in (args.ood_studies or "").split(",") if s.strip()}

    for req in (id_col,):
        if req not in cols:
            raise ValueError(f"Missing required id column '{req}' in {cols}")
    for lc in label_cols:
        if lc not in cols:
            raise ValueError(f"Label column '{lc}' not found in {cols}")

    seen_ids: set[str] = set()
    for r in rows:
        rid = r[id_col].strip()
        if not rid:
            raise ValueError("Found empty row ID")
        if rid in seen_ids:
            raise ValueError(f"Duplicate row ID detected: '{rid}'")
        seen_ids.add(rid)

    uf = UnionFind()
    missing_flags: dict[str, bool] = {}
    id_to_row: dict[str, dict[str, str]] = {}
    for r in rows:
        rid = r[id_col].strip()
        id_to_row[rid] = r
        uf.find(f"row:{rid}")

        ent = r.get(entity_col, "").strip() if entity_col else ""
        grp = r.get(group_col, "").strip() if group_col else ""
        std = r.get(study_col, "").strip() if study_col else ""
        missing = (bool(entity_col) and not ent) or (bool(group_col) and not grp) or (bool(study_col) and not std)
        missing_flags[rid] = missing

        if ent:
            uf.union(f"row:{rid}", f"ent:{ent}")
        if grp:
            uf.union(f"row:{rid}", f"grp:{grp}")
        if std and not args.allow_study_split:
            uf.union(f"row:{rid}", f"std:{std}")
        if parent_col:
            for pid in parse_parents(r.get(parent_col, "")):
                uf.union(f"row:{rid}", f"row:{pid}")

    components: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in rows:
        comp = uf.find(f"row:{r[id_col].strip()}")
        components[comp].append(r)

    comp_assignments: dict[str, str] = {}
    coverage_gaps: list[str] = []
    regular_comps: list[str] = []

    for comp_id in sorted(components):
        comp_rows = components[comp_id]
        has_ood_study = bool(
            ood_studies and study_col and any(r.get(study_col, "").strip() in ood_studies for r in comp_rows)
        )
        has_missing = any(missing_flags[r[id_col].strip()] for r in comp_rows)
        if has_ood_study:
            comp_assignments[comp_id] = "ood_diag"
        elif has_missing:
            # Conservative isolation: ambiguous/missing lineage never enters train.
            comp_assignments[comp_id] = "vault"
        else:
            regular_comps.append(comp_id)

    dev_ratio = float(args.dev_ratio)
    vault_ratio = float(args.vault_ratio)
    ood_ratio = float(args.ood_ratio)
    if dev_ratio < 0 or vault_ratio < 0 or ood_ratio < 0 or (dev_ratio + vault_ratio + ood_ratio) >= 1.0:
        raise ValueError("Split ratios must be >= 0 and sum strictly below 1.0 (remainder goes to train)")

    # Sort deterministically by hash so assignment is reproducible and balanced for small sets.
    ordered_regular = sorted(regular_comps, key=lambda c: stable_unit_float(c, args.seed))
    n_reg = len(ordered_regular)
    n_vault = round(n_reg * vault_ratio) if vault_ratio > 0 else 0
    n_dev = round(n_reg * dev_ratio) if dev_ratio > 0 else 0
    n_ood = round(n_reg * ood_ratio) if (ood_ratio > 0 and not ood_studies) else 0
    if n_reg >= 3:
        if vault_ratio > 0 and n_vault == 0:
            n_vault = 1
        if dev_ratio > 0 and n_dev == 0:
            n_dev = 1
    while n_vault + n_dev + n_ood >= n_reg and n_reg > 0:
        if n_ood > 0:
            n_ood -= 1
        elif n_dev > 1:
            n_dev -= 1
        elif n_vault > 1:
            n_vault -= 1
        else:
            break

    for idx, comp_id in enumerate(ordered_regular):
        if idx < n_vault:
            comp_assignments[comp_id] = "vault"
        elif idx < n_vault + n_dev:
            comp_assignments[comp_id] = "dev"
        elif idx < n_vault + n_dev + n_ood:
            comp_assignments[comp_id] = "ood_diag"
        else:
            comp_assignments[comp_id] = "train"

    split_rows: dict[str, list[dict[str, str]]] = {s: [] for s in SPLIT_ORDER}
    registry: list[dict[str, Any]] = []
    for comp_id in sorted(components):
        sp = comp_assignments[comp_id]
        for r in components[comp_id]:
            rid = r[id_col].strip()
            split_rows[sp].append(r)
            registry.append(
                {
                    "row_id": rid,
                    "entity_id": r.get(entity_col, "").strip() if entity_col else "",
                    "group_id": r.get(group_col, "").strip() if group_col else "",
                    "study_id": r.get(study_col, "").strip() if study_col else "",
                    "parents": parse_parents(r.get(parent_col, "")) if parent_col else [],
                    "component_id": comp_id,
                    "split": sp,
                    "lineage_missing": missing_flags[rid],
                    "allow_train": sp == "train",
                    "allow_ref": sp == "train",
                    "allow_query": sp in PROTECTED_SPLITS,
                }
            )

    for sp in ("dev", "ood_diag", "vault"):
        if not split_rows[sp]:
            coverage_gaps.append(f"{sp}: NO_COVERAGE")

    out_root: Path = args.out
    blind_dir = out_root / "public_blind"
    truth_dir = out_root / "truth"
    vault_dir = out_root / "vault"
    blind_dir.mkdir(parents=True, exist_ok=True)
    truth_dir.mkdir(parents=True, exist_ok=True)
    vault_dir.mkdir(parents=True, exist_ok=True)

    forbidden_cols = set(label_cols) | set(private_cols)
    blind_cols = [c for c in cols if c not in forbidden_cols]
    if id_col not in blind_cols:
        blind_cols = [id_col] + blind_cols

    blind_files: dict[str, str] = {}
    write_csv(blind_dir / "train_public.csv", cols, split_rows["train"])
    blind_files["train_public.csv"] = sha256_file(blind_dir / "train_public.csv")
    for sp in PROTECTED_SPLITS:
        qname = f"{sp}_queries.csv"
        write_csv(blind_dir / qname, blind_cols, split_rows[sp])
        blind_files[qname] = sha256_file(blind_dir / qname)

    write_csv(truth_dir / "dev_truth.csv", cols, split_rows["dev"])
    write_csv(truth_dir / "ood_diag_truth.csv", cols, split_rows["ood_diag"])

    # Serialize vault truth as canonical UTF-8 JSONL before sealing.
    vault_plain = (
        "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True) for r in split_rows["vault"])
        + ("\n" if split_rows["vault"] else "")
    ).encode("utf-8")
    passphrase = args.passphrase
    if not passphrase and args.passphrase_env:
        passphrase = os.environ.get(args.passphrase_env) or None
    sealed_blob, vault_meta = seal_vault(vault_plain, passphrase)
    vault_meta["row_count"] = len(split_rows["vault"])
    vault_meta["row_ids_sha256"] = sha256_bytes(
        json.dumps(sorted(r[id_col].strip() for r in split_rows["vault"])).encode("utf-8")
    )
    (vault_dir / "vault_truth.seal").write_bytes(sealed_blob)
    (vault_dir / "vault_meta.json").write_text(
        json.dumps(vault_meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )

    ref_entities = sorted({r["entity_id"] for r in registry if r["allow_ref"] and r["entity_id"]})
    ref_groups = sorted({r["group_id"] for r in registry if r["allow_ref"] and r["group_id"]})
    ref_allow = {
        "allowed_entities": ref_entities,
        "allowed_groups": ref_groups,
        "source_split": "train",
        "excluded_splits": list(PROTECTED_SPLITS),
    }
    (blind_dir / "reference_allowlist.json").write_text(
        json.dumps(ref_allow, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    blind_files["reference_allowlist.json"] = sha256_file(blind_dir / "reference_allowlist.json")

    blind_manifest = {
        "blind_cols": blind_cols,
        "stripped_cols": sorted(forbidden_cols),
        "files": blind_files,
        "counts": {sp: len(split_rows[sp]) for sp in SPLIT_ORDER},
    }
    (blind_dir / "blind_manifest.json").write_text(
        json.dumps(blind_manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )

    write_jsonl(out_root / "registry.jsonl", registry)

    policy = {
        "seed": args.seed,
        "dev_ratio": dev_ratio,
        "vault_ratio": vault_ratio,
        "ood_ratio": ood_ratio,
        "ood_studies": sorted(ood_studies),
        "allow_study_split": bool(args.allow_study_split),
        "id_col": id_col,
        "entity_col": entity_col,
        "group_col": group_col,
        "study_col": study_col,
        "parent_col": parent_col,
        "label_cols": label_cols,
        "private_cols": private_cols,
    }

    frozen_paths = [
        "public_blind/train_public.csv",
        "public_blind/dev_queries.csv",
        "public_blind/ood_diag_queries.csv",
        "public_blind/vault_queries.csv",
        "public_blind/reference_allowlist.json",
        "public_blind/blind_manifest.json",
        "truth/dev_truth.csv",
        "truth/ood_diag_truth.csv",
        "vault/vault_truth.seal",
        "vault/vault_meta.json",
        "registry.jsonl",
    ]
    frozen_hashes = {rel: sha256_file(out_root / rel) for rel in frozen_paths}
    manifest = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "policy": policy,
        "counts": {sp: len(split_rows[sp]) for sp in SPLIT_ORDER},
        "component_count": len(components),
        "missing_lineage_count": sum(1 for v in missing_flags.values() if v),
        "coverage_gaps": coverage_gaps,
        "vault_cipher_mode": vault_meta["cipher_mode"],
        "frozen_files_sha256": frozen_hashes,
    }
    (out_root / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )

    audit = run_audit(out_root, passphrase=passphrase)
    (out_root / "audit_report.json").write_text(
        json.dumps(audit, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return {"manifest": manifest, "audit": audit}


def load_registry(eval_root: Path) -> list[dict[str, Any]]:
    lines = (eval_root / "registry.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines if line.strip()]


def _pair_overlaps(groups: dict[str, set[str]], pairs: list[tuple[str, str]]) -> dict[str, int]:
    out: dict[str, int] = {}
    for a, b in pairs:
        hit = groups.get(a, set()) & groups.get(b, set())
        if hit:
            out[f"{a}&{b}"] = len(hit)
    return out


def run_audit(eval_root: Path, passphrase: str | None = None) -> dict[str, Any]:
    """Run all 12 zero-overlap and isolation audit checks."""
    manifest = json.loads((eval_root / "manifest.json").read_text(encoding="utf-8"))
    policy = manifest["policy"]
    registry = load_registry(eval_root)
    blind_dir = eval_root / "public_blind"
    truth_dir = eval_root / "truth"
    vault_dir = eval_root / "vault"

    checks: list[dict[str, Any]] = []
    all_pairs = [(SPLIT_ORDER[i], SPLIT_ORDER[j]) for i in range(len(SPLIT_ORDER)) for j in range(i + 1, len(SPLIT_ORDER))]

    def record(cid: int, name: str, passed: bool, detail: Any) -> None:
        checks.append({"id": cid, "name": name, "passed": bool(passed), "detail": detail})

    # 1. row_id_disjoint
    seen_row: dict[str, list[str]] = defaultdict(list)
    split_ids: dict[str, set[str]] = {s: set() for s in SPLIT_ORDER}
    for r in registry:
        seen_row[r["row_id"]].append(r["split"])
        split_ids[r["split"]].add(r["row_id"])
    dups = {k: v for k, v in seen_row.items() if len(v) > 1}
    record(1, "row_id_disjoint", not dups, {"duplicate_or_overlapping_ids": len(dups)})

    # 2. entity_disjoint
    ent_by_split: dict[str, set[str]] = {s: set() for s in SPLIT_ORDER}
    for r in registry:
        if r.get("entity_id"):
            ent_by_split[r["split"]].add(r["entity_id"])
    ent_ov = _pair_overlaps(ent_by_split, all_pairs)
    record(2, "entity_disjoint", not ent_ov, {"overlaps": ent_ov})

    # 3. group_disjoint
    grp_by_split: dict[str, set[str]] = {s: set() for s in SPLIT_ORDER}
    for r in registry:
        if r.get("group_id"):
            grp_by_split[r["split"]].add(r["group_id"])
    grp_ov = _pair_overlaps(grp_by_split, all_pairs)
    record(3, "group_disjoint", not grp_ov, {"overlaps": grp_ov})

    # 4. study_disjoint
    std_by_split: dict[str, set[str]] = {s: set() for s in SPLIT_ORDER}
    for r in registry:
        if r.get("study_id"):
            std_by_split[r["split"]].add(r["study_id"])
    std_ov = _pair_overlaps(std_by_split, all_pairs)
    study_ok = (not std_ov) or bool(policy.get("allow_study_split"))
    record(4, "study_disjoint", study_ok, {"overlaps": std_ov, "allow_study_split": bool(policy.get("allow_study_split"))})

    # 5. lineage_closure (ancestor-descendant cross-split check)
    row_to_split = {r["row_id"]: r["split"] for r in registry}
    cross_lineage = 0
    for r in registry:
        child_sp = r["split"]
        for pid in r.get("parents", []):
            par_sp = row_to_split.get(pid)
            if par_sp is not None and par_sp != child_sp:
                cross_lineage += 1
    record(5, "lineage_closure", cross_lineage == 0, {"cross_split_parent_edges": cross_lineage})

    # 6. public_blind_no_labels
    forbidden_cols = set(policy.get("label_cols", [])) | set(policy.get("private_cols", []))
    leaked_cols: dict[str, list[str]] = {}
    for sp in PROTECTED_SPLITS:
        qpath = blind_dir / f"{sp}_queries.csv"
        _, qcols = load_rows(qpath)
        bad = sorted(set(qcols) & forbidden_cols)
        if bad:
            leaked_cols[qpath.name] = bad
    record(6, "public_blind_no_labels", not leaked_cols, {"leaked_columns": leaked_cols})

    # 7. public_blind_query_counts
    id_col = policy["id_col"]
    vault_meta = json.loads((vault_dir / "vault_meta.json").read_text(encoding="utf-8"))
    count_issues: dict[str, Any] = {}
    for sp in ("dev", "ood_diag"):
        qrows, _ = load_rows(blind_dir / f"{sp}_queries.csv")
        trows, _ = load_rows(truth_dir / f"{sp}_truth.csv")
        qids = {r[id_col].strip() for r in qrows}
        tids = {r[id_col].strip() for r in trows}
        if len(qrows) != len(trows) or qids != tids:
            count_issues[sp] = {"query_count": len(qrows), "truth_count": len(trows), "id_match": qids == tids}
    vqrows, _ = load_rows(blind_dir / "vault_queries.csv")
    vq_ids_sha = sha256_bytes(json.dumps(sorted(r[id_col].strip() for r in vqrows)).encode("utf-8"))
    if len(vqrows) != vault_meta.get("row_count") or vq_ids_sha != vault_meta.get("row_ids_sha256"):
        count_issues["vault"] = {
            "query_count": len(vqrows),
            "meta_count": vault_meta.get("row_count"),
            "ids_sha_match": vq_ids_sha == vault_meta.get("row_ids_sha256"),
        }
    record(7, "public_blind_query_counts", not count_issues, {"issues": count_issues})

    # 8. reference_allowlist_clean
    ref_allow = json.loads((blind_dir / "reference_allowlist.json").read_text(encoding="utf-8"))
    prot_ent = set().union(*(ent_by_split[s] for s in PROTECTED_SPLITS))
    prot_grp = set().union(*(grp_by_split[s] for s in PROTECTED_SPLITS))
    bad_ref_ent = sorted(set(ref_allow.get("allowed_entities", [])) & prot_ent)
    bad_ref_grp = sorted(set(ref_allow.get("allowed_groups", [])) & prot_grp)
    record(
        8,
        "reference_allowlist_clean",
        not bad_ref_ent and not bad_ref_grp,
        {"leaked_entities": len(bad_ref_ent), "leaked_groups": len(bad_ref_grp)},
    )

    # 9. missing_lineage_isolated
    bad_missing = [r["row_id"] for r in registry if r.get("lineage_missing") and r["split"] == "train"]
    record(9, "missing_lineage_isolated", not bad_missing, {"missing_lineage_in_train": len(bad_missing)})

    # 10. vault_integrity
    seal_bytes = (vault_dir / "vault_truth.seal").read_bytes()
    v_ok, v_msg = verify_vault_seal(seal_bytes, vault_meta, passphrase=passphrase)
    record(10, "vault_integrity", v_ok, {"mode": vault_meta.get("cipher_mode"), "status": v_msg})

    # 11. frozen_manifest_sha256
    hash_mismatches: dict[str, str] = {}
    for rel, expected in manifest.get("frozen_files_sha256", {}).items():
        fp = eval_root / rel
        if not fp.exists():
            hash_mismatches[rel] = "missing"
        elif sha256_file(fp) != expected:
            hash_mismatches[rel] = "sha256_mismatch"
    record(11, "frozen_manifest_sha256", not hash_mismatches, {"mismatches": hash_mismatches})

    # 12. no_extra_files_in_public_blind
    allowed_blind = {
        "train_public.csv",
        "dev_queries.csv",
        "ood_diag_queries.csv",
        "vault_queries.csv",
        "reference_allowlist.json",
        "blind_manifest.json",
    }
    actual_blind = {p.name for p in blind_dir.iterdir()} if blind_dir.exists() else set()
    extra = sorted(actual_blind - allowed_blind)
    missing = sorted(allowed_blind - actual_blind)
    record(12, "no_extra_files_in_public_blind", not extra and not missing, {"extra": extra, "missing": missing})

    passed_count = sum(1 for c in checks if c["passed"])
    return {
        "eval_root": str(eval_root),
        "all_passed": passed_count == 12,
        "passed_count": passed_count,
        "total_checks": len(checks),
        "checks": checks,
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
    }


def verify_frozen_unchanged(eval_root: Path, manifest: dict[str, Any]) -> list[str]:
    drifts: list[str] = []
    for rel, expected in manifest.get("frozen_files_sha256", {}).items():
        fp = eval_root / rel
        if not fp.exists() or sha256_file(fp) != expected:
            drifts.append(rel)
    return drifts


def run_admit(args: argparse.Namespace) -> dict[str, Any]:
    eval_root: Path = args.eval_root
    manifest = json.loads((eval_root / "manifest.json").read_text(encoding="utf-8"))
    pre_drifts = verify_frozen_unchanged(eval_root, manifest)
    if pre_drifts:
        raise RuntimeError(f"Frozen manifest already drifted before admission: {pre_drifts}")

    policy = manifest["policy"]
    registry = load_registry(eval_root)
    id_col = args.id_col or policy["id_col"]
    ent_col = args.entity_col if args.entity_col is not None else policy["entity_col"]
    grp_col = args.group_col if args.group_col is not None else policy["group_col"]
    std_col = args.study_col if args.study_col is not None else policy["study_col"]
    par_col = args.parent_col if args.parent_col is not None else policy["parent_col"]

    prot_ids = {r["row_id"] for r in registry if r["split"] in PROTECTED_SPLITS}
    prot_ent = {r["entity_id"] for r in registry if r["split"] in PROTECTED_SPLITS and r["entity_id"]}
    prot_grp = {r["group_id"] for r in registry if r["split"] in PROTECTED_SPLITS and r["group_id"]}
    prot_std = {r["study_id"] for r in registry if r["split"] in PROTECTED_SPLITS and r["study_id"]}
    train_ids = {r["row_id"] for r in registry if r["split"] == "train"}
    train_ent = {r["entity_id"] for r in registry if r["split"] == "train" and r["entity_id"]}
    train_grp = {r["group_id"] for r in registry if r["split"] == "train" and r["group_id"]}

    new_rows, cols = load_rows(args.new_data)
    admitted: list[dict[str, str]] = []
    quarantined: list[dict[str, Any]] = []
    reasons_summary: dict[str, int] = defaultdict(int)

    for r in new_rows:
        rid = r.get(id_col, "").strip()
        ent = r.get(ent_col, "").strip() if ent_col else ""
        grp = r.get(grp_col, "").strip() if grp_col else ""
        std = r.get(std_col, "").strip() if std_col else ""
        parents = parse_parents(r.get(par_col, "")) if par_col else []

        hits: list[str] = []
        if rid in prot_ids:
            hits.append("protected_row_id")
        if ent and ent in prot_ent:
            hits.append("protected_entity")
        if grp and grp in prot_grp:
            hits.append("protected_group")
        if std and std in prot_std and not policy.get("allow_study_split"):
            hits.append("protected_study")
        if any(p in prot_ids for p in parents):
            hits.append("protected_ancestor")
        if args.dataset_kind == "external_eval":
            if rid in train_ids:
                hits.append("train_row_id")
            if ent and ent in train_ent:
                hits.append("train_entity")
            if grp and grp in train_grp:
                hits.append("train_group")
            if any(p in train_ids for p in parents):
                hits.append("train_ancestor")
        if (bool(ent_col) and not ent) or (bool(grp_col) and not grp) or (bool(std_col) and not std):
            hits.append("missing_lineage")

        if hits:
            rec = dict(r)
            rec["quarantine_reasons"] = ";".join(hits)
            quarantined.append(rec)
            for h in hits:
                reasons_summary[h] += 1
        else:
            rec = dict(r)
            rec["admission_route"] = (
                "admit_train_pool" if args.dataset_kind == "train_pool" else "admit_external_eval"
            )
            admitted.append(rec)

    admit_dir = eval_root / "admissions" / args.admission_id
    admit_dir.mkdir(parents=True, exist_ok=True)
    write_csv(admit_dir / "admitted_rows.csv", cols + ["admission_route"], admitted)
    write_csv(admit_dir / "quarantined_rows.csv", cols + ["quarantine_reasons"], quarantined)

    post_drifts = verify_frozen_unchanged(eval_root, manifest)
    if post_drifts:
        raise RuntimeError(f"Frozen manifest mutated during admission: {post_drifts}")

    report = {
        "admission_id": args.admission_id,
        "dataset_kind": args.dataset_kind,
        "source_file": str(args.new_data),
        "source_sha256": sha256_file(args.new_data),
        "total_new_rows": len(new_rows),
        "admitted_count": len(admitted),
        "quarantined_count": len(quarantined),
        "quarantine_reasons": dict(reasons_summary),
        "frozen_files_checked": len(manifest.get("frozen_files_sha256", {})),
        "frozen_sha256_unchanged": len(post_drifts) == 0,
        "admitted_at_utc": datetime.now(timezone.utc).isoformat(),
    }
    (admit_dir / "admission_report.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n"
    )
    return report


def run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="vault_splitter_demo_") as tmp:
        root = Path(tmp)
        data_csv = root / "synthetic.csv"
        rows = []
        # 12 regular studies, each with distinct entities, groups, and a parent->child pair
        for s_idx in range(12):
            study = f"study_{s_idx:02d}"
            grp = f"grp_{s_idx:02d}"
            ent = f"ent_{s_idx:02d}"
            parent_id = f"r_{s_idx:02d}_p"
            child_id = f"r_{s_idx:02d}_c"
            rows.append(
                {
                    "id": parent_id,
                    "entity_id": ent,
                    "group_id": grp,
                    "study_id": study,
                    "parent_id": "",
                    "feature_x": f"{s_idx * 0.1:.2f}",
                    "target": f"{s_idx % 2}",
                }
            )
            rows.append(
                {
                    "id": child_id,
                    "entity_id": ent,
                    "group_id": grp,
                    "study_id": study,
                    "parent_id": parent_id,
                    "feature_x": f"{s_idx * 0.1 + 0.05:.2f}",
                    "target": f"{s_idx % 2}",
                }
            )
        # Explicit OOD study
        rows.append(
            {
                "id": "r_ood_1",
                "entity_id": "ent_ood",
                "group_id": "grp_ood",
                "study_id": "study_ext",
                "parent_id": "",
                "feature_x": "1.99",
                "target": "1",
            }
        )
        # Missing lineage row -> conservatively isolated from train
        rows.append(
            {
                "id": "r_miss_1",
                "entity_id": "",
                "group_id": "grp_miss",
                "study_id": "study_miss",
                "parent_id": "",
                "feature_x": "0.50",
                "target": "0",
            }
        )
        write_csv(data_csv, ["id", "entity_id", "group_id", "study_id", "parent_id", "feature_x", "target"], rows)

        eval_root = root / "eval_v1"
        passphrase = "demo-local-test-passphrase"
        split_args = argparse.Namespace(
            input=data_csv,
            out=eval_root,
            id_col="id",
            entity_col="entity_id",
            group_col="group_id",
            study_col="study_id",
            parent_col="parent_id",
            label_cols="target",
            private_cols="",
            ood_studies="study_ext",
            allow_study_split=False,
            dev_ratio=0.25,
            vault_ratio=0.25,
            ood_ratio=0.0,
            seed=2026,
            passphrase=passphrase,
            passphrase_env=None,
        )
        split_res = run_split(split_args)
        assert split_res["audit"]["all_passed"], f"Expected 12/12 audit pass, got {split_res['audit']}"

        # Admit external batch: 1 clean row + 1 colliding with vault entity
        vault_ent = next(
            r["entity_id"]
            for r in load_registry(eval_root)
            if r["split"] == "vault" and r["entity_id"]
        )
        new_csv = root / "external_new.csv"
        write_csv(
            new_csv,
            ["id", "entity_id", "group_id", "study_id", "parent_id", "feature_x", "target"],
            [
                {
                    "id": "ext_clean_1",
                    "entity_id": "ent_new_clean",
                    "group_id": "grp_new_clean",
                    "study_id": "study_new_clean",
                    "parent_id": "",
                    "feature_x": "0.77",
                    "target": "1",
                },
                {
                    "id": "ext_collide_1",
                    "entity_id": vault_ent,
                    "group_id": "grp_new_2",
                    "study_id": "study_new_2",
                    "parent_id": "",
                    "feature_x": "0.88",
                    "target": "0",
                },
            ],
        )
        admit_res = run_admit(
            argparse.Namespace(
                eval_root=eval_root,
                new_data=new_csv,
                admission_id="demo_batch_01",
                dataset_kind="external_eval",
                id_col=None,
                entity_col=None,
                group_col=None,
                study_col=None,
                parent_col=None,
            )
        )
        assert admit_res["admitted_count"] == 1 and admit_res["quarantined_count"] == 1
        assert admit_res["frozen_sha256_unchanged"]

        # Negative test: inject label column into public_blind/dev_queries.csv and verify audit fails
        dq = eval_root / "public_blind" / "dev_queries.csv"
        drows, dcols = load_rows(dq)
        for dr in drows:
            dr["target"] = "0"
        write_csv(dq, dcols + ["target"], drows)
        bad_audit = run_audit(eval_root, passphrase=passphrase)
        failed_names = [c["name"] for c in bad_audit["checks"] if not c["passed"]]
        assert "public_blind_no_labels" in failed_names and "frozen_manifest_sha256" in failed_names

        print(
            json.dumps(
                {
                    "demo_status": "PASS",
                    "counts": split_res["manifest"]["counts"],
                    "vault_cipher_mode": split_res["manifest"]["vault_cipher_mode"],
                    "audit_initial": f"{split_res['audit']['passed_count']}/{split_res['audit']['total_checks']}",
                    "admit_admitted": admit_res["admitted_count"],
                    "admit_quarantined": admit_res["quarantined_count"],
                    "frozen_sha256_unchanged": admit_res["frozen_sha256_unchanged"],
                    "negative_audit_caught": failed_names,
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Lineage-aware splitter producing public_blind tables, sealed vault, 12 audits, and admission."
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in end-to-end self-test in a temp directory.")
    sub = parser.add_subparsers(dest="command")

    p_sp = sub.add_parser("split", help="Run lineage-aware split, seal vault, and execute 12 audits.")
    p_sp.add_argument("--input", type=Path, required=True)
    p_sp.add_argument("--out", type=Path, required=True)
    p_sp.add_argument("--id-col", default="id")
    p_sp.add_argument("--entity-col", default="")
    p_sp.add_argument("--group-col", default="")
    p_sp.add_argument("--study-col", default="")
    p_sp.add_argument("--parent-col", default="")
    p_sp.add_argument("--label-cols", required=True, help="Comma-separated label columns to strip from public_blind.")
    p_sp.add_argument("--private-cols", default="", help="Optional comma-separated private metadata columns to strip.")
    p_sp.add_argument("--ood-studies", default="", help="Comma-separated study IDs routed to ood_diag.")
    p_sp.add_argument("--allow-study-split", action="store_true", help="Do not merge components by study_col.")
    p_sp.add_argument("--dev-ratio", type=float, default=0.2)
    p_sp.add_argument("--vault-ratio", type=float, default=0.2)
    p_sp.add_argument("--ood-ratio", type=float, default=0.0)
    p_sp.add_argument("--seed", type=int, default=2026)
    p_sp.add_argument("--passphrase", default=None, help="Optional vault passphrase (prefer --passphrase-env).")
    p_sp.add_argument("--passphrase-env", default=None, help="Env var holding vault passphrase.")

    p_au = sub.add_parser("audit", help="Run 12 zero-overlap and isolation audits on an existing split root.")
    p_au.add_argument("--eval-root", type=Path, required=True)
    p_au.add_argument("--passphrase-env", default=None, help="Optional env var to authenticate encrypted vault.")

    p_ad = sub.add_parser("admit", help="Admit new external rows without mutating frozen split SHA-256.")
    p_ad.add_argument("--eval-root", type=Path, required=True)
    p_ad.add_argument("--new-data", type=Path, required=True)
    p_ad.add_argument("--admission-id", required=True)
    p_ad.add_argument("--dataset-kind", choices=["train_pool", "external_eval"], default="external_eval")
    p_ad.add_argument("--id-col", default=None)
    p_ad.add_argument("--entity-col", default=None)
    p_ad.add_argument("--group-col", default=None)
    p_ad.add_argument("--study-col", default=None)
    p_ad.add_argument("--parent-col", default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.demo:
        return run_demo()

    if args.command == "split":
        res = run_split(args)
        print(json.dumps(res["audit"], indent=2, ensure_ascii=False))
        return 0 if res["audit"]["all_passed"] else 2

    if args.command == "audit":
        pw = os.environ.get(args.passphrase_env) if args.passphrase_env else None
        res = run_audit(args.eval_root, passphrase=pw)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["all_passed"] else 2

    if args.command == "admit":
        res = run_admit(args)
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0 if res["frozen_sha256_unchanged"] else 2

    parser.print_help()
    return 1


if __name__ == "__main__":
    sys.exit(main())
