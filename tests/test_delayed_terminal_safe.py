"""Independent terminal regression, permissions and exhaustive short paths."""

from dataclasses import asdict
from hashlib import sha256
from itertools import product
from pathlib import Path

import pytest

from agentob.engines.delayed_director import PlannerConfig, PlanningFrame
from agentob.engines.delayed_readability import BASE_PLANNER_SOURCE_SHA256, KnownDeathDwellPlanner
from agentob.engines.delayed_terminal_safe import BASE_READABILITY_SOURCE_SHA256, TerminalSafeKnownDeathPlanner
from agentob.engines.lookahead_input import EventObservation, FutureWindow


def frame(tick, baseline="A", live=("A", "B", "C"), menu=None, protected=False, round_id=1):
    return PlanningFrame(tick, round_id, tuple(live), baseline,
                         tuple(live) if menu is None else tuple(menu), protected, 0)


def window(tick, horizon=5, events=()):
    return FutureWindow(tick, horizon*64, tick+horizon*64, tuple(events), events[-1].tick if events else None)


def primed(kind=TerminalSafeKnownDeathPlanner, scope="live"):
    planner = kind(PlannerConfig(horizon_seconds=5, scope=scope))
    planner.decide(frame(0), (), window(0))
    return planner


def test_frozen_ancestors_are_unchanged_and_rewards_are_inherited():
    root = Path(__file__).resolve().parents[1]/"src/agentob/engines"
    assert sha256((root/"delayed_director.py").read_bytes()).hexdigest() == BASE_PLANNER_SOURCE_SHA256
    assert sha256((root/"delayed_readability.py").read_bytes()).hexdigest() == BASE_READABILITY_SOURCE_SHA256
    assert TerminalSafeKnownDeathPlanner._rewards is KnownDeathDwellPlanner._rewards


@pytest.mark.parametrize("scope", ["live", "menu_protected"])
def test_original_empty_future_terminal_counterexample_keeps_current_target_live(scope):
    planner = primed(scope=scope)
    current = frame(32, "B", live=("B", "C"))
    terminal = frame(64, None, live=(), menu=())
    result = planner.decide(current, (terminal,), window(32, events=(EventObservation(64, "round_end"),)))
    assert result["target_player_id"] == "B"
    assert result["target_player_id"] in current.live_players
    assert result["blocked_by"] == "dead_or_invalid_camera"
    assert result["meta"]["terminal_safety"]["terminal_frame_tick"] == 64
    assert result["meta"]["terminal_safety"]["continuation_cutoff_tick"] == 64


@pytest.mark.parametrize("scope", ["live", "menu_protected"])
def test_terminal_current_choice_matches_explicit_enumeration_of_finite_short_paths(scope):
    # The terminal itself has no camera utility and no required target. Enumerate
    # only the finite occupied steps preceding it; no DP recurrence is copied.
    for baselines in product(("A", "B", "C"), repeat=3):
        config = PlannerConfig(horizon_seconds=5, scope=scope)
        planner = primed(scope=scope)
        occupied = [frame(t, b, protected=i == 1) for i, (t, b) in enumerate(zip((128, 160, 192), baselines))]
        terminal = frame(224, None, live=(), menu=())
        rewards = planner._rewards(occupied, (), ("A", "B", "C"), terminal.tick)
        best_score, best_first = -float("inf"), set()
        for path in product(("A", "B", "C"), repeat=3):
            current, entered, score = "A", 0, 0.0
            for i, (f, chosen) in enumerate(zip(occupied, path)):
                if chosen != current:
                    if f.tick-entered < 128:
                        break
                    if scope == "menu_protected" and f.protected and chosen != f.baseline_target:
                        break
                    score -= config.switch_cost
                    current, entered = chosen, f.tick
                score += rewards[i, ("A", "B", "C").index(chosen)]
            else:
                if score > best_score + 1e-9:
                    best_score, best_first = score, {path[0]}
                elif abs(score-best_score) < 1e-9:
                    best_first.add(path[0])
        result = planner.decide(occupied[0], (*occupied[1:], terminal), window(128))
        assert result["target_player_id"] in best_first


