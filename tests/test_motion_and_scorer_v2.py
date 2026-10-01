"""Causal motion/view pair features and the columnar scorer v2.

Synthetic contract tests only. Passing them is not evidence of better observing.
"""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from agentob.map_event_prior import (
    EVENT_ANCHOR, MOTION_FEATURES, make_sample, motion_features, pair_features, validate_samples,
)
from agentob.map_event_prior_adapter import _motion_fields, _motion_index


def _p(pid, team, x, y=0.0, z=0.0, **extra):
    return {"id": pid, "team": team, "alive": True, "x": x, "y": y, "z": z, "zone_id": "z", "weapon_class": "rifle",
            **extra}


def test_facing_closing_and_los_proxy():
    t = _p("T", "T", 0, yaw=0.0, pitch=0.0, vx=100.0, vy=0.0, vz=0.0, since_damage_s=None, damage_peers={})
    ct = _p("CT", "CT", 1000, yaw=180.0, pitch=0.0, vx=0.0, vy=0.0, vz=0.0, since_damage_s=2.0,
            damage_peers={})
    f = motion_features(t, ct, (0.0, 0.0, 0.0), (1000.0, 0.0, 0.0))
    assert f["t_yaw_off"] == pytest.approx(0.0) and f["ct_yaw_off"] == pytest.approx(0.0)
    assert f["closing_speed"] == pytest.approx(100.0)
    assert f["t_speed"] == pytest.approx(100.0) and f["ct_speed"] == pytest.approx(0.0)
    assert f["mutual_facing_30"] == 1 and f["los_proxy"] == 1
    assert f["since_t_damage_s"] is None and f["since_ct_damage_s"] == 2.0 and f["since_pair_damage_s"] is None
    far = motion_features(t, dict(ct, x=2000), (0.0, 0.0, 0.0), (2000.0, 0.0, 0.0))
    assert far["mutual_facing_30"] == 1 and far["los_proxy"] == 0  # beyond 1500 units
    away = motion_features(dict(t, yaw=170.0), ct, (0.0, 0.0, 0.0), (1000.0, 0.0, 0.0))
    assert away["t_yaw_off"] == pytest.approx(170.0) and away["mutual_facing_30"] == 0
    # wrap-around: yaw -179 vs bearing 180 is 1 degree
    wrap = motion_features(dict(t, yaw=-179.0), dict(ct, x=-1000), (0.0, 0.0, 0.0), (-1000.0, 0.0, 0.0))
    assert wrap["t_yaw_off"] == pytest.approx(1.0)
    # Source pitch: positive looks down; target 1000 units away and 1000 below -> need +45
    down = motion_features(dict(t, pitch=45.0), ct, (0.0, 0.0, 1000.0), (1000.0, 0.0, 0.0))
    assert down["t_pitch_off"] == pytest.approx(0.0)


def test_missing_motion_inputs_are_null_not_invented():
    t = _p("T", "T", 0, yaw=None, pitch=None, vx=None, vy=None, vz=None, since_damage_s=None, damage_peers={})
    ct = _p("CT", "CT", 500, yaw=0.0, pitch=0.0, vx=None, vy=None, vz=None, since_damage_s=None, damage_peers={})
    f = motion_features(t, ct, (0.0, 0.0, 0.0), (500.0, 0.0, 0.0))
    assert f["closing_speed"] is None and f["t_yaw_off"] is None and f["mutual_facing_30"] is None
    assert f["los_proxy"] is None and f["ct_yaw_off"] == pytest.approx(180.0)


def _snap(motion):
    snap = {"round": 1, "tick": 640, "as_of_tick": 640, "round_elapsed_s": 5.0, "phase": "live",
            "players": [_p("T", "T", 0, yaw=0.0, pitch=0.0, vx=0.0, vy=0.0, vz=0.0, since_damage_s=None, damage_peers={}),
                        _p("CT", "CT", 300, yaw=180.0, pitch=0.0, vx=0.0, vy=0.0, vz=0.0, since_damage_s=None,
                           damage_peers={})]}
    if motion:
        snap["motion"] = True
    return snap


