"""Stage 0 Decision Unit tests — fixtures, no .dem required."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentob.engines.passthrough import PassthroughEngine
from agentob.engines.rule_baseline import RuleBaselineEngine
from agentob.models import GameState

FIXTURES = Path(__file__).parent / "fixtures"

# Core DUs required for MVP acceptance
CORE_DUS = [
    "du-01_clutch_1v2.json",
    "du-02_site_anchor.json",
    "du-03_early_t_bias.json",
    "du-04_execute_handoff.json",
    "du-08_switch_cost.json",
    "du-10_defuse_hero.json",
]


def _load(name: str) -> tuple[GameState, dict]:
    raw = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    expected = raw.pop("expected", {})
    return GameState.model_validate(raw), expected


@pytest.mark.parametrize("fixture_name", CORE_DUS, ids=lambda n: n.split("_")[0])
def test_rule_baseline_core_dus(fixture_name: str):
    state, expected = _load(fixture_name)
    engine = RuleBaselineEngine()
    engine.reset()
    decision = engine.decide(state)

    assert decision.action == expected["action"], (
        f"{fixture_name}: action {decision.action} != {expected['action']}; "
        f"reasons={decision.reason_codes}"
    )
    assert decision.target_player_id == expected["target_player_id"], (
        f"{fixture_name}: target {decision.target_player_id} != {expected['target_player_id']}; "
        f"reasons={decision.reason_codes}"
    )
    # Soft assert: expected reason codes should appear
    for code in expected.get("reason_codes", []):
        assert code in decision.reason_codes, (
            f"{fixture_name}: missing reason {code} in {decision.reason_codes}"
        )


def test_passthrough_keeps_current():
    state, _ = _load("du-01_clutch_1v2.json")
    engine = PassthroughEngine()
    d = engine.decide(state)
    assert d.action == "KEEP"
    assert d.target_player_id == state.current_pov


def test_clutch_keep_when_already_on_lone():
    state, _ = _load("du-01_clutch_1v2.json")
    state.current_pov = "P1"
    engine = RuleBaselineEngine()
    engine.reset()
    d = engine.decide(state)
    assert d.action == "KEEP"
    assert d.target_player_id == "P1"


def test_rule_baseline_leaves_dead_pov_despite_min_dwell():
    state, _ = _load("du-08_switch_cost.json")
    current = state.player_by_id("P1")
    assert current is not None
    current.alive = False
    engine = RuleBaselineEngine()
    engine.reset()
    decision = engine.decide(state)
    assert decision.action == "SWITCH"
    assert decision.target_player_id != "P1"
    assert "DEAD_POV" in decision.reason_codes
    assert "MIN_DWELL" not in decision.reason_codes
    assert decision.meta["switch_guard"]["version"] == "v0"
    assert decision.meta["switch_guard"]["min_dwell_ticks"] == 192


def test_rule_logs_suggested_action_before_guards():
    state, _ = _load("du-08_switch_cost.json")
    decision = RuleBaselineEngine().decide(state)
    assert decision.action == "KEEP"
    assert decision.target_player_id == "P1"
    assert decision.meta["suggested_action"] == {"action": "SWITCH", "target": "P6"}
    assert decision.meta["final_action"]["action"] == "KEEP"
    assert decision.meta["final_action"]["target"] == "P1"
    assert decision.meta["final_action"]["desired_target"] == "P6"
    assert "MIN_DWELL" in decision.meta["final_action"]["blocked_by"]


def test_rule_baseline_records_generated_clutch_candidate():
    state, _ = _load("du-01_clutch_1v2.json")
    engine = RuleBaselineEngine()
    decision = engine.decide(state)
    kinds = {item["type"] for item in decision.meta["generated_candidates"]}
    assert "clutch" in kinds
    assert any(ev.type == "clutch" for ev in decision.candidate_events)


def test_all_fixture_files_parse():
    files = sorted(FIXTURES.glob("du-*.json"))
    assert len(files) >= 6
    for path in files:
        state, expected = _load(path.name)
        assert state.tick >= 0
        assert "action" in expected
        assert "target_player_id" in expected
