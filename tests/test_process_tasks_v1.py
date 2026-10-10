"""Causal tasks are hypotheses; completed exposure is observed, not proposed."""
from copy import deepcopy

import pytest

from agentob.engines.process_tasks_v1 import ProcessTaskEngine
from agentob.engines.rule_baseline import RuleBaselineEngine, _Choice
from agentob.models import EventRecord, GameState, Player


def state(tick=0, pov="t1", events=()):
    return GameState(tick=tick, t_sec=tick/64, current_pov=pov, players=[
        Player(id="t1", team="T", x=0, y=0, weapon="AK-47"),
        Player(id="t2", team="T", x=-600, y=300, weapon="AK-47"),
        Player(id="c1", team="CT", x=800, y=0, weapon="M4A1"),
        Player(id="c2", team="CT", x=2500, y=300, weapon="M4A1"),
    ], recent_events=list(events))


def shot(tick, actor="t1", weapon="smokegrenade"):
    return EventRecord(tick=tick, type="weapon_fire", player_id=actor, extra={"weapon":weapon})


@pytest.fixture
def keep_rule(monkeypatch):
    monkeypatch.setattr(RuleBaselineEngine, "_choose", lambda self,s,g: _Choice(s.current_pov, .5, ["TEST_KEEP"], None, False, False))


def task_meta(decision):
    return decision.meta["process_task"]


def test_future_events_rejected_without_mutating_history():
    engine = ProcessTaskEngine()
    with pytest.raises(ValueError, match="future"):
        engine.decide(state(100, events=[shot(101)]))
    assert engine._previous_tick is None


@pytest.mark.parametrize("recipe", ["control", "tasks"])
def test_shared_floor_in_both_arms_and_no_proposal_history(recipe, monkeypatch):
    monkeypatch.setattr(RuleBaselineEngine, "_choose", lambda self,s,g: _Choice("c1", 1, [], "engagement_lock", True, True))
    engine = ProcessTaskEngine(recipe)
    first = engine.decide(state())
    assert first.action == "KEEP"
    assert "PROCESS_HARD_FLOOR" in first.reason_codes
    assert engine._hist.recent_povs == [(0,"t1")]
    proposed = engine.decide(state(128))
    assert proposed.target_player_id == "c1"
    assert engine._hist.pov_started_tick == 0
    assert engine._hist.recent_povs == [(0,"t1")]
    engine.decide(state(160, "c1"))
    assert engine._hist.pov_started_tick == 160


def test_dead_camera_recovers_inside_floor(monkeypatch):
    monkeypatch.setattr(RuleBaselineEngine, "_choose", lambda self,s,g: _Choice("c1", .8, [], None, False, False))
    engine = ProcessTaskEngine("control")
    engine.decide(state())
    s = state(32)
    s.players[0].alive = False
    decision = engine.decide(s)
    assert decision.target_player_id == "c1"
    assert "DEAD_POV" in decision.reason_codes


def test_defense_task_actual_exposure_and_immutable_logs(keep_rule):
    engine = ProcessTaskEngine()
    engine.decide(state())
    d = engine.decide(state(128, events=[shot(128)]))
    saved = deepcopy(d.model_dump())
    assert d.target_player_id == "c1"
    assert task_meta(d)["task"]["kind"] == "defense_context"
    # Proposal ignored: no credit at all.
    ignored = engine.decide(state(160, events=[shot(128)]))
    assert task_meta(ignored)["task"]["shown_ticks"] == 0
    engine.decide(state(192, "c1"))
    almost = engine.decide(state(288, "c1"))
    assert task_meta(almost)["task"]["shown_ticks"] == 96
    complete = engine.decide(state(320, "c1"))
    assert task_meta(complete)["task"]["status"] == "fulfilled"
    assert task_meta(complete)["fulfilled_goals"][0]["shown_ticks"] == 128
    assert d.model_dump() == saved
    assert task_meta(d)["max_support_tick"] <= d.tick
    assert task_meta(d)["viewer_quality_verified"] is False