def _ctx(name="m", split="train", day=1):
    return {"match_id": name, "series_id": "s-" + name, "demo_sha256": hashlib.sha256(name.encode()).hexdigest(),
            "map": "synthetic_map", "map_revision": "synthetic-v1", "zone_schema": "synthetic-zones-v1",
            "played_at": f"2026-01-{day:02d}T00:00:00Z", "split": split, "source_kind": "synthetic"}


def test_motion_features_are_opt_in_and_validated():
    plain = pair_features(_snap(False))[0]["features"]
    assert not MOTION_FEATURES & set(plain)
    moved = pair_features(_snap(True))[0]["features"]
    assert MOTION_FEATURES <= set(moved)
    sample = make_sample(_ctx(), _snap(True), [], target="kill", horizon_s=3, tick_rate=64,
                         observed_until_tick=10000, round_end_tick=10000, events_complete=True)
    validate_samples([sample])
    for field, bad in (("mutual_facing_30", 2), ("t_speed", -1.0), ("los_proxy", True), ("t_yaw_off", float("nan"))):
        broken = copy.deepcopy(sample)
        broken["pairs"][0]["features"][field] = bad
        with pytest.raises(ValueError, match=field):
            validate_samples([broken])
    signed = copy.deepcopy(sample)
    signed["pairs"][0]["features"]["closing_speed"] = -50.0  # moving apart is allowed
    validate_samples([signed])


def test_adapter_motion_fields_use_only_past_frames_and_damage():
    ticks = [{"tick": 608, "player_id": "a", "X": 0.0, "Y": 0.0, "Z": 0.0, "is_alive": True},
             {"tick": 640, "player_id": "a", "X": 32.0, "Y": 0.0, "Z": 0.0, "is_alive": True,
              "yaw": 90.0, "pitch": -5.0}]
    duels = [{"round": 1, "tick": 600, "type": "player_hurt", "attacker_id": "a", "victim_id": "b", "damage": 10},
             {"round": 1, "tick": 650, "type": "player_hurt", "attacker_id": "c", "victim_id": "a", "damage": 10},
             {"round": 2, "tick": 100, "type": "player_hurt", "attacker_id": "a", "victim_id": "d", "damage": 10}]
    index = _motion_index(ticks, duels)
    out = _motion_fields(index, ticks[1], "a", 640, 640, 1, 64)
    assert out["vx"] == pytest.approx(64.0) and out["vy"] == 0.0  # 32 units in 0.5 s
    assert out["yaw"] == 90.0 and out["pitch"] == -5.0
    assert out["since_damage_s"] == pytest.approx(40 / 64)  # tick 650 is in the future: ignored
    assert out["damage_peers"] == {"b": pytest.approx(40 / 64)}
    capped = _motion_fields(index, ticks[1], "a", 640, 640 + 64 * 60, 1, 64)
    assert capped["since_damage_s"] == 30.0
    no_prev = _motion_fields(_motion_index(ticks[1:], []), ticks[1], "a", 640, 640, 1, 64)
    assert no_prev["vx"] is None and no_prev["since_damage_s"] is None


# --- columnar scorer v2 --------------------------------------------------------

