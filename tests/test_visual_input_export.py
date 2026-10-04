from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import polars as pl
import pytest
from sklearn.dummy import DummyRegressor
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "visual_input_export", REPO / "tools/visual-eval/export_algorithm_inputs.py"
)
exporter = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(exporter)


def make_match(path: Path, *, changed_future: bool = False, target: str = "A") -> Path:
    path.mkdir(parents=True)
    ticks = []
    for tick in (0, 32, 64, 128, 256):
        for i, name in enumerate(("A", "B", "C")):
            future = changed_future and 64 < tick < 256
            ticks.append({
                "tick": tick, "name": name, "X": float(i * 240 + tick + (7000 if future else 0)),
                "Y": float(i * 50), "is_alive": tick < 256,
                "team_name": "T" if name == "A" else "CT", "health": 100 if not future else 7,
                "armor_value": 100, "yaw": float(i * 25),
            })
    pl.DataFrame(ticks).write_parquet(path / "ticks.parquet")
    events = [
        {"tick": 0, "event_name": "round_start", "attacker_name": None, "user_name": None, "weapon": None},
        {"tick": 16, "event_name": "weapon_fire", "attacker_name": None, "user_name": "A", "weapon": "weapon_ak47"},
        {"tick": 20, "event_name": "player_hurt", "attacker_name": "A", "user_name": "B", "weapon": None},
    ]
    if not changed_future:
        events.append({"tick": 80, "event_name": "player_death", "attacker_name": "A", "user_name": "B", "weapon": None})
    else:
        events.append({"tick": 81, "event_name": "weapon_fire", "attacker_name": None, "user_name": "C", "weapon": "weapon_awp"})
    pl.DataFrame(events).write_parquet(path / "events.parquet")
    decisions = path / "ab-povopt" / "decisions_baseline.jsonl"
    decisions.parent.mkdir()
    rows = [{
        "tick": tick, "action": "SWITCH" if tick == 64 else "KEEP", "target_player_id": target,
        "candidates": [{"player_id": "A", "participants": ["A", "B"],
                        "pov_options": [{"player_id": "A"}, {"player_id": "B"}]}],
        "all_candidates": [{"player_id": "C", "pov_options": [{"player_id": "C"}]}],
    } for tick in (64, 192, 256)]
    decisions.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return decisions


def constant_model():
    return DummyRegressor(strategy="constant", constant=0.25).fit(
        np.zeros((2, len(exporter.FEATURES))), np.zeros(2)
    )


