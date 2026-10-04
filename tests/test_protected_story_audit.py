"""Exact shadow-lock boundary, identity and source tests; no engine run."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("audit_protected_story", ROOT / "tools/visual-eval/audit_protected_story.py")
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)
from agentob.models import Player


def raw(kind, tick, user="A", attacker=None, *, source_row=1, rnd=1):
    return {"tick": tick, "round": rnd, "event_name": kind, "type": kind,
            "user_name": user, "attacker_name": attacker, "player_id": user,
            "weapon": "ak47", "source_row": source_row}


def state(events, *, tick=200, enemy_near=True, current_alive=True, forced=False):
    return audit.GameState(tick=tick, t_sec=tick / 64, round=1, current_pov="A",
        players=[Player(id="A", team="T", alive=current_alive, x=1, y=1, z=1),
                 Player(id="B", team="CT", x=501 if enemy_near else 1301, y=1, z=1)],
        recent_events=[audit.raw_record(e) for e in events if e["tick"] >= tick - 320],
        meta={"engagement_lock": True} if forced else {})


def run(events, **kwargs):
    return audit.audit_lock(state(events, **kwargs), events, observed_target="A", observed_score=.88,
                            observed_p0=True, observed_clear_p0=True)


def test_inclusive128_then_129_is_verified_expired():
    event = raw("weapon_fire", 72)
    result = run([event])
    assert result["classification"] == "normal_rule_hold"
    assert result["latest_qualifying_support"]["age_ticks"] == 128
    assert result["nominal_remaining_ticks"] == 0
    assert result["nominal_support_until_tick_inclusive"] == 200
    expired = run([event], tick=201)
    assert expired["classification"] == "verified_expiry_defect"
    assert expired["exact_lock_target_at_T"] is None
    assert expired["raw_support_events"] == []


def test_hurt_names_victim_not_attacker():
    current_hit = run([raw("player_hurt", 195, user="A", attacker="B")])
    assert current_hit["classification"] == "normal_rule_hold"
    assert current_hit["latest_qualifying_support"]["mechanism"] == "taken_hurt_with_near_enemy"
    dealt_damage = run([raw("player_hurt", 195, user="B", attacker="A")])
    assert dealt_damage["exact_lock_target_at_T"] is None
    assert dealt_damage["raw_support_events"] == []


def test_past_own_kill_does_not_require_near_enemy():
    result = run([raw("player_death", 180, user="B", attacker="A")], enemy_near=False)
    assert result["classification"] == "normal_rule_hold"
    assert result["latest_qualifying_support"]["mechanism"] == "own_past_kill"
    assert result["geometry"]["enemy_within_1200"] is False


def test_unrelated_death_does_not_refresh_protected_story():
    result = run([raw("weapon_fire", 70), raw("player_death", 199, user="C", attacker="B", source_row=2)])
    assert result["classification"] == "verified_expiry_defect"
    assert result["nominal_remaining_ticks"] is None
    assert result["last_related_raw_events_by_type"]["weapon_fire"]["tick"] == 70


def test_fire_requires_current_live_enemy_and_current_alive_pov():
    fire = raw("weapon_fire", 190)
    assert run([fire], enemy_near=False)["exact_lock_target_at_T"] is None
    dead = run([fire], current_alive=False)
    assert dead["exact_lock_target_at_T"] is None
    assert dead["classification"] == "verified_contract_defect"


def test_new_causal_event_refreshes_but_future_fire_does_not():
    events = [raw("weapon_fire", 80), raw("weapon_fire", 199, source_row=2), raw("weapon_fire", 201, source_row=3)]
    result = run(events)
    assert result["latest_qualifying_support"]["tick"] == 199
    assert result["nominal_remaining_ticks"] == 127
    assert all(e["tick"] <= 200 for e in result["raw_support_events"])
    assert all(e["tick"] <= 200 for e in result["last_related_raw_events_by_type"].values())


def test_candidate_valid_until_and_story_age_do_not_extend_lock():
    events = [raw("weapon_fire", 70)]
    snapshot = state(events)
    snapshot.story = audit.Story(story_id="cam:A", protagonist="A", started_tick=199)
    snapshot.meta["candidate_valid_until_tick"] = 1000
    result = audit.audit_lock(snapshot, events, observed_target="A", observed_score=.88, observed_p0=True, observed_clear_p0=True)
    assert result["classification"] == "verified_expiry_defect"


def test_forced_fixture_lock_is_not_visual_or_raw_evidence():
    result = run([], forced=True)
    assert result["exact_lock_target_at_T"] == "A"
    assert result["classification"] == "insufficient_evidence"
    assert result["quality_status"] == "unknown_visual_expression"
    assert result["policy_change_supported"] is False


def test_no_invented_round_filter_on_recent_contact():
    result = run([raw("weapon_fire", 195, rnd=0)])
    assert result["classification"] == "normal_rule_hold"
    assert result["latest_qualifying_support"]["cross_round_evidence"] is True


def test_original_choice_trace_invariants_are_verified():
    events = [raw("weapon_fire", 195)]
    result = audit.audit_lock(state(events), events, observed_target="B", observed_score=.7, observed_p0=True, observed_clear_p0=True)
    assert result["recorded_choice_invariants_valid"] is False
    assert result["classification"] == "verified_contract_defect"


def test_case_point_duplicates_are_preserved_without_claiming_independence():
    point = {"tick": 190, "in_action_predeath": True,
             "model_frozen_value": {"original_choice": {"unit": "engagement_lock"}},
             "participants": [{"qualified_before_protection": True, "protected_same_tick": True}]}
    diag = {"cases": [{"event_id": "match:200:B", "decision_points": [point]},
                      {"event_id": "match:201:C", "decision_points": [point]}]}
    occurrences = audit.select_occurrences(diag, expected=2)
    assert len(occurrences) == 2
    assert len({i["point"]["tick"] for i in occurrences}) == 1
    with pytest.raises(ValueError, match="expected 43"):
        audit.select_occurrences(diag)


def test_diagnosis_sha_mismatch_is_rejected_before_reading_raw_inputs(tmp_path):
    diag_path = tmp_path / "diagnosis.json"
    diag_path.write_text('{"status":"completed"}')
    source = audit.loss.fingerprint(diag_path)
    source["sha256"] = "0" * 64
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(json.dumps({"outputs": [source]}))
    # Only its fingerprint is read before the diagnosis integrity rejection.
    # Keep this unit test runnable without the ignored local replay artifacts.
    replay_path = tmp_path / "replay-manifest.json"
    replay_path.write_text("{}")
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        audit.load_and_audit(diag_path, manifest_path, replay_path)


@pytest.mark.skipif(not (ROOT / "data/derived/protected-story-audit-v1/audit.json").exists(), reason="local shadow audit unavailable")
def test_real_frozen43_occurrences_are40_normal_unique_points():
    result = json.loads((ROOT / "data/derived/protected-story-audit-v1/audit.json").read_text())
    assert result["counts"]["case_point_occurrences"] == 43
    assert result["counts"]["unique_decision_ticks"] == 40
    assert result["counts"]["classification_unique_ticks"] == {"normal_rule_hold": 40}
    assert result["counts"]["independent_samples"] is False
    assert result["policy_changed"] is False
    assert result["engine_replayed"] is False
    assert result["D_complete"] is False
    for source in result["sources"]:
        audit.loss.checked_file(source)
    parent_source = next(s for s in result["sources"] if s["path"].endswith("policy-loss-diagnosis-v1/diagnosis.json"))
    assert result["source_diagnosis_sha256"] == parent_source["sha256"]
    for point in result["points"]:
        assert point["snapshot_tick"] <= point["tick"]
        assert point["audit"]["exact_lock_target_at_T"] == point["input_pov"]
        assert 0 <= point["audit"]["latest_qualifying_support"]["age_ticks"] <= 128
        assert point["audit"]["nominal_remaining_ticks"] >= 0
        assert point["audit"]["quality_status"] == "unknown_visual_expression"
        assert all(event["tick"] <= point["tick"] for event in point["audit"]["raw_support_events"])
