#!/usr/bin/env python3
"""Describe guarded frozen-policy replay with Evaluation Contract v1.

Killer/victim membership is a participant proxy, not verified visual visibility.
One demo yields descriptive comparisons only; no significance or quality claim.
"""
from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import json
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/judge"))
sys.path.insert(0, str(ROOT / "src"))
from event_window import (DEFAULT_EVENT_LOOKBACK, DEFAULT_LEAD_SEARCH,
                          STATES, TICK_RATE, classify_state,
                          fixed_timepoint_hits, load_events, pov_at)  # noqa: E402
from agentob.metrics import dwell_stats, ping_pong_rate  # noqa: E402
from agentob.models import Decision  # noqa: E402

ARMS = ("baseline", "frozen_menu_guarded", "own_menu_guarded")
CONTROL = "rule_liveness_control"


def evaluation_arms(logs: dict[str, list[dict]]) -> tuple[str, ...]:
    if not set(ARMS) <= set(logs) or set(logs) - set(ARMS) - {CONTROL}:
        raise ValueError("Expected baseline, both guarded arms, and optional liveness control")
    return ("baseline", CONTROL, *ARMS[1:]) if CONTROL in logs else ARMS
TIMEPOINTS = ((3.0, "t3"), (2.0, "t2"), (1.0, "t1"),
              (0.5, "t05"), (0.0, "t0"))
BOUNDARY = (
    "Single-demo descriptive participant-proxy evaluation. No visual visibility, "
    "human acceptance, generalized significance or default-policy recommendation. "
    "Frozen ranking through Rule switch guards; these are versioned research arms."
)


