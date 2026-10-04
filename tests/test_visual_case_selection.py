"""Guard posthoc diagnostic selection, causal camera inheritance, and role retention."""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import random
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "tools/visual-eval/build_algorithm_cases.py"
SPEC = importlib.util.spec_from_file_location("algorithm_visual_cases", MODULE_PATH)
cases = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(cases)


def candidate(tick, bucket="same_menu_gain", *, event="death-1", group="duel-1"):
    return {
        "candidate_id": f"t{tick}:{bucket}", "tick": tick, "match": "one-demo",
        "bucket": bucket, "status": "eligible", "rule_player": "A",
        "learned_pid_player": "B", "expansion_posthoc_effect": "loss",
        "anchor": {"event_key": event, "engagement_group": group},
    }


def test_same_death_at_multiple_prediction_T_is_selected_once():
    rows = [candidate(100), candidate(108), candidate(116)]
    selected, report = cases.select_cases(rows)
    assert [row["tick"] for row in selected] == [100]
    assert report["bucket_counts"]["same_menu_gain"] == 1
    assert rows[1]["skip_reason"] == "event_or_nearby_same_pair_engagement_already_selected"


def test_quota_shortfalls_are_preserved_without_fabrication():
    selected, report = cases.select_cases([candidate(100)], quota_per_bucket=3)
    assert len(selected) == 1
    assert report["selected_cases"] == 1
    assert report["bucket_shortfalls"] == {
        "same_menu_gain": 2, "same_menu_loss": 3, "same_pick": 3, "menu_expansion_change": 3,
    }


def test_nearby_hurt_and_death_for_same_unordered_pair_deduplicate():
    rounds = [{"round": 1, "freeze_end_tick": 0, "round_end_tick": 1000}]
    events = cases.normalize_events([
        {"tick": 110, "type": "player_hurt", "attacker_name": "A", "user_name": "B", "dmg_health": 20},
        {"tick": 150, "type": "player_death", "attacker_name": "B", "user_name": "A"},
        {"tick": 240, "type": "player_death", "attacker_name": "A", "user_name": "B"},
    ], rounds, near_ticks=64)
    assert events[0]["engagement_group"] == events[1]["engagement_group"]
    assert events[2]["engagement_group"] != events[0]["engagement_group"]
    selected, _ = cases.select_cases([
        candidate(100, event=events[0]["event_key"], group=events[0]["engagement_group"]),
        candidate(140, "same_menu_loss", event=events[1]["event_key"], group=events[1]["engagement_group"]),
    ], quota_per_bucket=1)
    assert len(selected) == 1


def test_rule_sequence_inherits_latest_preceding_record_without_using_future():
    decisions = cases.unique_ticks([
        {"tick": 80, "action": "SWITCH", "target_player_id": "A"},
        {"tick": 100, "action": "KEEP", "target_player_id": "A"},
        {"tick": 160, "action": "SWITCH", "target_player_id": "B"},
        {"tick": 200, "action": "SWITCH", "target_player_id": "C"},
    ])
    sequence = cases.rule_sequence(decisions, 150, 180)
    assert sequence["initial_camera_record"]["tick"] == 100
    assert sequence["initial_camera_record"]["target_player_id"] == "A"
    assert sequence["initial_camera_effective_from_tick"] == 150
    assert sequence["records_in_window"] == [{"tick": 160, "action": "SWITCH", "target_player_id": "B"}]
    with pytest.raises(ValueError, match="initial_camera_unknown"):
        cases.rule_sequence({160: decisions[160]}, 150, 180)


def test_same_fixed_POV_job_merges_but_keeps_all_roles_and_T_boundary():
    identity = {"name": "A", "steamid": "76561198000000001", "source_player_id": "A", "death_tick_in_window": 190}
    case = {
        "case_id": "c1", "bucket": "same_pick", "tick": 160, "rule_player": "A",
        "learned_pid_player": "A", "players": {"A": identity},
        "window": {"start_tick": 100, "end_tick": 300, "duration_seconds": 200 / 64},
        "rule_actual_sequence": {"initial_camera_record": {"tick": 80, "target_player_id": "A"}, "records_in_window": []},
    }
    jobs = cases.capture_jobs([case], 64)
    assert len(jobs) == 2
    fixed = jobs[0]
    assert len(fixed["roles"]) == 2
    assert {row["role"] for row in fixed["roles"]} == {"rule_fixed_at_T", "learned_fixed_same_pid"}
    assert {row["applies_from_tick"] for row in fixed["roles"]} == {160}
    assert all(row["pre_T_context_only"] for row in fixed["roles"])
    assert case["role_mapping"]["rule_fixed_at_T"] == case["role_mapping"]["learned_fixed_same_pid"]
    assert fixed["actual"] is None
    assert fixed["identity_until_death"]["death_tick_in_window"] == 190


