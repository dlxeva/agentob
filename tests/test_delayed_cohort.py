"""Historical finite-bound cohort checks must not silently change the experiment."""
import copy
import importlib.util
import json
from pathlib import Path
import sys

import polars as pl
import pytest

SPEC = importlib.util.spec_from_file_location("cohort_runner",Path(__file__).resolve().parents[1] / "tools/visual-eval/run_delayed_cohort.py")
cohort = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = cohort
SPEC.loader.exec_module(cohort)


def write(path,payload):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(payload))
    return cohort.study.replay.fingerprint(path)


@pytest.fixture
def cache(tmp_path):
    root = tmp_path / "cache"
    prepared = root / "prepare/match"
    ticks = write(prepared / "ticks.parquet",{"fake":True})
    events = write(prepared / "events.parquet",{"fake":True})
    raw = write(tmp_path / "original.dem",{"demo":True})
    meta = write(prepared / "parse_meta.json",{"tick_rate":64,"tick_rate_evidence":{"verified":True},"raw_demo":raw})
    replay = write(root / "replay/decisions_rule_liveness_control.jsonl",{})
    infer = write(root / "infer/frozen/manifest.json",{"target_inputs":{"demo":raw,"ticks":ticks,"events":events,"parse_meta":meta}})
    write(root / "status.json",{"state":"complete","match":"fixture","stages":{
        "prepare":{"state":"complete","product":str(prepared),"files":[ticks,events,meta]},
        "replay":{"state":"complete","product":str(root / "replay"),"files":[replay]},
        "infer":{"state":"complete","files":[infer]}}})
    return root


def test_source_identity_reaches_original_demo_and_parquets(cache):
    _status,_paths,meta,facts = cohort.load_source(cache)
    assert meta["raw_demo"] in facts
    assert len({f["path"] for f in facts}) == len(facts)


def test_source_file_hash_drift_refused(cache):
    (cache / "prepare/match/events.parquet").write_text("changed")
    with pytest.raises(ValueError,match="mismatch"):
        cohort.load_source(cache)


def test_infer_demo_identity_disagreement_refused(cache):
    path = cache / "infer/frozen/manifest.json"
    infer = json.loads(path.read_text());infer["target_inputs"]["demo"]["sha256"] = "other"
    fact = write(path,infer)
    status_path = cache / "status.json";status=json.loads(status_path.read_text());status["stages"]["infer"]["files"]=[fact];write(status_path,status)
    with pytest.raises(ValueError,match="identity differs"):
        cohort.load_source(cache)


def test_unbound_required_source_refused(cache):
    p=cache / "status.json";s=json.loads(p.read_text());s["stages"]["prepare"]["files"]=[f for f in s["stages"]["prepare"]["files"] if Path(f["path"]).name!="ticks.parquet"];write(p,s)
    with pytest.raises(ValueError,match="not bound"):
        cohort.load_source(cache)


def test_finite_bounds_do_not_assume_full_round_world_clock():
    rows=[{"tick":t,"round":r} for t,r in [(100,1),(132,1),(800,2),(864,2)]]
    assert cohort.decision_bounds(rows)=={1:(100,132),2:(800,864)}


@pytest.mark.parametrize("rows",[[{"tick":100,"round":1}], [{"tick":100,"round":1},{"tick":132,"round":2},{"tick":164,"round":1},{"tick":196,"round":2}], [{"tick":100,"round":True},{"tick":132,"round":True}]])
def test_bad_or_overlapping_ranges_refused(rows):
    with pytest.raises(ValueError):cohort.decision_bounds(rows)


def test_stable_player_order_uses_steamid_not_name():
    names=["Zulu","Alpha",*['P'+str(i) for i in range(8)]]
    df=pl.DataFrame({"tick":[8]*10,"name":names,"steamid":["2","11",*[str(i+20) for i in range(8)]]})
    order,roster=cohort.source_player_order(df)
    assert order[0:2]==("Zulu","Alpha")
    assert roster[0]["steamid"]=="2"


def test_incomplete_initial_roster_is_not_silently_completed_from_future():
    df=pl.DataFrame({"tick":[8]*9+[16],"name":[str(i)for i in range(10)],"steamid":[str(i+1)for i in range(10)]})
    with pytest.raises(ValueError,match="ten identified"):
        cohort.source_player_order(df)


def audit_row(**change):
    audit={"publish_tick":100,"cutoff_tick":132,"max_event_support_tick":120,"max_frame_support_tick":132,"boundary_violations":0,"decide_wall_ms":1.0,"future_event_count":2,"future_frame_count":1}
    audit.update(change)
    return {"tick":100,"round":1,"meta":{"runner_measurement":audit,"lookahead":{"max_support_tick":132}}}


@pytest.mark.parametrize("change",[{"cutoff_tick":500},{"max_event_support_tick":133},{"max_frame_support_tick":133},{"publish_tick":101},{"boundary_violations":1}])
def test_actual_support_and_cap_violations_refused(change):
    with pytest.raises(ValueError):cohort.audit_execution([audit_row(**change)],5,{1:(100,132)})


