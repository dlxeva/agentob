"""Boundary and provenance tests; no re-training or full-engine execution."""
from __future__ import annotations

import copy
import importlib.util
import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("diagnose_policy_losses", ROOT / "tools/visual-eval/diagnose_policy_losses.py")
diagnosis = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(diagnosis)


def raw_index():
    ticks = [{"tick": tick, "round": rnd, "name": player, "is_alive": live}
             for tick, rnd in ((64, 1), (96, 1), (104, 1), (200, 2))
             for player in ("A", "B", "X")
             for live in (False if player == "B" and tick == 104 else True,)]
    events = [{"event_name": "player_death", "tick": 100, "round": 1,
               "user_name": "B", "attacker_name": "A"}]
    return diagnosis.AliveIndex(ticks, events)


def candidate(primary="A", options=("A", "B"), priority="P1", valid_from=64, valid_until=128, expression=0.3):
    return diagnosis.GeneratedCandidate(type="initiative", player_id=primary, participants=["A", "B", "X"],
        area="mid_round", evidence=["causal evidence"], valid_from_tick=valid_from, valid_until_tick=valid_until,
        score=0.68, extra={"reason_codes": ["INITIATIVE"]}, decision_unit="initiative", priority=priority,
        probability=0.55, impact=0.4, clear_p0=False,
        pov_options=[diagnosis.PovOption(player_id=p, expression=expression, features={"hp": 1.0}, evidence=["explicit POV"]) for p in options])


def row_fixture(tick=90, protected=False, final="X", generated=None, line=1):
    generated = [candidate()] if generated is None else generated
    menus = diagnosis.own_menus(generated, "X")
    original = {"target": "X", "desired": "X", "unit": "initiative", "p0": protected,
                "clear_p0": False, "contact_override": False}
    desired = "X" if protected else "A"
    blocked = [] if desired == final else ["SWITCH_COST", "MIN_DWELL"]
    return {"tick": tick, "round": 1, "source_line": line, "action": "KEEP" if final == "X" else "SWITCH",
            "input_pov": "X", "input_story": None, "desired_target": desired, "target_player_id": final,
            "winning_unit": "initiative", "blocked_by": blocked, "reason_codes": ["INITIATIVE"],
            "causal_liveness": {"target_live": True, "target_known_death_tick": None},
            "meta": {"generated_candidates": [c.as_dict() for c in generated],
                     "editorial": {"winning_unit": "initiative"},
                     "suggested_action": {"action": "SWITCH", "target": desired},
                     "final_action": {"action": "KEEP" if final == "X" else "SWITCH", "target": final, "desired_target": desired, "blocked_by": blocked},
                     "switch_guard": {"min_dwell_ticks": 192, "ping_pong_window_ticks": 128},
                     "frozen_value": {"arm": diagnosis.MODEL_ARM, "menu_level": "engine", "selection_policy": "event_preserving",
                                      "own_menus": menus, "selected_menu": menus["engine"], "menu_known": bool(generated),
                                      "reference_menus": menus, "reference_menu_known": bool(generated),
                                      "original_choice": original, "heuristic_choice_score": 0.68,
                                      "p0_protected": protected, "proposal_target": "A", "learned_selected": None if protected else "A",
                                      "rejected_unsupported_ordinary_players": []}}}


def record_fixture(row):
    return {"tick": row["tick"], "source_line": row["source_line"], "snapshot_tick": min(row["tick"], 96), "status": "ok",
            "menus": row["meta"]["frozen_value"]["reference_menus"], "menu_known": True,
            "ranking": [{"player": p, "score": score, "rank": rank} for rank, (p, score) in enumerate((("A", .9), ("B", .8), ("X", .7)), 1)]}


def point_evidence(row, features=None):
    features = {(row["tick"], p): {"hp": 100.0} for p in ("A", "B", "X")} if features is None else features
    return diagnosis.decision_evidence(row, copy.deepcopy(row), record_fixture(row), features, raw_index(), ["A", "B"])


def csv_row(arm, victim="B", state="miss", peak=100, start=85):
    row = {"arm": arm, "event_id": diagnosis.event_id("match", peak, victim), "match": "match",
           "killer": "A", "victim": victim, "peak_tick": str(peak), "event_tick": str(peak),
           "event_start_tick": str(start), "start_source": "weapon_fire", "state": state,
           "in_coverage": "True", "visual_visibility_verified": "False",
           "participant_one_tick_before_peak": "False", "participant_ticks_during_action": "5"}
    row.update({"state_" + key: str(key == state) for key in ("predict", "pass_by", "react", "miss")})
    return row


