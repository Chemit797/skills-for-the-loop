#!/usr/bin/env python3
"""Pure-stdlib deadline, quota, freeze-cutoff, and 5-gate planner."""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from typing import Sequence

REQUIRED_GATES = (
    "compute_auth",
    "scientific_go",
    "exploratory_admission",
    "delivery_pass",
    "external_submit_auth",
)


def compute_prep_hours(
    scorer_hours: float,
    baseline_hours: float,
    prep_mode: str,
    extra_prep_hours: float = 0.0,
) -> float:
    base = max(scorer_hours, baseline_hours) if prep_mode == "parallel" else (scorer_hours + baseline_hours)
    return round(base + extra_prep_hours, 4)


def compute_schedule(
    hours_left: float,
    prep_hours: float,
    delivery_margin_hours: float,
    round_hours: float,
    preserve_rounds: Sequence[int] = (1, 2, 3),
) -> dict[str, object]:
    if round_hours <= 0.0:
        raise ValueError("round_hours must be > 0")
    usable_hours = hours_left - prep_hours - delivery_margin_hours
    full_rounds = max(0, math.floor(usable_hours / round_hours))

    if hours_left < delivery_margin_hours:
        phase = "past_cutoff"
    elif full_rounds == 0:
        phase = "freeze_only"
    elif full_rounds == 1:
        phase = "single_round"
    else:
        phase = "multi_round"

    prep_deadlines = {
        f"preserve_{n}_rounds_prep_by_hour": round(hours_left - delivery_margin_hours - n * round_hours, 2)
        for n in preserve_rounds
    }

    freeze_cutoffs = {
        "last_explore_start_at_hours_left": round(delivery_margin_hours + round_hours, 2)
        if full_rounds >= 1
        else None,
        "code_freeze_at_hours_left": round(delivery_margin_hours, 2),
        "packaging_and_dryrun_at_hours_left": round(min(hours_left, delivery_margin_hours), 2),
        "fallback_lock_at_hours_left": round(min(hours_left, delivery_margin_hours * 0.5), 2),
    }

    return {
        "hours_left": round(hours_left, 2),
        "prep_hours": round(prep_hours, 2),
        "delivery_margin_hours": round(delivery_margin_hours, 2),
        "round_hours": round(round_hours, 2),
        "usable_hours_after_prep_and_margin": round(usable_hours, 2),
        "full_rounds": full_rounds,
        "phase": phase,
        "prep_deadlines_hours_from_now": prep_deadlines,
        "freeze_cutoffs": freeze_cutoffs,
    }


def allocate_quota(total_quota: int, phase: str, min_safe_reserve: int, explore_share: float) -> dict[str, int | str]:
    if total_quota < 0:
        raise ValueError("total_quota must be >= 0")
    if not (0.0 <= explore_share <= 1.0):
        raise ValueError("explore_share must be in [0, 1]")
    locked = min(total_quota, max(0, min_safe_reserve))
    discretionary = total_quota - locked

    if phase in ("past_cutoff", "freeze_only"):
        explore = 0
        safe_exploit = discretionary
        policy = "freeze_preserve_safe_path_only"
    elif phase == "single_round":
        # At most one cautious challenger if discretionary budget permits >= 2.
        explore = 1 if discretionary >= 2 else 0
        safe_exploit = discretionary - explore
        policy = "single_round_parent_recheck_and_at_most_one_challenger"
    else:
        explore = int(math.floor(discretionary * explore_share))
        safe_exploit = discretionary - explore
        policy = "multi_round_balanced_exploit_explore"

    return {
        "total": total_quota,
        "locked_reserve": locked,
        "safe_exploit": safe_exploit,
        "explore": explore,
        "policy": policy,
    }