def test_selection_is_reproducible_across_input_order_and_random_seeds():
    original = [
        candidate(120, event="e2", group="g2"), candidate(100, event="e1", group="g1"),
        candidate(140, "same_menu_loss", event="e3", group="g3"),
        candidate(160, "same_pick", event="e4", group="g4"),
        candidate(180, "menu_expansion_change", event="e5", group="g5"),
    ]
    sequences = []
    for seed in (0, 9, 321):
        rows = copy.deepcopy(original)
        random.Random(seed).shuffle(rows)
        selected, _ = cases.select_cases(rows, quota_per_bucket=1)
        sequences.append([row["candidate_id"] for row in selected])
    assert sequences[0] == sequences[1] == sequences[2]
    assert sequences[0][0] == "t100:same_menu_gain"


def test_death_is_preferred_over_earlier_hurt_inside_H1():
    rounds = [{"round": 1, "freeze_end_tick": 0, "round_end_tick": 1000}]
    events = cases.normalize_events([
        {"tick": 110, "type": "player_hurt", "attacker_name": "A", "user_name": "B", "dmg_health": 20},
        {"tick": 150, "type": "player_death", "attacker_name": "B", "user_name": "A"},
    ], rounds, 64)
    anchor = cases.anchor_for(events, 100, {"A"}, 1, 64)
    assert anchor["type"] == "player_death"
    assert anchor["tick"] == 150


def test_round_clipping_keeps_actual_duration_and_reason():
    window = cases.clip_window(100, {"freeze_end_tick": 80, "round_end_tick": 400}, 64)
    assert window["start_tick"] == 80
    assert window["end_tick"] == 400
    assert window["duration_seconds"] == 5
    assert window["clipping_reasons"] == ["start_clipped_to_round_freeze_end", "end_clipped_to_round_end"]


def prepare_fake_export(tmp_path):
    frozen, derived = tmp_path / "frozen", tmp_path / "derived"
    frozen.mkdir()
    derived.mkdir()
    demo = tmp_path / "same-demo.dem"
    demo.write_bytes(b"synthetic demo hash fixture")
    names = ["A", "B", "C"]
    ticks = [
        {"tick": tick, "round": 1, "name": name, "steamid": str(76561198000000001 + index),
         "player_id": name, "is_alive": True}
        for tick in range(0, 2001, 8) for index, name in enumerate(names)
    ]
    pq.write_table(pa.Table.from_pylist(ticks), derived / "ticks.parquet")
    events = [
        {"tick": 10, "type": "round_freeze_end"}, {"tick": 2000, "type": "round_end"},
        *[{"tick": tick + 30, "type": "player_hurt", "attacker_name": actor,
           "user_name": victim, "dmg_health": 20}
          for tick, actor, victim in [(100, "B", "C"), (500, "A", "C"), (900, "A", "C"), (1300, "C", "B")]],
    ]
    # Explicit column union ensures sparse freeze rows keep combat columns.
    pq.write_table(pa.table({key: [row.get(key) for row in events] for key in
                            ["tick", "type", "attacker_name", "user_name", "dmg_health"]}),
                   derived / "events.parquet")
    spec = [(100, "B", "B", {"A": 0, "B": 1, "C": 0}),
            (500, "B", "B", {"A": 1, "B": 0, "C": 0}),
            (900, "A", "A", {"A": 1, "B": 0, "C": 0}),
            (1300, "A", "C", {"A": 0, "B": 0, "C": 1})]
    decisions = tmp_path / "rule.jsonl"
    rules = [{"tick": 5, "action": "KEEP", "target_player_id": "A"}]
    rules += [{"tick": tick, "action": "KEEP", "target_player_id": "A"} for tick, *_ in spec]
    decisions.write_text("\n".join(json.dumps(row) for row in rules) + "\n")
    features = [{"match": "synthetic", "tick": tick, "player": name, "causal_feature": 1.0}
                for tick in [5, 100, 500, 900, 1300] for name in names]
    pq.write_table(pa.Table.from_pylist(features), frozen / "features.parquet")
    predictions = [{"match": "synthetic", "tick": 5, "status": "menu_unknown", "rule_target": "A"}]
    labels = [{"match": "synthetic", "tick": 5, "player": name, "y": 0.0} for name in names]
    for tick, pid, engine, ys in spec:
        ranking_names = [engine, pid, "A", "B", "C"]
        ranking_names = list(dict.fromkeys(ranking_names))
        ranking = [{"player": name, "score": 10.0 - index, "rank": index + 1}
                   for index, name in enumerate(ranking_names)]
        predictions.append({
            "match": "synthetic", "tick": tick, "status": "ok", "snapshot_tick": tick - tick % 8,
            "rule_target": "A", "rule_action": "KEEP", "menu_known": True,
            "menus": {"pid": ["A", "B"], "contact": ["A", "B"], "engine": names},
            "ranking": ranking, "top1": {"pid": pid, "engine": engine, "contact": pid, "all": engine},
        })
        labels += [{"match": "synthetic", "tick": tick, "player": name, "y": float(ys[name])} for name in names]
    (frozen / "predictions.jsonl").write_text("\n".join(json.dumps(row) for row in predictions) + "\n")
    pq.write_table(pa.Table.from_pylist(labels), frozen / "posthoc_labels.parquet")
    (frozen / "model.joblib").write_bytes(b"not loaded: frozen model hash fixture")
    manifest = {
        "schema_version": 1, "kind": "frozen_causal_snapshot_ranking_inputs",
        "status": "complete_inputs_native_capture_pending",
        "recipe": {"tick_rate": 64, "horizon_seconds": 1, "features": ["causal_feature"]},
        "target_inputs": {name: cases.fingerprint(path) for name, path in
                          {"decisions": decisions, "demo": demo, "ticks": derived / "ticks.parquet",
                           "events": derived / "events.parquet"}.items()},
        "outputs": {name: cases.fingerprint(frozen / name) for name in
                    ["features.parquet", "posthoc_labels.parquet", "predictions.jsonl", "model.joblib"]},
    }
    (frozen / "manifest.json").write_text(json.dumps(manifest))
    return argparse.Namespace(frozen=frozen, target_derived=derived, rule_decisions=decisions,
                              demo=demo, out=tmp_path / "cases", quota_per_bucket=1)


