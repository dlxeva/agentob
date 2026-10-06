"""Independent observable choices, causal history and task-boundary contracts."""
from dataclasses import replace

import numpy as np
import pytest

from agentob.engines.camera_tasks import CameraTaskPlanner, ContextPlayer, TaskContext, process_signals
from agentob.engines.delayed_director import PlannerConfig, PlanningFrame
from agentob.engines.delayed_verified_handoff import VerifiedFlashHandoffPlanner
from agentob.engines.lookahead_support_v2 import EventObservation as Event
from agentob.engines.lookahead_input import FutureWindow


RECIPES = ("control", "wait", "defense", "multiline", "combined")
NAMES = ("A", "B", "C", "D")


def frame(tick, baseline="A", live=NAMES, round_id=1):
    return PlanningFrame(tick, round_id, tuple(live), baseline, tuple(live), False, 0)


def context(f, ct=("B",)):
    return TaskContext(f.tick, f.round_id, tuple(ContextPlayer(n, "CT" if n in ct else "T", True, 0., 0., 0.) for n in f.live_players))


def window(tick, events=(), horizon=5):
    return FutureWindow(tick, horizon*64, tick+horizon*64, tuple(events), max((e.tick for e in events), default=None))


def prime(recipe="control", horizon=5, baseline="A"):
    p = CameraTaskPlanner(PlannerConfig(horizon_seconds=horizon, scope="live"), recipe=recipe)
    f = frame(0, baseline)
    p.decide(f, (), window(0, horizon=horizon), context=context(f))
    return p


def duel(start=288, end=416, actor="C", other="B"):
    return (Event(start, "weapon_fire", actor, weapon="weapon_ak47"), Event(end, "player_death", actor, other))


def future(now, events=(), step=64, baseline="A"):
    return tuple(frame(t, baseline, live=tuple(n for n in NAMES if not any(e.kind == "player_death" and e.other == n and e.tick <= t for e in events)))
                 for t in range(now+step, now+321, step))


def decide(p, now=128, events=(), step=64, observed=(), baseline="A", ct=("B",)):
    f = frame(now, baseline)
    return p.decide(f, future(now, events, step, baseline), window(now, events), observed, context=context(f, ct))


@pytest.mark.parametrize("recipe", RECIPES)
def test_all_registered_recipes_construct_and_commit_a_live_initial_camera(recipe):
    p = prime(recipe)
    assert p.current == "A" and p.last_tick == p.entered_tick == 0
    assert p.task["entered_tick"] == 0


@pytest.mark.parametrize("recipe", RECIPES)
def test_every_h0_recipe_matches_verified_planner_choices_and_history(recipe):
    p = prime(recipe, horizon=0)
    old = VerifiedFlashHandoffPlanner(PlannerConfig(horizon_seconds=0, scope="live"))
    old.decide(frame(0), (), window(0, horizon=0))
    for t, b in ((32, "B"), (128, "C"), (160, "D"), (256, "B")):
        f = frame(t, b)
        actual = p.decide(f, (), window(t, horizon=0), context=context(f))
        expected = old.decide(f, (), window(t, horizon=0))
        assert tuple(actual[k] for k in ("action", "target_player_id", "desired_target", "blocked_by")) == tuple(expected[k] for k in ("action", "target_player_id", "desired_target", "blocked_by"))
        assert (p.current, p.entered_tick, p.last_tick) == (old.current, old.entered_tick, old.last_tick)
        assert actual["meta"]["camera_task"]["adjustments"] == []


def test_h5_control_actual_choices_match_verified_handoff_over_camera_divergence_inputs():
    p = prime()
    old = VerifiedFlashHandoffPlanner(PlannerConfig(horizon_seconds=5, scope="live"))
    old.decide(frame(0), (), window(0))
    for t, b in ((128, "A"), (160, "D"), (288, "C")):
        es = (Event(t+64, "weapon_fire", "D", weapon="weapon_flashbang"),
              Event(t+224, "player_death", "C", "B", "D", assistedflash=True))
        f = frame(t, b)
        actual = p.decide(f, future(t, es, baseline=b), window(t, es), context=context(f))
        expected = old.decide(f, future(t, es, baseline=b), window(t, es))
        assert tuple(actual[k] for k in ("action", "target_player_id", "desired_target", "blocked_by")) == tuple(expected[k] for k in ("action", "target_player_id", "desired_target", "blocked_by"))
        assert (p.current, p.entered_tick, p.last_tick) == (old.current, old.entered_tick, old.last_tick)
        assert actual["meta"]["process_objective"] == expected["meta"]["process_objective"]


@pytest.mark.parametrize("events", [(Event(256, "weapon_fire", "C", weapon="weapon_ak47"),),
                                    (Event(256, "grenade_throw", "C", weapon="weapon_flashbang"),)])