@pytest.mark.parametrize("scope", ["live", "menu_protected"])
def test_no_empty_future_preserves_old_candidate_target_action_and_guard(scope):
    for baselines in product(("A", "B", "C"), repeat=3):
        old, safe = primed(KnownDeathDwellPlanner, scope), primed(scope=scope)
        current = frame(128, baselines[0])
        future = [frame(160, baselines[1], protected=True), frame(192, baselines[2])]
        events = (EventObservation(203, "player_death", "C", "B"),)
        old_result = old.decide(current, future, window(128, events=events))
        new_result = safe.decide(current, future, window(128, events=events))
        for field in ("target_player_id", "action", "blocked_by", "desired_target"):
            assert new_result[field] == old_result[field]
        assert new_result["meta"]["lookahead"] == old_result["meta"]["lookahead"]
        assert new_result["meta"]["terminal_safety"]["applied"] is False


def test_terminal_does_not_bypass_actual_camera_dwell_or_change_current_roster():
    planner = primed()
    current = frame(32, "B")
    before = asdict(current)
    result = planner.decide(current, (frame(64, None, live=(), menu=()),), window(32))
    assert result["target_player_id"] == "A" and result["action"] == "KEEP"
    assert result["meta"]["actual_camera_age_ticks"] == 32
    assert result["meta"]["lookahead"]["max_support_tick"] == 64
    assert asdict(current) == before


def test_terminal_recovery_preserves_protected_menu_and_does_not_choose_outsider():
    planner = primed(scope="menu_protected")
    current = frame(32, "B", live=("B", "C"), menu=("B",), protected=True)
    facts = (EventObservation(60, "player_hurt", "C", damage=100),)
    result = planner.decide(current, (frame(64, None, live=(), menu=()),), window(32, events=facts))
    assert result["target_player_id"] == "B"


def test_terminal_does_not_hide_invalid_tail_or_commit_history_on_failure():
    for tail in ((frame(421, "B"),), (frame(96, "B", round_id=2),), (frame(60, "B"),)):
        planner = primed()
        with pytest.raises(ValueError):
            planner.decide(frame(32, "B"), (frame(64, None, live=(), menu=()), *tail), window(32))
        assert planner.last_tick == 0 and planner.current == "A"


def test_terminal_retains_last_legal_death_at_same_tick_and_ignores_later_facts():
    planner = primed()
    current = frame(128, "B")
    events = (EventObservation(160, "player_death", "C", "B"),
              EventObservation(160, "round_end"), EventObservation(161, "player_death", "B", "C"))
    result = planner.decide(current, (frame(160, None, live=(), menu=()),), window(128, events=events))
    assert result["target_player_id"] == "C"
    assert result["meta"]["lookahead"]["max_support_tick"] <= 160
    assert result["meta"]["known_death_dwell"]["current_known_short_shot_candidates"] == [
        {"player_id":"B", "death_tick":160, "remaining_ticks":32, "event_id":None}]


def test_empty_future_in_later_round_does_not_clip_current_round_already_bounded():
    planner = primed()
    events = (EventObservation(64, "round_end"),)
    result = planner.decide(frame(32), (frame(96, None, live=(), menu=()),), window(32, events=events))
    assert result["target_player_id"] == "A"
    assert result["meta"]["terminal_safety"]["applied"] is False


def test_empty_current_remains_empty_even_when_future_players_are_live():
    planner = primed()
    result = planner.decide(frame(32, None, live=(), menu=()), (frame(64, "B"),), window(32))
    assert result["target_player_id"] is None and result["blocked_by"] == "no_live_players"


def test_reward_override_on_subclass_is_used_after_terminal_clipping():
    class FavorC(TerminalSafeKnownDeathPlanner):
        def _rewards(self, frames, facts, names, cutoff):
            rewards = super()._rewards(frames, facts, names, cutoff)
            rewards[:, names.index("C")] += 100
            return rewards
    planner = FavorC(PlannerConfig(horizon_seconds=5, scope="live"))
    result = planner.decide(frame(32, "B", live=("B", "C")),
                            (frame(64, None, live=(), menu=()),), window(32))
    assert result["target_player_id"] == "C"
