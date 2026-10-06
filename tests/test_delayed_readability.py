"""Candidate-only known-death readability probe; frozen base remains intact."""

from dataclasses import asdict, replace
from hashlib import sha256
from itertools import product
from pathlib import Path

import pytest

from agentob.engines.delayed_director import DelayedPlanner, PlannerConfig, PlanningFrame
from agentob.engines.delayed_readability import BASE_PLANNER_SOURCE_SHA256, KnownDeathDwellPlanner
from agentob.engines.lookahead_input import EventObservation, EventWindowSource, FutureWindow


def frame(tick, baseline="A", live=("A", "B", "C"), menu=None, protected=False, round_id=1):
    return PlanningFrame(tick, round_id, tuple(live), baseline,
                         tuple(live) if menu is None else tuple(menu), protected, 0)


def window(tick, horizon=5, events=(), cutoff=None):
    return FutureWindow(tick, horizon*64, tick+horizon*64 if cutoff is None else cutoff,
                        tuple(events), events[-1].tick if events else None)


def primed(kind=KnownDeathDwellPlanner, *, scope="live"):
    planner = kind(PlannerConfig(horizon_seconds=5, scope=scope))
    assert planner.decide(frame(0), (), window(0))["target_player_id"] == "A"
    return planner


def test_frozen_base_source_matches_declared_basis_and_is_not_monkeypatched():
    base_path = Path(__file__).resolve().parents[1]/"src/agentob/engines/delayed_director.py"
    assert sha256(base_path.read_bytes()).hexdigest() == BASE_PLANNER_SOURCE_SHA256
    assert KnownDeathDwellPlanner._rewards is DelayedPlanner._rewards
    assert KnownDeathDwellPlanner.__init__ is DelayedPlanner.__init__


@pytest.mark.parametrize("scope", ["live", "menu_protected"])
def test_h0_matches_base_actions_and_targets_on_every_committed_row(scope):
    # Many sequential traces include protecting proposals, changing menus,
    # dead/empty-roster recovery, and actual dwell before and after two seconds.
    for baselines in product(("A", "B", "C"), repeat=3):
        config = PlannerConfig(horizon_seconds=0, scope=scope)
        old, candidate = DelayedPlanner(config), KnownDeathDwellPlanner(config)
        fixtures = [frame(0, baselines[0]), frame(32, baselines[1], protected=True),
                    frame(128, baselines[2], menu=(baselines[2],)),
                    frame(160, None, live=("B", "C"), menu=()),
                    frame(192, None, live=(), menu=()),
                    frame(224, "C", live=("C",), menu=()),
                    frame(256, "B", round_id=2)]
        for f in fixtures:
            observed = (EventObservation(f.tick, "weapon_fire", f.baseline_target, weapon="ak47"),)
            before = asdict(f)
            original = old.decide(f, (), window(f.tick, 0), observed)
            result = candidate.decide(f, (), window(f.tick, 0), observed)
            assert (result["target_player_id"], result["action"], result["blocked_by"]) == (
                original["target_player_id"], original["action"], original["blocked_by"])
            assert candidate.current == old.current and candidate.entered_tick == old.entered_tick
            assert asdict(f) == before
            assert result["meta"]["known_death_dwell"]["current_known_short_shot_candidates"] == []


@pytest.mark.parametrize("remaining", [1, 32, 43, 127])
def test_new_switch_to_known_short_lived_victim_is_avoided_without_marking_dead(remaining):
    current = frame(128, "B")
    death = EventObservation(128+remaining, "player_death", "C", "B", event_id="raw-death")
    old = primed(DelayedPlanner).decide(current, (), window(128, events=(death,)))
    assert old["target_player_id"] == "B"  # Positive control: base takes victim.
    before = asdict(current)
    result = primed().decide(current, (), window(128, events=(death,)))
    assert result["target_player_id"] == "C"
    assert "B" in current.live_players and asdict(current) == before
    assert result["meta"]["known_death_dwell"]["current_known_short_shot_candidates"] == [
        {"player_id": "B", "death_tick": death.tick, "remaining_ticks": remaining, "event_id": "raw-death"}]
    assert result["meta"]["known_death_dwell"]["unavoidable_short_shot"] is False


@pytest.mark.parametrize("remaining", [128, 129, 320])
def test_known_death_at_or_after_actual_floor_does_not_exclude_new_shot(remaining):
    current = frame(128, "B")
    death = EventObservation(128+remaining, "player_death", "C", "B")
    result = primed().decide(current, (), window(128, events=(death,)))
    assert result["target_player_id"] == "B"
    assert result["meta"]["known_death_dwell"]["current_known_short_shot_candidates"] == []


