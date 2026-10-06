from dataclasses import replace

import pytest

from agentob.engines.delayed_director import DelayedPlanner, PlannerConfig, PlanningFrame
from agentob.engines.lookahead_input import EventObservation, FutureWindow


def frame(tick, baseline="A", live=("A", "B"), menu=("A", "B"), protected=False, round_id=1):
    return PlanningFrame(tick, round_id, live, baseline, menu, protected)


def window(tick, h=5, events=(), cap=None):
    return FutureWindow(tick, h*64, cap if cap is not None else tick+h*64,
                        tuple(events), events[-1].tick if events else None)


def test_exact_window_cutoff_changes_action_but_next_tick_cannot_be_supplied():
    # A death at the authorized boundary is usable at its preceding decision.
    f = frame(100, live=("A", "B", "C"), menu=("A", "B", "C"))
    future = [replace(f, tick=t) for t in range(132, 421, 32)]
    death = EventObservation(420, "player_death", "B", "C")
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=5, scope="live", baseline_bonus=0))
    result = planner.decide(f, future, window(100, events=(death,)))
    assert result["target_player_id"] in ("B", "C")
    assert result["meta"]["lookahead"]["max_support_tick"] == 420
    with pytest.raises(ValueError, match="outside"):
        window(100, events=(replace(death, tick=421),))


def test_empty_h0_prefers_rule_with_no_future_support():
    p = DelayedPlanner(PlannerConfig(horizon_seconds=0))
    r = p.decide(frame(100), [], window(100, h=0))
    assert r["target_player_id"] == "A"
    assert r["meta"]["lookahead"]["max_support_tick"] == 100
    assert r["meta"]["lookahead"]["future_event_count"] == 0


def test_normal_important_event_cannot_bypass_actual_camera_floor():
    p = DelayedPlanner(PlannerConfig(horizon_seconds=0))
    p.decide(frame(100), [], window(100, 0))
    r = p.decide(frame(132, baseline="B", protected=True), [], window(132, 0))
    assert r["target_player_id"] == "A"
    assert r["blocked_by"] == "actual_camera_min_dwell"
    r = p.decide(frame(228, baseline="B", protected=True), [], window(228, 0))
    assert r["target_player_id"] == "B"


def test_dead_camera_uses_current_alive_identity_not_future_alive_snapshot():
    p = DelayedPlanner(PlannerConfig(horizon_seconds=5))
    p.decide(frame(100), [], window(100))
    r = p.decide(frame(132, baseline="B", live=("B",)), [], window(132))
    assert r["target_player_id"] == "B"
    assert r["blocked_by"] == "dead_or_invalid_camera"
    q = DelayedPlanner(PlannerConfig(horizon_seconds=5, scope="live", baseline_bonus=0))
    q.decide(frame(100), [], window(100))
    death = EventObservation(200, "player_death", "B", "A")
    r = q.decide(frame(132), [frame(196), frame(228, live=("B",), baseline="B")], window(132, events=(death,)))
    assert r["target_player_id"] == "A"  # Present camera can show a future victim.


def test_menu_scope_holds_fixed_permissions_while_live_scope_can_escape():
    f = frame(100, live=("A", "B", "C"), menu=("A",))
    future = [replace(f, tick=132), replace(f, tick=164)]
    death = EventObservation(200, "player_death", "B", "C")
    assert DelayedPlanner(PlannerConfig(horizon_seconds=5)).decide(f, future, window(100, events=(death,)))["target_player_id"] == "A"
    assert DelayedPlanner(PlannerConfig(horizon_seconds=5, scope="live")).decide(f, future, window(100, events=(death,)))["target_player_id"] == "B"


def test_keep_wins_tie_and_history_cannot_be_rewritten():
    p = DelayedPlanner(PlannerConfig(horizon_seconds=0, baseline_bonus=0, switch_cost=0))
    r = p.decide(frame(100, baseline="B"), [], window(100, 0))
    assert r["target_player_id"] == "B"
    r2 = p.decide(frame(260, baseline="A"), [], window(260, 0))
    assert r2["target_player_id"] == "B"
    assert r["target_player_id"] == "B" and r["tick"] == 100
    with pytest.raises(ValueError, match="history"):
        p.decide(frame(100), [], window(100, 0))


def test_new_round_resets_guard_without_importing_next_round_facts():
    p = DelayedPlanner(PlannerConfig(horizon_seconds=5, scope="live"))
    e = (EventObservation(110, "round_end"), EventObservation(200, "player_death", "B", "C"))
    r = p.decide(frame(100, live=("A", "B", "C")), [], window(100, events=e))
    assert r["target_player_id"] == "A"
    assert r["meta"]["lookahead"]["max_support_tick"] == 110
    r2 = p.decide(frame(132, baseline="B", round_id=2), [], window(132))
    assert r2["target_player_id"] == "B"


@pytest.mark.parametrize("problem", ["future_event", "future_frame", "wrong_round", "wrong_window", "ordering"])
def test_rejects_unbounded_or_inconsistent_input(problem):
    p = DelayedPlanner(PlannerConfig(horizon_seconds=5))
    f = frame(100)
    future = []
    w = window(100)
    past = ()
    if problem == "future_event": past = (EventObservation(101, "weapon_fire", "B", weapon="ak47"),)
    if problem == "future_frame": future = [frame(421)]
    if problem == "wrong_round": future = [frame(132, round_id=2)]
    if problem == "wrong_window": w = window(100, h=10)
    if problem == "ordering": future = [frame(164), frame(132)]
    with pytest.raises(ValueError): p.decide(f, future, w, past)


def test_partial_dataset_cutoff_and_no_alive_do_not_fabricate_full_window():
    p = DelayedPlanner(PlannerConfig(horizon_seconds=30))
    r = p.decide(frame(100, baseline=None, live=(), menu=()), [], window(100, h=30, cap=100))
    assert r["target_player_id"] is None
    assert r["meta"]["lookahead"]["authorized_cutoff_tick"] == 100
    assert r["blocked_by"] == "no_live_players"


@pytest.mark.parametrize("kwargs", [{"horizon_seconds":1},{"scope":"oracle"},{"switch_cost":float("nan")},{"min_dwell_seconds":-1},{"tick_rate":0}])
def test_invalid_experiment_configuration(kwargs):
    with pytest.raises(ValueError): PlannerConfig(**kwargs)