def evaluate_gates(
    gates: dict[str, bool],
    phase: str,
    submit_quota: int,
    compute_quota: int,
) -> dict[str, object]:
    missing = [g for g in REQUIRED_GATES if g not in gates]
    if missing:
        raise ValueError(f"Missing gate keys: {', '.join(missing)}")
    g = {k: bool(gates[k]) for k in REQUIRED_GATES}

    blocked_reasons: list[str] = []
    if g["compute_auth"] and compute_quota <= 0:
        blocked_reasons.append("compute_auth_true_but_compute_quota_zero")
    if g["external_submit_auth"] and not g["delivery_pass"]:
        blocked_reasons.append("external_submit_blocked_delivery_pass_false")
    if g["external_submit_auth"] and submit_quota <= 0:
        blocked_reasons.append("external_submit_blocked_submit_quota_zero")
    if g["external_submit_auth"] and phase == "past_cutoff":
        blocked_reasons.append("external_submit_blocked_past_cutoff")

    can_run_compute = g["compute_auth"] and compute_quota > 0 and phase != "past_cutoff"
    can_run_exploratory = can_run_compute and g["exploratory_admission"]
    adoption_recommended = g["scientific_go"]
    can_submit_external = (
        g["external_submit_auth"]
        and g["delivery_pass"]
        and submit_quota > 0
        and phase != "past_cutoff"
    )

    notes: list[str] = []
    if g["delivery_pass"] and not g["scientific_go"]:
        notes.append("delivery_pass does NOT imply scientific_go; do not claim scientific adoption.")
    if g["exploratory_admission"] and not g["scientific_go"]:
        notes.append("exploratory_admission allows diagnostic/comparison runs only (adoption_recommended=false).")
    if g["scientific_go"] and not g["external_submit_auth"]:
        notes.append("scientific_go does NOT authorize external submission without explicit human auth.")

    return {
        "gates_input": g,
        "actions_allowed": {
            "run_compute": can_run_compute,
            "run_exploratory_comparison": can_run_exploratory,
            "adoption_recommended": adoption_recommended,
            "package_delivery_ready": g["delivery_pass"],
            "submit_external": can_submit_external,
        },
        "blocked_reasons": blocked_reasons,
        "decoupling_notes": notes,
    }