def _corpus(tmp_path):
    """T looks at the FAR CT; distance alone always picks the near CT. Far is the kill."""
    pytest.importorskip("sklearn")
    pytest.importorskip("polars")

    def snap(tick):
        return {"round": 1, "tick": tick, "as_of_tick": tick, "round_elapsed_s": 5.0, "phase": "live", "motion": True,
                "players": [
                    _p("T", "T", 0, yaw=180.0, pitch=0.0, vx=0.0, vy=0.0, vz=0.0, since_damage_s=None, damage_peers={}),
                    _p("near", "CT", 100, yaw=90.0, pitch=0.0, vx=0.0, vy=0.0, vz=0.0, since_damage_s=None,
                       damage_peers={}),
                    _p("far", "CT", -1200, yaw=0.0, pitch=0.0, vx=0.0, vy=0.0, vz=0.0, since_damage_s=None,
                       damage_peers={})]}

    samples_paths, anchor_paths, events = [], [], []
    for day, (name, split) in enumerate((("a", "train"), ("b", "train"), ("c", "train"), ("v", "validation")), 1):
        fixed, anchors = [], []
        for i in range(40):
            tick = 1000 + i * 1000
            ev = [{"tick": tick + 192, "round": 1, "type": "player_death", "attacker_id": "T", "victim_id": "far"}]
            kw = dict(target="kill", horizon_s=3, tick_rate=64, observed_until_tick=10**6, round_end_tick=10**6,
                      events_complete=True)
            fixed.append(make_sample(_ctx(name, split, day), snap(tick), ev, **kw))
            fixed.append(make_sample(_ctx(name, split, day), snap(tick + 32), [], **kw))
            anchor = make_sample(_ctx(name, split, day), snap(tick), ev, **kw)
            anchor["sample_kind"] = EVENT_ANCHOR
            anchor["anchor_frame_tick"] = tick
            anchors.append(anchor)
            events.append({"match_id": name, **ev[0]})
        for kind, rows, bucket in (("s", fixed, samples_paths), ("a", anchors, anchor_paths)):
            path = tmp_path / f"{name}-{kind}.jsonl"
            path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
            bucket.append(path)
    events_path = tmp_path / "events.jsonl"
    events_path.write_text("".join(json.dumps(e) + "\n" for e in events), encoding="utf-8")
    return samples_paths, anchor_paths, events_path


def test_scorer_v2_motion_beats_distance_and_reports_contrasts(tmp_path):
    from agentob.pair_scorer_v2 import build_table, score

    samples, anchors, events = _corpus(tmp_path)
    table = tmp_path / "pairs.parquet"
    info = build_table(samples, anchors, table)
    assert info["rows"] == 4 * (80 + 40) * 2
    with pytest.raises(ValueError, match="new output path"):
        build_table(samples, anchors, table)
    report = score(table, events, eval_split="validation", bootstrap=50,
                   include=("lr_distance", "lr_move", "gbdt_move", "gbdt_nozone", "gbdt_full"))
    an = report["event_anchored_pair_recall"]
    assert an["anchored_events"] == 40
    assert an["recall_at_k"]["distance"]["1"] == 0
    assert an["recall_at_k"]["lr_move"]["1"] == 1
    assert report["first_death_pair_at_minus_h"]["top1"]["gbdt_move"] == 1
    primary = report["bootstrap"]["contrasts"]["primary_gbdt_full_vs_distance"]
    assert primary["minuend"] == "gbdt_full" and primary["anchored_r3"]["ci95"] is not None
    assert "_base_rate" in report["fixed_snapshot_pair_recall"]["brier"]
    assert report["train_matches"] == ["a", "b", "c"]


def test_scorer_v2_refuses_leaks_and_mixed_anchor_files(tmp_path):
    from agentob.pair_scorer_v2 import build_table, main, score

    samples, anchors, events = _corpus(tmp_path)
    # an anchor file passed as fixed samples is refused
    with pytest.raises(ValueError):
        build_table([anchors[0]], [anchors[0]], tmp_path / "bad.parquet")
    # same demo under two splits is refused
    rows = [json.loads(line) for line in samples[3].read_text().splitlines()]
    for r in rows:
        r["demo_sha256"] = hashlib.sha256(b"a").hexdigest()
    leak = tmp_path / "leak.jsonl"
    leak.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    with pytest.raises(ValueError, match="leakage|masquerade"):
        build_table([samples[0], leak], [anchors[0], empty], tmp_path / "leak.parquet")
    table = tmp_path / "t.parquet"
    assert main(["table", "--samples", *map(str, samples), "--anchors", *map(str, anchors), "--out", str(table)]) == 0
    with pytest.raises(ValueError, match="held-out"):
        score(table, events, eval_split="test", bootstrap=0)
