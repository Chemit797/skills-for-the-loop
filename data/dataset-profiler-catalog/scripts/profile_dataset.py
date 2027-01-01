#!/usr/bin/env python3
"""Scan dataset directories/tables to build data dictionary, SHA-256 inventory, and collision report."""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import hashlib
import json
import re
import sys
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

TABLE_EXTS = {".csv", ".tsv", ".json", ".jsonl"}
OPTIONAL_TABLE_EXTS = {".parquet"}
SKIP_DIRS = {".git", "__pycache__", ".ipynb_checkpoints", ".venv", "node_modules"}
BOOL_TOKENS = {"true", "false", "yes", "no"}
INT_RE = re.compile(r"^[+-]?\d+$")
FLOAT_RE = re.compile(r"^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$")
NULL_TOKENS = {"", "na", "n/a", "nan", "none", "null", "."}


def _norm_alias(name: str) -> str:
    stem = Path(name).stem.lower()
    return re.sub(r"[^a-z0-9]+", "", stem)


def _sha256_file(path: Path, max_bytes: int | None = None) -> tuple[str | None, str]:
    size = path.stat().st_size
    if max_bytes is not None and size > max_bytes:
        return None, f"skipped_over_limit({size}>{max_bytes})"
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest(), "hashed"


def _infer_scalar_type(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "bool"
    if isinstance(val, int):
        return "int"
    if isinstance(val, float):
        return "float"
    if isinstance(val, (list, dict)):
        return "nested"
    s = str(val).strip()
    if s.lower() in NULL_TOKENS:
        return "null"
    if s.lower() in BOOL_TOKENS:
        return "bool"
    if INT_RE.match(s):
        return "int"
    if FLOAT_RE.match(s):
        return "float"
    return "str"


def _merge_dtypes(seen: set[str]) -> str:
    clean = seen - {"null"}
    if not clean:
        return "empty/null"
    if len(clean) == 1:
        return next(iter(clean))
    if clean == {"int", "float"}:
        return "float"
    return "mixed(" + ",".join(sorted(clean)) + ")"


def _profile_records_iter(
    rel_path: str,
    rows_iter: Any,
    max_rows: int,
    existing_units: dict[tuple[str, str], str],
) -> tuple[int, bool, list[dict[str, Any]]]:
    col_stats: dict[str, dict[str, Any]] = {}
    row_count = 0
    truncated = False
    for row in rows_iter:
        if row_count >= max_rows:
            truncated = True
            break
        if not isinstance(row, dict):
            continue
        row_count += 1
        for k, v in row.items():
            ck = str(k)
            st = col_stats.setdefault(
                ck,
                {"non_null": 0, "missing": 0, "types": set(), "uniques": set(), "uniq_cap": False, "example": None},
            )
            t = _infer_scalar_type(v)
            if t == "null":
                st["missing"] += 1
            else:
                st["non_null"] += 1
                st["types"].add(t)
                sv = json.dumps(v, ensure_ascii=False) if isinstance(v, (list, dict)) else str(v).strip()
                if st["example"] is None:
                    st["example"] = sv[:80]
                if len(st["uniques"]) < 500:
                    st["uniques"].add(sv)
                else:
                    st["uniq_cap"] = True
        # Account for keys absent in this row later via row_count - non_null
    entries: list[dict[str, Any]] = []
    for col, st in col_stats.items():
        missing = row_count - st["non_null"]
        unit = existing_units.get((rel_path, col)) or existing_units.get(("*", col)) or "<TBD>"
        entries.append(
            {
                "file": rel_path,
                "column": col,
                "dtype": _merge_dtypes(st["types"]),
                "rows_scanned": row_count,
                "non_null": st["non_null"],
                "missing": missing,
                "missing_ratio": round(missing / max(1, row_count), 5),
                "unique_count": len(st["uniques"]),
                "unique_capped": st["uniq_cap"],
                "example": st["example"] if st["example"] is not None else "",
                "units": unit,
            }
        )
    return row_count, truncated, entries


def _profile_table(
    path: Path,
    rel_path: str,
    max_rows: int,
    existing_units: dict[tuple[str, str], str],
) -> tuple[int | None, bool, list[dict[str, Any]], str]:
    ext = path.suffix.lower()
    if ext in (".csv", ".tsv"):
        delim = "\t" if ext == ".tsv" else ","
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh, delimiter=delim)
            if not reader.fieldnames:
                return 0, False, [], "empty_header"
            n, trunc, entries = _profile_records_iter(rel_path, reader, max_rows, existing_units)
            # Ensure all header columns appear even if 0 data rows
            seen_cols = {e["column"] for e in entries}
            for col in reader.fieldnames:
                if col not in seen_cols:
                    entries.append(
                        {
                            "file": rel_path,
                            "column": col,
                            "dtype": "empty/null",
                            "rows_scanned": n,
                            "non_null": 0,
                            "missing": n,
                            "missing_ratio": 1.0 if n else 0.0,
                            "unique_count": 0,
                            "unique_capped": False,
                            "example": "",
                            "units": existing_units.get((rel_path, col), "<TBD>"),
                        }
                    )
            return n, trunc, entries, "ok"
    if ext == ".jsonl":
        def _iter_jsonl() -> Any:
            with path.open("r", encoding="utf-8-sig") as fh:
                for line in fh:
                    s = line.strip()
                    if not s:
                        continue
                    yield json.loads(s)
        n, trunc, entries = _profile_records_iter(rel_path, _iter_jsonl(), max_rows, existing_units)
        return n, trunc, entries, "ok"
    if ext == ".json":
        obj = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(obj, list) and all(isinstance(x, dict) for x in obj[:50]):
            n, trunc, entries = _profile_records_iter(rel_path, iter(obj), max_rows, existing_units)
            return n, trunc, entries, "ok"
        if isinstance(obj, dict):
            for key in ("records", "items", "rows", "data"):
                if isinstance(obj.get(key), list) and obj[key] and isinstance(obj[key][0], dict):
                    n, trunc, entries = _profile_records_iter(rel_path, iter(obj[key]), max_rows, existing_units)
                    return n, trunc, entries, f"ok(key={key})"
            n, trunc, entries = _profile_records_iter(rel_path, iter([obj]), max_rows, existing_units)
            return n, trunc, entries, "ok(single_object)"
        return None, False, [], "non_tabular_json"
    if ext == ".parquet":
        try:
            import pandas as pd  # type: ignore
            df = pd.read_parquet(path)
            records = df.head(max_rows).to_dict(orient="records")
            n, trunc, entries = _profile_records_iter(rel_path, iter(records), max_rows, existing_units)
            return len(df), len(df) > max_rows, entries, "ok(pandas)"
        except Exception as exc:
            return None, False, [], f"skipped_parquet({exc.__class__.__name__})"
    return None, False, [], "non_tabular"