def test_forbidden_death_beyond_actual_window_cap_is_never_read():
    source = EventWindowSource([{"event_name":"player_death", "tick":171,
        "attacker_name":"C", "user_name":"B"}], 1000)
    limited = source.window(128, 320, available_until_tick=170)
    result = primed().decide(frame(128, "B"), (), limited)
    assert result["target_player_id"] == "B"
    assert result["meta"]["known_death_dwell"]["current_known_short_shot_candidates"] == []
    with pytest.raises(ValueError, match="outside"):
        FutureWindow(128, 320, 170, (EventObservation(171, "player_death", "C", "B"),), 171)


@pytest.mark.parametrize("horizon", [5, 10, 30])
def test_all_registered_future_horizons_apply_the_same_actual_dwell_floor(horizon):
    planner = KnownDeathDwellPlanner(PlannerConfig(horizon_seconds=horizon, scope="live"))
    planner.decide(frame(0), (), window(0, horizon))
    death = EventObservation(171, "player_death", "C", "B")
    result = planner.decide(frame(128, "B"), (), window(128, horizon, events=(death,)))
    assert result["target_player_id"] == "C"
    assert result["meta"]["known_death_dwell"]["floor_ticks"] == 128
    assert result["meta"]["lookahead"]["authorized_cutoff_tick"] == 128+horizon*64


@pytest.mark.parametrize("scope", ["live", "menu_protected"])
def test_positive_horizon_with_no_future_deaths_preserves_base_outputs(scope):
    config = PlannerConfig(horizon_seconds=5, scope=scope)
    old, candidate = DelayedPlanner(config), KnownDeathDwellPlanner(config)
    old.decide(frame(0), (), window(0))
    candidate.decide(frame(0), (), window(0))
    current = frame(128, "B")
    future = [frame(160, "C", protected=True), frame(192, None, menu=())]
    facts = (EventObservation(200, "player_hurt", "B", "C", damage=30),)
    original = old.decide(current, future, window(128, events=facts))
    result = candidate.decide(current, future, window(128, events=facts))
    assert (result["target_player_id"], result["action"], result["blocked_by"]) == (
        original["target_player_id"], original["action"], original["blocked_by"])


@pytest.mark.parametrize("scope", ["live", "menu_protected"])
def test_existing_camera_is_not_removed_or_escaped_before_its_actual_floor(scope):
    planner = primed(scope=scope)
    current = frame(32, "B", protected=True)
    death = EventObservation(75, "player_death", "B", "A")
    result = planner.decide(current, (), window(32, events=(death,)))
    assert result["target_player_id"] == "A"
    assert result["action"] == "KEEP"
    assert result["meta"]["known_death_dwell"]["unavoidable_short_shot"] is False


def test_keep_existing_victim_remains_legal_even_when_camera_age_exceeds_floor():
    planner = primed(scope="menu_protected")
    current = frame(128, "A", menu=("A",), protected=True)
    death = EventObservation(171, "player_death", "C", "A")
    result = planner.decide(current, (), window(128, events=(death,)))
    assert result["target_player_id"] == "A"
    assert result["action"] == "KEEP"
    assert result["meta"]["actual_camera_age_ticks"] == 128


def test_no_safe_protected_target_means_keep_live_camera_outside_that_menu():
    planner = primed(scope="menu_protected")
    current = frame(128, "B", menu=("B",), protected=True)
    result = planner.decide(current, (), window(128,
        events=(EventObservation(171, "player_death", "C", "B"),)))
    assert result["target_player_id"] == "A"  # Must not select safe C outside permissions.
    assert result["action"] == "KEEP"


def test_initial_all_unsafe_protected_menu_recovers_with_audited_short_shot():
    planner = KnownDeathDwellPlanner(PlannerConfig(horizon_seconds=5, scope="menu_protected"))
    current = frame(100, "B", menu=("B",), protected=True)
    result = planner.decide(current, (), window(100,
        events=(EventObservation(143, "player_death", "C", "B"),)))
    assert result["target_player_id"] == "B"  # Safe C is outside legal protected menu.
    audit = result["meta"]["known_death_dwell"]
    assert audit["unavoidable_short_shot"] is True
    assert audit["fallback_death_tick"] == 143 and audit["fallback_remaining_ticks"] == 43


