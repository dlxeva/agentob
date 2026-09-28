"""Synthetic contract tests. Passing these is not evidence of better observing."""
from __future__ import annotations

import copy
import hashlib
import json

import pytest

from agentob.map_event_prior import (
    DEVELOPMENT_DEMO, FrequencyPrior, main, make_sample, pair_features,
    run_experiment, validate_samples,
)


def context(name="train-a", split="train", day=1, revision="synthetic-v1"):
    return {"match_id": name, "series_id": "series-" + name,
            "demo_sha256": hashlib.sha256(name.encode()).hexdigest(),
            "map": "synthetic_map", "map_revision": revision,
            "zone_schema": "synthetic-zones-v1", "played_at": f"2026-01-{day:02d}T00:00:00Z",
            "split": split, "source_kind": "synthetic"}


def snapshot(tick=100):
    return {"round": 1, "tick": tick, "as_of_tick": tick, "round_elapsed_s": 5.0,
            "phase": "live", "players": [
                {"id": "T", "team": "T", "alive": True, "x": 0, "y": 0, "z": 0,
                 "zone_id": "sniper", "weapon_class": "sniper"},
                {"id": "near", "team": "CT", "alive": True, "x": 100, "y": 0, "z": 0,
                 "zone_id": "shelter", "weapon_class": "rifle"},
                {"id": "far", "team": "CT", "alive": True, "x": 3000, "y": 0, "z": 0,
                 "zone_id": "crossing", "weapon_class": "rifle"},
            ]}


def event(tick=120, target="far", kind="player_death", rnd=1):
    return {"tick": tick, "round": rnd, "type": kind,
            "attacker_id": "T", "victim_id": target, "damage": 100}


def sample(ctx=None, snap=None, events=None, **kwargs):
    defaults = dict(target="kill", horizon_s=3, tick_rate=64, observed_until_tick=1000,
                    round_end_tick=1000, events_complete=True)
    defaults.update(kwargs)
    return make_sample(ctx or context(), snap or snapshot(),
                       [event()] if events is None else events, **defaults)


def corpus():
    return [sample(context("train-a")), sample(context("train-b", day=2)),
            sample(context("train-c", day=3)), sample(context("held", "validation", 10))]


def test_distant_pair_and_shared_actor_are_preserved():
    rows = pair_features(snapshot())
    assert len(rows) == 2
    assert rows[0]["ct_id"] == "far"
    assert rows[0]["features"]["distance_units"] == 3000
    assert len({row["t_id"] for row in rows}) == 1


def test_all_25_pairs_are_kept():
    snap = snapshot()
    snap["players"] = [{"id": f"{team}{i}", "team": team, "alive": True}
                       for team in ("T", "CT") for i in range(5)]
    assert len(pair_features(snap)) == 25


def test_features_do_not_read_future_fields():
    snap = snapshot()
    before = pair_features(snap)
    snap["future_killer"] = "near"
    snap["future_events"] = [event()]
    assert pair_features(snap) == before
    snap["as_of_tick"] = 101
    with pytest.raises(ValueError, match="future"):
        pair_features(snap)


@pytest.mark.parametrize("tick,label", [(100, 0), (101, 1), (292, 1), (293, 0)])
def test_label_interval_open_left_closed_right(tick, label):
    rows = sample(events=[event(tick)])["pairs"]
    assert next(row for row in rows if row["ct_id"] == "far")["label"] == label


def test_next_round_and_weapon_fire_are_not_duel_labels():
    assert all(row["label"] == 0 for row in sample(events=[event(rnd=2), event(kind="weapon_fire")])["pairs"])


def test_damage_is_separate_target():
    assert sample(target="damage")["pairs"][0]["label"] == 0
    assert sample(target="damage", events=[event(kind="player_hurt")])["pairs"][0]["label"] == 1
    ev = event(kind="player_hurt"); ev["damage"] = 0
    assert sample(target="damage", events=[ev])["pairs"][0]["label"] == 0


@pytest.mark.parametrize("kwargs", [{"observed_until_tick": 200}, {"round_end_tick": 200}, {"events_complete": False}])
def test_censored_windows_are_unknown_for_every_pair(kwargs):
    assert all(row["label"] is None for row in sample(**kwargs)["pairs"])


def test_negative_exposures_count():
    row = sample(events=[])
    assert all(pair["label"] == 0 for pair in row["pairs"])
    prior = FrequencyPrior(1).fit([row])
    prediction = prior.predict(row, row["pairs"][0])
    assert prediction["probability_estimate"] == pytest.approx(1 / 3)
    assert prediction["calibrated"] is False


@pytest.mark.parametrize("field", ["match_id", "series_id", "demo_sha256"])
def test_no_cross_split_identity_leak(field):
    rows = corpus()
    rows[-1][field] = rows[0][field]
    with pytest.raises(ValueError):
        run_experiment(rows)


def test_demo_alias_cannot_inflate_support():
    rows = corpus()
    rows[1]["demo_sha256"] = rows[0]["demo_sha256"]
    with pytest.raises(ValueError, match="masquerade"):
        validate_samples(rows)


@pytest.mark.parametrize("split", ["train", "validation", "test"])
def test_existing_development_demo_is_never_heldout(split):
    row = sample(context("x", split)); row["demo_sha256"] = DEVELOPMENT_DEMO
    with pytest.raises(ValueError, match="development demo"):
        validate_samples([row])
    row["split"] = "development"
    validate_samples([row])


def test_training_must_precede_evaluation():
    rows = corpus(); rows[-1]["played_at"] = "2025-01-01T00:00:00Z"
    with pytest.raises(ValueError, match="precede"):
        run_experiment(rows)