def evaluation_summary(rows):
    arms = {}
    for arm in (diagnosis.MODEL_ARM, diagnosis.RULE_ARM):
        selected = [r for r in rows if r["arm"] == arm]
        counts = Counter(r["state"] for r in selected)
        arms[arm] = {"n_events": len(selected), "state_counts": {key: counts[key] for key in ("predict", "pass_by", "react", "miss")}}
    return {"arms": arms, "covered_event_count": len(rows) // 2}


def test_known_death_is_exclusive_alive_boundary_even_with_stale_sample():
    alive = raw_index()
    assert alive.status("B", 99, 1)["alive"] is True
    assert alive.status("B", 100, 1) == {"snapshot_tick": 96, "sampled_alive": True, "known_death_tick": 100,
        "alive": False, "status": "dead", "boundary": "all raw deaths <=T; no sub-tick event ordering; same round"}
    assert alive.status("B", 200, 2)["alive"] is True
    assert alive.status("B", 200, 2)["known_death_tick"] is None


@pytest.mark.parametrize("killer", [None, "B"])
def test_world_and_self_deaths_also_overlay(killer):
    ticks = [{"tick": 96, "round": 1, "name": "B", "is_alive": True}]
    alive = diagnosis.AliveIndex(ticks, [{"tick": 100, "round": 1, "event_name": "player_death", "user_name": "B", "attacker_name": killer}])
    assert alive.status("B", 100, 1)["alive"] is False


def test_ordinary_support_and_protection_are_observed_on_the_same_tick():
    point = point_evidence(row_fixture(protected=True))
    party = {p["player"]: p for p in point["participants"]}
    assert party["B"]["ordinary_supported"] is True
    assert party["B"]["ordinary_binding"]["score_source"] == "target_pov_expression"
    assert party["B"]["qualified_before_protection"] is True
    assert party["B"]["protected_same_tick"] is True
    assert party["B"]["replacement_allowed_by_protection"] is False
    assert point["model_frozen_value"]["learned_selected"] is None
    assert diagnosis.flags([point])["qualified_protected_same_tick_seen"] is True


def test_participant_list_does_not_supply_ordinary_pov():
    row = row_fixture(generated=[candidate(options=())])
    party = {p["player"]: p for p in point_evidence(row)["participants"]}
    assert party["B"]["ordinary_supported"] is False
    assert party["B"]["qualified_before_protection"] is False


@pytest.mark.parametrize("tick", [63, 129])
def test_ordinary_validity_is_current_not_window_membership(tick):
    base = diagnosis._Choice("X", .68, [], "initiative", False, False)
    assert diagnosis.ordinary_choice(SimpleNamespace(tick=tick), [candidate()], "B", base) is None


def test_death_tick_support_does_not_make_dead_victim_qualified():
    row = row_fixture(tick=100)
    point = point_evidence(row, {(100, "A"): {"hp": 100.0}})
    party = {p["player"]: p for p in point["participants"]}
    assert party["B"]["ordinary_supported"] is True
    assert party["B"]["feature_status"] == "missing"
    assert party["B"]["liveness"]["known_death_tick"] == 100
    assert party["B"]["qualified_before_protection"] is False


def test_missing_feature_is_unknown_not_ordinary_unsupported():
    row = row_fixture()
    point = point_evidence(row, {(90, "A"): {"hp": 100.0}})
    party = {p["player"]: p for p in point["participants"]}
    assert party["B"]["ordinary_supported"] is True
    assert party["B"]["feature_status"] == "missing"
    assert party["B"]["qualified_before_protection"] is None


def test_unknown_menu_is_unknown_not_false():
    row = row_fixture()
    row["meta"]["frozen_value"]["menu_known"] = False
    generated = diagnosis.generated_candidates(row)
    evidence = diagnosis.player_evidence("B", row, record_fixture(row), {(90, "B"): {"hp": 100.0}}, raw_index(), generated, diagnosis.base_choice(row))
    assert evidence["menu_membership"] is None
    assert evidence["ordinary_supported"] is True
    assert evidence["qualified_before_protection"] is None


def test_nonfinite_feature_is_explicit_unknown():
    row = row_fixture()
    evidence = diagnosis.player_evidence("B", row, record_fixture(row), {(90, "B"): {"hp": float("nan")}}, raw_index(), diagnosis.generated_candidates(row), diagnosis.base_choice(row))
    assert evidence["feature_status"] == "nonfinite"
    assert evidence["qualified_before_protection"] is None


def test_source_fingerprint_must_match_bytes_and_sha(tmp_path):
    path = tmp_path / "source.json"
    path.write_text('{"frozen":true}')
    source = diagnosis.fingerprint(path)
    assert diagnosis.checked_file(source) == path
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        diagnosis.checked_file(dict(source, sha256="0" * 64))
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        diagnosis.checked_file(dict(source, bytes=source["bytes"] + 1))
    path.write_text('{"frozen":false}')
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        diagnosis.checked_file(source)


def test_carry_in_is_strict_prior_and_no_future_backfill():
    rows = [row_fixture(tick=80, final="A", line=1), row_fixture(tick=90, line=2)]
    assert diagnosis.carry_in(rows, 85, 1, ["A", "B"], raw_index())["source_decision_tick"] == 80
    assert diagnosis.carry_in(rows, 90, 1, ["A", "B"], raw_index())["target"] == "A"
    assert diagnosis.carry_in(rows, 75, 1, ["A", "B"], raw_index())["target"] is None
    assert diagnosis.carry_in(rows, 201, 2, ["A", "B"], raw_index())["target"] is None
    intervals = diagnosis.camera_intervals(rows, 85, 100, 1, ["A", "B"])
    assert intervals["participant_ticks"] == 5
    assert intervals["intervals"][0] == {"start": 85, "end_exclusive": 90, "target": "A", "participant": True, "source_line": 1}
    assert diagnosis.camera_intervals(rows, 75, 85, 1, ["A", "B"])["unknown_ticks"] == 5


def test_actual_action_search_death_and_carry_have_separate_evidence():
    model = [row_fixture(tick=t, final="A" if t == 80 else "X", line=i) for i, t in enumerate((80, 90, 100), 1)]
    rule = copy.deepcopy(model)
    ranks = {r["tick"]: record_fixture(r) for r in model}
    features = {(r["tick"], p): {"hp": 100.0} for r in model for p in ("A", "B", "X")}
    event = {"event_id": "match:100:B", "peak_tick": 100, "event_start_tick": 85, "killer": "A", "victim": "B",
             "start_source": "weapon_fire", "rule_state": "miss", "model_state": "miss",
             "model": csv_row(diagnosis.MODEL_ARM), "rule": csv_row(diagnosis.RULE_ARM)}
    case = diagnosis.diagnose_case(event, model, rule, ranks, features, raw_index(), 16)
    assert case["search_window"]["requested_start"] == 84
    assert case["action_window"]["start_inclusive"] == 85
    assert case["search_window"]["decision_count"] == 1
    assert case["action_window"]["decision_count"] == 1
    assert [p["tick"] for p in case["decision_points"] if p["at_death_tick"]] == [100]
    assert case["carry_in"]["action"]["model"]["participant"] is True
    assert case["camera_membership_intervals"]["action"]["model"]["participant_ticks"] == 5
    assert case["flags"]["action_predeath"]["final_participant_seen"] is False
    assert "?tick=100&round=1" in case["player_link"]
    assert "#" not in case["player_link"]


def test_zero_length_action_has_no_predeath_action_rows():
    model = [row_fixture(tick=90, line=1), row_fixture(tick=100, line=2)]
    event = {"event_id": "match:100:B", "peak_tick": 100, "event_start_tick": 100, "killer": "A", "victim": "B",
             "start_source": "weapon_fire", "rule_state": "miss", "model_state": "miss",
             "model": dict(csv_row(diagnosis.MODEL_ARM, start=100), participant_ticks_during_action="0"),
             "rule": dict(csv_row(diagnosis.RULE_ARM, start=100), participant_ticks_during_action="0")}
    case = diagnosis.diagnose_case(event, model, copy.deepcopy(model), {r["tick"]: record_fixture(r) for r in model},
                                   {(r["tick"], p): {"hp": 100.0} for r in model for p in ("A", "B", "X")}, raw_index(), 16)
    assert case["action_window"]["decision_count"] == 0
    assert case["flags"]["action_predeath"]["ordinary_support_seen"] is False
    assert case["flags"]["death_tick"]["ordinary_support_seen"] is True


def test_multikill_ids_and_paired_predict_changes_are_preserved():
    rows = [csv_row(diagnosis.RULE_ARM, "B", "miss"), csv_row(diagnosis.MODEL_ARM, "B", "pass_by"),
            csv_row(diagnosis.RULE_ARM, "X", "pass_by"), csv_row(diagnosis.MODEL_ARM, "X", "miss"),
            csv_row(diagnosis.RULE_ARM, "Y", "react", peak=110), csv_row(diagnosis.MODEL_ARM, "Y", "predict", peak=110)]
    events = diagnosis.paired_events(rows, evaluation_summary(rows))
    assert {e["event_id"] for e in events if e["peak_tick"] == 100} == {"match:100:B", "match:100:X"}
    comparison = diagnosis.compare_event_sets(events)
    assert comparison["rule_only_miss"] == ["match:100:B"]
    assert comparison["model_only_miss"] == ["match:100:X"]
    assert comparison["predict_gained"] == ["match:110:Y"]
    assert comparison["predict_lost"] == []


def test_duplicate_event_identity_and_mismatched_state_are_rejected():
    rows = [csv_row(diagnosis.RULE_ARM), csv_row(diagnosis.MODEL_ARM)]
    with pytest.raises(ValueError, match="duplicate event"):
        diagnosis.paired_events(rows + [rows[-1]], evaluation_summary(rows + [rows[-1]]))
    rows[-1]["state_predict"] = "True"
    with pytest.raises(ValueError, match="state flag mismatch"):
        diagnosis.paired_events(rows, evaluation_summary(rows))


def test_candidate_schema_and_stored_selection_cannot_be_guessed():
    row = row_fixture()
    del row["meta"]["generated_candidates"][0]["priority"]
    with pytest.raises(ValueError, match="candidate schema"):
        diagnosis.generated_candidates(row)
    row = row_fixture()
    row["meta"]["frozen_value"]["learned_selected"] = "B"
    with pytest.raises(ValueError, match="selection does not reproduce"):
        point_evidence(row)


def test_original_rule_target_retention_does_not_require_ordinary_binding():
    row = row_fixture()
    trace = row["meta"]["frozen_value"]
    record = record_fixture(row)
    record["ranking"] = [{"player": "X", "score": .9, "rank": 1}, {"player": "A", "score": .8, "rank": 2}]
    trace["proposal_target"] = trace["learned_selected"] = "X"
    generated = diagnosis.generated_candidates(row)
    diagnosis.verify_selection(row, record, raw_index(), generated, diagnosis.base_choice(row))
    evidence = diagnosis.player_evidence("X", row, record, {(90, "X"): {"hp": 100.0}}, raw_index(), generated, diagnosis.base_choice(row))
    assert evidence["ordinary_supported"] is False
    assert evidence["original_rule_target_retained"] is True
    assert evidence["qualified_before_protection"] is True


@pytest.mark.skipif(not (ROOT / "data/derived/policy-loss-diagnosis-v1/diagnosis.json").exists(), reason="local frozen diagnostic output unavailable")
def test_frozen_real_inputs_reproduce_every_case_and_verified_sources():
    archived = json.loads((ROOT / "data/derived/policy-loss-diagnosis-v1/diagnosis.json").read_text())
    # Reproduce the analytical result from frozen inputs. The historical report
    # also fingerprints its then-current UI template for navigation; editing
    # presentation later must not require overwriting that archival evidence.
    inputs = diagnosis.load_inputs(ROOT / "data/derived/continuous-frozen-policy-v3-p0-engine/manifest.json",
                                   ROOT / "data/derived/player-comparison-v0/comparison.json")
    result = diagnosis.diagnose(inputs, 37)
    assert result["cases"] == archived["cases"]
    assert result["all_event_comparisons"] == archived["all_event_comparisons"]
    assert len(result["cases"]) == 37
    assert len({case["event_id"] for case in result["cases"]}) == 37
    assert len(result["all_event_comparisons"]) == 146
    assert len(result["event_comparison"]["shared_miss"]) == 36
    assert result["event_comparison"]["predict_net"] == 2
    assert result["D_complete"] is False
    for source in result["sources"]:
        diagnosis.checked_file(source)
    for case in result["cases"]:
        for point in case["decision_points"]:
            assert point["feature_snapshot_tick"] is None or point["feature_snapshot_tick"] <= point["tick"]
            assert not (point["at_death_tick"] and point["in_action_predeath"])
            for party in point["participants"]:
                death = party["liveness"]["known_death_tick"]
                assert death is None or death <= point["tick"]