def test_dead_camera_with_only_unsafe_legal_menu_does_not_expand_to_safe_outsider():
    planner = primed(scope="menu_protected")
    current = frame(32, "B", live=("B", "C"), menu=("B",), protected=True)
    result = planner.decide(current, (), window(32,
        events=(EventObservation(75, "player_death", "C", "B"),)))
    assert result["target_player_id"] == "B"
    assert result["blocked_by"] == "dead_or_invalid_camera"
    assert result["meta"]["known_death_dwell"]["unavoidable_short_shot"] is True


def test_dead_camera_empty_original_menu_uses_base_alive_recovery_preferring_safe():
    planner = primed(scope="menu_protected")
    current = frame(32, None, live=("B", "C"), menu=())
    result = planner.decide(current, (), window(32,
        events=(EventObservation(75, "player_death", "C", "B"),)))
    assert result["target_player_id"] == "C"
    assert result["meta"]["known_death_dwell"]["unavoidable_short_shot"] is False


def test_dead_camera_all_alive_recovery_options_unsafe_still_outputs_picture():
    planner = primed(scope="menu_protected")
    current = frame(32, None, live=("B", "C"), menu=())
    events = (EventObservation(75, "player_death", "C", "B"),
              EventObservation(80, "player_death", "B", "C"))
    result = planner.decide(current, (), window(32, events=events))
    assert result["target_player_id"] in current.live_players
    assert result["meta"]["known_death_dwell"]["unavoidable_short_shot"] is True


def test_round_end_same_tick_death_masks_victim_but_round_start_same_tick_does_not():
    current = frame(128, "B")
    death = EventObservation(171, "player_death", "C", "B")
    ended = primed().decide(current, (), window(128,
        events=(EventObservation(171, "round_end"), death)))
    assert ended["target_player_id"] == "C"
    assert len(ended["meta"]["known_death_dwell"]["current_known_short_shot_candidates"]) == 1
    started = primed().decide(current, (), window(128,
        events=(EventObservation(171, "round_start"), death)))
    assert started["target_player_id"] == "B"
    assert started["meta"]["known_death_dwell"]["current_known_short_shot_candidates"] == []


def test_no_alive_players_returns_none_without_inventing_a_fallback():
    planner = primed()
    result = planner.decide(frame(32, None, live=(), menu=()), (), window(32))
    assert result["target_player_id"] is None
    assert result["blocked_by"] == "no_live_players"
    assert result["meta"]["known_death_dwell"]["unavoidable_short_shot"] is False


def test_future_mask_applies_to_planned_new_shots_and_original_inputs_remain_immutable():
    current = frame(128, "A")
    future = [frame(160, "B"), frame(192, "B")]
    facts = (EventObservation(203, "player_death", "C", "B"),)
    w = window(128, events=facts)
    before = [asdict(f) for f in [current, *future]], asdict(w)
    result = primed().decide(current, future, w)
    assert result["target_player_id"] != "B"
    assert ([asdict(f) for f in [current, *future]], asdict(w)) == before
    assert result["meta"]["lookahead"]["max_support_tick"] <= w.cutoff_tick


def test_known_death_probe_rejects_future_observed_facts_without_committing():
    planner = primed()
    with pytest.raises(ValueError, match="future facts"):
        planner.decide(frame(32), (), window(32), (EventObservation(33, "player_death", "B", "A"),))
    assert planner.last_tick == 0 and planner.current == "A"


@pytest.mark.parametrize("kind", [DelayedPlanner, KnownDeathDwellPlanner])
@pytest.mark.xfail(strict=True, reason=(
    "Unresolved legacy direct-API terminal boundary: an empty future roster "
    "makes all DP values -inf and can choose the dead prior. Frozen study and "
    "probe runners reject empty-roster planning frames; fix in a separate version."
))
def test_legacy_direct_api_empty_terminal_future_must_not_choose_dead_prior(kind):
    # Minimal failure evidence: this is deliberately excluded from the mask's
    # claimed successes. It reproduces in both frozen V1 and its opt-in subclass.
    # The actual study's planning_frames gate requires a live baseline target at
    # every supplied frame, so this synthetic empty-roster frame cannot enter it.
    planner = primed(kind)
    current = frame(32, "B", live=("B", "C"))
    terminal = frame(64, None, live=(), menu=())
    result = planner.decide(current, (terminal,), window(32,
        events=(EventObservation(64, "round_end"),)))
    assert result["target_player_id"] in current.live_players, {
        "current_live": current.live_players, "actual_target": result["target_player_id"],
        "terminal_tick": terminal.tick, "input_pov": result["input_pov"],
    }