def test_future_ticks_and_events_do_not_change_causal_features_or_scores(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    a_log = make_match(first)
    b_log = make_match(second, changed_future=True)
    a = exporter.MatchView(first, a_log)
    b = exporter.MatchView(second, b_log)
    fa = exporter.causal_feature_rows(a, 64, "match")
    fb = exporter.causal_feature_rows(b, 64, "match")
    assert fa == fb
    model = constant_model()
    np.testing.assert_array_equal(
        exporter.predict_feature_rows(model, fa), exporter.predict_feature_rows(model, fb)
    )
    # Future modifications really changed the posthoc answers.
    assert a.oracle_value(64, "A", 1) != b.oracle_value(64, "A", 1)


def test_inference_keeps_zero_signal_and_empty_timestamps_without_oracle_access(tmp_path, monkeypatch):
    decisions = make_match(tmp_path / "match")
    view = exporter.MatchView(decisions.parent.parent, decisions)
    records = exporter.read_decision_records(decisions)
    def forbidden(*args):
        raise AssertionError("Target inference read future labels")
    monkeypatch.setattr(view, "oracle_value", forbidden)
    features, predictions, timestamps = exporter.infer_target(view, records, constant_model(), "match")
    assert [r["tick"] for r in timestamps] == [64, 192, 256]
    assert timestamps[1]["status"] == "ok"  # Zero future signal did not suppress inference.
    assert timestamps[2]["status"] == "no_feature_players"
    assert timestamps[2]["ranking"] == []
    assert timestamps[2]["top1"]["all"] is None
    assert {r["tick"] for r in features} == {64, 192}
    assert len(predictions) == len(features)
    assert set(features[0]) == set(exporter.KEYS + exporter.FEATURES)
    assert "y" not in timestamps[0] and "has_signal" not in timestamps[0]


def test_training_matches_existing_build_and_retains_zero_signal(tmp_path):
    decisions = make_match(tmp_path / "match")
    view = exporter.MatchView(decisions.parent.parent, decisions)
    rows = exporter.build_training_rows(view, "match", horizon=1, stride=1)
    from learned_value import build
    existing = build(tmp_path, "ab-povopt", "baseline", 1, 1, None)
    actual = pd.DataFrame(rows)
    columns = exporter.KEYS + exporter.FEATURES + exporter.TRAIN_LABELS
    pd.testing.assert_frame_equal(
        actual[columns], existing[columns], check_dtype=False
    )
    assert actual[actual.tick == 192]["has_signal"].eq(False).all()
    assert actual[actual.tick == 192]["y"].eq(0).all()
    assert 256 not in actual.tick.values  # Existing training recipe drops fewer than two features.


def test_three_menus_are_nested_and_include_rule_target(tmp_path):
    decisions = make_match(tmp_path / "match", target="C")
    view = exporter.MatchView(decisions.parent.parent, decisions)
    menus = exporter.menus_at(view, 64)
    assert set(menus["pid"]) <= set(menus["contact"]) <= set(menus["engine"])
    assert all("C" in s for s in menus.values())
    features, predictions, timestamps = exporter.infer_target(
        view, exporter.read_decision_records(decisions), constant_model(), "match"
    )
    assert timestamps[0]["rule_target"] == "C"
    assert timestamps[0]["rule_action"] == "SWITCH"
    assert timestamps[0]["top1"] == {"pid": "A", "contact": "A", "engine": "A", "all": "A"}
    view.menu_all[64] = {"B"}  # Equal cardinality would not reveal this containment failure.
    with pytest.raises(ValueError, match="not nested"):
        exporter.menus_at(view, 64)


def test_score_ties_use_player_name_not_snapshot_input_order():
    rows = [{"player": p} for p in ("z", "a", "m")]
    first = exporter.ranked_players(rows, np.asarray([1.0, 1.0, 0.5]))
    second = exporter.ranked_players(rows[::-1], np.asarray([0.5, 1.0, 1.0]))
    assert first == second
    assert [r["player"] for r in first] == ["a", "z", "m"]


def write_split(path, rows):
    path.write_text(json.dumps(rows))
    return path


def test_frozen_split_rejects_unknown_duplicate_changed_and_missing_ids(tmp_path):
    path = tmp_path / "split.json"
    train = frozenset({"hltv1", "hltv2"})
    validation = frozenset({"hltv3"})
    valid = [{"hltv_demo_id": str(i), "split": "train" if i < 3 else "validation"} for i in (3, 2, 1)]
    selected = exporter.load_training_selection(
        write_split(path, valid), train_ids=train, validation_ids=validation
    )
    assert [r["match"] for r in selected] == ["hltv1", "hltv2"]
    cases = [
        (valid + [{"hltv_demo_id": "4", "split": "train"}], "Unknown"),
        (valid + [valid[0]], "Duplicate"),
        ([{**r, "split": "train"} for r in valid], "membership changed"),
        (valid[:-1], "incomplete"),
    ]
    for rows, reason in cases:
        with pytest.raises(ValueError, match=reason):
            exporter.load_training_selection(
                write_split(path, rows), train_ids=train, validation_ids=validation
            )


def test_target_training_content_overlap_is_rejected_even_with_different_paths(tmp_path):
    target_ticks = tmp_path / "target-ticks.parquet"
    train_ticks = tmp_path / "renamed-ticks.parquet"
    target_events = tmp_path / "target-events.parquet"
    train_events = tmp_path / "train-events.parquet"
    target_ticks.write_bytes(b"same source content")
    train_ticks.write_bytes(target_ticks.read_bytes())
    target_events.write_bytes(b"target events")
    train_events.write_bytes(b"train events")
    target_demo = tmp_path / "target.dem"
    train_demo = tmp_path / "train.dem"
    target_demo.write_bytes(b"target raw")
    train_demo.write_bytes(b"train raw")
    target = {"ticks": exporter.fingerprint(target_ticks), "events": exporter.fingerprint(target_events),
              "demo": exporter.fingerprint(target_demo)}
    training = [{"match": "hltv1", "inputs": {
        "ticks": exporter.fingerprint(train_ticks), "events": exporter.fingerprint(train_events),
        "raw_demo": exporter.fingerprint(train_demo)}}]
    with pytest.raises(ValueError, match="input overlap"):
        exporter.check_target_disjoint(target, training)
    train_ticks.write_bytes(b"new train ticks")
    training[0]["inputs"]["ticks"] = exporter.fingerprint(train_ticks)
    exporter.check_target_disjoint(target, training)
    training[0]["split_file_name"] = "different/target.dem"
    with pytest.raises(ValueError, match="appears in training"):
        exporter.check_target_disjoint(target, training, Path("/elsewhere/target.dem"))


def test_model_and_features_parquet_reproduce_exact_scores(tmp_path):
    decisions = make_match(tmp_path / "match")
    view = exporter.MatchView(decisions.parent.parent, decisions)
    rows = exporter.build_training_rows(view, "match", 1, 1)
    model = HistGradientBoostingRegressor(max_iter=3, min_samples_leaf=1, random_state=0)
    with threadpool_limits(limits=2):
        model.fit(exporter.feature_matrix(rows), np.asarray([r["y"] for r in rows]))
    features, predictions, timestamps = exporter.infer_target(
        view, exporter.read_decision_records(decisions), model, "match"
    )
    exporter.write_parquet(tmp_path / "features.parquet", features, exporter.KEYS + exporter.FEATURES)
    exporter.write_parquet(tmp_path / "predictions.parquet", predictions, exporter.KEYS + exporter.PRED_FIELDS)
    joblib.dump(model, tmp_path / "model.joblib")
    reread_features = pl.read_parquet(tmp_path / "features.parquet").to_dicts()
    reread_predictions = pl.read_parquet(tmp_path / "predictions.parquet").to_dicts()
    restored = exporter.predict_feature_rows(joblib.load(tmp_path / "model.joblib"), reread_features)
    score_by_key = {tuple(r[k] for k in exporter.KEYS): r["score"] for r in reread_predictions}
    expected = np.asarray([score_by_key[tuple(r[k] for k in exporter.KEYS)] for r in reread_features])
    np.testing.assert_array_equal(restored, expected)
    labels = exporter.posthoc_label_rows(view, features, 1)
    assert all(not r["has_signal"] for r in labels if r["tick"] == 192)
    assert len(timestamps) == 3


def test_duplicate_rule_ticks_are_refused(tmp_path):
    log = tmp_path / "decisions.jsonl"
    log.write_text('{"tick": 32}\n{"tick": 32}\n')
    with pytest.raises(ValueError, match="Duplicate decision tick"):
        exporter.read_decision_records(log)


def test_existing_output_is_refused_before_reading_inputs(tmp_path):
    import argparse
    args = argparse.Namespace(out=tmp_path)
    with pytest.raises(ValueError, match="Output exists"):
        exporter.export(args)


def test_identical_raw_demo_is_rejected_after_renaming_and_reparsing(tmp_path):
    paths = {}
    for name, content in {
        "target-ticks": b"target ticks", "train-ticks": b"different sampling",
        "target-events": b"target event format", "train-events": b"other parser",
        "target.dem": b"identical raw demo", "renamed.dem": b"identical raw demo",
    }.items():
        path = tmp_path / name
        path.write_bytes(content)
        paths[name] = exporter.fingerprint(path)
    target = {"ticks": paths["target-ticks"], "events": paths["target-events"], "demo": paths["target.dem"]}
    train = [{"match": "hltv1", "inputs": {
        "ticks": paths["train-ticks"], "events": paths["train-events"], "raw_demo": paths["renamed.dem"]}}]
    with pytest.raises(ValueError, match="raw demo content overlap"):
        exporter.check_target_disjoint(target, train)


def make_rule_receipt(tmp_path):
    repo = tmp_path / "repo"
    product = repo / "src/agentob/models.py"
    runner = repo / "tools/tree-b-attribution/ab_runner.py"
    generator = tmp_path / "rule_run.py"
    for p in (product, runner, generator):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# fixture code: " + p.name + "\n")
    target = {}
    for key in ("ticks", "events", "demo", "decisions"):
        p = tmp_path / (key + ".fixture")
        p.write_bytes(("fixture input " + key).encode())
        target[key] = exporter.fingerprint(p)
    receipt = {
        "kind": "current_rule_baseline_run", "status": "completed", "exit_code": 0,
        "inputs": {"ticks": target["ticks"], "events": target["events"], "raw_demo": target["demo"]},
        "outputs": {"decisions": target["decisions"]},
        "code_sources": [exporter.fingerprint(p) for p in (product, runner)],
        "generator": {"path": str(generator), "sha256": exporter.sha256(generator)},
        "argv": ["python", str(runner), "--arms", "baseline", "--every-n-ticks", "32"],
        "config": {"arm": "baseline", "every_n_ticks": 32,
                   "includes_event_trigger_ticks": True, "p0_hardened": False},
        "git_head": "a" * 40,
    }
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(receipt))
    return repo, target, receipt, path