def _load_existing_units(path: str | None) -> dict[tuple[str, str], str]:
    units: dict[tuple[str, str], str] = {}
    if not path:
        return units
    p = Path(path)
    if not p.exists():
        return units
    with p.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            u = (row.get("units") or "").strip()
            col = (row.get("column") or "").strip()
            f = (row.get("file") or "*").strip()
            if u and u != "<TBD>" and col:
                units[(f, col)] = u
    return units


def scan_target(
    target: Path,
    *,
    max_depth: int,
    max_rows: int,
    skip_hash_mb: float | None,
    existing_units: dict[tuple[str, str], str],
    include_exts: set[str] | None,
) -> dict[str, Any]:
    if target.is_file():
        root = target.parent
        files = [target]
    else:
        root = target
        files = []
        for p in sorted(root.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(root)
            if any(part in SKIP_DIRS for part in rel.parts):
                continue
            if len(rel.parts) - 1 > max_depth:
                continue
            if include_exts and p.suffix.lower() not in include_exts:
                continue
            files.append(p)

    max_bytes = int(skip_hash_mb * 1024 * 1024) if skip_hash_mb is not None else None
    inventory: list[dict[str, Any]] = []
    dictionary: list[dict[str, Any]] = []
    by_filename: dict[str, list[str]] = defaultdict(list)
    by_alias: dict[str, list[str]] = defaultdict(list)
    by_sha: dict[str, list[str]] = defaultdict(list)
    col_aliases: dict[str, list[str]] = defaultdict(list)

    total_bytes = 0
    for f in files:
        rel_posix = f.relative_to(root).as_posix()
        st = f.stat()
        total_bytes += st.st_size
        sha, hash_status = _sha256_file(f, max_bytes=max_bytes)
        by_filename[f.name.lower()].append(rel_posix)
        by_alias[_norm_alias(f.name)].append(rel_posix)
        if sha:
            by_sha[sha].append(rel_posix)

        rows_scanned: int | None = None
        truncated = False
        table_status = "non_tabular"
        ext = f.suffix.lower()
        if ext in TABLE_EXTS or ext in OPTIONAL_TABLE_EXTS:
            try:
                rows_scanned, truncated, entries, table_status = _profile_table(f, rel_posix, max_rows, existing_units)
                dictionary.extend(entries)
                for e in entries:
                    col_aliases[re.sub(r"[^a-z0-9]+", "", e["column"].lower())].append(f"{rel_posix}::{e['column']}")
            except Exception as exc:
                table_status = f"error({exc.__class__.__name__}: {exc})"

        inventory.append(
            {
                "path": rel_posix,
                "filename": f.name,
                "ext": ext,
                "size_bytes": st.st_size,
                "mtime_utc": dt.datetime.fromtimestamp(st.st_mtime, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "sha256": sha,
                "hash_status": hash_status,
                "table_status": table_status,
                "rows_scanned": rows_scanned,
                "rows_truncated": truncated,
            }
        )

    dup_filenames = [{"key": k, "paths": v} for k, v in sorted(by_filename.items()) if len(v) > 1]
    alias_collisions = []
    for k, paths in sorted(by_alias.items()):
        if not k or len(paths) < 2:
            continue
        exact_names = {Path(p).name.lower() for p in paths}
        if len(exact_names) > 1:
            alias_collisions.append({"normalized": k, "paths": paths})
    dup_contents = [{"sha256": k, "paths": v} for k, v in sorted(by_sha.items()) if len(v) > 1]
    col_alias_collisions = []
    for k, refs in sorted(col_aliases.items()):
        if not k or len(refs) < 2:
            continue
        raw_cols = {r.split("::", 1)[1] for r in refs}
        if len(raw_cols) > 1:
            col_alias_collisions.append({"normalized": k, "columns": sorted(refs)})

    return {
        "meta": {
            "root_name": target.name,
            "generated_at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "n_files": len(inventory),
            "total_bytes": total_bytes,
            "n_dictionary_rows": len(dictionary),
            "max_rows_per_table": max_rows,
        },
        "inventory": inventory,
        "dictionary": dictionary,
        "collisions": {
            "duplicate_filenames": dup_filenames,
            "filename_alias_collisions": alias_collisions,
            "duplicate_sha256_content": dup_contents,
            "column_alias_collisions": col_alias_collisions,
        },
    }


def render_markdown(catalog: dict[str, Any]) -> str:
    m = catalog["meta"]
    c = catalog["collisions"]
    lines = [
        f"# Dataset Catalog: {m['root_name']}",
        "",
        f"- Generated: `{m['generated_at']}`",
        f"- Files: `{m['n_files']}` | Total bytes: `{m['total_bytes']}` | Dictionary entries: `{m['n_dictionary_rows']}`",
        "",
        "## Collision & Duplicate Alerts",
        "",
        f"- Duplicate filenames (exact, case-insensitive): `{len(c['duplicate_filenames'])}`",
        f"- Filename alias collisions (normalized stem): `{len(c['filename_alias_collisions'])}`",
        f"- Duplicate SHA-256 content: `{len(c['duplicate_sha256_content'])}`",
        f"- Column alias collisions: `{len(c['column_alias_collisions'])}`",
    ]
    for title, key in (
        ("Duplicate Filenames", "duplicate_filenames"),
        ("Alias Collisions", "filename_alias_collisions"),
        ("Duplicate SHA-256", "duplicate_sha256_content"),
        ("Column Alias Collisions", "column_alias_collisions"),
    ):
        items = c[key]
        if items:
            lines.append("")
            lines.append(f"### {title}")
            for it in items[:25]:
                vals = it.get("paths") or it.get("columns") or []
                lines.append(f"- `{it.get('key') or it.get('normalized') or it.get('sha256', '')[:12]}`: " + ", ".join(f"`{x}`" for x in vals))

    lines.extend(["", "## SHA-256 File Inventory", "", "| Path | Bytes | Rows | Status | SHA-256 (prefix) |", "| --- | ---: | ---: | --- | --- |"])
    for it in catalog["inventory"][:200]:
        sha_p = it["sha256"][:12] if it["sha256"] else it["hash_status"]
        rows_s = str(it["rows_scanned"]) + ("+" if it["rows_truncated"] else "") if it["rows_scanned"] is not None else "-"
        lines.append(f"| `{it['path']}` | {it['size_bytes']} | {rows_s} | {it['table_status']} | `{sha_p}` |")

    lines.extend(["", "## Data Dictionary (excerpt)", "", "| File | Column | dtype | Missing | Unique | Example | Units |", "| --- | --- | --- | ---: | ---: | --- | --- |"])
    for e in catalog["dictionary"][:200]:
        ex = str(e["example"]).replace("|", "\\|")[:40]
        uniq = str(e["unique_count"]) + ("+" if e["unique_capped"] else "")
        lines.append(
            f"| `{e['file']}` | `{e['column']}` | {e['dtype']} | {e['missing']} ({e['missing_ratio']:.1%}) | {uniq} | {ex} | `{e['units']}` |"
        )
    return "\n".join(lines) + "\n"


def _write_demo_dataset(demo_dir: Path) -> None:
    (demo_dir / "raw").mkdir(parents=True, exist_ok=True)
    (demo_dir / "processed").mkdir(parents=True, exist_ok=True)
    samples = (
        "sample_id,batch,dose_uM,response,is_ctrl\n"
        "S01,B1,0.0,0.02,true\n"
        "S02,B1,1.5,0.48,false\n"
        "S03,B2,3.0,,false\n"
        "S04,B2,10.0,1.25,false\n"
    )
    (demo_dir / "raw" / "samples.csv").write_text(samples, encoding="utf-8", newline="\n")
    (demo_dir / "processed" / "samples.csv").write_text(samples, encoding="utf-8", newline="\n")  # dup filename + dup sha256
    (demo_dir / "raw" / "sample_meta.tsv").write_text(
        "sample-id\torganism\tqc_score\nS01\thuman\t0.95\nS02\thuman\t0.89\nS03\tmouse\t0.77\n",
        encoding="utf-8",
        newline="\n",
    )
    (demo_dir / "processed" / "samples-v2.csv").write_text(
        "sample_id,batch,dose_uM,response\nS01,B1,0.0,0.01\n",
        encoding="utf-8",
        newline="\n",
    )
    (demo_dir / "raw" / "Samples.tsv").write_text(
        "SampleID\tnote\nS01\talias_test\n",
        encoding="utf-8",
        newline="\n",
    )
    (demo_dir / "raw" / "events.jsonl").write_text(
        '{"event_id": 1, "status": "ok", "metric": 0.81}\n{"event_id": 2, "status": "warn", "metric": null}\n',
        encoding="utf-8",
        newline="\n",
    )


def build_arg_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Build data dictionary, SHA-256 inventory, and duplicate/alias collision report.")
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--input", help="Dataset directory or single table file.")
    src.add_argument("--demo", action="store_true", help="Run on a temporary synthetic dataset directory.")
    p.add_argument("--out-dir", default="catalog_out", help="Output directory for catalog artifacts.")
    p.add_argument("--max-depth", type=int, default=6, help="Max directory recursion depth.")
    p.add_argument("--max-rows", type=int, default=50000, help="Max rows scanned per table.")
    p.add_argument("--skip-hash-mb", type=float, default=None, help="Skip SHA-256 for files larger than this MB limit.")
    p.add_argument("--include-ext", default=None, help="Comma-separated extensions to include (e.g., .csv,.tsv,.h5ad).")
    p.add_argument("--preserve-units", default=None, help="Existing dictionary.csv path to carry over filled units.")
    return p


def main() -> int:
    args = build_arg_parser().parse_args()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    include_exts = None
    if args.include_ext:
        include_exts = {x.strip().lower() if x.strip().startswith(".") else "." + x.strip().lower() for x in args.include_ext.split(",") if x.strip()}
    existing_units = _load_existing_units(args.preserve_units)

    if args.demo:
        with tempfile.TemporaryDirectory(prefix="dataset_profiler_demo_") as tmp:
            demo_dir = Path(tmp) / "demo_dataset"
            _write_demo_dataset(demo_dir)
            catalog = scan_target(
                demo_dir,
                max_depth=args.max_depth,
                max_rows=args.max_rows,
                skip_hash_mb=args.skip_hash_mb,
                existing_units=existing_units,
                include_exts=include_exts,
            )
    else:
        target = Path(args.input)
        if not target.exists():
            print(f"[ERROR] Path not found: {target}", file=sys.stderr)
            return 2
        catalog = scan_target(
            target,
            max_depth=args.max_depth,
            max_rows=args.max_rows,
            skip_hash_mb=args.skip_hash_mb,
            existing_units=existing_units,
            include_exts=include_exts,
        )

    json_path = out_dir / "catalog.json"
    md_path = out_dir / "catalog.md"
    dict_csv = out_dir / "dictionary.csv"

    json_path.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    md_path.write_text(render_markdown(catalog), encoding="utf-8", newline="\n")
    fieldnames = ["file", "column", "dtype", "rows_scanned", "non_null", "missing", "missing_ratio", "unique_count", "unique_capped", "example", "units"]
    with dict_csv.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames, lineterminator="\n")
        w.writeheader()
        for row in catalog["dictionary"]:
            w.writerow(row)

    c = catalog["collisions"]
    print(
        f"[OK] wrote {out_dir} | files={catalog['meta']['n_files']} dict_rows={catalog['meta']['n_dictionary_rows']} "
        f"dup_names={len(c['duplicate_filenames'])} alias_hits={len(c['filename_alias_collisions'])} "
        f"dup_sha={len(c['duplicate_sha256_content'])} col_alias={len(c['column_alias_collisions'])}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