def fingerprint(path: Path) -> dict:
    return {"path": str(path.resolve()), "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def read_decisions(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    if not rows:
        raise ValueError(f"Empty log: {path}")
    previous = -1
    for row in rows:
        tick = row.get("tick")
        if isinstance(tick, bool) or not isinstance(tick, int) or tick <= previous:
            raise ValueError(f"Unordered, duplicate or invalid tick: {path}")
        if row.get("error") or row.get("action") not in {"KEEP", "SWITCH"}:
            raise ValueError(f"Failed decision cannot silently become a valid timeline: {path}@{tick}")
        if not isinstance(row.get("target_player_id"), str) or not row["target_player_id"]:
            raise ValueError(f"Missing camera: {path}@{tick}")
        previous = tick
    return rows


def action_window_coverage(event, pov: dict[int, str], clock: list[int]) -> dict:
    """Descriptive participant holding on [event_start, death), not at death.

    This supplements Contract v1. A death-tick switch cannot be counted as an
    earlier departure. Carry-forward decision clocks do not certify pixels.
    """
    start, end = max(event.event_start_tick, clock[0]), event.peak_tick
    total = max(0, end - start)
    current = pov_at(pov, clock, start)
    cursor, covered, exits = start, 0, 0
    for tick in clock[bisect.bisect_right(clock, start):bisect.bisect_left(clock, end)]:
        if current in event.party:
            covered += tick - cursor
        following = pov[tick]
        exits += current in event.party and following not in event.party
        current, cursor = following, tick
    if current in event.party:
        covered += max(0, end - cursor)
    return {
        "action_window_ticks": total,
        "participant_ticks_during_action": covered,
        "participant_exits_during_action": exits,
        "participant_held_entire_action": bool(total and covered == total),
        "action_window_start_clipped": event.event_start_tick < clock[0],
    }


def evaluate_events(events, logs: dict[str, list[dict]], match: str) -> tuple[list[dict], list[dict]]:
    """Use precisely the same clock and event denominator for every paired arm."""
    arms = evaluation_arms(logs)
    clock = [r["tick"] for r in logs["baseline"]]
    if not clock:
        raise ValueError("No replay decisions")
    for arm, log in logs.items():
        if [r["tick"] for r in log] != clock:
            raise ValueError(f"Unequal decision clocks: {arm}")
    timelines = {arm: {r["tick"]: r["target_player_id"] for r in log}
                 for arm, log in logs.items()}
    rows, excluded = [], []
    seen = set()
    for ev in events:
        event_id = f"{match}:{ev.tick}:{ev.victim}"
        if event_id in seen:
            raise ValueError(f"Duplicate event identity: {event_id}")
        seen.add(event_id)
        if not clock[0] <= ev.tick <= clock[-1]:
            excluded.append({"event_id": event_id, "reason": "outside_common_decision_coverage"})
            continue
        for arm in arms:
            pov = timelines[arm]
            st = classify_state(ev, pov, clock, lead_search=DEFAULT_LEAD_SEARCH)
            assert st["in_coverage"]
            row = {"event_id": event_id, "match": match, "arm": arm,
                   "killer": ev.killer, "victim": ev.victim,
                   "acceptable_pov_basis": "unverified_killer_victim_participant_proxy",
                   "visual_visibility_verified": False, **st}
            before_peak = pov_at(pov, clock, ev.peak_tick - 1)
            at_peak = pov_at(pov, clock, ev.peak_tick)
            row.update({"target_one_tick_before_peak": before_peak,
                        "target_at_peak": at_peak,
                        "participant_one_tick_before_peak": before_peak in ev.party,
                        "camera_changed_exactly_at_peak": before_peak != at_peak,
                        "victim_left_exactly_at_peak": before_peak == ev.victim and at_peak not in ev.party})
            row.update(action_window_coverage(ev, pov, clock))
            for state in STATES:
                row[f"state_{state}"] = st["state"] == state
            hits = fixed_timepoint_hits(ev, pov, clock, tuple(t for t, _ in TIMEPOINTS))
            for off, tag in TIMEPOINTS:
                row[f"hit_{tag}"] = hits[off]
            rows.append(row)
    return rows, excluded


def summarize(rows: list[dict], logs: dict[str, list[dict]]) -> dict:
    if not rows:
        raise ValueError("No common covered events")
    result = {"arms": {}, "descriptive_paired_differences": {}}
    ids = {}
    arms = evaluation_arms(logs)
    for arm in arms:
        sub = [r for r in rows if r["arm"] == arm]
        ids[arm] = {r["event_id"]: r for r in sub}
        if len(ids[arm]) != len(sub):
            raise ValueError(f"Duplicate paired rows: {arm}")
        states = {s: sum(r["state"] == s for r in sub) for s in STATES}
        assert sum(states.values()) == len(sub)
        decision_models = [Decision(tick=r["tick"], t_sec=r["tick"]/TICK_RATE,
                                   action=r["action"], target_player_id=r["target_player_id"])
                           for r in logs[arm]]
        result["arms"][arm] = {
            "n_events": len(sub), "state_counts": states,
            "state_rates": {s: states[s]/len(sub) for s in STATES},
            "fixed_timepoint_hits": {tag: sum(r[f"hit_{tag}"] for r in sub)
                                    for _, tag in TIMEPOINTS},
            "lead_time_capped_count": sum(r["lead_time_capped"] for r in sub),
            "lead_time_capped_fraction_all_events": sum(r["lead_time_capped"] for r in sub)/len(sub),
            "left_before_peak_count": sum(r["leave_before_event"] for r in sub),
            "action_window_continuity": {
                "participant_held_entire_action_count": sum(r["participant_held_entire_action"] for r in sub),
                "events_with_participant_exit_count": sum(r["participant_exits_during_action"] > 0 for r in sub),
                "participant_exit_count": sum(r["participant_exits_during_action"] for r in sub),
                "participant_ticks": sum(r["participant_ticks_during_action"] for r in sub),
                "window_ticks": sum(r["action_window_ticks"] for r in sub),
                "clipped_start_count": sum(r["action_window_start_clipped"] for r in sub),
                "boundary": "Participant membership over [event_start,death), excluding death-tick switches; not action visibility or Contract v1 replacement.",
            },
            "peak_boundary_sensitivity": {
                "participant_one_tick_before_peak_count": sum(r["participant_one_tick_before_peak"] for r in sub),
                "camera_changed_exactly_at_peak_count": sum(r["camera_changed_exactly_at_peak"] for r in sub),
                "victim_left_exactly_at_peak_count": sum(r["victim_left_exactly_at_peak"] for r in sub),
                "boundary": "Supplemental death-minus-one-tick membership; does not replace Contract v1 or verify visible action.",
            },
            "switches": sum(r["action"] == "SWITCH" for r in logs[arm]),
            "action_counts": dict(Counter(r["action"] for r in logs[arm])),
            "ping_pong": asdict(ping_pong_rate(decision_models)),
            "dwell_over_decision_log": asdict(dwell_stats(decision_models)),
            "dwell_boundary": "Approximate log-span dwell; gaps/intermissions are included, not live-picture dwell.",
            "classifier_boundary": "Contract v1 predict checks pre-start entry and presence at peak; intervening departures are reported separately.",
        }
    for arm in arms[1:]:
        reference = CONTROL if CONTROL in ids and arm != CONTROL else "baseline"
        base = ids[reference]
        if set(ids[arm]) != set(base):
            raise ValueError(f"Unequal event denominator: {arm}")
        comparisons = {}
        for metric in ("state_predict", "state_pass_by", "state_react", "state_miss",
                       *(f"hit_{tag}" for _, tag in TIMEPOINTS)):
            up = sum(not bool(base[key][metric]) and bool(ids[arm][key][metric]) for key in base)
            down = sum(bool(base[key][metric]) and not bool(ids[arm][key][metric]) for key in base)
            comparisons[metric] = {"false_to_true": up, "true_to_false": down,
                                   "delta_percentage_points": 100*(up-down)/len(base)}
        result["descriptive_paired_differences"][arm] = comparisons
    result["comparison_references"] = {arm: (CONTROL if CONTROL in ids and arm != CONTROL else "baseline")
                                       for arm in arms[1:]}
    result["inferential_statistics"] = "not_reported_single_match"
    return result


def run(derived: Path, replay: Path, out: Path) -> dict:
    if out.exists():
        raise ValueError("Output must be a fresh directory")
    paths = {arm: replay/f"decisions_{arm}.jsonl" for arm in ARMS}
    if (replay/f"decisions_{CONTROL}.jsonl").is_file():
        paths[CONTROL] = replay/f"decisions_{CONTROL}.jsonl"
    logs = {arm: read_decisions(p) for arm, p in paths.items()}
    arms = evaluation_arms(logs)
    sources = {arm: fingerprint(p) for arm, p in paths.items()}
    sources["events"] = fingerprint(derived/"events.parquet")
    sources["contract_implementation"] = fingerprint(ROOT/"tools/judge/event_window.py")
    sources["evaluator"] = fingerprint(Path(__file__))
    events = load_events(derived, lookback=DEFAULT_EVENT_LOOKBACK)
    rows, excluded = evaluate_events(events, logs, derived.name)
    summary = {
        "kind": "frozen_policy_participant_proxy_evaluation", "boundary": BOUNDARY,
        "source_event_count": len(events), "covered_event_count": len(rows)//len(arms),
        "excluded_events": excluded, "decision_count_per_arm": len(logs["baseline"]),
        "parameters": {"tick_rate": TICK_RATE, "event_lookback_ticks": DEFAULT_EVENT_LOOKBACK,
                       "lead_search_ticks": DEFAULT_LEAD_SEARCH},
        "sources": sources, "start_sources": dict(Counter(r["start_source"] for r in rows if r["arm"]=="baseline")),
        **summarize(rows, logs),
        "native_status": "not_evaluated", "human_status": "not_evaluated", "D_status": "incomplete",
    }
    for name, source in sources.items():
        if fingerprint(Path(source["path"])) != source:
            raise ValueError(f"Source changed during evaluation: {name}")
    out.mkdir(parents=True)
    with (out/"events.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    (out/"summary.json").write_text(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False)+"\n")
    if json.loads((out/"summary.json").read_text()) != summary:
        raise ValueError("Summary readback mismatch")
    return summary


def main() -> int:
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--derived",type=Path,required=True)
    p.add_argument("--replay",type=Path,required=True)
    p.add_argument("--out",type=Path,required=True)
    args=p.parse_args()
    try:
        summary=run(args.derived,args.replay,args.out)
    except (OSError,ValueError,KeyError,TypeError) as exc:
        print(f"Evaluation refused: {exc}",file=sys.stderr)
        return 1
    print(json.dumps({"out":str(args.out.resolve()),"covered_events":summary["covered_event_count"],
                      "counts":{a:x["state_counts"] for a,x in summary["arms"].items()},
                      "boundary":BOUNDARY},ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
