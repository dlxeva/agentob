import importlib.util
from pathlib import Path

import pytest

from agentob.engines.rule_baseline import RuleBaselineEngine
from agentob.models import GameState, Player, Story

SPEC = importlib.util.spec_from_file_location(
    "hard_min_probe", Path(__file__).resolve().parents[1] / "tools/visual-eval/hard_min_dwell_probe.py")
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


def state(tick, *, current="A", live=True, round=1):
    return GameState(tick=tick, t_sec=tick / 64, round=round, current_pov=current,
                     players=[Player(id="A", team="T", alive=live),
                              Player(id="B", team="CT", alive=True)])


def switch(engine, world, *, preferred="B", clear=True, contact=False):
    return engine._apply_switch_guards(world, preferred, 1, 0,
                                      clear_p0=clear, p0_event="local_anchor",
                                      contact_override=contact)


@pytest.mark.parametrize("age", [0, 32, 64, 96, 127])
def test_live_shot_floor_cannot_be_bypassed_by_scores_or_p0(age):
    e = RuleBaselineEngine()
    with probe.enabled():
        switch(e, state(100))
        result = switch(e, state(100 + age), contact=True)
        assert result.action == "KEEP" and result.target == "A"
        assert result.reasons == ["HARD_MIN_DWELL"]
        assert switch(e, state(228)).action == "SWITCH"


def test_story_or_meta_age_does_not_make_a_new_camera_look_old():
    e = RuleBaselineEngine()
    s = state(1000)
    s.story = Story(story_id="old", started_tick=0, protagonist="A")
    s.meta.update(pov_started_tick=0, candidate_bump=10)
    with probe.enabled():
        assert switch(e, s).action == "KEEP"


def test_dead_invalid_targets_and_time_travel_keep_existing_legality():
    e = RuleBaselineEngine()
    with probe.enabled():
        assert switch(e, state(100, current=None)).action == "SWITCH"
        assert switch(e, state(101, live=False)).reasons == ["DEAD_POV"]
        assert switch(e, state(102), preferred="missing").reasons == ["INVALID_TARGET"]
        e._hist.last_tick = 200
        assert switch(e, state(103)).reasons == ["TIME_TRAVEL"]


def test_round_transition_and_actual_switch_restart_the_floor():
    e = RuleBaselineEngine()
    with probe.enabled():
        switch(e, state(100))
        assert switch(e, state(228)).action == "SWITCH"
        e._hist.last_switch_tick = 228
        e._hist.recent_povs.append((228, "B"))
        assert switch(e, state(260, current="B"), preferred="A").action == "KEEP"
        assert switch(e, state(400, current="B"), preferred="A").action == "SWITCH"
        assert switch(e, state(900, current="B", round=2), preferred="A").action == "KEEP"


def test_restore_on_failure_and_reuse_engine_in_new_probe():
    original = RuleBaselineEngine._apply_switch_guards
    e = RuleBaselineEngine()
    with pytest.raises(RuntimeError):
        with probe.enabled():
            switch(e, state(100))
            raise RuntimeError("probe interrupted")
    assert RuleBaselineEngine._apply_switch_guards is original
    with probe.enabled():
        assert switch(e, state(1000)).action == "KEEP"


@pytest.mark.parametrize("value", [0, -1, True, 1.5])
def test_floor_requires_a_positive_integer(value):
    with pytest.raises(ValueError):
        with probe.enabled(value):
            pass