def test_timezone_required():
    row = sample(); row["played_at"] = "2026-01-01"
    with pytest.raises(ValueError, match="timezone"):
        validate_samples([row])


def test_map_revision_backoff_never_crosses_version():
    rows = corpus()
    model = FrequencyPrior().fit(rows[:3])
    held = copy.deepcopy(rows[-1]); held["map_revision"] = "new-version"
    assert model.predict(held, held["pairs"][0])["probability_estimate"] is None


def test_repeated_ticks_do_not_replace_independent_matches():
    rows = [sample(snap=snapshot(tick=100 + i)) for i in range(10)]
    model = FrequencyPrior(3).fit(rows)
    assert model.predict(rows[0], rows[0]["pairs"][0])["probability_estimate"] is None


def test_unseen_zone_backs_off():
    rows = corpus()
    model = FrequencyPrior().fit(rows[:3])
    pair = copy.deepcopy(rows[-1]["pairs"][0]); pair["features"]["t_zone"] = "unseen"
    pred = model.predict(rows[-1], pair)
    assert pred["backoff_level"] == 1
    assert pred["support_matches"] == 3


def test_learner_cannot_read_validation_labels():
    rows = corpus(); model = FrequencyPrior().fit(rows[:3])
    pair = copy.deepcopy(rows[-1]["pairs"][0])
    before = model.predict(rows[-1], pair)
    pair["label"] = 1 - pair["label"]
    assert model.predict(rows[-1], pair) == before
    with pytest.raises(ValueError, match="train only"):
        FrequencyPrior().fit(rows)


@pytest.mark.parametrize("change", ["pruned", "duplicate", "future_feature", "bad_distance", "partial_labels", "bad_label", "mixed_source", "bad_hash", "bool_tick"])
def test_bad_input_fails_closed(change):
    rows = corpus(); row = rows[-1]
    if change == "pruned": row["pairs"].pop()
    elif change == "duplicate": rows.append(copy.deepcopy(row))
    elif change == "future_feature": row["pairs"][0]["features"]["later_kill"] = True
    elif change == "bad_distance": row["pairs"][0]["features"]["distance_units"] = float("nan")
    elif change == "partial_labels": row["pairs"][0]["label"] = None
    elif change == "bad_label": row["pairs"][0]["label"] = True
    elif change == "mixed_source": row["source_kind"] = "real"
    elif change == "bad_hash": row["demo_sha256"] = "unknown"
    elif change == "bool_tick": row["tick"] = True
    with pytest.raises(ValueError):
        validate_samples(rows)


def test_synthetic_long_distance_pattern_is_learnable():
    report = run_experiment(corpus())
    assert report["evidence_level"] == "synthetic_chain_only"
    result = report["results"][0]
    assert result["recall_at_k"]["distance"]["1"] == 0
    assert result["recall_at_k"]["map_prior"]["1"] == 1
    assert result["positive_pair_windows"] == 1
    assert result["pair_exposures"] == 2
    assert result["supported_pairs"] == 2
    assert result["brier_on_supported_pairs"] >= 0


def test_no_positive_evaluation_is_na():
    rows = corpus()
    for pair in rows[-1]["pairs"]: pair["label"] = 0
    result = run_experiment(rows)["results"][0]
    assert result["recall_at_k"]["distance"]["3"] is None
    assert result["brier_on_supported_pairs"] is not None


def test_complete_snapshot_falls_back_when_domain_unknown():
    rows = corpus(); rows[-1]["map_revision"] = "new-version"
    result = run_experiment(rows)["results"][0]
    assert result["supported_pairs"] == 0
    assert result["brier_on_supported_pairs"] is None
    assert result["recall_at_k"]["distance"] == result["recall_at_k"]["map_prior"]


def test_cli_and_hash_receipt(tmp_path):
    data = tmp_path / "samples.jsonl"; out = tmp_path / "report.json"
    data.write_text("\n".join(json.dumps(row) for row in corpus()), encoding="utf-8")
    assert main(["--samples", str(data), "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert report["input_sha256"] == hashlib.sha256(data.read_bytes()).hexdigest()
    assert main(["--samples", str(data), "--out", str(out)]) == 2
    assert main(["--samples", str(data), "--out", str(data)]) == 2
    assert main(["--samples", str(tmp_path / "absent"), "--out", str(tmp_path / "new")]) == 2


def test_event_anchored_recall_is_a_separate_metric():
    from agentob.map_event_prior import run_experiment as experiment

    rows = corpus()
    held = rows[-1]
    missing = {"match_id": held["match_id"], "round": 1, "tick": 120, "type": "player_death",
               "attacker_id": "T", "victim_id": "far"}
    early = experiment(rows, events=[missing])
    assert early["metric"] == "fixed_snapshot_pair_recall"
    assert early["event_anchored"]["metric"] == "event_anchored_pair_recall"
    assert early["event_anchored"]["results"][0]["unaligned_events"] == 1
    assert early["event_anchored"]["results"][0]["anchored_events"] == 0
    aligned = dict(missing, tick=100 + 3 * 64)
    report = experiment(rows, events=[aligned])
    assert report["results"][0]["recall_at_k"]["map_prior"]["1"] == 1
    row = report["event_anchored"]["results"][0]
    assert row["anchored_events"] == 1
    assert row["recall_at_k"]["distance"]["1"] == 0
    assert row["recall_at_k"]["map_prior"]["1"] == 1
    assert "event_anchored" not in experiment(rows)


def test_empty_dataset_and_censored_training_rejected():
    with pytest.raises(ValueError, match="empty"):
        validate_samples([])
    with pytest.raises(ValueError, match="no fully"):
        FrequencyPrior(1).fit([sample(events_complete=False)])
