#!/usr/bin/env python3
"""Export source-checked delayed-directing research tracks from an existing cache.

No parsing, fitting, production changes or human-quality claim. Baseline is
reproduced exactly before any candidate runs; future inputs have explicit bounds.
"""
from __future__ import annotations

import argparse
import bisect
from collections import Counter
import copy
from dataclasses import asdict
import importlib.util
import json
import os
from pathlib import Path
import sys
from time import perf_counter

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "player"))
from agentob.state_builder import StateBuilder
from agentob.engines.lookahead_input import EventWindowSource
from build_comparison import prepare_page
from director_results import load_results
import build_delay_review as renderer
import generic_director as generic
import prepare_comparison as support


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    spec.loader.exec_module(result)
    return result


replay = module("delay_study_replay", ROOT / "tools/visual-eval/replay_frozen_policy.py")
evaluate = module("delay_study_evaluate", ROOT / "tools/visual-eval/evaluate_frozen_policy.py")
probe = module("delay_study_probe", ROOT / "tools/visual-eval/hard_min_dwell_probe.py")


def load_cache(cache: Path):
    status_path = cache / "status.json"
    status = json.loads(status_path.read_text())
    if status.get("config", {}).get("tick_rate") != 64:
        raise ValueError("Only verified 64 tick/second caches are supported")
    sources = [replay.fingerprint(status_path), renderer.check_source(status["demo"])]
    paths = {}
    for stage in ("parse", "replay", "export", "build"):
        entry = status["stages"][stage]
        if entry.get("state") != "complete" or not entry.get("files"):
            raise ValueError(f"Cache stage incomplete: {stage}")
        paths[stage] = Path(entry["product"])
        sources.extend(renderer.check_source(fact) for fact in entry["files"])
    comparison = json.loads((paths["export"] / "comparison.json").read_text())
    world = json.loads((paths["export"] / "comparison-world.json").read_text())
    original = prepare_page(comparison, world)
    if original["meta"]["source_sha"] != status["demo"]["sha256"]:
        raise ValueError("Cache demo/export SHA mismatch")
    original_results = load_results(original)
    return paths, original, world, original_results, sources


def validate_grid(logs: dict):
    expected = [(r["tick"], r["round"]) for r in logs["baseline"]]
    if not expected or [r[0] for r in expected] != sorted({r[0] for r in expected}):
        raise ValueError("Baseline needs a sorted unique decision clock")
    for key, rows in logs.items():
        if [(r["tick"], r["round"]) for r in rows] != expected:
            raise ValueError(f"Cross-track decision clock mismatch: {key}")


def causal_menu(row: dict, live: tuple[str, ...]) -> tuple[str, ...]:
    targets = {row["target_player_id"]}
    for candidate in row.get("all_candidates", []):
        targets.add(candidate.get("player_id"))
        targets.update(p.get("player_id") for p in candidate.get("pov_options", []))
    return tuple(target for target in live if target in targets)


def planning_frames(builder, baseline, deaths, player_order=(), bounds=None):
    from agentob.engines.delayed_director import PlanningFrame
    frames = []
    for row in baseline:
        state = builder.at(row["tick"])
        deaths.apply(state)
        if state.round != row["round"]:
            raise ValueError("Planning frame/baseline round mismatch")
        live_set = {p.id for p in state.alive_players()}
        order = player_order or tuple(p.id for p in state.players)
        if not live_set <= set(order):
            raise ValueError("Stable source player order does not cover state identities")
        live = tuple(name for name in order if name in live_set)
        if row["target_player_id"] not in live:
            raise ValueError("Baseline frame target is not live")
        editorial = row.get("meta", {}).get("editorial", {})
        protected = bool(editorial.get("clear_p0") or row.get("winning_unit") == "engagement_lock")
        frames.append(PlanningFrame(tick=row["tick"], round_id=state.round, live_players=live,
                                    baseline_target=row["target_player_id"], menu=causal_menu(row, live), protected=protected,
                                    round_start_tick=bounds[state.round][0] if bounds is not None else None))
    return frames