def test_isolated_gun_or_utility_does_not_release_wait_reference(events):
    p = prime("wait")
    r = decide(p, events=events)
    assert not r["meta"]["camera_task"]["adjustments"]
    assert r["target_player_id"] == "A"
    assert r["meta"]["camera_task"]["task"]["status"] == "unknown"


def test_supported_current_process_is_never_released_even_with_competition():
    p = prime("wait")
    es = (Event(160, "weapon_fire", "A", weapon="weapon_ak47"),
          Event(192, "weapon_fire", "C", weapon="weapon_ak47"),
          Event(352, "player_death", "A", "B"), Event(416, "player_death", "C", "D"))
    r = decide(p, events=es)
    assert all(a["kind"] != "wait_reference_released" for a in r["meta"]["camera_task"]["adjustments"])


def test_wait_release_reaches_real_exit_and_new_task_without_claiming_causal_gain():
    p = prime("wait")
    es = duel(160, 352)
    r = decide(p, events=es, step=32)
    audit = r["meta"]["camera_task"]
    assert any(a["kind"] == "wait_reference_released" for a in audit["adjustments"])
    assert r["action"] == "SWITCH" and r["target_player_id"] in {"B", "C"}
    assert audit["transition"]["kind"] == "exit" and audit["task"]["status"] == "supported"
    assert p.entered_tick == 128 and p.exposures == [(0, 128, "A")]


def test_wait_reward_withdraws_only_current_reference_without_rewarding_rivals():
    p = prime("wait")
    frames = [frame(128), frame(192), frame(256)]
    es = duel(160, 352)
    base = VerifiedFlashHandoffPlanner(p.config)._rewards(frames, es, NAMES, 288)
    delta = p._rewards(frames, es, NAMES, 288)-base
    assert np.allclose(delta[:, 0], [-0.6, -0.6, -0.6])
    assert np.array_equal(delta[:, 1:], np.zeros((3, 3)))


def test_defense_reward_is_capped_at_two_seconds_and_only_related_defender():
    p = prime("defense")
    p._context = context(frame(128))
    frames = [frame(128), frame(192), frame(256)]
    es = duel()
    base = VerifiedFlashHandoffPlanner(p.config)._rewards(frames, es, NAMES, 320)
    delta = p._rewards(frames, es, NAMES, 320)-base
    assert np.allclose(delta[:, 1], [0.8, 0.8, 0])
    assert np.array_equal(delta[:, (0, 2, 3)], np.zeros((3, 3)))


def test_defense_changes_real_choice_before_action_with_only_current_context():
    control, defense = prime(), prime("defense")
    es = duel()
    reference, actual = decide(control, events=es), decide(defense, events=es)
    assert reference["target_player_id"] == "A"
    assert actual["target_player_id"] == "B" and actual["action"] == "SWITCH"
    a = actual["meta"]["camera_task"]["adjustments"][0]
    assert a["kind"] == "defense_background_missing" and a["already_shown_ticks"] == 0
    assert a["background_end_tick"] == 256
    assert defense.exposures == [(0, 128, "A")] and defense.entered_tick == 128


def test_already_shown_defender_is_not_rewarded_again():
    p = prime("defense", baseline="B")
    es = duel()
    r = decide(p, events=es)
    assert p.exposures == [(0, 128, "B")]
    assert not any(a["kind"] == "defense_background_missing" for a in r["meta"]["camera_task"]["adjustments"])


def test_defense_does_not_bypass_two_second_actual_camera_minimum():
    p = prime("defense")
    es = duel(224, 320)
    r = decide(p, now=32, events=es, step=32)
    assert r["target_player_id"] == "A" and p.entered_tick == 0
    assert any(a["kind"] == "defense_background_missing" for a in r["meta"]["camera_task"]["adjustments"])


def test_future_context_and_wrong_round_are_rejected_without_committing_history():
    for ctx in (replace(context(frame(128)), tick=129), replace(context(frame(128)), round_id=2)):
        p = prime("defense")
        before = (p.current, p.last_tick, p.entered_tick, list(p.exposures), dict(p.task))
        with pytest.raises(ValueError, match="publish clock"):
            p.decide(frame(128), (), window(128), context=ctx)
        assert before == (p.current, p.last_tick, p.entered_tick, p.exposures, p.task)


def test_context_dead_roster_mismatch_is_rejected():
    p = prime("defense")
    ctx = context(frame(128))
    ctx = replace(ctx, players=(replace(ctx.players[0], alive=False), *ctx.players[1:]))
    with pytest.raises(ValueError, match="live roster"):
        p.decide(frame(128), (), window(128), context=ctx)
    assert p.last_tick == 0


