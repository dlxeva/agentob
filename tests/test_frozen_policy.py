"""Legacy diagnostic replay regression: guard retention, history and causal boundaries."""
from __future__ import annotations

import copy
import importlib.util
import json
from pathlib import Path
import sys

import pytest

from agentob.engines.frozen_value import FrozenValueEngine, own_menus
from agentob.engines.rule_baseline import RuleBaselineEngine
from agentob.models import GameState

REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "agentob_test_frozen_replay", REPO / "tools/visual-eval/replay_frozen_policy.py")
assert SPEC is not None and SPEC.loader is not None
REPLAY = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = REPLAY
SPEC.loader.exec_module(REPLAY)


def state(tick=100, current="P1"):
    raw = json.loads((REPO / "tests/fixtures/du-08_switch_cost.json").read_text())
    raw.pop("expected", None)
    result = GameState.model_validate(raw)
    result.tick = tick
    result.round = 1
    result.t_sec = tick / 64
    result.current_pov = current
    return result


def ranking(tick, players=("P6", "P1"), menu=None):
    selected = list(players if menu is None else menu)
    return {
        "match": "fixture", "tick": tick, "status": "ok", "snapshot_tick": tick,
        "rule_target": "P1", "rule_action": "KEEP",
        "ranking_kind": "fixed_snapshot_ranking", "menu_known": True,
        "menus": {"pid": selected, "contact": selected, "engine": selected},
        "ranking": [{"player": player, "score": 1000.0 - i, "rank": i + 1}
                    for i, player in enumerate(players)],
    }


def test_target_replacement_keeps_rule_guard_score_and_block():
    s = state()
    original = RuleBaselineEngine().decide(s)
    engine = FrozenValueEngine({s.tick: ranking(s.tick)}, arm="frozen_menu_guarded", selection_policy="legacy_target_replace")
    result = engine.decide(s)
    assert original.action == result.action == "KEEP"
    assert original.target_player_id == result.target_player_id == "P1"
    assert result.meta["frozen_value"]["learned_selected"] == "P6"
    assert result.meta["frozen_value"]["learned_score"] == 1000.0
    assert result.meta["frozen_value"]["heuristic_choice_score"] == pytest.approx(0.85)
    assert result.meta["frozen_value"]["heuristic_current_score"] == 0.8
    assert "MIN_DWELL" in result.reason_codes
    assert result.meta["switch_guard"] == original.meta["switch_guard"]


def test_future_rankings_and_labels_do_not_change_current_decision():
    first = {100: ranking(100), 200: ranking(200)}
    second = copy.deepcopy(first)
    second[200]["ranking"] = []
    second[100]["posthoc_labels"] = {"fake_future_outcome": 999999}
    a = FrozenValueEngine(first, arm="frozen_menu_guarded", selection_policy="legacy_target_replace").decide(state())
    b = FrozenValueEngine(second, arm="frozen_menu_guarded", selection_policy="legacy_target_replace").decide(state())
    assert a.model_dump() == b.model_dump()


def test_frozen_menu_restricts_and_nonlive_player_is_rejected():
    s = state()
    s.player_by_id("P6").alive = False
    engine = FrozenValueEngine({100: ranking(100)}, arm="frozen_menu_guarded", selection_policy="legacy_target_replace")
    result = engine.decide(s)
    trace = result.meta["frozen_value"]
    assert trace["rejected_nonlive_ranked_players"] == ["P6"]
    assert trace["learned_selected"] == "P1"
    assert result.target_player_id == "P1"


@pytest.mark.parametrize("fallback", ["unknown_menu", "no_feature_players", "no_live_ranked_menu_player"])
def test_fallback_keeps_timestamp_and_rule_choice(fallback):
    s = state()
    row = ranking(100)
    if fallback == "unknown_menu":
        row["menu_known"] = False
        row["menus"] = {"pid": None, "contact": None, "engine": None}
    elif fallback == "no_feature_players":
        row["ranking"] = []
        row["status"] = "no_feature_players"
    else:
        row["menus"] = {k: ["absent"] for k in ("pid", "contact", "engine")}
    result = FrozenValueEngine({100: row}, arm="frozen_menu_guarded", selection_policy="legacy_target_replace").decide(s)
    original = RuleBaselineEngine().decide(s)
    assert result.tick == 100
    assert (result.action, result.target_player_id) == (original.action, original.target_player_id)
    assert result.meta["frozen_value"]["fallback_reason"] == fallback