def test_recent_defense_exposure_prevents_duplicate_context(keep_rule):
    engine = ProcessTaskEngine()
    engine.decide(state(0,"c1"))
    engine.decide(state(128,"c1"))
    engine.decide(state(160,"t1"))
    result = engine.decide(state(288, events=[shot(288)]))
    assert task_meta(result)["task"] is None


def test_spatial_tie_is_ambiguous_not_name_order(keep_rule):
    engine = ProcessTaskEngine()
    s = state(0, events=[shot(0)])
    s.players[3].x = 800
    s.players[3].y = 0
    result = engine.decide(s)
    assert task_meta(result)["task"] is None
    assert any(p["kind"] == "ambiguous_candidates" for p in task_meta(result)["derived_process"])


def test_flash_setup_and_observed_throw_handoff(keep_rule):
    engine = ProcessTaskEngine()
    s = state(0,"c1")
    s.players[2].weapon = "Flashbang"
    s.players[3].x = 400
    s.players[3].y = 0
    setup = engine.decide(s)
    assert any(p["kind"] == "potential_support_setup" for p in task_meta(setup)["derived_process"])
    assert task_meta(setup)["task"] is None
    s.tick=128; s.t_sec=2; s.recent_events=[shot(128,"c1","flashbang")]
    thrown = engine.decide(s)
    assert task_meta(thrown)["task"]["kind"] == "support_handoff"
    assert thrown.target_player_id == "c2"
    assert task_meta(thrown)["task"]["max_support_tick"] == 128


def test_assistedflash_death_is_not_support_evidence(keep_rule):
    engine = ProcessTaskEngine()
    s = state(128,"c1",[EventRecord(tick=128,type="player_death",player_id="t1",extra={"assistedflash":True,"attacker_name":"c2"})])
    result=engine.decide(s)
    assert task_meta(result)["task"] is None


def test_task_expires_and_resets_round_or_backward(keep_rule):
    engine = ProcessTaskEngine()
    engine.decide(state(128, events=[shot(128)]))
    expired=engine.decide(state(384))
    assert task_meta(expired)["task"]["status"] == "expired"
    assert task_meta(expired)["branch"] == "rule"
    reset=engine.decide(state(64))
    assert task_meta(reset)["reset_reason"] == "time_backwards"
    assert task_meta(reset)["task"] is None
    s=state(96); s.round=2
    reset=engine.decide(s)
    assert task_meta(reset)["reset_reason"] == "round_changed"


def test_protected_rule_defers_pending_task(monkeypatch):
    monkeypatch.setattr(RuleBaselineEngine, "_choose", lambda self,s,g: _Choice("t2", .9, [], "plant", True, True))
    engine=ProcessTaskEngine()
    engine.decide(state())
    d=engine.decide(state(192, events=[shot(192)]))
    assert d.target_player_id == "t2"
    assert task_meta(d)["branch"] == "rule"
    assert task_meta(d)["deferred_reason"] == "protected_rule_or_camera_recovery"
    assert task_meta(d)["task"]["status"] == "pending"


def test_quiet_wait_without_competing_signal_has_no_task(keep_rule):
    engine=ProcessTaskEngine()
    engine.decide(state())
    d=engine.decide(state(640))
    assert d.target_player_id == "t1"
    assert task_meta(d)["task"] is None
    waiting=task_meta(d)["derived_process"][-1]
    assert waiting["waiting_value"] == "unknown"


def test_wait_with_observed_competing_gunfire_and_progress_reset(keep_rule):
    engine=ProcessTaskEngine()
    engine.decide(state())
    s=state(640, events=[shot(640,"t2","ak47")])
    s.players[1].x=400; s.players[1].y=0
    d=engine.decide(s)
    assert task_meta(d)["task"]["kind"] == "waiting_alternative"
    assert d.target_player_id == "t2"
    other=ProcessTaskEngine()
    other.decide(state())
    s.players[0].x=65
    d=other.decide(s)
    assert task_meta(d)["task"] is None


