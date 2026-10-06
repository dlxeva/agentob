#!/usr/bin/env python3
"""Single-factor known-death entry probe, using verified V1 study inputs.

No default or frozen source is modified. Each output is a fresh independently
rendered study; V1 results remain available for comparison and rollback.
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "player"))
import polars as pl
from agentob.engines import delayed_director as frozen
from agentob.engines.delayed_director import PlanningFrame
from agentob.engines.delayed_readability import KnownDeathDwellPlanner

spec = importlib.util.spec_from_file_location("readability_study_support", ROOT / "tools/visual-eval/run_delayed_study.py")
runner = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = runner
spec.loader.exec_module(runner)


def run(base: Path, out: Path, *, render=True):
    base, out = base.resolve(), out.resolve()
    if out.exists() or out.is_relative_to(base):
        raise ValueError("Fresh output outside V1 input required")
    receipt = json.loads((base / "study-receipt.json").read_text())
    if receipt.get("status") != "research_not_default" or receipt.get("skip_planner") or not receipt.get("same_tick_grid"):
        raise ValueError("Only verified complete V1 studies can be probed")
    sources = [runner.replay.fingerprint(base / name) for name in ("study-receipt.json", "study.json", "study-world.json", "planning-frames.jsonl")]
    for fact in receipt["source_files"] + receipt["implementation"]:
        sources.append(runner.renderer.check_source(fact))
    implementation = [runner.replay.fingerprint(p) for p in (
        Path(__file__), ROOT / "src/agentob/engines/delayed_readability.py",
        ROOT / "docs/research/known-death-dwell-probe-v1.md")]
    study = json.loads((base / "study.json").read_text())
    world = json.loads((base / "study-world.json").read_text())
    scope = receipt["scope"]
    frames = [PlanningFrame(tick=r["tick"], round_id=r["round"], live_players=tuple(r["live_players"]),
                            baseline_target=r["baseline_target"], menu=tuple(r["menu"]), protected=r["protected"],
                            round_start_tick=r.get("round_start_tick"))
              for r in runner.replay.read_jsonl(base / "planning-frames.jsonl")]
    bounds = {r["round"]: (r["start_tick"], r["end_tick"]) for r in study["rounds"]}
    event_paths = {Path(f["path"]) for f in receipt["source_files"] if Path(f["path"]).name == "events.parquet"}
    if len(event_paths) != 1:
        raise ValueError("Ambiguous raw event source")
    events_path = event_paths.pop()
    raw = pl.read_parquet(events_path).to_dicts()
    events = runner.evaluate.load_events(events_path.parent)
    event_sources = runner.round_event_sources(raw, bounds)
    baseline = runner.replay.read_jsonl(base / "decisions_baseline.jsonl")
    deaths = runner.replay.DeathIndex(raw, [(r["tick"], r["round"]) for r in baseline])
    new_logs = {}
    original_class = frozen.DelayedPlanner
    # Existing runner imports this symbol inside run_planner. This temporary
    # in-process adapter changes one class only; finally always restores it.
    # Other workers run separate processes and cannot observe this replacement.
    try:
        frozen.DelayedPlanner = KnownDeathDwellPlanner
        for h in (0, 5, 10, 30):
            new_logs[f"h{h}"] = runner.run_planner(frames, event_sources, bounds, horizon=h, scope=scope)
    finally:
        frozen.DelayedPlanner = original_class
    runner.validate_grid({"baseline": baseline, **new_logs})
    old_h0 = runner.replay.read_jsonl(base / "decisions_h0.jsonl")
    if [(r["tick"], r["round"], r["action"], r["target_player_id"]) for r in new_logs["h0"]] != [(r["tick"], r["round"], r["action"], r["target_player_id"]) for r in old_h0]:
        raise ValueError("H0 changed despite no future knowledge")
    out.mkdir(parents=True)
    metrics, full_events, audit = {}, {}, {}
    study = copy.deepcopy(study)
    for key, rows in new_logs.items():
        path = out / f"decisions_{key}.jsonl"
        runner.replay.write_jsonl(path, rows)
        compact = runner.support.compact_rows(path, study["meta"]["players"])
        for row, raw_row in zip(compact, rows):
            row["round"] = raw_row["round"]
        changes = runner.support.changes(compact)
        label = f"未来{key[1:]}秒 · 避免已知死亡快闪（候选）"
        result, full_events[key], metrics[key] = runner.evaluate_track(events, rows, events_path.parent.name, bounds, key, label, deaths)
        identities = lambda es: [(e["event_id"], e["tick"], e["event_start_tick"]) for e in es]
        if identities(result["events"]) != identities(study["results"]["tracks"][key]["events"]):
            raise ValueError("Candidate changed event denominator")
        if metrics[key]["ordinary_short_shots"]:
            raise ValueError("Candidate violated ordinary dwell")
        for row, frame in zip(rows, frames):
            if row["target_player_id"] not in frame.live_players or row["meta"]["lookahead"]["max_support_tick"] > row["meta"]["lookahead"]["authorized_cutoff_tick"]:
                raise ValueError("Candidate source/liveness violation")
        study["tracks"][key] = {"label":label, "rows":compact, "pov":[c[:2] for c in changes], "switches":changes,
                                "fbs":[], "source":runner.replay.fingerprint(path), "summaries":{"research":metrics[key]}}
        study["results"]["tracks"][key] = result
        audit[key] = {"decisions":len(rows), "boundary_checks":len(rows), "boundary_violations":0,
                      "future_event_uses":sum(r["meta"]["runner_measurement"]["future_event_count"] for r in rows),
                      "h0_actual_choices_equal_v1":True if key == "h0" else None}
    study["meta"].update(review_version="known-death-entry-probe-v1", default_track="baseline")
    study["results"]["sources"] = [t["source"] for t in study["tracks"].values()]
    world["directorTracks"] = study["tracks"]
    study_path, world_path = out / "study.json", out / "study-world.json"
    study_path.write_text(json.dumps(study,ensure_ascii=False,separators=(",", ":")))
    world_path.write_text(json.dumps(world,ensure_ascii=False,separators=(",", ":")))
    (out / "evaluation-events.json").write_text(json.dumps(full_events,ensure_ascii=False,indent=2)+"\n")
    for fact in sources + implementation:
        runner.renderer.check_source(fact)
    result_receipt = {"kind":"known_death_entry_probe", "status":"research_not_default", "source_study":str(base),
                      "source_files":sources, "implementation":implementation, "scope":scope,
                      "source_sha":receipt["source_sha"], "parameters":receipt["parameters"],
                      "single_factor":"Avoid new shots with authorized known death <actual min dwell; preserve KEEP and explicit forced recovery",
                      "metrics":metrics, "v1_metrics":receipt["metrics"], "execution_audits":audit,
                      "human_quality_verified":False, "default_policy_changed":False}
    (out / "probe-receipt.json").write_text(json.dumps(result_receipt,ensure_ascii=False,indent=2)+"\n")
    if render:
        runner.renderer.build(study_path, world_path, out / "review")
    print(json.dumps({"out":str(out), "metrics":metrics},ensure_ascii=False))
    return result_receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--no-render", action="store_true")
    args = parser.parse_args()
    run(args.base, args.out, render=not args.no_render)
