"""Exhaustive small camera paths, independent from the planner's DP recurrence.

The objective array is shared deliberately: these tests check whether the
planner optimizes its declared rewards under real camera dwell and permissions,
without claiming that those rewards measure human viewing quality.
"""

from dataclasses import replace
from itertools import product

import numpy as np
import pytest

from agentob.engines.delayed_director import DelayedPlanner, PlannerConfig, PlanningFrame
from agentob.engines.lookahead_input import EventObservation, FutureWindow


def frame(tick, baseline="A", live=("A", "B"), menu=None, *, protected=False, round_id=1, **kwargs):
    return PlanningFrame(tick, round_id, tuple(live), baseline,
                         tuple(live) if menu is None else tuple(menu), protected, **kwargs)


def window(tick, horizon=5, events=(), cutoff=None):
    return FutureWindow(tick, horizon * 64, tick + horizon * 64 if cutoff is None else cutoff,
                        tuple(events), events[-1].tick if events else None)


def exhaustive_first_actions(config, frames, rewards, names, prior, entered_tick):
    """Enumerate complete paths, rejecting each illegal actual camera transition.

    No dynamic programming, quantized age state or recurrence is used here.
    Past camera age is always computed from the last actual switch tick.
    """
    positions = {name: i for i, name in enumerate(names)}
    best_score = -float("inf")
    first_actions = set()
    floor = round(config.min_dwell_seconds * config.tick_rate)
    for path in product(*(f.live_players or (None,) for f in frames)):
        camera, entered, score = prior, entered_tick, 0.0
        for i, (f, selected) in enumerate(zip(frames, path)):
            if selected != camera:
                camera_valid = camera in f.live_players
                if camera_valid and f.tick - entered < floor:
                    break
                allowed = set(f.live_players)
                if config.scope == "menu_protected":
                    allowed &= set(f.menu) | {f.baseline_target}
                    if f.protected and f.baseline_target in f.live_players:
                        allowed &= {f.baseline_target}
                    if not allowed and not camera_valid:
                        allowed = set(f.live_players)
                if selected is not None and selected not in allowed:
                    break
                score -= config.switch_cost
                entered = f.tick
                camera = selected
            if selected is not None:
                score += rewards[i, positions[selected]]
        else:
            if score > best_score + 1e-9:
                best_score, first_actions = score, {path[0]}
            elif abs(score - best_score) <= 1e-9:
                first_actions.add(path[0])
    assert first_actions, "fixture must admit at least one legal complete path"
    return first_actions


@pytest.mark.parametrize("players", [("A", "B"), ("A", "B", "C")])
@pytest.mark.parametrize("scope", ["live", "menu_protected"])
@pytest.mark.parametrize("age,gaps", [(64, (32, 32)), (128, (64, 64)), (163, (37, 53))])
def test_current_action_is_on_an_exhaustively_optimal_short_path(players, scope, age, gaps):
    config = PlannerConfig(horizon_seconds=5, scope=scope)
    # Every baseline sequence and a few permission patterns, not just paths
    # selected by the implementation. A switch may be beneficial only later.
    for baselines in product(players, repeat=3):
        for permission_pattern in ("full", "narrow", "protected", "empty"):
            first_tick = age
            ticks = [first_tick, first_tick + gaps[0], first_tick + sum(gaps)]
            frames = [frame(t, b, players,
                            menu=() if permission_pattern == "empty" else ((b,) if permission_pattern == "narrow" else players),
                            protected=permission_pattern == "protected" and i == 1)
                      for i, (t, b) in enumerate(zip(ticks, baselines))]
            planner = DelayedPlanner(config)
            planner.decide(frame(0, "A", players), (), window(0))
            raw_events = (EventObservation(ticks[-1] + 20, "player_death", players[-1], players[-2]),)
            w = window(first_tick, events=raw_events)
            names = tuple(dict.fromkeys(p for f in frames for p in f.live_players))
            rewards = planner._rewards(frames, raw_events, names, w.cutoff_tick)
            allowed_first = exhaustive_first_actions(config, frames, rewards, names, "A", 0)
            result = planner.decide(frames[0], frames[1:], w)
            assert result["target_player_id"] in allowed_first, {
                "scope": scope, "age": age, "ticks": ticks, "baseline": baselines,
                "permission_pattern": permission_pattern, "best_first": allowed_first,
                "actual": result["target_player_id"],
            }