def test_execution_report_counts_real_future_uses_and_truncated_cap():
    result=cohort.audit_execution([audit_row()],5,{1:(100,132)})
    assert result["decisions_with_future_events"]==1
    assert result["future_event_observation_uses"]==2
    assert result["max_actual_cutoff_lead_ticks"]==32
    assert result["boundary_violations"]==0


def test_output_never_overwrites_or_writes_source_tree(cache,tmp_path):
    allowed=tmp_path / "derived";allowed.mkdir()
    with pytest.raises(ValueError,match="fresh"):cohort.safe_out(cache / "new",cache,allowed_root=allowed)
    with pytest.raises(ValueError,match="fresh"):cohort.safe_out(allowed,cache,allowed_root=allowed)
    with pytest.raises(ValueError,match="fresh"):cohort.safe_out(tmp_path / "outside",cache,allowed_root=allowed)
    link=allowed / "link";link.symlink_to(allowed,target_is_directory=True)
    with pytest.raises(ValueError,match="symlink"):cohort.safe_out(link / "new",cache,allowed_root=allowed)


def test_baseline_failure_stops_before_planning_and_outputs(tmp_path,monkeypatch):
    study=cohort.study
    rows=[{"tick":100,"round":1,"target_player_id":"A"},{"tick":132,"round":1,"target_player_id":"A"}]
    fake=type('Builder',(),{"ticks":pl.DataFrame({"tick":[0]*10,"round":[1]*10,"name":["A",*['P'+str(i)for i in range(9)]],"steamid":[str(i+1)for i in range(10)],"health":[100]*10,"is_alive":[True]*10}),"events":pl.DataFrame({"tick":[]})})()
    monkeypatch.setattr(cohort,"load_source",lambda p:({"match":"fixture"},{"prepare":tmp_path / "prepare","replay":tmp_path / "replay"},{},[]))
    monkeypatch.setattr(study.replay,"read_jsonl",lambda p:rows)
    monkeypatch.setattr(study.StateBuilder,"from_parquet",lambda *a,**k:fake)
    monkeypatch.setattr(study.replay,"DeathIndex",lambda *a:object())
    monkeypatch.setattr(cohort,"historical_deaths",lambda *a:object())
    monkeypatch.setattr(cohort,"epoch_liveness_audit",lambda *a:{"state_player_conflict_occurrences":0})
    monkeypatch.setattr(study.replay,"replay_arm",lambda *a,**k:[{**r,"target_player_id":"different"} for r in rows])
    monkeypatch.setattr(study,"planning_frames",lambda *a,**k:pytest.fail("Must not plan after baseline equality failure"))
    out=tmp_path / "out"
    with pytest.raises((ValueError,AssertionError),match="(?i)(baseline|differ|mismatch)"):
        cohort.run_match(tmp_path,out,[])
    assert not out.exists()


def test_preregistered_three_ids_cannot_be_result_selected(tmp_path,monkeypatch):
    prereg=tmp_path / "prereg.md";prereg.write_text("one ID hltv106422 only")
    monkeypatch.setattr(cohort,"PREREG",prereg)
    with pytest.raises(ValueError,match="preregistered"):
        cohort.run_cohort(tmp_path / "source",tmp_path / "derived/run",allowed_root=tmp_path / "derived")
    assert cohort.COHORT_IDS==("hltv106422","hltv106559","hltv106791")


def epoch_builder():
    ticks=pl.DataFrame({"tick":[0,16,176,576,1856],"round":[1]*5,"name":["A"]*5,
                        "is_alive":[True,False,True,True,True],"health":[100,0,100,100,100]})
    events=pl.DataFrame({"tick":[1,14,576],"event_name":["round_start","player_death","round_start"],
                         "user_name":[None,"A",None],"round":[1,None,1]})
    return type('Builder',(),{"ticks":ticks,"events":events})()


def test_historical_death_grid_reproduces_original_warmup_assignment():
    builder=epoch_builder()
    historical=cohort.historical_deaths(builder)
    shortened=cohort.study.replay.DeathIndex(builder.events.to_dicts(),[(1856,1)])
    assert historical.known(1,1856)=={"A":14}
    assert shortened.known(1,1856)=={}


def test_raw_alive_after_new_round_start_is_excluded_not_quality_certified():
    builder=epoch_builder()
    audit=cohort.epoch_liveness_audit(builder,[{"tick":1856,"round":1}],cohort.historical_deaths(builder))
    assert audit["status"]=="excluded_invalid_liveness"
    assert audit["unique_epoch_conflicts"]==1
    assert audit["conflicts"][0]["latest_round_start_tick"]==576
    assert audit["conflicts"][0]["sampled_health"]==100


def test_ordinary_sample_lag_is_not_a_respawn_epoch_conflict():
    builder=epoch_builder()
    audit=cohort.epoch_liveness_audit(builder,[{"tick":14,"round":1}],cohort.historical_deaths(builder))
    assert audit["state_player_conflict_occurrences"]==0