def plan_once(
    name: str,
    hours_left: float,
    scorer_hours: float,
    baseline_hours: float,
    prep_mode: str,
    extra_prep_hours: float,
    delivery_margin_hours: float,
    round_hours: float,
    compute_quota: int,
    submit_quota: int,
    min_safe_reserve: int,
    explore_share: float,
    gates: dict[str, bool],
    feedback_cutoff_hours: float | None = None,
    feedback_margin_hours: float | None = None,
) -> dict[str, object]:
    prep = compute_prep_hours(scorer_hours, baseline_hours, prep_mode, extra_prep_hours)
    sched = compute_schedule(hours_left, prep, delivery_margin_hours, round_hours)
    phase = str(sched["phase"])
    out: dict[str, object] = {
        "scenario": name,
        "prep_mode": prep_mode,
        "prep_components": {
            "scorer_hours": scorer_hours,
            "baseline_hours": baseline_hours,
            "extra_prep_hours": extra_prep_hours,
            "effective_prep_hours": prep,
        },
        "main_schedule": sched,
        "compute_allocation": allocate_quota(compute_quota, phase, min_safe_reserve, explore_share),
        "submit_allocation": allocate_quota(
            submit_quota, phase, min(submit_quota, max(1, min_safe_reserve // 2)) if submit_quota > 0 else 0, 0.35
        ),
        "gate_evaluation": evaluate_gates(gates, phase, submit_quota, compute_quota),
    }
    if feedback_cutoff_hours is not None:
        fm = feedback_margin_hours if feedback_margin_hours is not None else min(12.0, delivery_margin_hours)
        out["feedback_window_schedule"] = compute_schedule(
            feedback_cutoff_hours, prep, fm, round_hours, preserve_rounds=(1, 2)
        )
    return out


def build_demo_scenarios() -> list[dict[str, object]]:
    return [
        plan_once(
            name="parallel_on_track",
            hours_left=120,
            scorer_hours=24,
            baseline_hours=8,
            prep_mode="parallel",
            extra_prep_hours=0,
            delivery_margin_hours=24,
            round_hours=24,
            compute_quota=20,
            submit_quota=6,
            min_safe_reserve=2,
            explore_share=0.4,
            feedback_cutoff_hours=72,
            feedback_margin_hours=12,
            gates={
                "compute_auth": True,
                "scientific_go": False,
                "exploratory_admission": True,
                "delivery_pass": False,
                "external_submit_auth": False,
            },
        ),
        plan_once(
            name="serial_scorer_delayed",
            hours_left=120,
            scorer_hours=60,
            baseline_hours=8,
            prep_mode="serial",
            extra_prep_hours=0,
            delivery_margin_hours=24,
            round_hours=24,
            compute_quota=12,
            submit_quota=4,
            min_safe_reserve=2,
            explore_share=0.4,
            gates={
                "compute_auth": True,
                "scientific_go": False,
                "exploratory_admission": True,
                "delivery_pass": True,
                "external_submit_auth": False,
            },
        ),
        plan_once(
            name="endgame_freeze_only",
            hours_left=36,
            scorer_hours=4,
            baseline_hours=0,
            prep_mode="parallel",
            extra_prep_hours=0,
            delivery_margin_hours=24,
            round_hours=24,
            compute_quota=4,
            submit_quota=2,
            min_safe_reserve=2,
            explore_share=0.4,
            gates={
                "compute_auth": True,
                "scientific_go": True,
                "exploratory_admission": False,
                "delivery_pass": True,
                "external_submit_auth": True,
            },
        ),
    ]


def format_text(scenarios: Sequence[dict[str, object]]) -> str:
    lines: list[str] = ["=== Quota & Endgame Plan ==="]
    for s in scenarios:
        ms = s["main_schedule"]
        ca = s["compute_allocation"]
        sa = s["submit_allocation"]
        ge = s["gate_evaluation"]
        lines.append(
            f"\n[{s['scenario']}] mode={s['prep_mode']} prep={ms['prep_hours']}h "
            f"left={ms['hours_left']}h margin={ms['delivery_margin_hours']}h "
            f"round={ms['round_hours']}h -> full_rounds={ms['full_rounds']} ({ms['phase']})"
        )
        lines.append(f"  prep_deadlines={ms['prep_deadlines_hours_from_now']}")
        lines.append(f"  freeze_cutoffs={ms['freeze_cutoffs']}")
        if "feedback_window_schedule" in s:
            fw = s["feedback_window_schedule"]
            lines.append(
                f"  feedback_window: left={fw['hours_left']}h margin={fw['delivery_margin_hours']}h "
                f"-> full_rounds={fw['full_rounds']} ({fw['phase']})"
            )
        lines.append(
            f"  compute_quota: total={ca['total']} reserve={ca['locked_reserve']} "
            f"safe={ca['safe_exploit']} explore={ca['explore']} ({ca['policy']})"
        )
        lines.append(
            f"  submit_quota : total={sa['total']} reserve={sa['locked_reserve']} "
            f"safe={sa['safe_exploit']} explore={sa['explore']}"
        )
        lines.append(f"  gates_allowed: {ge['actions_allowed']}")
        if ge["blocked_reasons"]:
            lines.append(f"  blocked      : {', '.join(ge['blocked_reasons'])}")
        for note in ge["decoupling_notes"]:
            lines.append(f"  note         : {note}")
    return "\n".join(lines)


def parse_bool_flag(raw: str | None) -> bool:
    if raw is None:
        return False
    val = raw.strip().lower()
    if val in ("1", "true", "yes", "y", "go", "pass"):
        return True
    if val in ("0", "false", "no", "n", "stop", "fail"):
        return False
    raise argparse.ArgumentTypeError(f"Invalid boolean value: {raw}")


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Compute remaining iteration rounds, quota splits, freeze cutoffs, and 5 decoupled gates."
    )
    p.add_argument("--demo", action="store_true", help="Run built-in multi-scenario demo.")
    p.add_argument("--hours-left", type=float, help="Hours remaining until final deadline.")
    p.add_argument("--scorer-hours", type=float, default=0.0, help="Remaining scorer prep hours.")
    p.add_argument("--baseline-hours", type=float, default=0.0, help="Remaining baseline prep hours.")
    p.add_argument("--extra-prep-hours", type=float, default=0.0, help="Extra data/infra prep hours.")
    p.add_argument(
        "--prep-mode", choices=("parallel", "serial"), default="parallel", help="Prep path concurrency."
    )
    p.add_argument("--delivery-margin-hours", type=float, default=24.0, help="Final delivery & buffer hours.")
    p.add_argument("--round-hours", type=float, default=24.0, help="Full evaluate-analyze-edit-retest round hours.")
    p.add_argument("--feedback-cutoff-hours", type=float, help="Optional earlier external feedback cutoff.")
    p.add_argument("--feedback-margin-hours", type=float, help="Margin hours before feedback cutoff.")
    p.add_argument("--compute-quota", type=int, default=10, help="Total scarce compute unit quota.")
    p.add_argument("--submit-quota", type=int, default=4, help="Total remaining external submission quota.")
    p.add_argument("--min-safe-reserve", type=int, default=2, help="Locked compute reserve for safe delivery.")
    p.add_argument("--explore-share", type=float, default=0.4, help="Explore share of discretionary compute.")
    p.add_argument("--gates-json", type=Path, help="JSON file containing the 5 decoupled gate booleans.")
    p.add_argument("--compute-auth", type=str, help="true/false override for compute_auth.")
    p.add_argument("--scientific-go", type=str, help="true/false override for scientific_go.")
    p.add_argument("--exploratory-admission", type=str, help="true/false override for exploratory_admission.")
    p.add_argument("--delivery-pass", type=str, help="true/false override for delivery_pass.")
    p.add_argument("--external-submit-auth", type=str, help="true/false override for external_submit_auth.")
    p.add_argument("--format", choices=("text", "json"), default="text", help="Output format.")
    p.add_argument("--output", type=Path, help="Optional output file path.")
    return p.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    if args.demo:
        scenarios = build_demo_scenarios()
    else:
        if args.hours_left is None:
            print("Error: specify --demo or --hours-left (see --help).", file=sys.stderr)
            return 2
        gates = {k: False for k in REQUIRED_GATES}
        if args.gates_json:
            loaded = json.loads(args.gates_json.read_text(encoding="utf-8-sig"))
            for k in REQUIRED_GATES:
                if k in loaded:
                    gates[k] = bool(loaded[k])
        overrides = {
            "compute_auth": args.compute_auth,
            "scientific_go": args.scientific_go,
            "exploratory_admission": args.exploratory_admission,
            "delivery_pass": args.delivery_pass,
            "external_submit_auth": args.external_submit_auth,
        }
        for k, raw in overrides.items():
            if raw is not None:
                gates[k] = parse_bool_flag(raw)
        scenarios = [
            plan_once(
                name="custom",
                hours_left=args.hours_left,
                scorer_hours=args.scorer_hours,
                baseline_hours=args.baseline_hours,
                prep_mode=args.prep_mode,
                extra_prep_hours=args.extra_prep_hours,
                delivery_margin_hours=args.delivery_margin_hours,
                round_hours=args.round_hours,
                compute_quota=args.compute_quota,
                submit_quota=args.submit_quota,
                min_safe_reserve=args.min_safe_reserve,
                explore_share=args.explore_share,
                gates=gates,
                feedback_cutoff_hours=args.feedback_cutoff_hours,
                feedback_margin_hours=args.feedback_margin_hours,
            )
        ]

    rendered = (
        json.dumps({"scenarios": scenarios}, indent=2, ensure_ascii=False)
        if args.format == "json"
        else format_text(scenarios)
    )
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8", newline="\n")
    else:
        print(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