def round_event_sources(raw_events, bounds):
    """Associate raw events using verified playback bounds, not nullable raw round.

    The demoparser event 'round' column is mostly null. World frame intervals are
    already verified against StateBuilder decision rounds. Gap events are omitted.
    """
    grouped = {number: [] for number in bounds}
    ordered = sorted((lo, hi, number) for number, (lo, hi) in bounds.items())
    starts = [lo for lo, _hi, _number in ordered]
    for row in raw_events:
        pos = bisect.bisect_right(starts, row["tick"]) - 1
        if pos >= 0 and row["tick"] <= ordered[pos][1]:
            number = ordered[pos][2]
            grouped[number].append(row)
    return {number: EventWindowSource(rows, data_end_tick=bounds[number][1]) for number, rows in grouped.items()}


def run_planner(frames, sources, bounds, *, horizon, scope):
    from agentob.engines.delayed_director import DelayedPlanner, PlannerConfig
    planner = DelayedPlanner(PlannerConfig(tick_rate=64, horizon_seconds=horizon, scope=scope))
    ticks = [frame.tick for frame in frames]
    rows = []
    for index, frame in enumerate(frames):
        source = sources[frame.round_id]
        window = source.window(frame.tick, horizon * 64, available_until_tick=bounds[frame.round_id][1])
        future = [f for f in frames[index + 1:bisect.bisect_right(ticks, window.cutoff_tick)] if f.round_id == frame.round_id]
        if any(f.tick > window.cutoff_tick or f.round_id != frame.round_id for f in future):
            raise ValueError("Unauthorized future frame")
        observed = source.observed(frame.tick, 3 * 64)
        started = perf_counter()
        row = planner.decide(frame, future, window, observed_events=observed)
        elapsed_ms = (perf_counter() - started) * 1000
        if row["target_player_id"] not in frame.live_players:
            raise ValueError("Planner emitted a dead/invalid target")
        row.update(tick=frame.tick, round=frame.round_id, t_sec=frame.tick / 64,
                   winning_unit="delayed_research", engine=f"delayed_{scope}_h{horizon}")
        row.setdefault("candidates", [])
        row.setdefault("all_candidates", [])
        reported = row.get("meta", {}).get("lookahead", {})
        if reported.get("max_support_tick", frame.tick) > window.cutoff_tick:
            raise ValueError("Planner audit reports unauthorized support")
        row.setdefault("meta", {})["runner_measurement"] = {
            "decide_wall_ms": elapsed_ms, "future_event_count": len(window.events),
            "observed_event_count": len(observed), "future_frame_count": len(future),
            "requested_horizon_ticks": window.requested_horizon_ticks, "cutoff_tick": window.cutoff_tick,
            "max_event_support_tick": window.max_support_tick,
            "max_frame_support_tick": future[-1].tick if future else frame.tick,
            "publish_tick": frame.tick, "boundary_violations": 0,
        }
        rows.append(row)
    return rows


