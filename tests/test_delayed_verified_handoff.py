"""Raw verified association changes only the extra frozen handoff objective."""

from dataclasses import asdict, replace
from hashlib import sha256
from pathlib import Path

import numpy as np
import pytest

from agentob.engines.delayed_director import PlannerConfig, PlanningFrame
from agentob.engines.delayed_process import ProcessObjectivePlanner
from agentob.engines.delayed_terminal_safe import TerminalSafeKnownDeathPlanner
from agentob.engines.delayed_verified_handoff import ASSOCIATION, HANDOFF_FORMULA_SOURCE_SHA256, VerifiedFlashHandoffPlanner
from agentob.engines.lookahead_input import EventObservation as LegacyEvent, FutureWindow
from agentob.engines.lookahead_support_v2 import EventObservation, EventWindowSource


NAMES = ("H","K","V")


def frame(tick, baseline="V", live=NAMES, menu=None, protected=False):
    return PlanningFrame(tick, 1, tuple(live), baseline, tuple(live) if menu is None else tuple(menu), protected, 0)


def facts(flag=True, legacy=False):
    cls = LegacyEvent if legacy else EventObservation
    death = cls(350,"player_death","K","V","H") if legacy else cls(350,"player_death","K","V","H",assistedflash=flag)
    return (cls(160,"weapon_fire","H",weapon="weapon_flashbang"), death)


def frames():
    return [frame(t) for t in (32,128,160,192,320)]


def test_frozen_handoff_formula_source_remains_unchanged():
    path = Path(__file__).resolve().parents[1]/"src/agentob/engines/delayed_process.py"
    assert sha256(path.read_bytes()).hexdigest() == HANDOFF_FORMULA_SOURCE_SHA256


def test_true_flag_matches_old_handoff_extra_rewards_exactly():
    config = PlannerConfig(horizon_seconds=10)
    new = VerifiedFlashHandoffPlanner(config)
    old = ProcessObjectivePlanner(config,recipe="handoff")
    actual = new._rewards(frames(),facts(),NAMES,400)
    expected = old._rewards(frames(),facts(),NAMES,400)
    assert np.array_equal(actual,expected)
    base = TerminalSafeKnownDeathPlanner(config)._rewards(frames(),facts(),NAMES,400)
    # Manually calculated duration × 2/sec, independent of the reward loop.
    assert np.allclose(actual-base,np.array([[3,0,0],[1,0,0],[1,0,0],[0,4,0],[0,.9375,0]]),atol=1e-12,rtol=0)
    chain = new.process_audit["chains"][0]
    assert chain["association"] == ASSOCIATION and chain["assistedflash"] is True
    assert chain["max_support_tick"] == new.process_audit["max_support_tick"] == 350
    assert new.process_audit["reference_preferences_removed"] == []


@pytest.mark.parametrize("flag,legacy", [(False,False),(None,False),(None,True)])
def test_false_unknown_or_legacy_fact_retains_exact_base_without_extra_association(flag,legacy):
    config = PlannerConfig(horizon_seconds=10)
    events = facts(flag,legacy)
    new = VerifiedFlashHandoffPlanner(config)
    base = TerminalSafeKnownDeathPlanner(config)._rewards(frames(),events,NAMES,400)
    assert np.array_equal(base,new._rewards(frames(),events,NAMES,400))
    assert new.process_audit["chains"] == []
    assert new.process_audit["max_support_tick"] is None
    # The assister still supports the original helper utility. Stripping it
    # before calling super would erase this real base difference.
    no_assister = (events[0],replace(events[1],assister=None))
    stripped = TerminalSafeKnownDeathPlanner(config)._rewards(frames(),no_assister,NAMES,400)
    assert np.any(base[:,0] > stripped[:,0])


@pytest.mark.parametrize("recipe", ["control","handoff"])
def test_h0_actual_targets_and_camera_history_equal_old_handoff_and_control(recipe):
    config = PlannerConfig(horizon_seconds=0,scope="live")
    old_handoff = ProcessObjectivePlanner(config,recipe="handoff")
    old_control = ProcessObjectivePlanner(config,recipe="control")
    new = VerifiedFlashHandoffPlanner(config,recipe=recipe)
    for tick,baseline in ((0,"H"),(32,"V"),(128,"K"),(160,"V"),(256,"H")):
        f=frame(tick,baseline)
        w=FutureWindow(tick,0,tick,(),None)
        observed=(EventObservation(tick,"player_death","K","V","H",assistedflash=True),)
        outputs=[p.decide(f,(),w,observed) for p in (old_handoff,old_control,new)]
        assert len({(r["action"],r["target_player_id"]) for r in outputs}) == 1
        assert new.current == old_handoff.current == old_control.current
        assert new.entered_tick == old_handoff.entered_tick == old_control.entered_tick
        assert outputs[-1]["meta"]["process_objective"]["chains"] == []


