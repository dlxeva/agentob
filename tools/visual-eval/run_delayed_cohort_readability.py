#!/usr/bin/env python3
"""Two eligible historical matches: frozen planner versus known-death entry mask.

No fit, world export, source cache update or quality claim. Third registered match
retains its invalid-liveness exclusion. All output directories must be fresh.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from dataclasses import asdict
import importlib.util
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("readability_cohort_support",ROOT / "tools/visual-eval/run_delayed_cohort.py")
cohort = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = cohort
SPEC.loader.exec_module(cohort)
study = cohort.study
from agentob.engines import delayed_director as frozen
from agentob.engines.delayed_readability import KnownDeathDwellPlanner,BASE_PLANNER_SOURCE_SHA256

ELIGIBLE = ("hltv106422","hltv106559")
OLD_ROOT = ROOT / "data/derived/delayed-directing-study-20261005/confirmation-v1"
ELIGIBILITY = ROOT / "data/derived/delayed-directing-study-20261005/confirmation-v2/liveness-eligibility-summary.json"
DEFAULT_OUT = ROOT / "data/derived/delayed-directing-study-20261005/confirmation-safe-entry-v1"


@contextmanager
def candidate_class():
    original = frozen.DelayedPlanner
    try:
        frozen.DelayedPlanner = KnownDeathDwellPlanner
        yield
    finally:
        frozen.DelayedPlanner = original


def actual_choices(rows):
    return [(r["tick"],r["round"],r["action"],r["target_player_id"]) for r in rows]


def metric_delta(new,old):
    keys=("miss","full_action_hold","switches","ordinary_short_shots","emergency_short_shots",
          "ping_pong","action_covered_ticks","events_with_departure")
    return {k:new[k]-old[k] for k in keys}


def check_old(base: Path):
    receipt_path=base / "study-receipt.json"
    receipt=json.loads(receipt_path.read_text())
    if receipt.get("status")!="descriptive_research_not_default" or not receipt.get("same_tick_grid") or not receipt.get("same_event_ids"):
        raise ValueError("Old cohort result lacks complete paired checks")
    facts=[study.replay.fingerprint(receipt_path)]
    remappings=[]
    snapshot=OLD_ROOT / "run_delayed_cohort-v1.py"
    for fact in receipt["source_files_before"]+receipt["outputs"]:
        facts.append(cohort.source_check(fact))
    for fact in receipt["implementation"]:
        if Path(fact["path"]).name=="run_delayed_cohort.py":
            snap=study.replay.fingerprint(snapshot)
            if (snap["sha256"],snap["bytes"])!=(fact["sha256"],fact["bytes"]):
                raise ValueError("Old helper snapshot does not match its original receipt")
            facts.append(snap)
            remappings.append({"original_receipt_fact":fact,"immutable_snapshot_fact":snap,
                               "reason":"original helper advanced to v2; v1 bytes preserved without rewriting old receipt"})
        else:
            facts.append(cohort.source_check(fact))
    return receipt,list({f["path"]:f for f in facts}.values()),remappings


def frame_records(frames):
    return [{"tick":f.tick,"round":f.round_id,"live_players":list(f.live_players),"baseline_target":f.baseline_target,
             "menu":list(f.menu),"protected":f.protected,"round_start_tick":f.round_start_tick} for f in frames]


def run_match(ident: str,out: Path,implementation):
    if ident not in ELIGIBLE or out.exists():
        raise ValueError("Only fixed eligible matches with fresh output are allowed")
    total=perf_counter()
    old,old_facts,remappings=check_old(OLD_ROOT / ident)
    status,paths,meta,source_before=cohort.load_source(cohort.INPUT_ROOT / ident)
    baseline=study.replay.read_jsonl(paths["replay"] / "decisions_rule_liveness_control.jsonl")
    if actual_choices(baseline)!=actual_choices(study.replay.read_jsonl(OLD_ROOT / ident / "decisions_baseline.jsonl")):
        raise ValueError("Original baseline actual choices changed")
    bounds=cohort.decision_bounds(baseline)
    builder=study.StateBuilder.from_parquet(paths["prepare"] / "ticks.parquet",paths["prepare"] / "events.parquet",tick_rate=64)
    deaths=cohort.historical_deaths(builder)
    liveness=cohort.epoch_liveness_audit(builder,baseline,deaths)
    if liveness["state_player_conflict_occurrences"]:
        raise ValueError("Eligible match acquired an invalid life-epoch conflict")
    order,roster=cohort.source_player_order(builder.ticks)
    started=perf_counter()
    reproduced=study.replay.replay_arm(builder,{r["tick"]:{} for r in baseline},arm=study.replay.LIVENESS_CONTROL,
                                     menu_level="engine",match_id=paths["prepare"].name,deaths=deaths)
    acceptance=study.replay.assert_baseline_equal(reproduced,baseline)
    times={"baseline_exact_replay_seconds":perf_counter()-started}
    started=perf_counter()
    frames=study.planning_frames(builder,baseline,deaths,order,bounds)
    records=frame_records(frames)
    if records!=study.replay.read_jsonl(OLD_ROOT / ident / "planning-frames.jsonl"):
        raise ValueError("Candidate planning frames differ from frozen old study")
    sources=study.round_event_sources(builder.events.to_dicts(),bounds)
    times["frames_and_sources_seconds"]=perf_counter()-started
    logs={"baseline":baseline,"dwell":study.replay.read_jsonl(OLD_ROOT / ident / "decisions_dwell.jsonl")}
    audits,parameters,old_logs={}, {}, {}
    with candidate_class():
        for scope in cohort.SCOPES:
            for horizon in cohort.HORIZONS:
                key=f"{scope}_h{horizon}"
                parameter=asdict(frozen.PlannerConfig(tick_rate=64,horizon_seconds=horizon,scope=scope))
                if parameter!=old["parameters"][key]:
                    raise ValueError("Shared planner configuration changed")
                parameters[key]=parameter
                start=perf_counter()
                logs[key]=study.run_planner(frames,sources,bounds,horizon=horizon,scope=scope)
                times[key]=perf_counter()-start
                audits[key]=cohort.audit_execution(logs[key],horizon,bounds)
                old_logs[key]=study.replay.read_jsonl(OLD_ROOT / ident / f"decisions_{key}.jsonl")
                if horizon==0 and actual_choices(logs[key])!=actual_choices(old_logs[key]):
                    raise ValueError("H0 actual target/action changed")
                print(json.dumps({"match":ident,"finished_track":key,"seconds":round(times[key],3)},ensure_ascii=False),flush=True)
    study.validate_grid(logs)
    events=study.evaluate.load_events(paths["prepare"])
    full,results,metrics={}, {}, {}
    for key,rows in logs.items():
        results[key],full[key],metrics[key]=study.evaluate_track(events,rows,paths["prepare"].name,bounds,key,key,deaths)
        if key in {"baseline","dwell"} and metrics[key]!=old["metrics"][key]:
            raise ValueError("Reference metrics changed")
        if key not in {"baseline","dwell"} and metrics[key]["ordinary_short_shots"]:
            raise ValueError("Candidate violated ordinary shot floor")
    ids=lambda rs:{(e["event_id"],e["tick"],e["event_start_tick"])for e in rs["events"]}
    common=ids(results["baseline"])
    if any(ids(r)!=common for r in results.values()):
        raise ValueError("Candidate event denominator changed")
    old_full=json.loads((OLD_ROOT / ident / "evaluation-events.json").read_text())
    if any(set(full[k])!=set(old_full[k]) for k in full):
        raise ValueError("New/old event IDs differ")
    deltas={key:metric_delta(metrics[key],old["metrics"][key]) for key in old_logs}
    within={scope:{f"h{h}":metric_delta(metrics[f"{scope}_h{h}"],metrics[f"{scope}_h0"]) for h in cohort.HORIZONS}for scope in cohort.SCOPES}
    for fact in source_before+old_facts+implementation:
        cohort.source_check(fact)
    out.mkdir(parents=True)
    for key,rows in logs.items():study.replay.write_jsonl(out / f"decisions_{key}.jsonl",rows)
    study.replay.write_jsonl(out / "planning-frames.jsonl",records)
    for name,payload in [("metrics",metrics),("evaluation-events",full),("mask-vs-old-deltas",deltas),("within-scope-horizon-deltas",within)]:
        (out / f"{name}.json").write_text(json.dumps(payload,ensure_ascii=False,indent=2)+"\n")
    times["total_seconds"]=perf_counter()-total
    receipt={"kind":"historical_cohort_known_death_entry_probe","status":"descriptive_candidate_not_default",
             "cohort_id":ident,"match":paths["prepare"].name,"source_sha":meta["raw_demo"]["sha256"],
             "single_factor":"KnownDeathDwellPlanner class; shared frozen config/weights/frames/events/history permissions",
             "baseline_acceptance":acceptance,"same_tick_grid":True,"same_frames":True,"same_event_ids":True,
             "h0_actual_choices_equal_old":{s:True for s in cohort.SCOPES},"liveness_audit":liveness,
             "player_order_roster":roster,"finite_research_bounds":{str(k):list(v)for k,v in bounds.items()},
             "parameters":parameters,"metrics":metrics,"old_metrics":old["metrics"],"mask_vs_old_same_h_deltas":deltas,
             "within_scope_horizon_deltas":within,"execution_audits":audits,"elapsed_seconds":times,
             "source_files_before":source_before,"source_files_after":[cohort.source_check(f) for f in source_before],
             "old_result_source_facts":old_facts,"old_helper_version_bindings":remappings,"implementation":implementation,
             "boundaries":{"human_quality_verified":False,"default_policy_changed":False,"fresh_blind_test":False,
                           "denominator":"finite baseline decision bounds; do not mix with director-library wider world exports",
                           "third_cohort":"hltv106791 excluded_invalid_liveness; metrics null, no substitution",
                           "claim":"two descriptive historical checks; no significance or adoption claim"},
             "outputs":[study.replay.fingerprint(p)for p in sorted(out.iterdir())if p.is_file()]}
    (out / "probe-receipt.json").write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps({"match":ident,"finished":True,"mask_vs_old":deltas},ensure_ascii=False),flush=True)
    return receipt


def run(out=DEFAULT_OUT):
    out=cohort.safe_out(Path(out),cohort.INPUT_ROOT)
    eligibility=json.loads(ELIGIBILITY.read_text())
    if eligibility["records"]["hltv106791"]["status"]!="excluded_invalid_liveness":
        raise ValueError("Third match exclusion must be preserved")
    for ident in ELIGIBLE:
        if eligibility["records"][ident]["unique_epoch_conflicts"]:
            raise ValueError("Eligible cohort has epoch conflict")
    base_fact=study.replay.fingerprint(ROOT / "src/agentob/engines/delayed_director.py")
    if base_fact["sha256"]!=BASE_PLANNER_SOURCE_SHA256:
        raise ValueError("Known-death candidate base planner version mismatch")
    implementation=cohort.implementation_facts()+[study.replay.fingerprint(Path(__file__)),
       study.replay.fingerprint(ROOT / "src/agentob/engines/delayed_readability.py"),study.replay.fingerprint(ELIGIBILITY)]
    receipts={ident:run_match(ident,out / ident,implementation)for ident in ELIGIBLE}
    result={"kind":"two_eligible_readability_cohort","status":"descriptive_candidate_not_default","fixed_cohort_ids":list(cohort.COHORT_IDS),
            "eligible_ids":list(ELIGIBLE),"excluded":{"hltv106791":{"status":"excluded_invalid_liveness","metrics":None,
                      "source_eligibility":study.replay.fingerprint(ELIGIBILITY)}},
            "matches":{k:{"receipt":study.replay.fingerprint(out/k/'probe-receipt.json'),"mask_vs_old_same_h_deltas":r["mask_vs_old_same_h_deltas"],
                          "within_scope_horizon_deltas":r["within_scope_horizon_deltas"],"metrics":r["metrics"]}for k,r in receipts.items()},
            "human_quality_verified":False,"default_policy_changed":False,"significance_claim":False}
    (out / "summary.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out",type=Path,default=DEFAULT_OUT)
    opts=parser.parse_args()
    if not Path('/Volumes/ORICO').is_mount():raise ValueError("ORICO must be mounted")
    run(opts.out)