@pytest.mark.parametrize("recipe", RECIPES)
def test_current_death_recovers_to_live_camera_and_records_recovery(recipe):
    p = prime(recipe)
    f = frame(32, "B", live=("B", "C", "D"))
    r = p.decide(f, (), window(32), context=context(f))
    assert r["target_player_id"] in f.live_players
    assert r["meta"]["camera_task"]["transition"]["kind"] == "recover"
    assert p.entered_tick == 32


def test_new_round_resets_exposure_and_does_not_reuse_background_credit():
    p = prime("defense", baseline="B")
    decide(p, events=())
    f = frame(512, round_id=2)
    r = p.decide(f, (), window(512), context=context(f))
    assert p.exposures == [] and p.task["entered_tick"] == 512
    assert r["meta"]["camera_task"]["transition"]["kind"] == "enter"


def test_cross_round_future_is_rejected_without_committed_state_change():
    p = prime("combined")
    with pytest.raises(ValueError):
        p.decide(frame(128), (frame(160, round_id=2),), window(128), context=context(frame(128)))
    assert p.last_tick == 0 and p.current == "A" and p.exposures == []


def test_round_end_discards_future_tasks_past_boundary():
    p = prime("combined")
    es = (Event(160, "round_end"), Event(288, "weapon_fire", "C", weapon="weapon_ak47"), Event(416, "player_death", "C", "B"))
    r = decide(p, events=es)
    audit = r["meta"]["camera_task"]
    assert audit["adjustments"] == [] and audit["alternatives"] == []
    assert audit["max_support_tick"] <= 160
    assert r["target_player_id"] in NAMES


def test_multiline_bonus_requires_disjoint_unfinished_process_and_changes_reward_direction():
    p = prime("multiline")
    # Current process has observed evidence; the independent future process
    # has overlapping exposure opportunity. Ground truth is not a final winner.
    es = (Event(224, "weapon_fire", "C", weapon="weapon_ak47"),
          Event(300, "player_death", "A", "B"), Event(400, "player_death", "C", "D"))
    observed = (Event(120, "weapon_fire", "A", weapon="weapon_ak47"),)
    r = decide(p, events=es, observed=observed)
    a = next(a for a in r["meta"]["camera_task"]["adjustments"] if a["kind"] == "unfinished_multiline_continuity")
    assert a["players"] == ["A"] and set(a["retained_participants"]) == {"A", "B"}
    assert a["competing_participants"] == [["C", "D"]]
    assert r["target_player_id"] == "A" and p.entered_tick == 0
    frames = [frame(128), frame(192), frame(256)]
    raw = (*observed, *es)
    base = VerifiedFlashHandoffPlanner(p.config)._rewards(frames, raw, NAMES, 288)
    extra = p._rewards(frames, raw, NAMES, 288)-base
    assert np.allclose(extra[:, 0], [0.35, 0.35, 0.175])
    assert np.array_equal(extra[:, 1:], np.zeros((3, 3)))


def test_linked_overlapping_duels_merge_and_do_not_get_independent_multiline_bonus():
    p = prime("multiline")
    es = (Event(160, "weapon_fire", "A", weapon="weapon_ak47"),
          Event(352, "player_death", "A", "B"), Event(416, "player_death", "A", "C"))
    r = decide(p, events=es)
    assert r["meta"]["camera_task"]["adjustments"] == []
    signals = process_signals(es, 128, 64, 128)
    assert len(signals) == 1 and set(signals[0]["participants"]) == {"A", "B", "C"}


def test_multiple_related_defenders_remain_unknown_without_name_tiebreak():
    p = prime("defense")
    es = (Event(288, "weapon_fire", "C", weapon="weapon_ak47"),
          Event(384, "player_death", "C", "B"), Event(416, "player_death", "C", "D"))
    r = decide(p, events=es, ct=("B", "D"))
    assert not any(a["kind"] == "defense_background_missing" for a in r["meta"]["camera_task"]["adjustments"])


def test_task_completion_is_recorded_even_when_actual_camera_continues():
    p = prime("control")
    # A planted-bomb task can complete without killing the current actor.
    es = (Event(256, "bomb_planted", "A"),)
    r = decide(p, events=es)
    assert r["target_player_id"] == "A" and p.task["expected_end_tick"] == 256
    f = frame(256)
    r = p.decide(f, (), window(256), (Event(256, "bomb_planted", "A"),), context=context(f))
    assert r["target_player_id"] == "A" and r["action"] == "KEEP"
    assert r["meta"]["camera_task"]["transition"]["kind"] == "complete"
    assert p.task["entered_tick"] == 256


def test_context_validation_does_not_turn_coordinates_into_visibility():
    with pytest.raises(ValueError):
        ContextPlayer("A", "CT", True, float("nan"), 0., 0.)
    with pytest.raises(ValueError):
        TaskContext(128, 1, (ContextPlayer("A", "CT", True, 0., 0., 0.),)*2)