def test_empty_menu_does_not_let_a_live_camera_escape_candidate_scope():
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=5, scope="menu_protected"))
    planner.decide(frame(0), (), window(0))
    current = frame(128, None, menu=())
    future = [frame(160, None, menu=()), frame(192, None, menu=())]
    result = planner.decide(current, future,
                            window(128, events=(EventObservation(200, "player_death", "B"),)))
    assert result["target_player_id"] == "A"


def test_empty_menu_can_recover_a_dead_camera_without_floor_or_dead_target():
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=5, scope="menu_protected"))
    planner.decide(frame(0), (), window(0))
    result = planner.decide(frame(32, None, live=("B",), menu=()), (), window(32))
    assert result["target_player_id"] == "B"
    assert result["blocked_by"] == "dead_or_invalid_camera"


def test_lookahead_important_death_cannot_bypass_two_second_camera_floor():
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=5, scope="menu_protected"))
    planner.decide(frame(0, live=("A", "B", "C")), (), window(0))
    current = frame(32, "B", live=("A", "B", "C"), protected=True)
    future = [replace(current, tick=64), replace(current, tick=96)]
    result = planner.decide(current, future,
                            window(32, events=(EventObservation(100, "player_death", "B", "C"),)))
    assert result["target_player_id"] == "A"
    assert result["blocked_by"] == "actual_camera_min_dwell"


def test_future_roster_never_makes_a_current_dead_player_selectable():
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=5, scope="live"))
    current = frame(100, "A", live=("A",))
    future = [frame(132, "B"), frame(164, "B")]
    result = planner.decide(current, future,
                            window(100, events=(EventObservation(180, "player_death", "B"),)))
    assert result["target_player_id"] == "A"


def test_dead_recovery_current_action_is_also_exhaustively_optimal():
    config = PlannerConfig(horizon_seconds=5, scope="menu_protected")
    planner = DelayedPlanner(config)
    planner.decide(frame(0, live=("A", "B", "C")), (), window(0))
    frames = [frame(32, None, ("B", "C"), menu=()), frame(64, "C", ("B", "C")),
              frame(96, "C", ("C",))]
    facts = (EventObservation(80, "player_hurt", "C", "B", damage=50),)
    names = ("B", "C", "A")
    w = window(32, events=facts)
    rewards = planner._rewards(frames, facts, names, w.cutoff_tick)
    expected = exhaustive_first_actions(config, frames, rewards, names, "A", 0)
    result = planner.decide(frames[0], frames[1:], w)
    assert result["target_player_id"] in expected


@pytest.mark.parametrize("scope", ["live", "menu_protected"])
@pytest.mark.parametrize("age", [64, 128])
def test_exhaustive_paths_with_future_deaths_and_nonuniform_intervals(scope, age):
    config = PlannerConfig(horizon_seconds=5, scope=scope)
    for rosters in ((("A", "B", "C"), ("B", "C"), ("C",)),
                    (("A", "B", "C"), ("A", "C"), ("A",)),
                    (("A", "B", "C"), ("A", "B", "C"), ("B", "C"))):
        for baselines in product(("A", "B", "C"), repeat=3):
            frames = [frame(t, baseline, live, protected=i == 1)
                      for i, (t, baseline, live) in enumerate(zip((age, age + 37, age + 90), baselines, rosters))]
            planner = DelayedPlanner(config)
            planner.decide(frame(0, live=("A", "B", "C")), (), window(0))
            facts = (EventObservation(age + 60, "player_hurt", "B", "C", damage=50),
                     EventObservation(age + 100, "player_death", "C", "B"))
            w = window(age, events=facts)
            names = ("A", "B", "C")
            rewards = planner._rewards(frames, facts, names, w.cutoff_tick)
            expected = exhaustive_first_actions(config, frames, rewards, names, "A", 0)
            result = planner.decide(frames[0], frames[1:], w)
            assert result["target_player_id"] in expected


