#!/usr/bin/env python3
"""Run the preregistered three historical confirmation matches with frozen APIs.

No parsing, fitting, world export, default-policy mutation or fresh-blind-test claim.
Research bounds are the per-round first/last baseline decision, not world bounds.
"""
from __future__ import annotations

import argparse
import bisect
from dataclasses import asdict
import importlib.util
import json
from pathlib import Path
import sys
from time import perf_counter

import numpy as np
import polars as pl

ROOT = Path(__file__).resolve().parents[2]
COHORT_IDS = ("hltv106422", "hltv106559", "hltv106791")
SCOPES = ("menu_protected", "live")
HORIZONS = (0, 5, 10, 30)
PREREG = ROOT / "docs/research/delayed-directing-prereg-v1.md"
INPUT_ROOT = ROOT / "data/derived/continuous-validation-v2/confirmation"
DEFAULT_OUT = ROOT / "data/derived/delayed-directing-study-20261005/confirmation-v2"
HELPER_VERSION = "2-historical-death-grid-with-epoch-audit"


def load_module():
    spec = importlib.util.spec_from_file_location("cohort_frozen_study", ROOT / "tools/visual-eval/run_delayed_study.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


study = load_module()


def safe_out(out: Path, input_root: Path, *, allowed_root: Path | None = None):
    lexical = out.absolute()
    if any(p.is_symlink() for p in (lexical, *lexical.parents) if p.exists()):
        raise ValueError("Output crosses a symlink")
    out, input_root = out.resolve(), input_root.resolve()
    allowed = (allowed_root or ROOT / "data/derived").resolve()
    if out.exists() or out == allowed or not out.is_relative_to(allowed) or out.is_relative_to(input_root):
        raise ValueError("Use a fresh output outside source caches, below the allowed derived root")
    return out


def source_check(fact):
    return study.renderer.check_source(fact)


def load_source(cache: Path):
    status_path = cache.resolve() / "status.json"
    status = json.loads(status_path.read_text())
    if status.get("state") != "complete":
        raise ValueError("Historical cache is not complete")
    sources = [study.replay.fingerprint(status_path)]
    paths = {}
    for stage in ("prepare", "replay"):
        entry = status["stages"][stage]
        if entry.get("state") != "complete" or not entry.get("files"):
            raise ValueError(f"Missing complete stage: {stage}")
        paths[stage] = Path(entry["product"])
        sources.extend(source_check(f) for f in entry["files"])
    verified_paths = {f["path"] for f in sources}
    required = [paths["prepare"] / name for name in ("ticks.parquet", "events.parquet", "parse_meta.json")]
    required.append(paths["replay"] / "decisions_rule_liveness_control.jsonl")
    if any(str(p.resolve()) not in verified_paths for p in required):
        raise ValueError("Required source is not bound to a stage receipt")
    meta = json.loads((paths["prepare"] / "parse_meta.json").read_text())
    if meta.get("tick_rate") != 64 or not meta.get("tick_rate_evidence", {}).get("verified"):
        raise ValueError("Historical parse clock is not verified at 64 ticks/second")
    raw = meta.get("raw_demo")
    if not raw:
        raise ValueError("Missing original demo fingerprint")
    sources.append(source_check(raw))
    infer_entry = status["stages"].get("infer", {})
    infer_fact = next((f for f in infer_entry.get("files", []) if Path(f["path"]).name == "manifest.json" and Path(f["path"]).parent.name == "frozen"), None)
    if not infer_fact:
        raise ValueError("Missing historical inference identity receipt")
    sources.append(source_check(infer_fact))
    infer = json.loads(Path(infer_fact["path"]).read_text())
    if infer.get("target_inputs", {}).get("demo", {}).get("sha256") != raw["sha256"]:
        raise ValueError("Original demo identity differs across parse and infer receipts")
    for name in ("ticks", "events", "parse_meta"):
        fact = infer.get("target_inputs", {}).get(name)
        if not fact or str(Path(fact["path"]).resolve()) not in verified_paths:
            raise ValueError(f"Inference identity receipt lacks prepared {name}")
        sources.append(source_check(fact))
    # Deduplicate unchanged facts while preserving the chain of evidence.
    sources = list({f["path"]:f for f in sources}.values())
    return status, paths, meta, sources


def decision_bounds(rows):
    study.validate_grid({"baseline":rows})
    bounds = {}
    for row in rows:
        number, tick = row["round"], row["tick"]
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise ValueError("Invalid baseline round")
        low, high = bounds.get(number, (tick, tick))
        bounds[number] = min(low, tick), max(high, tick)
    if any(low >= high for low, high in bounds.values()):
        raise ValueError("Round needs at least two different decision ticks")
    ordered = sorted(bounds.values())
    if any(a[1] >= b[0] for a, b in zip(ordered, ordered[1:])):
        raise ValueError("Per-round finite decision ranges overlap")
    return bounds


def source_player_order(ticks):
    if not {"tick", "name", "steamid"} <= set(ticks.columns) or ticks.is_empty():
        raise ValueError("Missing source roster fields")
    first = ticks.filter(pl.col("tick") == ticks["tick"].min()).select("name", "steamid").unique().to_dicts()
    if len(first) != 10 or any(not row["name"] or not str(row["steamid"] or "").isdigit() or int(row["steamid"]) <= 0 for row in first):
        raise ValueError("Earliest source roster must contain ten identified players")
    if len({row["name"] for row in first}) != 10 or len({str(row["steamid"]) for row in first}) != 10:
        raise ValueError("Source roster identities are not one-to-one")
    ordered = sorted(first, key=lambda row:int(row["steamid"]))
    return tuple(row["name"] for row in ordered), ordered


def historical_deaths(builder):
    """Match the actual historical replay CLI, including its known epoch limits."""
    sampled = builder.ticks.select("tick","round").unique().to_dicts()
    return study.replay.DeathIndex(builder.events.to_dicts(),[(int(row["tick"]),int(row["round"])) for row in sampled])


def epoch_liveness_audit(builder, baseline, deaths):
    """Posthoc source audit: distinguish true alive-after-new-round from lagged frames.

    Only flag raw frames strictly after a death, with sampled alive/positive HP,
    when that death precedes a later round_start. A frame from before death can
    correctly need the overlay and is not an epoch conflict.
    """
    starts = sorted({int(e["tick"]) for e in builder.events.to_dicts() if (e.get("event_name") or e.get("type")) == "round_start"})
    frames = {}
    columns = ("tick","round","name","is_alive","health")
    if not set(columns) <= set(builder.ticks.columns):
        raise ValueError("Missing fields for epoch liveness source audit")
    for row in builder.ticks.select(*columns).sort("tick").to_dicts():
        frames.setdefault(row["name"],[]).append(row)
    times = {name:[row["tick"] for row in rows] for name,rows in frames.items()}
    conflicts = []
    for decision in baseline:
        tick,number = decision["tick"],decision["round"]
        start_pos = bisect.bisect_right(starts,tick)-1
        current_start = starts[start_pos] if start_pos >= 0 else None
        for name,death in deaths.known(number,tick).items():
            pos = bisect.bisect_right(times.get(name,[]),tick)-1
            if pos < 0:
                continue
            frame = frames[name][pos]
            if frame["round"] == number and frame["tick"] > death and frame["is_alive"] and frame["health"] > 0 and current_start is not None and death < current_start:
                conflicts.append({"decision_tick":tick,"round":number,"player":name,"known_death_tick":death,
                                  "sampled_tick":frame["tick"],"sampled_alive":True,"sampled_health":frame["health"],
                                  "latest_round_start_tick":current_start,"historical_overlay_would_mark_dead":True})
    unique = {(c["round"],c["player"],c["known_death_tick"]) for c in conflicts}
    return {"state_player_conflict_occurrences":len(conflicts),"unique_epoch_conflicts":len(unique),
            "affected_decisions":len({c["decision_tick"] for c in conflicts}),
            "conflicts":conflicts,"round_start_event_ticks":starts,
            "spawn_event_availability":"not established by this prepared event schema",
            "rule":"alive/positive-HP sampled frame after death, where death precedes later round_start",
            "status":"excluded_invalid_liveness" if conflicts else "no_detected_round_start_epoch_conflict",
            "limit":"absence of this narrow conflict does not certify all life/spawn transitions"}


def audit_execution(rows, horizon, bounds):
    audits = [row["meta"]["runner_measurement"] for row in rows]
    for row, audit in zip(rows, audits):
        tick, cutoff = row["tick"], audit["cutoff_tick"]
        if not tick <= cutoff <= min(tick+horizon*64, bounds[row["round"]][1]):
            raise ValueError("Actual cutoff outside authorized finite horizon")
        if audit["publish_tick"] != tick or audit["boundary_violations"]:
            raise ValueError("Invalid publish clock or reported boundary violation")
        for field in ("max_event_support_tick", "max_frame_support_tick"):
            support = audit[field]
            if support is not None and support > cutoff:
                raise ValueError("Event/frame support exceeds actual cutoff")
        support = row["meta"].get("lookahead", {}).get("max_support_tick", tick)
        if support is not None and support > cutoff:
            raise ValueError("Planner support exceeds actual cutoff")
    times = [a["decide_wall_ms"] for a in audits]
    if not times:
        raise ValueError("Empty planner execution")
    return {"decisions":len(rows), "decide_wall_ms":{"p50":float(np.percentile(times,50)), "p95":float(np.percentile(times,95)), "max":max(times)},
            "future_event_observation_uses":sum(a["future_event_count"] for a in audits),
            "decisions_with_future_events":sum(a["future_event_count"] > 0 for a in audits),
            "future_frame_observation_uses":sum(a["future_frame_count"] for a in audits),
            "cutoff_checks":len(audits), "support_checks":len(audits), "boundary_violations":0,
            "max_actual_cutoff_lead_ticks":max(a["cutoff_tick"]-a["publish_tick"] for a in audits),
            "raw_event_round_assignment":"finite same-source baseline decision intervals; nullable raw round ignored"}


def run_match(cache: Path, out: Path, implementation: list[dict]):
    if out.exists():
        raise ValueError("Match output must be fresh")
    total_start = perf_counter()
    status, paths, meta, source_before = load_source(cache)
    baseline = study.replay.read_jsonl(paths["replay"] / "decisions_rule_liveness_control.jsonl")
    bounds = decision_bounds(baseline)
    start = perf_counter()
    builder = study.StateBuilder.from_parquet(paths["prepare"] / "ticks.parquet", paths["prepare"] / "events.parquet", tick_rate=64)
    order, roster = source_player_order(builder.ticks)
    deaths = historical_deaths(builder)
    liveness_audit = epoch_liveness_audit(builder,baseline,deaths)
    timing = {"load_builder_seconds":perf_counter()-start}
    if liveness_audit["state_player_conflict_occurrences"]:
        # Preserve the original clock/mask as evidence, but don't run future arms
        # on players known to be alive after the earlier recorded death epoch.
        for fact in source_before+implementation:
            source_check(fact)
        out.mkdir(parents=True)
        receipt = {"kind":"delayed_historical_confirmation_study","status":"excluded_invalid_liveness",
                   "cohort_id":status["match"],"match":paths["prepare"].name,"source_sha":meta["raw_demo"]["sha256"],
                   "helper_version":HELPER_VERSION,"liveness_audit":liveness_audit,"metrics":None,
                   "candidate_generated":False,"baseline_acceptance":None,"source_files_before":source_before,
                   "source_files_after":[source_check(f) for f in source_before],"implementation":implementation,
                   "finite_research_bounds":{str(r):list(v) for r,v in bounds.items()},
                   "boundaries":{"default_policy_changed":False,"human_review":None,"quality_or_coverage_summary_eligible":False,
                                 "reason":"historical mask crosses an observed life/round-start epoch; exact restoration would not validate life state"}}
        (out / "study-receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n")
        return receipt
    args = dict(arm=study.replay.LIVENESS_CONTROL, menu_level="engine", match_id=paths["prepare"].name, deaths=deaths)
    clock = {row["tick"]:{} for row in baseline}
    start = perf_counter()
    reproduced = study.replay.replay_arm(builder, clock, **args)
    acceptance = study.replay.assert_baseline_equal(reproduced, baseline)
    timing["baseline_exact_replay_seconds"] = perf_counter()-start
    # Never regenerate expected baseline or continue after an equality failure.
    start = perf_counter()
    with study.probe.enabled(128):
        dwell = study.replay.replay_arm(builder, clock, **args)
    timing["hard_dwell_replay_seconds"] = perf_counter()-start
    logs = {"baseline":baseline,"dwell":dwell}
    start = perf_counter()
    frames = study.planning_frames(builder, baseline, deaths, order, bounds)
    sources = study.round_event_sources(builder.events.to_dicts(), bounds)
    timing["planning_frames_and_event_sources_seconds"] = perf_counter()-start
    parameters, execution = {}, {}
    from agentob.engines.delayed_director import PlannerConfig
    for scope in SCOPES:
        for horizon in HORIZONS:
            key = f"{scope}_h{horizon}"
            start = perf_counter()
            logs[key] = study.run_planner(frames, sources, bounds, horizon=horizon, scope=scope)
            timing[f"planner_{key}_seconds"] = perf_counter()-start
            parameters[key] = asdict(PlannerConfig(tick_rate=64,horizon_seconds=horizon,scope=scope))
            execution[key] = audit_execution(logs[key],horizon,bounds)
            print(json.dumps({"match":status["match"],"finished_track":key,"seconds":round(timing[f"planner_{key}_seconds"],3)},ensure_ascii=False),flush=True)
    study.validate_grid(logs)
    events = study.evaluate.load_events(paths["prepare"])
    results, full, metrics = {}, {}, {}
    start = perf_counter()
    for key, rows in logs.items():
        results[key],full[key],metrics[key] = study.evaluate_track(events,rows,paths["prepare"].name,bounds,key,key,deaths)
    timing["all_track_evaluation_seconds"] = perf_counter()-start
    identities = lambda result:{(e["event_id"],e["tick"],e["event_start_tick"]) for e in result["events"]}
    baseline_ids = identities(results["baseline"])
    if any(identities(r) != baseline_ids for r in results.values()):
        raise ValueError("Cross-arm event denominators differ")
    if metrics["dwell"]["ordinary_short_shots"]:
        raise ValueError("Hard dwell ordinary shot floor failed")
    for key,stats in metrics.items():
        if key not in {"baseline","dwell"} and stats["ordinary_short_shots"]:
            raise ValueError(f"Planner ordinary shot floor failed: {key}")
    source_after = [source_check(fact) for fact in source_before]
    for fact in implementation:
        source_check(fact)
    out.mkdir(parents=True)
    for key,rows in logs.items():
        study.replay.write_jsonl(out / f"decisions_{key}.jsonl",rows)
    study.replay.write_jsonl(out / "planning-frames.jsonl",[
        {"tick":f.tick,"round":f.round_id,"live_players":list(f.live_players),"baseline_target":f.baseline_target,"menu":list(f.menu),"protected":f.protected,"round_start_tick":f.round_start_tick} for f in frames])
    (out / "evaluation-events.json").write_text(json.dumps(full,ensure_ascii=False,indent=2)+"\n")
    (out / "metrics.json").write_text(json.dumps(metrics,ensure_ascii=False,indent=2)+"\n")
    timing["total_elapsed_seconds"] = perf_counter()-total_start
    receipt = {"kind":"delayed_historical_confirmation_study", "status":"descriptive_research_not_default", "cohort_id":status["match"],
               "helper_version":HELPER_VERSION,"liveness_audit":liveness_audit,
               "match":paths["prepare"].name,"source_sha":meta["raw_demo"]["sha256"],"tick_rate":64,
               "baseline_acceptance":acceptance,"same_tick_grid":True,"same_event_ids":True,"track_count":len(logs),
               "finite_research_bounds":{str(r):list(v) for r,v in bounds.items()},
               "player_order_source":{"method":"earliest source roster sorted by numeric steamid","roster":roster},
               "source_files_before":source_before,"source_files_after":source_after,"implementation":implementation,
               "parameters":parameters,"execution_audits":execution,"elapsed_seconds":timing,"metrics":metrics,
               "boundaries":{"scope":"two scopes, each compared to its own H0; baseline/dwell separate",
                             "time_range":"first/last baseline decision per round; boundary facts may be truncated; unlike director-library world bounds",
                             "event_denominator":"identical filtered source event IDs for all ten arms; do not pool with wider-world exports",
                             "exposure":"historical confirmation matches previously used, not new blind tests",
                             "evaluation":"participant proxies and mechanism checks only; no human narrative/visibility quality claim",
                             "human_review":None,"default_policy_changed":False},
               "outputs":[study.replay.fingerprint(p) for p in sorted(out.iterdir()) if p.is_file()]}
    (out / "study-receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"match":status["match"],"finished":True,"metrics":metrics},ensure_ascii=False),flush=True)
    return receipt


def implementation_facts():
    paths = [Path(__file__),PREREG,ROOT / "tools/visual-eval/run_delayed_study.py",ROOT / "tools/visual-eval/replay_frozen_policy.py",
             ROOT / "tools/visual-eval/evaluate_frozen_policy.py",ROOT / "tools/visual-eval/hard_min_dwell_probe.py",
             ROOT / "src/agentob/engines/delayed_director.py",ROOT / "src/agentob/engines/lookahead_input.py",ROOT / "tools/judge/event_window.py"]
    return [study.replay.fingerprint(p) for p in paths]


def run_cohort(input_root=INPUT_ROOT,out=DEFAULT_OUT,*,allowed_root=None):
    out = safe_out(Path(out),Path(input_root),allowed_root=allowed_root)
    prereg_text = PREREG.read_text()
    if any(ident not in prereg_text for ident in COHORT_IDS):
        raise ValueError("Fixed three cohort IDs must be preregistered")
    impl = implementation_facts()
    receipts = {}
    for ident in COHORT_IDS:
        print(json.dumps({"starting":ident},ensure_ascii=False),flush=True)
        receipts[ident] = run_match(Path(input_root) / ident,out / ident,impl)
    result = {"kind":"fixed_three_match_delayed_cohort","status":"descriptive_research_not_default",
              "cohort_ids":list(COHORT_IDS),"scopes":list(SCOPES),"horizons_seconds":list(HORIZONS),"planned_tracks_per_eligible_match":10,
              "completed_matches":sum(r["metrics"] is not None for r in receipts.values()),
              "excluded_matches":sum(r["metrics"] is None for r in receipts.values()),
              "implementation":impl,"matches":{k:{"receipt":study.replay.fingerprint(out / k / "study-receipt.json"),"status":r["status"],"metrics":r["metrics"],"elapsed_seconds":r.get("elapsed_seconds"),"liveness_audit":r["liveness_audit"]} for k,r in receipts.items()},
              "sample_boundary":"three historical confirmation matches; finite decision ranges; no fresh-blind-test or significance claim"}
    (out / "cohort-summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root",type=Path,default=INPUT_ROOT)
    parser.add_argument("--out",type=Path,default=DEFAULT_OUT)
    opts = parser.parse_args()
    if not Path("/Volumes/ORICO").is_mount():
        raise ValueError("ORICO must be mounted before writing")
    run_cohort(opts.input_root,opts.out)