def test_synthetic_end_to_end_writes_only_input_ready_blank_capture_requests(tmp_path):
    args = prepare_fake_export(tmp_path)
    result = cases.build(args)
    queue = json.loads((args.out / "capture-queue.json").read_text())
    assert result["selection"]["bucket_counts"] == dict.fromkeys(cases.BUCKETS, 1)
    assert result["D_status"] == "D_incomplete"
    assert queue["execution_status"] == "native_not_run"
    assert all(job["actual"] is None for job in queue["jobs"])
    assert all(case["human_annotation"]["visual_rating"] is None for case in result["cases"])
    assert sum(case["bucket"] == "menu_expansion_change" for case in result["cases"]) == 1
    assert set(queue["sources"]) >= {"manifest", "model.joblib", "features.parquet", "predictions.jsonl",
                                    "posthoc_labels.parquet", "demo", "ticks", "events", "decisions"}
    assert len((args.out / "candidate-selection.jsonl").read_text().splitlines()) == 6
    with pytest.raises(ValueError, match="Output exists"):
        cases.build(args)


def test_changed_frozen_inputs_fail_before_creating_output(tmp_path):
    args = prepare_fake_export(tmp_path)
    (args.frozen / "model.joblib").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Frozen output changed"):
        cases.build(args)
    assert not args.out.exists()


def sparse_alive_identities(death_tick):
    ticks = [
        {"tick": 96, "round": 1, "name": "B", "steamid": "76561198000000002",
         "player_id": "B", "is_alive": True},
        {"tick": 1096, "round": 2, "name": "B", "steamid": "76561198000000002",
         "player_id": "B", "is_alive": True},
    ]
    rounds = [
        {"round": 1, "freeze_end_tick": 0, "round_end_tick": 1000},
        {"round": 2, "freeze_end_tick": 1080, "round_end_tick": 2000},
    ]
    # Include an unattributed death; combat-pair normalization would drop it.
    events = [{"tick": death_tick, "type": "player_death", "user_name": "B"}]
    return cases.Identities(ticks, events, rounds)


@pytest.mark.parametrize("death_tick", [99, 100])
def test_known_death_before_or_at_T_overrides_stale_alive_snapshot(death_tick):
    identities = sparse_alive_identities(death_tick)
    assert identities.snapshot("B", 100, 1)["is_alive"] is True
    with pytest.raises(ValueError, match="player_death_at_or_before_T"):
        identities.verify("B", 100, 1)
    life = identities.life_status("B", 100, 1)
    assert life["alive"] is False
    assert life["snapshot_alive"] is True
    assert life["known_death_tick"] == death_tick
    assert life["actual_known_dead"] is True


