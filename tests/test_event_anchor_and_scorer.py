"""Exact event-anchor snapshots, v1 train-fill zones, and the combined pair scorer.

Synthetic contract tests only. Passing them is not evidence of better observing.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from agentob.map_event_prior import (
    EVENT_ANCHOR, FrequencyPrior, make_sample, pair_features, run_experiment, validate_samples,
)
from agentob.map_event_prior_adapter import build_anchor_samples, build_samples
from agentob.mirage_zones import check_zone_fill, fit_zone_fill, label_zone, label_zone_v1

FIXTURE = Path(__file__).parent / "fixtures" / "map_event_prior"
RECEIPT = {"player_death": {"ok": True, "rows": 1}, "player_hurt": {"ok": True, "rows": 0}}


def _match(name="anchor-match", split="train", day=1, anchor_path=None):
    return {
        "context": {
            "match_id": name, "series_id": "series-" + name,
            "demo_sha256": hashlib.sha256(name.encode()).hexdigest(), "map": "de_mirage",
            "map_revision": "cs2-mirage-experimental-geometry-v0", "zone_schema": "mirage-coarse-aabb-v0",
            "played_at": f"2026-03-{day:02d}T00:00:00+00:00", "split": split, "source_kind": "synthetic",
        },
        "tick_rate": 64,
        "ticks": json.loads((FIXTURE / "pattern_ticks.json").read_text(encoding="utf-8")),
        "events": json.loads((FIXTURE / "pattern_events.json").read_text(encoding="utf-8")),
        "event_parse": copy.deepcopy(RECEIPT),
        "anchor_ticks_path": anchor_path,
    }


def _anchor_table(tmp_path, tick):
    rows = [dict(row, tick=tick) for row in json.loads((FIXTURE / "pattern_ticks.json").read_text()) if row["tick"] == 100]
    path = tmp_path / "anchor_ticks.json"
    path.write_text(json.dumps(rows), encoding="utf-8")
    return str(path)


# --- exact event anchors -----------------------------------------------------

def test_anchor_on_existing_frame_is_flagged_and_labelled():
    samples, summary = build_anchor_samples([_match()], horizons=(3,))
    assert summary["matches"][0]["emitted"] == 1
    row = samples[0]
    assert row["sample_kind"] == EVENT_ANCHOR
    assert row["tick"] == 292 - 3 * 64 == row["anchor_frame_tick"]
    by_ct = {pair["ct_id"]: pair["label"] for pair in row["pairs"]}
    assert by_ct == {"CT_far": 1, "CT_near": 0}


def test_anchor_without_exact_frame_is_counted_not_guessed(tmp_path):
    samples, summary = build_anchor_samples([_match()], horizons=(1,))
    assert samples == []
    assert summary["matches"][0]["no_exact_frame"] == 1
    with_table, summary = build_anchor_samples([_match(anchor_path=_anchor_table(tmp_path, 292 - 64))], horizons=(1,))
    assert summary["matches"][0]["emitted"] == 1
    assert with_table[0]["tick"] == 228


def test_anchor_table_does_not_change_fixed_cadence_samples(tmp_path):
    plain, _e, _s = build_samples([_match()], horizons=(1,))
    extra, _e, _s = build_samples([_match(anchor_path=_anchor_table(tmp_path, 228))], horizons=(1,))
    assert plain == extra
    assert all("sample_kind" not in row for row in plain)


def test_anchor_samples_are_never_fitted_and_need_their_own_channel():
    anchors, _ = build_anchor_samples([_match()], horizons=(3,))
    with pytest.raises(ValueError, match="query set"):
        FrequencyPrior(1).fit(anchors)
    bad = copy.deepcopy(anchors)
    bad[0]["sample_kind"] = "something_else"
    with pytest.raises(ValueError, match="sample_kind"):
        validate_samples(bad)


def test_kernel_event_anchored_uses_anchor_query_set():
    train = []
    for day, name in enumerate(("tr-a", "tr-b", "tr-c"), start=1):
        rows, _e, _s = build_samples([_match(name, day=day)], horizons=(3,))
        train += rows
    val_fixed, val_events, _s = build_samples([_match("va", split="validation", day=9)], horizons=(3,))
    val_anchor, _ = build_anchor_samples([_match("va", split="validation", day=9)], horizons=(3,))
    events = [{"match_id": "va", **event} for event in val_events]
    with pytest.raises(ValueError, match="anchor_samples"):
        run_experiment(train + val_fixed + val_anchor, events=events)
    report = run_experiment(train + val_fixed, events=events, anchor_samples=val_anchor, min_matches=3)
    anchored = report["event_anchored"]
    assert anchored["query_set"] == "exact_event_anchor_snapshots"
    assert anchored["results"][0]["anchored_events"] == 1
    assert anchored["results"][0]["recall_at_k"]["map_prior"]["1"] == 1


def test_dz_feature_is_optional_and_validated():
    snap = {"round": 1, "tick": 10, "as_of_tick": 10, "round_elapsed_s": 1.0, "phase": "live", "players": [
        {"id": "a", "team": "T", "alive": True, "x": 0, "y": 0, "z": 10},
        {"id": "b", "team": "CT", "alive": True, "x": 3, "y": 4, "z": -30}]}
    assert pair_features(snap)[0]["features"]["dz_units"] == 40
    snap["players"][1]["z"] = None
    assert pair_features(snap)[0]["features"]["dz_units"] is None


# --- v1 zone fill ------------------------------------------------------------

def _fill():
    outside = [(3000.0 + i, 3000.0, 0.0) for i in range(30)] + [(-4000.0, -4000.0 + i, 100.0) for i in range(30)]
    inside = [(1250.0, -150.0, 0.0)] * 50  # t_spawn, must be ignored by the fit
    return fit_zone_fill(outside + inside, k=2, train_match_ids=["tr-a"])


def test_fill_only_covers_points_outside_v0_boxes():
    fill = _fill()
    check_zone_fill(fill)
    assert fill["fit"]["points_outside_v0"] == 60
    assert fill["zone_schema"] == "mirage-aabb-v0-trainfill-k2-v1"
    assert label_zone_v1(1250.0, -150.0, 0.0, fill) == label_zone(1250.0, -150.0) == "t_spawn"
    assert label_zone_v1(3010.0, 3000.0, 0.0, fill).startswith("fill_")
    assert label_zone_v1(20000.0, 20000.0, 0.0, fill) is None


def test_fill_requires_train_provenance_and_stamps_schema():
    fill = _fill()
    broken = dict(fill, fit=dict(fill["fit"], train_match_ids=[]))
    with pytest.raises(ValueError):
        check_zone_fill(broken)
    samples, _e, summary = build_samples([_match()], horizons=(3,), zone_fill=fill)
    assert {row["zone_schema"] for row in samples} == {fill["zone_schema"]}
    assert summary["zone_schema"] == fill["zone_schema"]


# --- combined scorer ---------------------------------------------------------

def _scorer_corpus():
    pytest.importorskip("sklearn")
    from agentob.map_event_prior import make_sample as mk

    def ctx(name, split, day):
        return {"match_id": name, "series_id": "s-" + name, "demo_sha256": hashlib.sha256(name.encode()).hexdigest(),
                "map": "synthetic_map", "map_revision": "synthetic-v1", "zone_schema": "synthetic-zones-v1",
                "played_at": f"2026-01-{day:02d}T00:00:00Z", "split": split, "source_kind": "synthetic"}

    def snap(tick):
        return {"round": 1, "tick": tick, "as_of_tick": tick, "round_elapsed_s": 5.0, "phase": "live", "players": [
            {"id": "T", "team": "T", "alive": True, "x": 0, "y": 0, "z": 0, "zone_id": "sniper", "weapon_class": "sniper"},
            {"id": "near", "team": "CT", "alive": True, "x": 100, "y": 0, "z": 0, "zone_id": "shelter", "weapon_class": "rifle"},
            {"id": "far", "team": "CT", "alive": True, "x": 3000, "y": 0, "z": 0, "zone_id": "crossing", "weapon_class": "rifle"}]}

    rows = []
    for day, (name, split) in enumerate((("a", "train"), ("b", "train"), ("c", "train"), ("v", "validation")), start=1):
        for i in range(20):
            tick = 100 + i * 1000
            ev = [{"tick": tick + 20, "round": 1, "type": "player_death", "attacker_id": "T", "victim_id": "far"}]
            rows.append(mk(ctx(name, split, day), snap(tick), ev, target="kill", horizon_s=3, tick_rate=64,
                           observed_until_tick=100000, round_end_tick=100000, events_complete=True))
    return rows


def test_scorer_learns_context_beyond_distance_and_refuses_anchor_training():
    from agentob.pair_scorer import evaluate, fit_models

    rows = _scorer_corpus()
    train = [r for r in rows if r["split"] == "train"]
    held = [r for r in rows if r["split"] == "validation"]
    models = fit_models(train)
    report = evaluate(models, held, None, None, horizon_s=3, bootstrap=50)
    recall = report["fixed_snapshot_pair_recall"]["recall_at_k"]
    assert recall["distance"]["1"] == 0
    assert recall["lr_full"]["1"] == 1
    assert "_base_rate" in report["fixed_snapshot_pair_recall"]["brier"]
    flagged = copy.deepcopy(train)
    flagged[0]["sample_kind"] = EVENT_ANCHOR
    with pytest.raises(ValueError, match="query set"):
        fit_models(flagged)
    with pytest.raises(ValueError, match="train only"):
        fit_models(held)


def test_scorer_cli_refuses_overwrite_and_unpaired_anchor_inputs(tmp_path):
    from agentob.pair_scorer import main

    rows = _scorer_corpus()
    path = tmp_path / "s.jsonl"
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    out = tmp_path / "r.json"
    assert main(["--samples", str(path), "--out", str(out), "--bootstrap", "20"]) == 0
    assert main(["--samples", str(path), "--out", str(out)]) == 2
    assert main(["--samples", str(path), "--out", str(tmp_path / "r2.json"), "--events", str(path)]) == 2


def test_fit_fill_uses_train_matches_only():
    from agentob.map_event_prior_adapter import fit_fill_from_matches

    train = _match("tr", split="train")
    val = _match("va", split="validation", day=9)
    val["ticks"] = [dict(row, x=row["x"] + 9000.0) for row in val["ticks"]]
    with pytest.raises(ValueError, match="no train"):
        fit_fill_from_matches([val], k=1)
    train["ticks"] = train["ticks"] + [dict(train["ticks"][0], tick=500 + i, x=5000.0 + i, y=5000.0) for i in range(5)]
    fill = fit_fill_from_matches([train, val], k=1)
    assert fill["fit"]["train_match_ids"] == ["tr"]
    assert fill["fit"]["points_outside_v0"] < 20