def evaluate_track(events, rows, match, bounds, key, label, deaths=None):
    """Reuse existing single-event Contract v1 functions for arbitrary tracks."""
    ticks = [r["tick"] for r in rows]
    timeline = {r["tick"]: r["target_player_id"] for r in rows}
    exported, full = [], {}
    for event in events:
        if not ticks[0] <= event.tick <= ticks[-1]:
            continue
        if not any(lo <= event.tick <= hi for lo, hi in bounds.values()):
            continue
        round_id = support.round_of(event.tick, bounds)
        identity = f"{match}:{event.tick}:{event.victim}"
        if identity in full:
            raise ValueError("Duplicate event identity")
        classified = evaluate.classify_state(event, timeline, ticks, lead_search=evaluate.DEFAULT_LEAD_SEARCH)
        coverage = evaluate.action_window_coverage(event, timeline, ticks)
        full[identity] = {"event_id": identity, "killer": event.killer, "victim": event.victim, **classified, **coverage}
        exported.append({"event_id": identity, "tick": event.peak_tick, "round": round_id,
                         "event_start_tick": event.event_start_tick, "killer": event.killer, "victim": event.victim,
                         "state": classified["state"], "participant_one_tick_before_peak": evaluate.pov_at(timeline, ticks, event.peak_tick - 1) in event.party})
    indices = {name: i for i, name in enumerate(sorted({r["target_player_id"] for r in rows}))}
    # Navigation only reads target/action/tick; full source player indices are added during export.
    compact = [{**r, "player_index": indices[r["target_player_id"]]} for r in rows]
    # The legacy departure helper has fixed presentation keys internally. Use
    # its supported slot, then relabel the already computed anchors explicitly.
    navigation = generic.track_navigation(compact, full, bounds, "fixed_engine", label)
    for anchors in navigation.values():
        for anchor in anchors:
            anchor["track"] = key
    switches = [r for r in rows if r["action"] == "SWITCH"]
    short = [b for a, b in zip(switches, switches[1:]) if a["round"] == b["round"] and b["tick"] - a["tick"] < 128]
    previous = {id(b): a for a, b in zip(switches, switches[1:])}
    def emergency_switch(row):
        old = previous[id(row)]
        if deaths is not None and old["target_player_id"] in deaths.known(row["round"], row["tick"]):
            return True
        blocked = row.get("blocked_by") or []
        if isinstance(blocked, str):
            return blocked in {"dead_or_invalid_camera", "round_reset", "DEAD_POV", "INVALID_POV"}
        return bool({"DEAD_POV", "INVALID_POV", "dead_or_invalid_camera"}.intersection(blocked))
    emergency = [r for r in short if emergency_switch(r)]
    stats = {"n_events": len(exported), "state_counts": {s: sum(e["state"] == s for e in exported) for s in evaluate.STATES},
             "switches": len(navigation["switches"]), "ping_pong": len(navigation["ping_pong"]),
             "miss": sum(e["state"] == "miss" for e in exported),
             "full_action_hold": sum(e["participant_held_entire_action"] for e in full.values()),
             "action_covered_ticks": sum(e["participant_ticks_during_action"] for e in full.values()),
             "action_total_ticks": sum(e["action_window_ticks"] for e in full.values()),
             "events_with_departure": sum(e["participant_exits_during_action"] > 0 for e in full.values()),
             "ordinary_short_shots": len(short) - len(emergency), "emergency_short_shots": len(emergency)}
    leads = [e["lead_time"] / 64 for e in full.values() if e["lead_time"] is not None]
    stats["entry_lead_seconds"] = {"n_arrived": len(leads), "median": float(np.median(leads)) if leads else None,
                                   "capped_count": sum(e["lead_time_capped"] for e in full.values()),
                                   "boundary": "first participant entry relative to posthoc event_start; 6s search cap; not verified visibility"}
    return {"events": exported, "navigation": navigation}, full, stats