@pytest.mark.parametrize("capture_start", [100, 101])
def test_known_death_at_or_before_capture_start_overrides_snapshot(capture_start):
    identities = sparse_alive_identities(100)
    life = identities.life_status("B", capture_start, 1)
    assert life["alive"] is False
    assert life["actual_known_dead"] is True
    assert life["known_death_tick"] == 100


def test_death_after_T_keeps_target_and_exclusive_validity_until_death():
    identities = sparse_alive_identities(101)
    identity = identities.verify("B", 100, 1)
    assert identity["alive_at_T"] is True
    assert identity["known_death_tick_in_round"] == 101
    assert identity["identity_valid_from_tick"] == 100
    assert identity["identity_valid_until_death_tick_exclusive"] == 101
    assert identities.life_status("B", 100, 1)["actual_known_dead"] is False
    assert identities.life_status("B", 101, 1)["alive"] is False
    # A previous-round death does not invalidate a respawn in the next round.
    assert identities.verify("B", 1100, 2)["alive_at_T"] is True


def append_fixture_death(args, tick, victim="B"):
    path = args.target_derived / "events.parquet"
    rows = pq.read_table(path).to_pylist()
    rows.append({"tick": tick, "type": "player_death", "user_name": victim})
    keys = sorted({key for row in rows for key in row})
    pq.write_table(pa.table({key: [row.get(key) for row in rows] for key in keys}), path)
    manifest_path = args.frozen / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["target_inputs"]["events"] = cases.fingerprint(path)
    manifest_path.write_text(json.dumps(manifest))


@pytest.mark.parametrize("death_tick", [99, 100])
def test_candidate_rejects_known_dead_target_in_snapshot_gap(tmp_path, death_tick):
    args = prepare_fake_export(tmp_path)
    append_fixture_death(args, death_tick)
    result = cases.build(args)
    assert not any(row["tick"] == 100 for row in result["cases"])
    candidates = cases.read_jsonl(args.out / "candidate-selection.jsonl")
    rejected = next(row for row in candidates if row["tick"] == 100)
    assert rejected["status"] == "ineligible"
    assert rejected["skip_reason"] == "player_death_at_or_before_T"


def test_future_death_stays_input_ready_and_recorded_in_fixed_capture_job(tmp_path):
    args = prepare_fake_export(tmp_path)
    append_fixture_death(args, 101)
    result = cases.build(args)
    gain = next(row for row in result["cases"] if row["tick"] == 100)
    identity = gain["players"]["B"]
    assert identity["alive_at_T"] is True
    assert identity["death_tick_in_window"] == 101
    assert identity["identity_valid_until_death_tick_exclusive"] == 101
    queue = json.loads((args.out / "capture-queue.json").read_text())
    job = next(row for row in queue["jobs"] if row["job_id"] == gain["role_mapping"]["learned_fixed_same_pid"])
    assert job["identity_until_death"]["death_tick_in_window"] == 101
    assert job["roles"][0]["applies_from_tick"] == 100
    assert job["roles"][0]["post_T_valid_until_death_tick"] == 101
    assert job["actual"] is None


def test_rule_sequence_keeps_source_target_but_reports_known_dead_between_samples(tmp_path):
    args = prepare_fake_export(tmp_path)
    append_fixture_death(args, 499)
    rules = cases.read_jsonl(args.rule_decisions)
    rules[2]["target_player_id"] = "B"  # Real source tick 500 follows death 499.
    args.rule_decisions.write_text("\n".join(json.dumps(row) for row in rules) + "\n")
    predictions_path = args.frozen / "predictions.jsonl"
    predictions = cases.read_jsonl(predictions_path)
    next(row for row in predictions if row["tick"] == 500)["rule_target"] = "B"
    predictions_path.write_text("\n".join(json.dumps(row) for row in predictions) + "\n")
    manifest_path = args.frozen / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    manifest["target_inputs"]["decisions"] = cases.fingerprint(args.rule_decisions)
    manifest["outputs"]["predictions.jsonl"] = cases.fingerprint(predictions_path)
    manifest_path.write_text(json.dumps(manifest))
    result = cases.build(args)
    gain = next(row for row in result["cases"] if row["tick"] == 100)
    record = next(row for row in gain["rule_actual_sequence"]["records_in_window"] if row["tick"] == 500)
    assert record["action"] == "KEEP"
    assert record["target_player_id"] == "B"
    assert record["snapshot_alive_at_effective_tick"] is True
    assert record["alive_snapshot_tick"] == 496
    assert record["known_death_tick"] == 499
    assert record["actual_known_dead"] is True
    assert record["alive_at_effective_tick"] is False
