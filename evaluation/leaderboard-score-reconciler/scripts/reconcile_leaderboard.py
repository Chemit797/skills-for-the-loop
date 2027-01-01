#!/usr/bin/env python3
"""Deterministic Decimal leaderboard recomputer separating observed fields from computed ranks."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import tempfile
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN, ROUND_HALF_UP, localcontext
from pathlib import Path
from typing import Any

ROUNDING_MODES = {"half_up": ROUND_HALF_UP, "half_even": ROUND_HALF_EVEN}
DECIMAL_RE = re.compile(r"^[+-]?(?:\d+(?:\.\d+)?|\.\d+)(?:[eE][+-]?\d+)?$")
HEADER_KEYS = {"date", "content-type", "content-length", "etag", "last-modified"}


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def unique_object_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key detected in snapshot")
    return obj


def reject_nonfinite_json(token: str) -> Any:
    raise ValueError(f"Non-finite JSON numeric constant rejected: {token}")


def to_decimal(value: Any, allow_none: bool = True) -> Decimal | None:
    if value is None:
        if allow_none:
            return None
        raise ValueError("Missing required numeric value")
    if isinstance(value, bool):
        raise ValueError(f"Boolean is not a valid score: {value!r}")
    if isinstance(value, Decimal):
        if not value.is_finite():
            raise ValueError(f"Non-finite Decimal rejected: {value}")
        return value
    text = str(value).strip()
    if text == "" or text.lower() in {"none", "null", "na"}:
        if allow_none:
            return None
        raise ValueError("Empty required numeric value")
    if not DECIMAL_RE.match(text):
        raise ValueError(f"Invalid or non-finite score string: {value!r}")
    try:
        dec = Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"Invalid Decimal value: {value!r}") from exc
    if not dec.is_finite():
        raise ValueError(f"Non-finite Decimal rejected: {value!r}")
    return dec


def render_decimal(x: Decimal) -> str:
    return format(x if x != 0 else abs(x), "f")


def read_headers(path: Path | None) -> dict[str, str]:
    if path is None or not path.exists():
        return {}
    out: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if ":" not in line:
            continue
        name, val = line.split(":", 1)
        if name.strip().lower() in HEADER_KEYS:
            out[name.strip().lower()] = val.strip()
    return out


def load_entries(
    snapshot: Path,
    entries_key: str | None = None,
    count_key: str | None = None,
) -> tuple[list[dict[str, Any]], int | None, int]:
    raw_bytes = snapshot.read_bytes()
    if snapshot.suffix.lower() == ".csv":
        text = raw_bytes.decode("utf-8-sig")
        rows = list(csv.DictReader(text.splitlines()))
        return rows, None, len(raw_bytes)

    payload = json.loads(
        raw_bytes.decode("utf-8-sig"),
        parse_float=str,
        parse_int=str,
        object_pairs_hook=unique_object_pairs,
        parse_constant=reject_nonfinite_json,
    )
    if isinstance(payload, list):
        return payload, None, len(raw_bytes)
    if not isinstance(payload, dict):
        raise ValueError("JSON snapshot must be an object or array")
    key = entries_key or "entries"
    entries = payload.get(key)
    if not isinstance(entries, list):
        raise ValueError(f"Expected array at top-level key '{key}'")
    declared: int | None = None
    if count_key and count_key in payload:
        declared = int(str(payload[count_key]))
        if declared != len(entries):
            raise ValueError(f"Snapshot count mismatch: {count_key}={declared}, observed={len(entries)}")
    return entries, declared, len(raw_bytes)


def parse_filters(items: list[str] | None) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in items or []:
        if "=" not in raw:
            raise ValueError(f"Filter must be key=value, got {raw!r}")
        k, v = raw.split("=", 1)
        out[k.strip()] = v.strip()
    return out


def matches_filters(entry: dict[str, Any], filters: dict[str, str]) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    for key, expected in filters.items():
        if key not in entry:
            reasons.append(f"missing_filter_field:{key}")
            continue
        actual = entry[key]
        if isinstance(actual, bool):
            actual_str = "true" if actual else "false"
        else:
            actual_str = str(actual).strip()
        if actual_str.lower() != expected.lower() if expected.lower() in {"true", "false"} else actual_str != expected:
            reasons.append(f"filter_mismatch:{key}={actual_str}")
    return len(reasons) == 0, reasons


def reconcile(
    snapshot: Path,
    id_col: str = "id",
    score_col: str = "score",
    display_col: str | None = None,
    entries_key: str | None = None,
    count_key: str | None = None,
    filters: dict[str, str] | None = None,
    direction: str = "higher",
    weights: dict[str, float] | None = None,
    normalize_weights: bool = False,
    allow_partial: bool = False,
    places: int = 4,
    rounding: str = "half_up",
    pair: tuple[str, str] | None = None,
    headers_path: Path | None = None,
) -> dict[str, Any]:
    if direction not in {"higher", "lower"}:
        raise ValueError("direction must be 'higher' or 'lower'")
    if rounding not in ROUNDING_MODES:
        raise ValueError(f"rounding must be one of {sorted(ROUNDING_MODES)}")
    if not (0 <= places <= 18):
        raise ValueError("places must be in [0, 18]")

    with localcontext() as ctx:
        ctx.prec = 60
        entries, declared_count, raw_byte_len = load_entries(snapshot, entries_key=entries_key, count_key=count_key)
        step = Decimal(1).scaleb(-places)
        round_mode = ROUNDING_MODES[rounding]
        eff_filters = filters or {}

        dec_weights: dict[str, Decimal] | None = None
        if weights:
            dec_weights = {k: to_decimal(str(v), allow_none=False) for k, v in weights.items()}
            if any(w <= 0 for w in dec_weights.values()):
                raise ValueError("All weights must be strictly positive")
            if normalize_weights:
                wsum = sum(dec_weights.values(), Decimal("0"))
                dec_weights = {k: w / wsum for k, w in dec_weights.items()}

        seen_ids: set[str] = set()
        scored: list[dict[str, Any]] = []
        excluded: list[dict[str, Any]] = []

        for idx, entry in enumerate(entries, 1):
            if not isinstance(entry, dict):
                raise ValueError(f"Entry #{idx} is not an object")
            eid = str(entry.get(id_col, "")).strip()
            if not eid:
                raise ValueError(f"Entry #{idx} is missing '{id_col}'")
            if eid in seen_ids:
                raise ValueError(f"Duplicate entry ID detected: '{eid}'")
            seen_ids.add(eid)

            ok_flt, flt_reasons = matches_filters(entry, eff_filters)
            if not ok_flt:
                excluded.append({"id": eid, "reasons": flt_reasons})
                continue

            comp_observed: dict[str, str | None] = {}
            partial_renorm = False
            if dec_weights is not None:
                present: dict[str, Decimal] = {}
                missing: list[str] = []
                for col in dec_weights:
                    val = to_decimal(entry.get(col), allow_none=True)
                    comp_observed[col] = render_decimal(val) if val is not None else None
                    if val is None:
                        missing.append(col)
                    else:
                        present[col] = val
                if missing and not (allow_partial and present):
                    excluded.append({"id": eid, "reasons": [f"incomplete_components:{','.join(missing)}"]})
                    continue
                if missing:
                    wsum = sum(dec_weights[c] for c in present)
                    raw_score = sum(present[c] * (dec_weights[c] / wsum) for c in present)
                    partial_renorm = True
                else:
                    raw_score = sum(present[c] * dec_weights[c] for c in present)
            else:
                raw_score = to_decimal(entry.get(score_col), allow_none=True)
                if raw_score is None:
                    excluded.append({"id": eid, "reasons": [f"missing_score:{score_col}"]})
                    continue

            disp_check: str | None = None
            disp_raw: str | None = None
            if display_col and entry.get(display_col) is not None and str(entry.get(display_col)).strip() != "":
                disp_val = to_decimal(entry.get(display_col), allow_none=False)
                disp_raw = render_decimal(disp_val)
                rounded_raw = raw_score.quantize(step, rounding=round_mode)
                disp_check = "ok" if rounded_raw == disp_val else "mismatch"
                if disp_check == "mismatch":
                    excluded.append(
                        {
                            "id": eid,
                            "reasons": ["display_mismatch"],
                            "observed_display": disp_raw,
                            "expected_rounded_from_raw": render_decimal(rounded_raw),
                        }
                    )
                    continue

            scored.append(
                {
                    "id": eid,
                    "raw_score": raw_score,
                    "display_observed": disp_raw,
                    "display_check": disp_check,
                    "rank_field_present": "rank" in entry and entry["rank"] not in (None, ""),
                    "rank_observed": entry.get("rank") if "rank" in entry else None,
                    "components_observed": comp_observed if dec_weights else None,
                    "partial_renormalized": partial_renorm,
                }
            )

        denom = len(scored)
        all_scores = [s["raw_score"] for s in scored]
        top_score = (max(all_scores) if direction == "higher" else min(all_scores)) if all_scores else None

        standings: list[dict[str, Any]] = []
        by_id: dict[str, dict[str, Any]] = {}
        for item in scored:
            sc = item["raw_score"]
            better = sum(1 for x in all_scores if (x > sc if direction == "higher" else x < sc))
            ties = sum(1 for x in all_scores if x == sc)
            rank_comp = better + 1
            gap_top = (sc - top_score) if top_score is not None else None
            rec = {
                "id": item["id"],
                "observed": {
                    "score_raw": render_decimal(sc) if dec_weights is None else None,
                    "display": item["display_observed"],
                    "rank_field_present": item["rank_field_present"],
                    "rank_observed": item["rank_observed"],
                    "components": item["components_observed"],
                },
                "computed": {
                    "score_used_unrounded": render_decimal(sc),
                    "score_rounded": render_decimal(sc.quantize(step, rounding=round_mode)),
                    "rank_computed": rank_comp,
                    "tie_count": ties,
                    "rank_denominator": denom,
                    "raw_gap_to_top": render_decimal(gap_top) if gap_top is not None else None,
                    "display_check": item["display_check"],
                    "partial_renormalized": item["partial_renormalized"],
                },
            }
            standings.append(rec)
            by_id[item["id"]] = rec

        standings.sort(key=lambda r: (r["computed"]["rank_computed"], r["id"]))

        pair_res: dict[str, Any] | None = None
        if pair is not None:
            id_a, id_b = pair
            if id_a not in by_id or id_b not in by_id:
                pair_res = {"pair": [id_a, id_b], "status": "unavailable", "missing": [x for x in pair if x not in by_id]}
            else:
                sa = Decimal(by_id[id_a]["computed"]["score_used_unrounded"])
                sb = Decimal(by_id[id_b]["computed"]["score_used_unrounded"])
                delta = sa - sb
                ra = by_id[id_a]["computed"]["rank_computed"]
                rb = by_id[id_b]["computed"]["rank_computed"]
                better_id = "tie" if delta == 0 else (id_a if (delta > 0 if direction == "higher" else delta < 0) else id_b)
                pair_res = {
                    "pair": [id_a, id_b],
                    "status": "ok",
                    "raw_delta_a_minus_b": render_decimal(delta),
                    "rounded_delta_a_minus_b": render_decimal(delta.quantize(step, rounding=round_mode)),
                    "raw_tie": delta == 0,
                    "rank_a": ra,
                    "rank_b": rb,
                    "position_gap_b_minus_a": rb - ra,
                    "better_in_pair": better_id,
                }

        return {
            "snapshot": str(snapshot),
            "snapshot_sha256": sha256_file(snapshot),
            "snapshot_bytes": raw_byte_len,
            "retrieval_response_headers": read_headers(headers_path),
            "declared_vs_observed_counts": {
                "declared": declared_count,
                "observed": len(entries),
                "scored_denominator": denom,
                "excluded_count": len(excluded),
            },
            "filters_applied": eff_filters,
            "direction": direction,
            "rounding": {"places": places, "mode": rounding},
            "weights_applied": ({k: render_decimal(v) for k, v in dec_weights.items()} if dec_weights else None),
            "rank_method": "competition_rank: 1 + count(strictly better); ties share minimum rank",
            "api_exposes_rank_field_for_any": any(s["observed"]["rank_field_present"] for s in standings),
            "observed_vs_computed_standings": standings,
            "pair_comparison": pair_res,
            "excluded_entries": excluded,
            "computed_at_utc": datetime.now(timezone.utc).isoformat(),
            "interpretation_limit": "Snapshot score and recomputed position do not identify causal model effects; computed ranks are not API-returned rank fields.",
        }


def compare_snapshots(base_rep: dict[str, Any], other_rep: dict[str, Any]) -> dict[str, Any]:
    with localcontext() as ctx:
        ctx.prec = 60
        b_map = {r["id"]: r for r in base_rep["observed_vs_computed_standings"]}
        o_map = {r["id"]: r for r in other_rep["observed_vs_computed_standings"]}
        shared = sorted(set(b_map) & set(o_map))
        drifts: list[dict[str, Any]] = []
        for eid in shared:
            bs = Decimal(b_map[eid]["computed"]["score_used_unrounded"])
            os_ = Decimal(o_map[eid]["computed"]["score_used_unrounded"])
            br = b_map[eid]["computed"]["rank_computed"]
            or_ = o_map[eid]["computed"]["rank_computed"]
            if bs != os_ or br != or_:
                drifts.append(
                    {
                        "id": eid,
                        "score_delta_new_minus_base": render_decimal(os_ - bs),
                        "rank_base": br,
                        "rank_new": or_,
                        "rank_delta_new_minus_base": or_ - br,
                    }
                )
        return {
            "base_sha256": base_rep["snapshot_sha256"],
            "new_sha256": other_rep["snapshot_sha256"],
            "added_ids": sorted(set(o_map) - set(b_map)),
            "removed_ids": sorted(set(b_map) - set(o_map)),
            "drifted_entries": drifts,
        }


def run_demo() -> int:
    with tempfile.TemporaryDirectory(prefix="reconcile_lb_demo_") as tmp:
        root = Path(tmp)
        snap_json = root / "lb_raw.json"
        payload = {
            "num_entries": 5,
            "entries": [
                {"id": "m1", "score": 0.90004, "display": "0.9000", "partition": "test", "is_final": True},
                {"id": "m2", "score": 0.90001, "display": "0.9000", "partition": "test", "is_final": True},
                {"id": "m3", "score": 0.85000, "display": "0.8500", "partition": "test", "is_final": True},
                {"id": "m4", "score": 0.85000, "display": "0.8500", "partition": "test", "is_final": True},
                {"id": "m5", "score": 0.99000, "display": "0.9900", "partition": "dev", "is_final": False},
            ],
        }
        snap_json.write_text(json.dumps(payload), encoding="utf-8", newline="\n")
        rep = reconcile(
            snap_json,
            id_col="id",
            score_col="score",
            display_col="display",
            entries_key="entries",
            count_key="num_entries",
            filters={"partition": "test", "is_final": "true"},
            direction="higher",
            places=4,
            rounding="half_up",
            pair=("m1", "m2"),
        )
        assert rep["declared_vs_observed_counts"]["scored_denominator"] == 4
        assert rep["pair_comparison"]["raw_delta_a_minus_b"] == "0.00003"
        assert rep["pair_comparison"]["rounded_delta_a_minus_b"] == "0.0000"
        assert rep["pair_comparison"]["raw_tie"] is False
        assert rep["observed_vs_computed_standings"][2]["computed"]["tie_count"] == 2
        assert rep["api_exposes_rank_field_for_any"] is False

        # Display mismatch detection & duplicate ID rejection
        bad_disp = root / "bad_disp.csv"
        bad_disp.write_text("id,score,display\na,0.12349,0.1234\nb,0.20000,0.2000\n", encoding="utf-8", newline="\n")
        rep_bad_disp = reconcile(bad_disp, display_col="display", places=4, rounding="half_up")
        assert rep_bad_disp["excluded_entries"][0]["reasons"] == ["display_mismatch"]

        dup_csv = root / "dup.csv"
        dup_csv.write_text("id,score\na,0.5\na,0.6\n", encoding="utf-8", newline="\n")
        dup_rejected = False
        try:
            reconcile(dup_csv)
        except ValueError:
            dup_rejected = True
        assert dup_rejected

        # Weighted multi-task CSV with missing component excluded
        multi_csv = root / "multi.csv"
        multi_csv.write_text(
            "id,task_a,task_b\nx,0.8,0.6\ny,0.9,\nz,0.5,0.5\n", encoding="utf-8", newline="\n"
        )
        rep_w = reconcile(multi_csv, weights={"task_a": 0.4, "task_b": 0.6}, normalize_weights=True)
        assert rep_w["declared_vs_observed_counts"]["scored_denominator"] == 2
        assert rep_w["excluded_entries"][0]["id"] == "y"

        # Snapshot drift comparison
        snap2 = root / "lb_raw_v2.json"
        payload2 = json.loads(json.dumps(payload))
        payload2["entries"][1]["score"] = 0.91000
        payload2["entries"][1]["display"] = "0.9100"
        snap2.write_text(json.dumps(payload2), encoding="utf-8", newline="\n")
        rep2 = reconcile(snap2, display_col="display", entries_key="entries", count_key="num_entries", filters={"partition": "test", "is_final": "true"})
        drift = compare_snapshots(rep, rep2)
        assert len(drift["drifted_entries"]) == 2

        print(
            json.dumps(
                {
                    "demo_status": "PASS",
                    "pair_raw_delta": rep["pair_comparison"]["raw_delta_a_minus_b"],
                    "pair_rounded_delta": rep["pair_comparison"]["rounded_delta_a_minus_b"],
                    "tie_count_at_m3": rep["observed_vs_computed_standings"][2]["computed"]["tie_count"],
                    "display_mismatch_caught": rep_bad_disp["excluded_entries"][0]["reasons"],
                    "duplicate_id_rejected": dup_rejected,
                    "weighted_missing_excluded": rep_w["excluded_entries"][0]["id"],
                    "drift_count": len(drift["drifted_entries"]),
                },
                indent=2,
                ensure_ascii=False,
            )
        )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Deterministic Decimal leaderboard recomputer separating observed fields from computed ranks."
    )
    parser.add_argument("--demo", action="store_true", help="Run built-in self-test.")
    parser.add_argument("--snapshot", type=Path, help="Raw JSON or CSV snapshot file.")
    parser.add_argument("--compare-snapshot", type=Path, default=None, help="Optional second snapshot to diff.")
    parser.add_argument("--headers", type=Path, default=None, help="Optional saved HTTP headers file.")
    parser.add_argument("--entries-key", default=None)
    parser.add_argument("--count-key", default=None)
    parser.add_argument("--id-col", default="id")
    parser.add_argument("--score-col", default="score")
    parser.add_argument("--display-col", default=None)
    parser.add_argument("--filters", nargs="*", default=[])
    parser.add_argument("--direction", choices=["higher", "lower"], default="higher")
    parser.add_argument("--weights", default=None, help="JSON dict of task_col -> positive weight.")
    parser.add_argument("--normalize-weights", action="store_true")
    parser.add_argument("--allow-partial", action="store_true")
    parser.add_argument("--places", type=int, default=4)
    parser.add_argument("--rounding", choices=sorted(ROUNDING_MODES), default="half_up")
    parser.add_argument("--pair", nargs=2, metavar=("ID_A", "ID_B"), default=None)
    parser.add_argument("--out", type=Path, default=None)
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.demo:
        return run_demo()
    if not args.snapshot:
        parser.print_help()
        return 1

    weights = json.loads(args.weights) if args.weights else None
    filters = parse_filters(args.filters)
    pair = tuple(args.pair) if args.pair else None
    rep = reconcile(
        args.snapshot,
        id_col=args.id_col,
        score_col=args.score_col,
        display_col=args.display_col,
        entries_key=args.entries_key,
        count_key=args.count_key,
        filters=filters,
        direction=args.direction,
        weights=weights,
        normalize_weights=args.normalize_weights,
        allow_partial=args.allow_partial,
        places=args.places,
        rounding=args.rounding,
        pair=pair,
        headers_path=args.headers,
    )
    if args.compare_snapshot is not None:
        rep2 = reconcile(
            args.compare_snapshot,
            id_col=args.id_col,
            score_col=args.score_col,
            display_col=args.display_col,
            entries_key=args.entries_key,
            count_key=args.count_key,
            filters=filters,
            direction=args.direction,
            weights=weights,
            normalize_weights=args.normalize_weights,
            allow_partial=args.allow_partial,
            places=args.places,
            rounding=args.rounding,
        )
        rep["snapshot_comparison"] = compare_snapshots(rep, rep2)

    text = json.dumps(rep, indent=2, ensure_ascii=False) + "\n"
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8", newline="\n")
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