@pytest.mark.parametrize("boundary_kind", ["round_end", "round_start"])
def test_next_round_outcomes_cannot_change_current_choice(boundary_kind):
    config = PlannerConfig(horizon_seconds=5, scope="live", baseline_bonus=0)
    f = frame(100, "A", live=("A", "B", "C"))
    boundary = EventObservation(132, boundary_kind)
    clean = DelayedPlanner(config).decide(f, (), window(100, events=(boundary,)))
    tail = DelayedPlanner(config).decide(f, (), window(100, events=(boundary,
        EventObservation(133, "player_death", "B", "C"))))
    assert clean["target_player_id"] == tail["target_player_id"] == "A"
    expected_cutoff = 132 if boundary_kind == "round_end" else 131
    assert tail["meta"]["lookahead"]["planning_cutoff_tick"] == expected_cutoff
    assert tail["meta"]["lookahead"]["max_support_tick"] <= expected_cutoff


def test_last_death_at_exact_round_end_is_an_authorized_old_round_fact():
    config = PlannerConfig(horizon_seconds=5, scope="live", baseline_bonus=0)
    current = frame(100, "A", live=("A", "B", "C"))
    events = (EventObservation(132, "round_end"), EventObservation(132, "player_death", "B", "C"))
    result = DelayedPlanner(config).decide(current, (), window(100, events=events))
    assert result["target_player_id"] in ("B", "C")
    assert result["meta"]["lookahead"]["planning_cutoff_tick"] == 132
    assert result["meta"]["lookahead"]["max_support_tick"] == 132
    # A round_start at exactly that tick excludes both new-round participants.
    new_round_events = (replace(events[0], kind="round_start"), events[1])
    excluded = DelayedPlanner(config).decide(current, (), window(100, events=new_round_events))
    assert excluded["target_player_id"] == "A"
    assert excluded["meta"]["lookahead"]["planning_cutoff_tick"] == 131


def test_observed_round_marker_discards_previous_round_contact():
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=0, baseline_bonus=0))
    f = frame(100, "A", round_id=2)
    past = (EventObservation(99, "player_hurt", "B", damage=100), EventObservation(100, "round_start"))
    result = planner.decide(f, (), window(100, 0), past)
    assert result["target_player_id"] == "A"


def test_old_hurt_at_exact_observed_round_end_cannot_enter_the_new_round():
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=0, baseline_bonus=0))
    past = (EventObservation(99, "player_hurt", "B", damage=100), EventObservation(99, "round_end"))
    result = planner.decide(frame(100, "A", round_id=2), (), window(100, 0), past)
    assert result["target_player_id"] == "A"


def test_hurt_at_exact_observed_round_start_remains_a_current_round_fact():
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=0, baseline_bonus=0))
    past = (EventObservation(100, "round_start"), EventObservation(100, "player_hurt", "B", damage=100))
    result = planner.decide(frame(100, "A", round_id=2), (), window(100, 0), past)
    assert result["target_player_id"] == "B"


def test_explicit_round_start_discards_old_contact_even_without_marker():
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=0, baseline_bonus=0))
    f = frame(100, "A", round_id=2, round_start_tick=100)
    result = planner.decide(f, (), window(100, 0),
                            (EventObservation(99, "player_hurt", "B", damage=100),))
    assert result["target_player_id"] == "A"


def test_illegal_future_past_and_round_frame_are_rejected_without_committing_history():
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=5))
    prior = planner.decide(frame(0), (), window(0))
    for future, observed in [([frame(421)], ()), ([frame(132, round_id=2)], ()),
                             ([frame(164), frame(132)], ()), ([], (EventObservation(101, "weapon_fire", "B"),))]:
        with pytest.raises(ValueError):
            planner.decide(frame(100), future, window(100), observed)
        assert planner.last_tick == 0 and planner.current == prior["target_player_id"]
    with pytest.raises(ValueError):
        FutureWindow(100, 320, 420, (EventObservation(421, "weapon_fire", "B"),), 421)
    with pytest.raises(ValueError):
        FutureWindow(100, 320, 420, (EventObservation(100, "weapon_fire", "B"),), 100)


def test_camera_entered_at_tick_zero_has_auditable_actual_age():
    planner = DelayedPlanner(PlannerConfig(horizon_seconds=0))
    planner.decide(frame(0), (), window(0, 0))
    result = planner.decide(frame(64), (), window(64, 0))
    assert result["action"] == "KEEP"
    assert result["meta"]["actual_camera_age_ticks"] == 64
