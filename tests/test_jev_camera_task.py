"""Contract and guard checks only; fake SDK answers prove no model benefit."""

import copy
from types import SimpleNamespace

import pytest

from agentob.engines.jev_camera_task import (
    QUESTION_ID, TaskContractError, apply_task_action, build_task_question, decode_task_answer,
)


@pytest.fixture
def payload():
    return {
        "tick": 400, "round": 4, "phase": "live", "current_player_id": "A",
        "world": {"players": [
            {"id": "A", "team": "CT", "alive": True, "hp": 100, "x": 1},
            {"id": "B", "team": "CT", "alive": True, "hp": 90, "x": 2},
            {"id": "C", "team": "T", "alive": False, "hp": 0, "x": 3},
        ], "bomb": {"planted": False}},
        "observed_events": [{"tick": 380, "type": "weapon_fire", "player_id": "B"}],
        "tasks": [{
            "task_id": "task_000", "kind": "defensive_context", "participants": ["A", "B"],
            "pov_options": ["B"], "evidence": [{"support_tick": 380, "type": "weapon_fire"}],
            "completion_signal": "观察接敌或等待依据失效", "unknowns": ["真实视线未知"],
        }],
        "camera_history": [{"start_tick": 200, "end_tick": 400, "player_id": "A"}],
        "current_task": None,
    }


def answer(code, sdk=False):
    if sdk:
        return SimpleNamespace(choices={QUESTION_ID: SimpleNamespace(choice=code)})
    return {"answers": {QUESTION_ID: {"choice": code}}}


def test_question_is_single_choice_and_fact_copy(payload):
    request = build_task_question(payload)
    assert list(request["questions"]) == [QUESTION_ID]
    q = request["questions"][QUESTION_ID]
    assert q["type"] == "choice"
    assert set(q["criteria"]) == {"KEEP", "ABSTAIN", "task_0::pov_0"}
    assert "未知" in q["instructions"]
    assert "score" not in q and "noul" not in q
    assert request["state"] == payload
    request["state"]["world"]["players"][0]["hp"] = 1
    assert payload["world"]["players"][0]["hp"] == 100


@pytest.mark.parametrize("sdk", [True, False])
def test_sdk_answer_and_unknown_abstention(payload, sdk):
    result = decode_task_answer(answer("ABSTAIN", sdk), payload)
    assert result["kind"] == "abstain" and result["target"] is None
    executed = apply_task_action(result, "A", ["A", "B"], 390, 400)
    assert executed["final_action"] == "KEEP"
    assert executed["guard_reason"] == "model_abstained"


def test_new_story_reachable_with_same_source_facts(payload):
    original = copy.deepcopy(payload)
    changed = copy.deepcopy(payload)
    changed["tasks"][0]["kind"] = "continue_support_handoff"
    assert build_task_question(original)["questions"] != build_task_question(changed)["questions"]
    decoded = decode_task_answer(answer("task_0::pov_0"), changed)
    result = apply_task_action(decoded, "A", ["A", "B"], 200, 400)
    assert result["final_action"] == "SWITCH" and result["target_player_id"] == "B"
    assert result["task_id"] == "task_000"


def test_legal_keep(payload):
    decoded = decode_task_answer(answer("KEEP"), payload)
    assert decoded["target_player_id"] == "A"
    result = apply_task_action(decoded, "A", ["A", "B"], 400, 400)
    assert result["final_action"] == "KEEP"


@pytest.mark.parametrize("response", [{}, {"choices": {}}, answer("B"), answer("task_8::pov_0"),
                                      answer(None), {"choices": {QUESTION_ID: {"probabilities": {"KEEP": 1}}}}])
def test_invalid_model_answers_are_errors(payload, response):
    with pytest.raises(TaskContractError):
        decode_task_answer(response, payload)


@pytest.mark.parametrize("section,field", [("observed_events", "tick"), ("evidence", "support_tick"),
                                            ("evidence", "observed_at_tick"), ("camera_history", "end_tick")])
