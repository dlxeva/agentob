"""Prevent misleading denominators, malformed clocks and significance claims."""
from __future__ import annotations
import importlib.util
import json
from pathlib import Path

import pytest

PATH = Path(__file__).resolve().parents[1]/"tools/visual-eval/evaluate_frozen_policy.py"
spec = importlib.util.spec_from_file_location("frozen_policy_evaluation", PATH)
mod = importlib.util.module_from_spec(spec)
assert spec.loader
spec.loader.exec_module(mod)
from event_window import KillEvent


def log(target="X", start=100, end=500):
    return [{"tick":start,"action":"SWITCH","target_player_id":target},
            {"tick":end,"action":"KEEP","target_player_id":target}]


def logs():
    return {arm:log() for arm in mod.ARMS}


def event(tick=400,victim="V"):
    return KillEvent(tick=tick,killer="K",victim=victim,event_start_tick=tick-100,start_source="weapon_fire")


def test_all_arms_exclude_out_of_coverage_events():
    rows,excluded=mod.evaluate_events([event(400),event(700)],logs(),"m")
    assert len(rows)==3
    assert {r["event_tick"] for r in rows}=={400}
    assert excluded==[{"event_id":"m:700:V","reason":"outside_common_decision_coverage"}]


def test_different_decision_clock_cannot_be_paired():
    arms=logs()
    arms["own_menu_guarded"][0]["tick"]=101
    with pytest.raises(ValueError,match="Unequal decision clocks"):
        mod.evaluate_events([event()],arms,"m")


def test_same_tick_multikill_keeps_distinct_denominator():
    rows,_=mod.evaluate_events([event(victim="V1"),event(victim="V2")],logs(),"m")
    summary=mod.summarize(rows,logs())
    assert all(s["n_events"]==2 for s in summary["arms"].values())


def test_duplicate_event_identity_refused():
    with pytest.raises(ValueError,match="Duplicate event"):
        mod.evaluate_events([event(),event()],logs(),"m")


def test_no_single_match_significance_and_opposite_flips_retained():
    arms=logs()
    arms["frozen_menu_guarded"]=log("K")
    rows,_=mod.evaluate_events([event()],arms,"m")
    summary=mod.summarize(rows,arms)
    delta=summary["descriptive_paired_differences"]["frozen_menu_guarded"]
    assert delta["state_predict"]=={"false_to_true":1,"true_to_false":0,"delta_percentage_points":100}
    assert delta["state_miss"]=={"false_to_true":0,"true_to_false":1,"delta_percentage_points":-100}
    assert summary["inferential_statistics"]=="not_reported_single_match"
    assert all(r["visual_visibility_verified"] is False for r in rows)


def test_research_arms_compared_to_same_liveness_control():
    arms=logs()
    arms[mod.CONTROL]=log("K")
    arms["frozen_menu_guarded"]=log("K")
    rows,_=mod.evaluate_events([event()],arms,"m")
    summary=mod.summarize(rows,arms)
    assert len(rows)==4
    assert summary["comparison_references"]["frozen_menu_guarded"]==mod.CONTROL
    assert summary["comparison_references"][mod.CONTROL]=="baseline"
    assert summary["descriptive_paired_differences"]["frozen_menu_guarded"]["state_predict"]["delta_percentage_points"]==0
    assert summary["descriptive_paired_differences"][mod.CONTROL]["state_predict"]["delta_percentage_points"]==100


def test_death_tick_switch_separated_from_before_peak_presence():
    arms=logs()
    arms[mod.CONTROL]=[
        {"tick":100,"action":"SWITCH","target_player_id":"V"},
        {"tick":400,"action":"SWITCH","target_player_id":"X"},
        {"tick":500,"action":"KEEP","target_player_id":"X"}]
    for arm in mod.ARMS:
        arms[arm]=[
            {"tick":100,"action":"SWITCH","target_player_id":"V"},
            {"tick":400,"action":"KEEP","target_player_id":"V"},
            {"tick":500,"action":"KEEP","target_player_id":"V"}]
    rows,_=mod.evaluate_events([event()],arms,"m")
    summary=mod.summarize(rows,arms)
    assert summary["arms"][mod.CONTROL]["state_counts"]["pass_by"]==1
    sensitivity=summary["arms"][mod.CONTROL]["peak_boundary_sensitivity"]
    assert sensitivity["participant_one_tick_before_peak_count"]==1
    assert sensitivity["victim_left_exactly_at_peak_count"]==1
    assert sensitivity["camera_changed_exactly_at_peak_count"]==1


def test_liveness_control_must_have_same_clock():
    arms=logs()
    arms[mod.CONTROL]=log(start=101)
    with pytest.raises(ValueError,match="Unequal decision clocks"):
        mod.evaluate_events([event()],arms,"m")


@pytest.mark.parametrize("bad",[
    [{"tick":100,"action":"SWITCH","target_player_id":"K"},{"tick":100,"action":"KEEP","target_player_id":"K"}],
    [{"tick":True,"action":"SWITCH","target_player_id":"K"}],
    [{"tick":100,"action":"SWITCH","target_player_id":"K","error":"backend_failed"}],
    [{"tick":100,"action":"SWITCH","target_player_id":None}],
    [{"tick":100,"action":"UNKNOWN","target_player_id":"K"}],
])
def test_failed_or_malformed_records_do_not_become_timelines(tmp_path,bad):
    p=tmp_path/"bad.jsonl"
    p.write_text("\n".join(json.dumps(r) for r in bad))
    with pytest.raises(ValueError):
        mod.read_decisions(p)


def test_action_window_excludes_departure_exactly_at_death():
    ev=event()
    clock=[100,300,400,500]
    pov={100:'X',300:'V',400:'X',500:'X'}
    result=mod.action_window_coverage(ev,pov,clock)
    assert result==dict(action_window_ticks=100,participant_ticks_during_action=100,
                        participant_exits_during_action=0,participant_held_entire_action=True,
                        action_window_start_clipped=False)


def test_action_window_records_actual_departure_before_death_and_return():
    ev=event()
    clock=[100,300,330,360,400,500]
    pov={100:'X',300:'V',330:'X',360:'K',400:'X',500:'X'}
    result=mod.action_window_coverage(ev,pov,clock)
    assert result['participant_ticks_during_action']==70
    assert result['participant_exits_during_action']==1
    assert not result['participant_held_entire_action']


def test_zero_length_action_window_not_called_full_hold():
    ev=KillEvent(tick=400,killer='K',victim='V',event_start_tick=400,start_source='death_tick')
    result=mod.action_window_coverage(ev,{100:'V',500:'V'},[100,500])
    assert result['action_window_ticks']==0
    assert not result['participant_held_entire_action']