def test_rule_receipt_checks_actual_run_inputs_output_and_executed_code(tmp_path):
    repo, target, receipt, path = make_rule_receipt(tmp_path)
    verified, sources = exporter.verify_rule_receipt(path, target, repo)
    assert verified == receipt
    assert len(sources) == 7
    assert exporter.sha256(Path(receipt["generator"]["path"])) in {r["sha256"] for r in sources}
    altered_target = {**target, "decisions": {**target["decisions"], "sha256": "0" * 64}}
    with pytest.raises(ValueError, match="decisions do not match"):
        exporter.verify_rule_receipt(path, altered_target, repo)
    changed = Path(receipt["code_sources"][0]["path"])
    changed.write_text("# changed actual product source")
    with pytest.raises(ValueError, match="source changed: product code"):
        exporter.verify_rule_receipt(path, target, repo)


@pytest.mark.parametrize("change,reason", [
    ({"status": "running"}, "completed"),
    ({"exit_code": 1}, "exit_code=0"),
    ({"exit_code": False}, "exit_code=0"),
    ({"code_sources": []}, "code_sources"),
    ({"argv": ["python", "--arms", "baseline", "--every-n-ticks", "64"]}, "argv disagrees"),
    ({"git_head": ""}, "git HEAD"),
])
def test_rule_receipt_refuses_unfinished_failed_or_untraceable_runs(tmp_path, change, reason):
    repo, target, receipt, path = make_rule_receipt(tmp_path)
    receipt.update(change)
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match=reason):
        exporter.verify_rule_receipt(path, target, repo)


def test_rule_receipt_refuses_changed_demo_and_incomplete_product_source_coverage(tmp_path):
    repo, target, receipt, path = make_rule_receipt(tmp_path)
    alternate_demo = tmp_path / "other-demo"
    alternate_demo.write_bytes(b"other raw demo")
    receipt["inputs"]["raw_demo"] = exporter.fingerprint(alternate_demo)
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="input does not match target: raw_demo"):
        exporter.verify_rule_receipt(path, target, repo)
    receipt["inputs"]["raw_demo"] = target["demo"]
    receipt["code_sources"] = receipt["code_sources"][:-1]
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="cover current product"):
        exporter.verify_rule_receipt(path, target, repo)


def test_export_inventory_excludes_other_active_review_tools():
    inventory = exporter.source_inventory(REPO)
    excluded = "tools/visual-eval/build_algorithm_cases.py"
    assert excluded not in {r["repo_path"] for r in inventory["tracked_code_sources"]}
    assert excluded not in {r["repo_path"] for r in inventory["dirty_code_sources"]}