def test_exact_tick_missing_fails_closed():
    with pytest.raises(ValueError, match="Missing exact"):
        FrozenValueEngine({101: ranking(101)}, arm="frozen_menu_guarded", selection_policy="legacy_target_replace").decide(state())


def test_own_menu_uses_arm_desired_fallback_and_records_difference(monkeypatch):
    import agentob.engines.frozen_value as engine_module
    import agentob.engines.rule_baseline as rule_module
    from agentob.candidates import GeneratedCandidate
    event = GeneratedCandidate(type="early_round", player_id="P1", participants=["P1"],
                               area=None, evidence=[], valid_from_tick=0, valid_until_tick=200,
                               score=0.7, decision_unit="early_round")
    monkeypatch.setattr(rule_module, "generate_candidates", lambda s: [event])
    monkeypatch.setattr(engine_module, "own_menus",
                        lambda generated, desired: {level: ["P1"] for level in ("pid", "contact", "engine")})
    result = FrozenValueEngine({100: ranking(100)}, arm="own_menu_guarded", selection_policy="legacy_target_replace").decide(state())
    trace = result.meta["frozen_value"]
    assert trace["learned_selected"] == "P1"
    assert trace["menu_differences"]["pid"]["reference_only"] == ["P6"]


def test_own_menu_options_and_rule_fallback_form_nested_sets():
    from agentob.candidates import GeneratedCandidate, PovOption
    options = [PovOption(player_id="A", expression=0.5, features={}),
               PovOption(player_id="B", expression=0.5, features={})]
    event = GeneratedCandidate(type="approaching_contact", player_id="A", participants=["A", "B"],
                               area=None, evidence=[], valid_from_tick=0, valid_until_tick=64,
                               score=0.8, decision_unit="approaching_contact", pov_options=options)
    menus = own_menus([event], "C")
    assert menus == {"pid": ["A", "C"], "contact": ["A", "B", "C"], "engine": ["A", "B", "C"]}
    assert own_menus([], "C") == {"pid": [], "contact": [], "engine": []}


def test_reset_and_independent_guard_history():
    rows = {100: ranking(100), 132: ranking(132), 400: ranking(400)}
    a = FrozenValueEngine(rows, arm="frozen_menu_guarded", selection_policy="legacy_target_replace")
    b = FrozenValueEngine(rows, arm="frozen_menu_guarded", selection_policy="legacy_target_replace")
    s = state(100, current="P1")
    # Explicit force fixture blocks the switch; alter margin to establish a camera.
    s.meta["candidate_bump"] = 0.5
    first = a.decide(s)
    assert first.action == "SWITCH"
    assert a._hist is not b._hist
    assert b._hist.last_tick is None
    before = state(132, current="P6")
    before.meta.pop("pov_started_tick", None)
    a.decide(before)
    assert a._hist.last_tick == 132
    assert b._hist.last_tick is None
    a.reset()
    assert a._hist.last_tick is None
    assert a._hist.recent_povs == []


def test_death_index_only_reveals_current_round_deaths_at_or_before_T():
    index = REPLAY.DeathIndex([
        {"tick": 101, "event_name": "player_death", "user_name": "P6", "round": 1},
        {"tick": 200, "event_name": "player_death", "user_name": "P1", "round": 1},
        {"tick": 401, "event_name": "player_death", "user_name": "P6", "round": 2},
    ], [(0, 1), (300, 2)])
    assert index.known(1, 100) == {}
    assert index.known(1, 101) == {"P6": 101}
    assert index.known(2, 400) == {}
    s = state(132)
    changes = index.apply(s)
    assert len(changes) == 1
    assert changes[0]["known_death_tick"] == 101
    assert s.player_by_id("P6").alive is False
    assert s.player_by_id("P1").alive is True


def test_world_death_and_missing_event_round_are_handled():
    index = REPLAY.DeathIndex([
        {"tick": 101, "type": "player_death", "user_name": "P6", "attacker_name": None},
    ], [(0, 1), (300, 2)])
    assert index.known(1, 101) == {"P6": 101}
    assert index.known(2, 400) == {}


def test_rankings_validation_rejects_duplicate_ticks_and_future_snapshots():
    baseline = [{"tick": 100, "target_player_id": "P1", "action": "KEEP"}]
    row = ranking(100)
    assert REPLAY.validate_rankings([row], baseline) == {100: row}
    with pytest.raises(ValueError, match="same sorted unique"):
        REPLAY.validate_rankings([row, row], baseline)
    row["snapshot_tick"] = 101
    with pytest.raises(ValueError, match="Future snapshot"):
        REPLAY.validate_rankings([row], baseline)