def test_recursive_future_injection(payload, section, field):
    if section == "evidence":
        payload["tasks"][0][section][0][field] = 401
    else:
        payload[section][0][field] = 401
    with pytest.raises(TaskContractError, match="future fact"):
        build_task_question(payload)


@pytest.mark.parametrize("key", ["score", "rule_score", "priority", "expression", "probability",
                                 "rank", "posthoc_labels", "post_hoc", "reference_answer"])
def test_recursive_rule_answer_injection(payload, key):
    payload["tasks"][0]["evidence"][0][key] = 0.8
    with pytest.raises(TaskContractError, match="judgment field"):
        build_task_question(payload)


def test_textual_planned_completion_allowed(payload):
    payload["tasks"][0]["completion_signal"] = "后续等待2秒后接敌或撤离，不宣称已经发生"
    build_task_question(payload)


def test_no_internal_or_expected_fields_in_state(payload):
    payload["expected"] = "task_0::pov_0"
    with pytest.raises(TaskContractError, match="whitelist"):
        build_task_question(payload)


def test_dead_or_unknown_pov_is_not_offered(payload):
    payload["tasks"][0]["participants"].append("C")
    payload["tasks"][0]["pov_options"] = ["C"]
    with pytest.raises(TaskContractError, match="alive participant"):
        build_task_question(payload)
    payload["tasks"][0]["pov_options"] = ["unknown"]
    with pytest.raises(TaskContractError):
        build_task_question(payload)


def test_two_second_experimental_dwell(payload):
    decoded = decode_task_answer(answer("task_0::pov_0"), payload)
    held = apply_task_action(decoded, "A", ["A", "B"], 300, 400)
    assert held["final_action"] == "KEEP" and held["guard_reason"] == "minimum_dwell"
    assert held["suggested_action"] == decoded and held["task_id"] is None
    switched = apply_task_action(decoded, "A", ["A", "B"], 272, 400)
    assert switched["final_action"] == "SWITCH" and switched["last_switch_tick"] == 400


def test_dead_current_immediate_recovery_and_target_death(payload):
    decoded = decode_task_answer(answer("task_0::pov_0"), payload)
    recovered = apply_task_action(decoded, "A", ["B"], 399, 400)
    assert recovered["target_player_id"] == "B"
    assert recovered["guard_reason"] == "invalid_current_recovery"
    unavailable = apply_task_action(decoded, "A", ["A"], 200, 400)
    assert unavailable["final_action"] == "KEEP"
    assert unavailable["guard_reason"] == "suggested_target_unavailable"


def test_abstain_recovery_is_explicit_not_model_choice(payload):
    decoded = decode_task_answer(answer("ABSTAIN"), payload)
    recovered = apply_task_action(decoded, None, ["B", "A"], 399, 400)
    assert recovered["target_player_id"] == "B" and recovered["suggested_action"]["target"] is None
    with pytest.raises(TaskContractError, match="no alive target"):
        apply_task_action(decoded, None, [], None, 400)


def test_dead_current_removes_keep_from_menu(payload):
    payload["current_player_id"] = "C"
    assert "KEEP" not in build_task_question(payload)["actions"]
    with pytest.raises(TaskContractError):
        decode_task_answer(answer("KEEP"), payload)


def test_neutral_task_ids(payload):
    payload["tasks"][0]["task_id"] = "reference_winner"
    with pytest.raises(TaskContractError, match="neutral"):
        build_task_question(payload)


def test_future_camera_state_and_no_arbitrary_kind(payload):
    decoded = decode_task_answer(answer("ABSTAIN"), payload)
    with pytest.raises(TaskContractError, match="future switch"):
        apply_task_action(decoded, "A", ["A"], 401, 400)
    with pytest.raises(TaskContractError, match="unknown action"):
        apply_task_action({"kind": "free_pick", "target_player_id": "A"}, "A", ["A"], None, 400)