@pytest.mark.parametrize("flag", [True,False,None])
def test_control_recipe_never_adds_reward_even_with_verified_flag(flag):
    config=PlannerConfig(horizon_seconds=10)
    new=VerifiedFlashHandoffPlanner(config,recipe="control")
    base=TerminalSafeKnownDeathPlanner(config)._rewards(frames(),facts(flag),NAMES,400)
    assert np.array_equal(base,new._rewards(frames(),facts(flag),NAMES,400))
    assert new.process_audit["chains"] == []


def test_evidence_prior_is_not_supported():
    with pytest.raises(ValueError,match="evidence_prior"):
        VerifiedFlashHandoffPlanner(PlannerConfig(),recipe="evidence_prior")


@pytest.mark.parametrize("events", [
    (EventObservation(350,"player_death","K","V","H",assistedflash=True),),
    (EventObservation(10,"weapon_fire","H",weapon="flashbang"),EventObservation(350,"player_death","K","V","H",assistedflash=True)),
    (EventObservation(160,"weapon_fire","H",weapon="flashbang"),EventObservation(350,"player_death","K","V",assistedflash=True)),
    (EventObservation(160,"weapon_fire","H",weapon="flashbang"),EventObservation(350,"player_death","H","V","H",assistedflash=True)),
])
def test_verified_flag_without_valid_support_does_not_invent_a_chain(events):
    config=PlannerConfig(horizon_seconds=10)
    new=VerifiedFlashHandoffPlanner(config)
    base=TerminalSafeKnownDeathPlanner(config)._rewards(frames(),events,NAMES,400)
    assert np.array_equal(base,new._rewards(frames(),events,NAMES,400))
    assert new.process_audit["chains"] == []


def test_raw_true_death_after_actual_cutoff_cannot_establish_association():
    rows=[{"event_name":"weapon_fire","tick":160,"user_name":"H","weapon":"flashbang"},
          {"event_name":"player_death","tick":350,"attacker_name":"K","user_name":"V","assister_name":"H","assistedflash":True}]
    source=EventWindowSource(rows,1000)
    w=source.window(32,640,349)
    p=VerifiedFlashHandoffPlanner(PlannerConfig(horizon_seconds=10))
    result=p.decide(frame(32),(frame(128),frame(192),frame(320)),w)
    assert result["meta"]["process_objective"]["chains"] == []
    assert result["meta"]["lookahead"]["max_support_tick"] <= 349
    with pytest.raises(ValueError): FutureWindow(32,640,349,facts(),350)
    with pytest.raises(ValueError):
        VerifiedFlashHandoffPlanner(p.config).decide(frame(32),(),source.window(32,640),
            (EventObservation(33,"player_death","K","V","H",assistedflash=True),))


def test_verified_handoff_keeps_existing_min_dwell_and_current_alive_roster():
    config=PlannerConfig(horizon_seconds=10,scope="live")
    p=VerifiedFlashHandoffPlanner(config)
    p.decide(frame(0,"V"),(),FutureWindow(0,640,640,(),None))
    current=frame(32,"H")
    before=asdict(current)
    result=p.decide(current,(frame(128),frame(192),frame(320)),FutureWindow(32,640,400,facts(),350))
    assert result["target_player_id"] == "V" and result["action"] == "KEEP"
    assert asdict(current) == before
    assert result["meta"]["process_objective"]["chains"][0]["association"] == ASSOCIATION


def test_verified_handoff_preserves_known_death_guard_and_protected_permissions():
    config=PlannerConfig(horizon_seconds=5,scope="menu_protected")
    p=VerifiedFlashHandoffPlanner(config)
    p.decide(frame(0,"H"),(),FutureWindow(0,320,320,(),None))
    current=frame(128,"V",menu=("V",),protected=True)
    events=(EventObservation(140,"weapon_fire","H",weapon="flashbang"),
            EventObservation(171,"player_death","K","V","H",assistedflash=True))
    result=p.decide(current,(),FutureWindow(128,320,448,events,171))
    assert result["target_player_id"] == "H" and result["action"] == "KEEP"
    assert result["meta"]["known_death_dwell"]["current_known_short_shot_candidates"][0]["player_id"] == "V"


def test_round_start_excludes_verified_new_round_relation():
    events=(EventObservation(100,"weapon_fire","H",weapon="flashbang"),
            EventObservation(160,"round_start"),
            EventObservation(160,"player_death","K","V","H",assistedflash=True))
    p=VerifiedFlashHandoffPlanner(PlannerConfig(horizon_seconds=5))
    result=p.decide(frame(32),(),FutureWindow(32,320,352,events,160))
    assert result["meta"]["process_objective"]["chains"] == []