@pytest.mark.parametrize("change", ["nan", "order", "nested", "rule_target"])
def test_rankings_validation_rejects_corrupt_frozen_input(change):
    row = ranking(100)
    if change == "nan":
        row["ranking"][0]["score"] = float("nan")
    elif change == "order":
        row["ranking"] = list(reversed(row["ranking"]))
    elif change == "nested":
        row["menus"]["contact"] = []
    else:
        row["rule_target"] = "P6"
    with pytest.raises(ValueError):
        REPLAY.validate_rankings([row], [{"tick": 100, "target_player_id": "P1", "action": "KEEP"}])


def test_baseline_comparison_checks_candidates_and_reason_order():
    original = [{"tick": 100, "action": "KEEP", "target_player_id": "P1",
                 "all_candidates": [], "reason_codes": ["A", "B"]}]
    assert REPLAY.assert_baseline_equal(copy.deepcopy(original), original)["status"] == "accepted"
    altered = copy.deepcopy(original)
    altered[0]["all_candidates"] = [{"player_id": "P6"}]
    with pytest.raises(ValueError, match="all_candidates"):
        REPLAY.assert_baseline_equal(altered, original)
    altered = copy.deepcopy(original)
    altered[0]["reason_codes"].reverse()
    with pytest.raises(ValueError, match="reason_codes"):
        REPLAY.assert_baseline_equal(altered, original)


def test_replay_retains_no_feature_tick_and_does_not_mutate_world(monkeypatch):
    s = state()
    s.current_pov = None
    source = s.model_dump()

    class Builder:
        tick_rate = 64
        def at(self, tick):
            return GameState.model_validate(copy.deepcopy(source))

    monkeypatch.setattr(REPLAY, "build_tree_a", lambda world, **kwargs: {})
    rows = {100: ranking(100)}
    rows[100]["ranking"] = []
    rows[100]["status"] = "no_feature_players"
    result = REPLAY.replay_arm(Builder(), rows, arm="frozen_menu_guarded", selection_policy="legacy_target_replace", menu_level="pid",
                               match_id="fixture", deaths=REPLAY.DeathIndex([], []))
    assert len(result) == 1 and result[0]["tick"] == 100
    assert result[0]["meta"]["frozen_value"]["fallback_reason"] == "no_feature_players"
    assert source == s.model_dump()
    assert result[0]["causal_liveness"]["target_known_death_tick"] is None


def test_actual_frozen_manifest_contract_accepts_capture_pending_input():
    manifest = {
        "kind": "frozen_causal_snapshot_ranking_inputs", "schema_version": 1,
        "status": "complete_inputs_native_capture_pending",
    }
    REPLAY.validate_manifest(manifest)


@pytest.mark.parametrize("key,value", [
    ("kind", "other"), ("kind", None),
    ("schema_version", 2), ("schema_version", "1"), ("schema_version", True),
    ("status", "completed"), ("status", "pending"), ("status", None),
])
def test_frozen_manifest_rejects_unknown_contract(key, value):
    manifest = {
        "kind": "frozen_causal_snapshot_ranking_inputs", "schema_version": 1,
        "status": "complete_inputs_native_capture_pending",
    }
    manifest[key] = value
    with pytest.raises(ValueError, match="kind/schema/status"):
        REPLAY.validate_manifest(manifest)


@pytest.mark.parametrize("players,expected_deviation", [
    (("P6", "P1"), True), (("P1", "P6"), False), ((), False),
])
def test_original_p0_target_deviation_is_explicit_and_countable(players, expected_deviation):
    raw = json.loads((REPO / "tests/fixtures/du-01_clutch_1v2.json").read_text())
    raw.pop("expected")
    s = GameState.model_validate(raw)
    record = ranking(s.tick, players=players, menu=["P1", "P6"])
    result = FrozenValueEngine({s.tick: record}, arm="frozen_menu_guarded", selection_policy="legacy_target_replace").decide(s)
    trace = result.meta["frozen_value"]
    assert trace["original_choice"]["target"] == "P1"
    assert trace["original_choice"]["unit"] == "global_clutch"
    assert trace["original_choice"]["p0"] is True
    assert trace["original_choice"]["clear_p0"] is True
    assert trace["learned_deviates_from_original_p0_target"] is expected_deviation
    assert trace["final_deviates_from_original_p0_target"] is expected_deviation
    row = REPLAY.decision_row(result)
    row["causal_liveness"] = {
        "target_live": True, "any_live_players": True, "corrected_sampled_alive": [],
    }
    summary = REPLAY.arm_summary([row], [REPLAY.decision_row(RuleBaselineEngine().decide(s))])
    assert summary["original_p0_choice_ticks"] == 1
    assert summary["learned_deviates_from_original_p0_target_ticks"] == int(expected_deviation)
    assert summary["final_deviates_from_original_p0_target_ticks"] == int(expected_deviation)
    assert summary["p0_semantic_quality_verified"] is False