def test_control_ignores_task_signals_and_irrelevant_annotation_perturbation(keep_rule):
    a=ProcessTaskEngine("control")
    result=a.decide(state(128, events=[shot(128)]))
    assert task_meta(result)["task"] is None
    first=ProcessTaskEngine(); second=ProcessTaskEngine()
    original=state(128, events=[shot(128)])
    perturbed=deepcopy(original)
    perturbed.recent_events.append(EventRecord(tick=128,type="round_end",extra={"future_hypothetical_winner":"changed"}))
    assert first.decide(original).model_dump() == second.decide(perturbed).model_dump()


def test_explicit_executor_confirmation_anchors_same_tick_actual_exposure(keep_rule):
    engine=ProcessTaskEngine()
    engine.decide(state(0))
    decision=engine.decide(state(128, events=[shot(128)]))
    assert decision.target_player_id == "c1"
    assert engine._hist.pov_started_tick == 0
    assert engine._task.shown_ticks == 0
    executed=state(128,"c1")
    engine.confirm_camera(executed)
    assert engine._hist.pov_started_tick == 128
    assert engine._task.shown_ticks == 0
    next_decision=engine.decide(state(160,"c1"))
    assert task_meta(next_decision)["task"]["shown_ticks"] == 32
    assert task_meta(next_decision)["observed_dwell_ticks"] == 32
    complete=engine.decide(state(256,"c1"))
    assert task_meta(complete)["task"]["status"] == "fulfilled"


def test_camera_confirmation_rejects_unmatched_tick_round_and_invalid_subject(keep_rule):
    engine=ProcessTaskEngine()
    engine.decide(state(128))
    with pytest.raises(ValueError, match="match"):
        engine.confirm_camera(state(160,"c1"))
    wrong_round=state(128,"c1"); wrong_round.round=2
    with pytest.raises(ValueError, match="match"):
        engine.confirm_camera(wrong_round)
    with pytest.raises(ValueError, match="live stable"):
        engine.confirm_camera(state(128,"not-a-player"))
    assert engine._observed == "t1"


def test_unrelated_camera_does_not_hide_observed_flash_handoff(keep_rule):
    engine=ProcessTaskEngine()
    engine.decide(state(0,"t1"))
    s=state(128,"t1",[shot(128,"c1","flashbang")])
    s.players[3].x=400; s.players[3].y=0
    d=engine.decide(s)
    assert task_meta(d)["task"]["kind"] == "support_handoff"
    assert task_meta(d)["task"]["target"] == "c2"
    assert any(p["kind"] == "observed_support_handoff" for p in task_meta(d)["derived_process"])


def test_support_setup_uses_all_world_holders_and_caps_enemy_range(keep_rule):
    engine=ProcessTaskEngine()
    s=state(128,"t1")
    s.players[2].weapon="Flashbang"
    s.players[3].x=400; s.players[3].y=0
    d=engine.decide(s)
    setup=[p for p in task_meta(d)["derived_process"] if p["kind"] == "potential_support_setup"]
    assert setup[0]["actor"] == "c1"
    assert setup[0]["tick"] <= s.tick
    assert task_meta(d)["task"] is None
    s.players[0].x=-3000; s.players[1].x=-3600
    far=ProcessTaskEngine().decide(s)
    assert not any(p["kind"] == "potential_support_setup" for p in task_meta(far)["derived_process"])


def test_pending_task_does_not_erase_supported_handoff_hypothesis(keep_rule):
    engine=ProcessTaskEngine()
    engine.decide(state(128,events=[shot(128)]))
    s=state(160,events=[shot(160,"c1","flashbang")])
    s.players[3].x=400; s.players[3].y=0
    d=engine.decide(s)
    assert task_meta(d)["task"]["kind"] == "defense_context"
    handoff=[p for p in task_meta(d)["derived_process"] if p["kind"] == "observed_support_handoff"]
    assert handoff[0]["potential_beneficiary"] == "c2"
    assert handoff[0]["request_blocked_by_pending_task"] == task_meta(d)["task"]["id"]