def run(cache: Path, out: Path, *, scope="menu_protected", skip_planner=False, rounds=None, render=True):
    cache, out = cache.resolve(), out.resolve()
    if out.exists() or out.is_relative_to(cache):
        raise ValueError("Use a fresh output directory outside the cache")
    code = [Path(__file__), ROOT / "tools/visual-eval/hard_min_dwell_probe.py",
            ROOT / "tools/visual-eval/replay_frozen_policy.py", ROOT / "tools/visual-eval/evaluate_frozen_policy.py",
            ROOT / "src/agentob/engines/lookahead_input.py", ROOT / "tools/judge/event_window.py",
            ROOT / "src/agentob/state_builder.py", ROOT / "src/agentob/tree_a.py", ROOT / "src/agentob/candidates.py",
            ROOT / "src/agentob/r1_compare.py", ROOT / "src/agentob/engines/rule_baseline.py",
            ROOT / "docs/research/delayed-directing-prereg-v1.md"]
    if not skip_planner:
        code.append(ROOT / "src/agentob/engines/delayed_director.py")
    implementation = [replay.fingerprint(p) for p in code]
    paths, original, world, original_results, source_files = load_cache(cache)
    old_path = paths["replay"] / "decisions_rule_liveness_control.jsonl"
    baseline = replay.read_jsonl(old_path)
    derived = paths["parse"]
    builder = StateBuilder.from_parquet(derived / "ticks.parquet", derived / "events.parquet", tick_rate=64)
    deaths = replay.DeathIndex(builder.events.to_dicts(), [(r["tick"], r["round"]) for r in baseline])
    args = dict(arm=replay.LIVENESS_CONTROL, menu_level="engine", match_id=derived.name, deaths=deaths)
    clock = {r["tick"]: {} for r in baseline}
    acceptance = replay.assert_baseline_equal(replay.replay_arm(builder, clock, **args), baseline)
    with probe.enabled(128):
        dwell = replay.replay_arm(builder, clock, **args)
    logs = {"baseline": baseline, "dwell": dwell}
    selected_rounds = [r for r in original["rounds"] if rounds is None or r["round"] in set(rounds)]
    if not selected_rounds or rounds is not None and set(rounds) != {r["round"] for r in selected_rounds}:
        raise ValueError("Unknown or empty selected rounds")
    if rounds is not None:
        chosen = set(rounds)
        logs = {key: [r for r in rows if r["round"] in chosen] for key, rows in logs.items()}
    bounds = {r["round"]: (r["start_tick"], r["end_tick"]) for r in selected_rounds}
    frame_facts = []
    if not skip_planner:
        source_players = original["meta"]["players"]
        if all(p.get("source_player_id") or p.get("steamid") for p in source_players):
            source_players = sorted(source_players, key=lambda p: str(p.get("source_player_id") or p["steamid"]))
        player_order = tuple(p["name"] for p in source_players)
        frames = planning_frames(builder, logs["baseline"], deaths, player_order, bounds)
        frame_facts = [{"tick": f.tick, "round": f.round_id, "live_players": list(f.live_players),
                        "baseline_target": f.baseline_target, "menu": list(f.menu), "protected": f.protected,
                        "round_start_tick": f.round_start_tick} for f in frames]
        sources = round_event_sources(builder.events.to_dicts(), bounds)
        for horizon in (0, 5, 10, 30):
            logs[f"h{horizon}"] = run_planner(frames, sources, bounds, horizon=horizon, scope=scope)
    validate_grid(logs)
    out.mkdir(parents=True)
    tracks, results, metrics, event_rows = {}, {}, {}, {}
    labels = {"baseline": "原版规则（对照）", "dwell": "规则 · 2秒停留候选", **{f"h{h}": f"延迟{h}秒 · {scope}（研究）" for h in (0, 5, 10, 30)}}
    events = evaluate.load_events(derived)
    for key, rows in logs.items():
        path = out / f"decisions_{key}.jsonl"
        replay.write_jsonl(path, rows)
        compact = support.compact_rows(path, original["meta"]["players"])
        for row, raw in zip(compact, rows):
            row["round"] = raw["round"]
        changes = support.changes(compact)
        results[key], event_rows[key], metrics[key] = evaluate_track(events, rows, derived.name, bounds, key, labels[key], deaths)
        tracks[key] = {"label": labels[key], "rows": compact, "pov": [c[:2] for c in changes], "switches": changes,
                       "fbs": [], "source": replay.fingerprint(path), "summaries": {"research": metrics[key]}}
    if rounds is None:
        if results["baseline"]["events"] != original_results["tracks"]["rule"]["events"]:
            raise ValueError("Baseline event results differ from existing source-checked export")
    event_identity = lambda result: {(e["event_id"], e["tick"], e["event_start_tick"]) for e in result["events"]}
    if any(event_identity(result) != event_identity(results["baseline"]) for result in results.values()):
        raise ValueError("Unequal event denominator")
    if metrics["dwell"]["ordinary_short_shots"]:
        raise ValueError("2-second candidate violated ordinary camera floor")
    meta = copy.deepcopy(original["meta"])
    meta.update(default_track="baseline", comparison_available=False, review_version="delay-study", planning_scope=scope,
                decision_count=len(logs["baseline"]), first_tick=selected_rounds[0]["start_tick"], last_tick=selected_rounds[-1]["end_tick"],
                common_event_count=len(results["baseline"]["events"]))
    study = {"meta": meta, "rounds": selected_rounds, "tracks": tracks,
             "results": {"tracks": results, "sources": [tracks[k]["source"] for k in tracks], "human_reference": None}}
    world = copy.deepcopy(world)
    world["directorTracks"] = tracks
    study_path, world_path = out / "study.json", out / "study-world.json"
    study_path.write_text(json.dumps(study, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))
    world_path.write_text(json.dumps(world, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))
    (out / "evaluation-events.json").write_text(json.dumps(event_rows, ensure_ascii=False, indent=2) + "\n")
    if frame_facts:
        replay.write_jsonl(out / "planning-frames.jsonl", frame_facts)
    for fact in source_files + implementation:
        renderer.check_source(fact)
    parameters = {}
    execution = {}
    if not skip_planner:
        from agentob.engines.delayed_director import PlannerConfig
        parameters = {f"h{h}": asdict(PlannerConfig(tick_rate=64, horizon_seconds=h, scope=scope)) for h in (0, 5, 10, 30)}
        for key in parameters:
            audit = [r["meta"]["runner_measurement"] for r in logs[key]]
            planner_audits = [r["meta"]["lookahead"] for r in logs[key]]
            times = [a["decide_wall_ms"] for a in audit]
            execution[key] = {"decisions": len(audit), "decide_wall_ms": {"p50": float(np.percentile(times, 50)),
                                                                       "p95": float(np.percentile(times, 95)), "max": max(times)},
                              "future_event_observation_uses": sum(a["future_event_count"] for a in audit),
                              "decisions_with_future_events": sum(a["future_event_count"] > 0 for a in audit),
                              "future_frame_observation_uses": sum(a["future_frame_count"] for a in audit),
                              "cutoff_checks": len(audit), "support_checks": len(audit),
                              "boundary_violations": sum(a["boundary_violations"] for a in audit),
                              "max_authorized_lead_ticks": max(a["cutoff_tick"] - a["publish_tick"] for a in audit),
                              "max_planner_support_lead_ticks": max(a["max_support_tick"] - r["tick"] for a, r in zip(planner_audits, logs[key])),
                              "raw_event_round_assignment": "verified_world_tick_intervals; nullable raw round ignored"}
        if rounds is None and any(execution[f"h{h}"]["future_event_observation_uses"] == 0 for h in (5, 10, 30)):
            raise ValueError("Full study future horizons have no actual event observations")
    receipt = {"kind": "delayed_directing_study", "status": "research_not_default", "scope": scope,
               "skip_planner": skip_planner, "horizons_seconds": [] if skip_planner else [0, 5, 10, 30],
               "parameters": parameters,
               "execution_audits": execution,
               "runtime": {"python": sys.version, "numpy": np.__version__,
                           "thread_environment": {key: os.environ.get(key) for key in ("POLARS_MAX_THREADS", "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS")}},
               "baseline_acceptance": acceptance, "same_tick_grid": True, "source_sha": meta["source_sha"], "match": meta["match"],
               "source_files": source_files, "rounds": [r["round"] for r in selected_rounds], "metrics": metrics,
               "boundaries": {"future": "Raw event and frame support <=P+H; same round, bounded by extracted round end",
                              "observed_lookback_seconds": 3, "scopes": "Compare horizons within scope; scope differences also change menu/protection permissions",
                              "evaluation": "Participant proxies only; no native visibility or narrative-quality certification",
                              "human_review": None, "default_policy_changed": False},
               "implementation": implementation}
    (out / "study-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    if render:
        renderer.build(study_path, world_path, out / "review")
    print(json.dumps({"out": str(out), "metrics": metrics}, ensure_ascii=False))
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--scope", choices=("menu_protected", "live"), default="menu_protected")
    parser.add_argument("--skip-planner", action="store_true")
    parser.add_argument("--rounds", help="Comma-separated round numbers; mechanical smoke only")
    parser.add_argument("--no-render", action="store_true")
    args = parser.parse_args()
    run(args.cache, args.out, scope=args.scope, skip_planner=args.skip_planner,
        rounds=[int(r) for r in args.rounds.split(",")] if args.rounds else None, render=not args.no_render)