def test_liveness_control_uses_rule_target_and_shared_causal_overlay(monkeypatch):
    raw = json.loads((REPO / "tests/fixtures/du-01_clutch_1v2.json").read_text())
    raw.pop("expected")
    raw.update(tick=100, t_sec=100 / 64, round=1, current_pov=None, story=None)
    source = GameState.model_validate(raw)

    class Builder:
        tick_rate = 64
        def at(self, tick):
            world = source.model_copy(deep=True)
            world.tick = tick
            world.t_sec = tick / 64
            return world

    monkeypatch.setattr(REPLAY, "build_tree_a", lambda world, **kwargs: {})
    rows = {tick: ranking(tick, players=("P6", "P1")) for tick in (100, 132)}
    deaths = REPLAY.DeathIndex([
        {"tick": 101, "event_name": "player_death", "user_name": "P1", "round": 1},
    ], [(0, 1)])
    control = REPLAY.replay_arm(Builder(), rows, arm="rule_liveness_control", menu_level="pid",
                                match_id="fixture", deaths=deaths)
    learned = REPLAY.replay_arm(Builder(), rows, arm="frozen_menu_guarded", selection_policy="legacy_target_replace", menu_level="pid",
                                match_id="fixture", deaths=deaths)
    assert control[0]["target_player_id"] == "P1"
    assert learned[0]["target_player_id"] == "P6"
    assert control[1]["input_pov"] == "P1"
    assert learned[1]["input_pov"] == "P6"
    assert control[1]["causal_liveness"]["corrected_sampled_alive"] == [
        {"player": "P1", "known_death_tick": 101, "sampled_alive": True, "corrected_alive": False}]
    assert control[1]["causal_liveness"] == learned[1]["causal_liveness"]
    assert all(row["engine"] == "rule_liveness_control" for row in control)
    assert all("frozen_value" not in row["meta"] for row in control)
    assert all(row["meta"]["liveness_control"]["target_replacement"] is False for row in control)
    assert source.player_by_id("P1").alive is True
    summary = REPLAY.arm_summary(control, control)
    assert summary["records"] == 2
    assert summary["death_overlay_ticks"] == 1
    assert summary["ranking_diagnostics_applicable"] is False
    assert summary["target_differs_from_baseline"] == 0


def test_liveness_control_does_not_consume_ranked_player_score(monkeypatch):
    s = state()
    s.current_pov = None

    class Builder:
        tick_rate = 64
        def at(self, tick):
            return s.model_copy(deep=True)

    monkeypatch.setattr(REPLAY, "build_tree_a", lambda world, **kwargs: {})
    rows = {100: ranking(100, players=("absent",))}
    result = REPLAY.replay_arm(Builder(), rows, arm="rule_liveness_control", menu_level="pid",
                               match_id="fixture", deaths=REPLAY.DeathIndex([], []))
    original = RuleBaselineEngine().decide(s.model_copy(deep=True))
    assert (result[0]["action"], result[0]["target_player_id"]) == (original.action, original.target_player_id)
    assert result[0]["desired_target"] == original.meta["final_action"]["desired_target"]


def test_p0_deviation_summary_preserves_original_unit_count():
    raw = json.loads((REPO / "tests/fixtures/du-01_clutch_1v2.json").read_text())
    raw.pop("expected")
    s = GameState.model_validate(raw)
    result = FrozenValueEngine({s.tick: ranking(s.tick)}, arm="frozen_menu_guarded", selection_policy="legacy_target_replace").decide(s)
    row = REPLAY.decision_row(result)
    row["causal_liveness"] = {
        "target_live": True, "any_live_players": True, "corrected_sampled_alive": [],
    }
    summary = REPLAY.arm_summary([row], [row])
    assert summary["original_p0_choices_by_unit"] == {"global_clutch": 1}
    assert summary["learned_p0_target_deviations_by_unit"] == {"global_clutch": 1}
    assert summary["final_p0_target_deviations_by_unit"] == {"global_clutch": 1}
