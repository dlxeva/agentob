from dataclasses import replace

import numpy as np
import pytest

from agentob.engines.delayed_director import PlannerConfig, PlanningFrame
from agentob.engines.delayed_process import ProcessObjectivePlanner
from agentob.engines.delayed_terminal_safe import TerminalSafeKnownDeathPlanner
from agentob.engines.lookahead_input import EventObservation, FutureWindow


def frame(tick, baseline="V", live=("H", "K", "V"), round_id=1):
    return PlanningFrame(tick, round_id, live, baseline, live, False, 0)


def events(flash=160, death=350):
    return (EventObservation(flash, "weapon_fire", "H", weapon="weapon_flashbang"),
            EventObservation(death, "player_death", "K", "V", "H"))


@pytest.mark.parametrize("recipe", ["control", "handoff", "evidence_prior"])
def test_zero_window_preserves_committed_actual_camera_history(recipe):
    c = PlannerConfig(horizon_seconds=0, scope="live")
    old, new = TerminalSafeKnownDeathPlanner(c), ProcessObjectivePlanner(c, recipe=recipe)
    for tick,baseline in ((0,"H"),(32,"V"),(128,"K"),(256,"V")):
        f = frame(tick, baseline)
        w = FutureWindow(tick, 0, tick, (), None)
        fact = (EventObservation(tick, "weapon_fire", "K", weapon="weapon_ak47"),)
        a, b = old.decide(f, (), w, fact), new.decide(f, (), w, fact)
        assert (a['action'],a['target_player_id']) == (b['action'],b['target_player_id'])
        assert new.current == old.current and new.entered_tick == old.entered_tick


def test_control_exactly_delegates_normal_rewards_and_targets():
    c=PlannerConfig(horizon_seconds=10,scope="live")
    old,new=TerminalSafeKnownDeathPlanner(c),ProcessObjectivePlanner(c)
    f=frame(32); tail=(frame(128),frame(192),frame(320))
    w=FutureWindow(32,640,400,events(),350)
    a,b=old.decide(f,tail,w),new.decide(f,tail,w)
    assert (a['target_player_id'],a['action'])==(b['target_player_id'],b['action'])


def test_assist_flash_reward_separates_throw_interval_and_executor():
    p=ProcessObjectivePlanner(PlannerConfig(horizon_seconds=10),recipe="handoff")
    frames=[frame(t) for t in (32,128,160,192,320)]
    base=TerminalSafeKnownDeathPlanner(p.config)._rewards(frames,events(),("H","K","V"),400)
    actual=p._rewards(frames,events(),("H","K","V"),400)
    delta=actual-base
    assert delta[0,0] > 0 and delta[1,0] > 0 and delta[2,0] > 0
    assert np.all(delta[:3,1] == 0) and np.all(delta[3:,0] == 0)
    assert delta[3,1] > 0 and delta[4,1] > 0 and np.all(delta[:,2] == 0)
    chain=p.process_audit['chains'][0]
    assert chain['handoff_tick']==192 and chain['max_support_tick']==350


@pytest.mark.parametrize("facts", [
    (EventObservation(350,"player_death","K","V","H"),),
    (EventObservation(10,"weapon_fire","H",weapon="flashbang"),EventObservation(350,"player_death","K","V","H")),
    (EventObservation(160,"weapon_fire","H",weapon="flashbang"),EventObservation(350,"player_death","K","V")),
    (EventObservation(160,"weapon_fire","H",weapon="flashbang"),EventObservation(350,"player_death","H","V","H")),
])
def test_missing_stale_or_self_support_does_not_invent_a_chain(facts):
    p=ProcessObjectivePlanner(PlannerConfig(horizon_seconds=10),recipe="handoff")
    frames=[frame(32),frame(160),frame(192)]
    base=TerminalSafeKnownDeathPlanner(p.config)._rewards(frames,facts,("H","K","V"),400)
    assert np.array_equal(base,p._rewards(frames,facts,("H","K","V"),400))
    assert p.process_audit['chains']==[]


def test_assist_after_authorized_cutoff_cannot_establish_story():
    p=ProcessObjectivePlanner(PlannerConfig(horizon_seconds=5),recipe="handoff")
    w=FutureWindow(0,320,320,(events()[0],),160)
    row=p.decide(frame(0),[frame(128),frame(192)],w)
    assert row['meta']['process_objective']['chains']==[]
    with pytest.raises(ValueError):
        FutureWindow(0,320,320,events(),350)


def test_competition_removes_only_unsupported_reference_bias():
    p=ProcessObjectivePlanner(PlannerConfig(horizon_seconds=5),recipe="evidence_prior")
    frames=[frame(32),frame(160),frame(320)]
    facts=(EventObservation(100,'weapon_fire','H',weapon='flashbang'),)
    base=TerminalSafeKnownDeathPlanner(p.config)._rewards(frames,facts,("H","K","V"),352)
    delta=base-p._rewards(frames,facts,("H","K","V"),352)
    assert np.all(delta[:2,2] == p.config.baseline_bonus)
    assert np.all(delta[:, :2] == 0) and delta[2,2]==0


@pytest.mark.parametrize('weapon', ['knife','weapon_knife_t','c4',None])
def test_nonaction_does_not_remove_quiet_camera_reference(weapon):
    p=ProcessObjectivePlanner(PlannerConfig(horizon_seconds=5),recipe="evidence_prior")
    p._rewards([frame(32)],(EventObservation(64,'weapon_fire','H',weapon=weapon),),("H","K","V"),352)
    assert p.process_audit['reference_preferences_removed']==[]


def test_supported_reference_or_absence_of_competition_does_not_force_exit():
    for facts in ((),(EventObservation(100,'weapon_fire','V',weapon='ak47'),)):
        p=ProcessObjectivePlanner(PlannerConfig(horizon_seconds=5),recipe="evidence_prior")
        p._rewards([frame(32)],facts,("H","K","V"),352)
        assert p.process_audit['reference_preferences_removed']==[]


def test_prior_round_assist_cannot_be_used_by_current_window():
    p=ProcessObjectivePlanner(PlannerConfig(horizon_seconds=10),recipe='handoff')
    w=FutureWindow(400,640,1040,(),None)
    row=p.decide(replace(frame(400),round_start_tick=400),(),w,events())
    assert row['meta']['process_objective']['chains']==[]


def test_process_subclass_inherits_terminal_fix_without_future_roster_leaking_current():
    p=ProcessObjectivePlanner(PlannerConfig(horizon_seconds=5,scope='live'),recipe='handoff')
    p.decide(frame(0,'H'),(),FutureWindow(0,320,320,(),None))
    current=frame(32,'K',live=('K','V'))
    row=p.decide(current,[frame(64,None,live=())],FutureWindow(32,320,64,(EventObservation(64,'round_end'),),64))
    assert row['target_player_id'] in current.live_players
    assert row['meta']['terminal_safety']['terminal_frame_tick']==64
