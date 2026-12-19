"""Adapter contracts. A green run is not evidence of better observing."""
from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from agentob.map_event_prior import DEVELOPMENT_DEMO, main as experiment_main, run_experiment
from agentob.map_event_prior_adapter import (
    build_anchor_samples,
    build_samples,
    cadence_step,
    events_complete_from_receipt,
    load_manifest,
    load_table,
    main as adapter_main,
    match_from_derived,
    weapon_class,
)
from agentob.mirage_zones import CHECKED_POINTS, label_zone
from agentob.tree_a import (
    T_SPAWN,
    _A_SITE,
    _B_APPS,
    _B_SITE,
    _BENCH,
    _CONNECTOR,
    _CT,
    _JUNGLE,
    _KITCHEN,
    _SHORT,
    _TRIPLE,
    _WINDOW,
)

FIXTURE = Path(__file__).parent / "fixtures" / "map_event_prior"
SRC = Path(__file__).resolve().parents[1] / "src" / "agentob"
RECEIPT = {
    "player_death": {"ok": True, "rows": 1},
    "player_hurt": {"ok": True, "rows": 0},
}


def _pattern_match(name="unit-match", split="train", day=1):
    return {
        "context": {
            "match_id": name,
            "series_id": "series-" + name,
            "demo_sha256": hashlib.sha256(name.encode()).hexdigest(),
            "map": "de_mirage",
            "map_revision": "cs2-mirage-experimental-geometry-v0",
            "zone_schema": "mirage-coarse-aabb-v0",
            "played_at": f"2026-03-{day:02d}T00:00:00+00:00",
            "split": split,
            "source_kind": "synthetic",
        },
        "tick_rate": 64,
        "ticks": json.loads((FIXTURE / "pattern_ticks.json").read_text(encoding="utf-8")),
        "events": json.loads((FIXTURE / "pattern_events.json").read_text(encoding="utf-8")),
        "event_parse": copy.deepcopy(RECEIPT),
    }


def test_checked_points_and_tree_a_anchors_share_zones():
    for zone_id, x, y in CHECKED_POINTS:
        assert label_zone(x, y, z=-40.0) == zone_id
    expected = {
        T_SPAWN: "t_spawn",
        _B_APPS: "b_apps",
        _B_SITE: "b_site",
        _BENCH: "b_site",
        _KITCHEN: "b_apartments",
        _SHORT: "b_short",
        _WINDOW: "mid",
        _CONNECTOR: "connector",
        _A_SITE: "a_site",
        _CT: "ct_spawn",
        _JUNGLE: "jungle",
        _TRIPLE: "a_site",
    }
    for (x, y), zone_id in expected.items():
        assert label_zone(x, y) == zone_id


def test_zones_are_half_open_and_ignore_z():
    assert label_zone(0.0, 0.0, 0.0) is None
    assert label_zone(-1050.0, -1950.0) is None
    assert label_zone(-1050.53, -2306.23, z=500.0) == "ct_spawn"
    with pytest.raises(ValueError):
        label_zone(float("nan"), 0.0)


@pytest.mark.parametrize("name,expected", [
    ("awp", "sniper"),
    ("weapon_awp", "sniper"),
    ("AWP", "sniper"),
    ("AK-47", "rifle"),
    ("M4A1-S", "rifle"),
    ("Glock-18", "pistol"),
    ("knife_t", "knife"),
    ("not-a-gun", "unknown"),
    (None, None),
    ("", None),
])
def test_weapon_class_buckets(name, expected):
    assert weapon_class(name) == expected


def test_event_names_are_not_a_completeness_receipt():
    assert events_complete_from_receipt({"event_names": ["player_death", "player_hurt"]}) is False
    assert events_complete_from_receipt(RECEIPT) is True
    assert events_complete_from_receipt({
        "player_death": {"ok": True, "rows": 1},
        "player_hurt": {"ok": "true", "rows": 0},
    }) is False
    assert events_complete_from_receipt({
        "player_death": {"ok": True, "rows": 1},
        "player_hurt": {"ok": False, "rows": 0, "error": "RuntimeError"},
    }) is False
    assert cadence_step(0.5, 64) == 32


def test_fixture_chain_keeps_pairs_zones_and_reports_recall(tmp_path):
    samples, events, summary = build_samples(load_manifest(FIXTURE / "manifest.json"), cadence_s=0.5)
    assert summary["evidence"].startswith("extraction chain only")
    assert summary["censored_samples"] > 0
    assert {row["match_id"] for row in samples if row["split"] == "train"} == {
        "fixture-mirage-train-a", "fixture-mirage-train-b", "fixture-mirage-train-c",
    }
    opening = next(row for row in samples if row["match_id"] == "fixture-mirage-val" and row["tick"] == 100)
    assert opening["schema_version"] == 1
    assert "CT_dead" not in opening["alive_ct_ids"]
    assert len(opening["pairs"]) == 2
    by_ct = {pair["ct_id"]: pair for pair in opening["pairs"]}
    assert by_ct["CT_far"]["features"]["t_zone"] == "t_spawn"
    assert by_ct["CT_far"]["features"]["ct_zone"] == "connector"
    assert by_ct["CT_near"]["features"]["ct_zone"] == "b_short"
    assert by_ct["CT_far"]["features"]["t_weapon"] == "sniper"
    assert by_ct["CT_near"]["features"]["distance_units"] < by_ct["CT_far"]["features"]["distance_units"]
    assert by_ct["CT_far"]["label"] == 1
    assert by_ct["CT_near"]["label"] == 0
    report = run_experiment(samples, events=events)
    assert report["evidence_level"] == "synthetic_chain_only"
    assert report["metric"] == "fixed_snapshot_pair_recall"
    result = report["results"][0]
    assert result["censored_snapshots"] > 0
    assert result["recall_at_k"]["distance"]["1"] == 0
    assert result["recall_at_k"]["map_prior"]["1"] == 1
    anchored = report["event_anchored"]
    assert anchored["metric"] == "event_anchored_pair_recall"
    assert anchored["metric"] != report["metric"]
    row = anchored["results"][0]
    assert row["anchored_events"] == 1
    assert row["recall_at_k"]["distance"]["1"] == 0
    assert row["recall_at_k"]["map_prior"]["1"] == 1
    samples_path = tmp_path / "samples.jsonl"
    events_path = tmp_path / "events.jsonl"
    report_path = tmp_path / "report.json"
    assert adapter_main([
        "--manifest", str(FIXTURE / "manifest.json"),
        "--out", str(samples_path), "--events-out", str(events_path),
    ]) == 0
    assert experiment_main([
        "--samples", str(samples_path), "--events", str(events_path),
        "--eval-split", "validation", "--out", str(report_path),
    ]) == 0
    written = json.loads(report_path.read_text(encoding="utf-8"))
    assert written["results"][0]["recall_at_k"]["map_prior"]["1"] == 1
    assert written["event_anchored"]["metric"] == "event_anchored_pair_recall"
    assert experiment_main([
        "--samples", str(samples_path), "--out", str(report_path),
    ]) == 2


def test_missing_coordinates_keep_the_full_pair_set():
    match = _pattern_match()
    for row in match["ticks"]:
        if row["player_id"] == "CT_far" and row["tick"] == 100:
            row["z"] = None
    samples, _events, _summary = build_samples([match])
    opening = next(row for row in samples if row["tick"] == 100)
    by_ct = {pair["ct_id"]: pair for pair in opening["pairs"]}
    assert set(by_ct) == {"CT_near", "CT_far"}
    assert by_ct["CT_far"]["features"]["distance_units"] is None
    assert by_ct["CT_far"]["features"]["ct_zone"] == "unknown"
    assert by_ct["CT_near"]["features"]["distance_units"] is not None


def test_capital_coords_team_name_and_steamid_join():
    match = _pattern_match("steam-match")
    match["ticks"] = [
        {"tick": 100, "name": "alpha", "steamid": "76561198000000001", "team_name": "TERRORIST",
         "is_alive": True, "X": 1250, "Y": -150, "Z": 0, "active_weapon_name": "AWP"},
        {"tick": 100, "name": "beta", "steamid": "76561198000000002", "team_name": "CT",
         "is_alive": True, "X": -496.01, "Y": -1309.0, "Z": 0, "active_weapon_name": "M4A1"},
    ]
    match["events"] = [
        {"tick": 64, "type": "round_start"},
        {"tick": 100, "type": "round_freeze_end"},
        {"tick": 200, "type": "player_death", "attacker_name": "alpha",
         "attacker_steamid": "76561198000000001", "user_name": "beta",
         "user_steamid": "76561198000000002"},
        {"tick": 800, "type": "round_end"},
    ]
    samples, events, _summary = build_samples([match], horizons=(3,))
    opening = next(row for row in samples if row["tick"] == 100)
    assert opening["alive_t_ids"] == ["76561198000000001"]
    assert opening["alive_ct_ids"] == ["76561198000000002"]
    assert opening["pairs"][0]["features"]["t_zone"] == "t_spawn"
    assert opening["pairs"][0]["features"]["ct_zone"] == "connector"
    assert opening["pairs"][0]["label"] == 1
    assert events[0]["attacker_id"] == "76561198000000001"


def test_damage_uses_dmg_health_and_inferred_round():
    match = _pattern_match("hurt-match")
    match["events"] = [
        {"tick": 64, "type": "round_start"},
        {"tick": 100, "type": "round_freeze_end"},
        {"tick": 140, "type": "player_hurt", "attacker_id": "T", "victim_id": "CT_near", "dmg_health": 27},
        {"tick": 800, "type": "round_end"},
    ]
    match["event_parse"]["player_death"]["rows"] = 0
    match["event_parse"]["player_hurt"]["rows"] = 1
    samples, _events, summary = build_samples([match], targets=("damage",), horizons=(1,))
    opening = next(row for row in samples if row["tick"] == 100 and row["target"] == "damage")
    by_ct = {pair["ct_id"]: pair for pair in opening["pairs"]}
    assert by_ct["CT_near"]["label"] == 1
    assert by_ct["CT_far"]["label"] == 0
    assert summary["matches"][0]["events_complete"] is True


def test_incomplete_receipt_and_broken_hurt_censor_every_pair():
    missing = _pattern_match("missing-receipt")
    missing["event_parse"] = {"event_names": ["player_death", "player_hurt"]}
    samples, _events, summary = build_samples([missing])
    assert summary["matches"][0]["events_complete"] is False
    assert all(pair["label"] is None for row in samples for pair in row["pairs"])

    broken = _pattern_match("broken-hurt", day=2)
    broken["events"] = list(broken["events"]) + [
        {"tick": 180, "round": 1, "type": "player_hurt", "attacker_id": "T", "victim_id": "CT_near"},
    ]
    broken["event_parse"]["player_hurt"]["rows"] = 1
    samples, _events, summary = build_samples([broken])
    assert summary["matches"][0]["events_complete"] is False
    assert summary["matches"][0]["event_receipt_errors"] == []
    assert summary["matches"][0]["event_attribution_complete"] is False
    assert all(pair["label"] is None for row in samples for pair in row["pairs"])


@pytest.mark.parametrize("field", ["type", "event_name"])
@pytest.mark.parametrize("event_type", ["player_death", "player_hurt"])
@pytest.mark.parametrize("mutation", ["remove", "duplicate", "stale_receipt"])
def test_raw_event_count_mismatch_censors_every_pair(field, event_type, mutation):
    match = _pattern_match()
    match["events"].append({"tick": 230, "round": 1, "type": "player_hurt",
                            "attacker_id": "T", "victim_id": "CT_near", "dmg_health": 15})
    match["event_parse"]["player_hurt"]["rows"] = 1
    row = next(row for row in match["events"] if row["type"] == event_type)
    if mutation == "remove":
        match["events"].remove(row)
    elif mutation == "duplicate":
        match["events"].append(dict(row))
    else:
        match["event_parse"][event_type]["rows"] = 3
    if field == "event_name":
        for event in match["events"]:
            event[field] = event.pop("type")

    samples, _events, summary = build_samples([match], targets=("kill", "damage"))
    result = summary["matches"][0]
    assert result["events_complete"] is False
    assert result["event_attribution_complete"] is True
    assert result["event_receipt_errors"] == [{
        "event_type": event_type,
        "expected_rows": 3 if mutation == "stale_receipt" else 1,
        "actual_rows": {"remove": 0, "duplicate": 2, "stale_receipt": 1}[mutation],
        "reason": "row_count_mismatch",
    }]
    assert samples
    assert all(pair["label"] is None for row in samples for pair in row["pairs"])


def test_anchor_samples_censor_on_unmatched_hurt_receipt():
    match = _pattern_match()
    match["event_parse"]["player_hurt"]["rows"] = 1
    samples, summary = build_anchor_samples([match])
    assert len(samples) == 1
    assert all(pair["label"] is None for pair in samples[0]["pairs"])
    assert summary["matches"][0]["event_receipt_errors"][0]["reason"] == "row_count_mismatch"


def test_confirmed_zero_rows_allow_negative_labels_and_failed_parse_censors():
    match = _pattern_match()
    match["events"] = [row for row in match["events"] if row["type"] != "player_death"]
    match["event_parse"]["player_death"]["rows"] = 0
    samples, _events, summary = build_samples([match])
    assert summary["matches"][0]["events_complete"] is True
    assert any(pair["label"] == 0 for row in samples for pair in row["pairs"])

    match["event_parse"]["player_death"]["ok"] = False
    samples, _events, summary = build_samples([match])
    assert summary["matches"][0]["events_complete"] is False
    assert summary["matches"][0]["event_receipt_errors"][0]["reason"] == "event_parse_failed"
    assert all(pair["label"] is None for row in samples for pair in row["pairs"])


def test_round_end_censors_even_when_the_export_is_complete():
    match = _pattern_match("short-round")
    for row in match["events"]:
        if row["type"] == "round_end":
            row["tick"] = 150
    samples, _events, summary = build_samples([match], horizons=(3,))
    assert summary["matches"][0]["events_complete"] is True
    assert samples
    assert all(pair["label"] is None for row in samples for pair in row["pairs"])


def test_world_and_self_kills_count_in_raw_export_but_not_in_duels():
    match = _pattern_match("world-kill")
    match["events"] = list(match["events"]) + [
        {"tick": 180, "round": 1, "type": "player_death", "victim_id": "CT_near"},
        {"tick": 190, "round": 1, "type": "player_death", "attacker_id": "CT_near", "victim_id": "CT_near"},
    ]
    match["event_parse"]["player_death"]["rows"] = 3
    _samples, events, summary = build_samples([match])
    assert summary["matches"][0]["events_complete"] is True
    assert [event["tick"] for event in events] == [292]


def test_post_round_exit_frag_is_dropped_not_fail_closed():
    match = _pattern_match("exit-frag")
    end = max(row["tick"] for row in match["events"] if row["type"] == "round_end")
    match["events"] = list(match["events"]) + [
        {"tick": end + 40, "type": "player_hurt", "attacker_id": "T", "victim_id": "CT_near", "dmg_health": 30},
        {"tick": end + 41, "type": "player_death", "attacker_id": "T", "victim_id": "CT_near"},
    ]
    match["events"].sort(key=lambda row: row["tick"])
    match["event_parse"]["player_death"]["rows"] = 2
    match["event_parse"]["player_hurt"]["rows"] = 1
    samples, events, summary = build_samples([match])
    assert summary["matches"][0]["events_complete"] is True
    assert summary["matches"][0]["post_round_duels_dropped"] == 2
    assert all(event["tick"] <= end for event in events)
    assert any(pair["label"] is not None for row in samples for pair in row["pairs"])


def test_duel_before_first_live_window_still_fails_closed():
    match = _pattern_match("pre-live")
    start = min(row["tick"] for row in match["events"] if row["type"] in ("round_freeze_end", "round_start"))
    match["events"] = [
        {"tick": max(start - 10, 0), "type": "player_death", "attacker_id": "T", "victim_id": "CT_near"},
    ] + list(match["events"])
    match["event_parse"]["player_death"]["rows"] = 2
    _samples, _events, summary = build_samples([match])
    assert summary["matches"][0]["events_complete"] is False


@pytest.mark.parametrize("split", ["train", "validation", "test"])
def test_liquid_nrg_hash_cannot_enter_learned_splits(split):
    match = _pattern_match("liquid", split=split)
    match["context"]["demo_sha256"] = DEVELOPMENT_DEMO
    match["context"]["source_kind"] = "real"
    with pytest.raises(ValueError, match="development"):
        build_samples([match])


def test_liquid_nrg_hash_can_stay_development():
    match = _pattern_match("liquid-dev", split="development")
    match["context"]["demo_sha256"] = DEVELOPMENT_DEMO
    match["context"]["source_kind"] = "real"
    samples, _events, _summary = build_samples([match])
    assert {row["split"] for row in samples} == {"development"}
    assert {row["demo_sha256"] for row in samples} == {DEVELOPMENT_DEMO}


def test_caller_cannot_set_events_complete(tmp_path):
    manifest = json.loads((FIXTURE / "manifest.json").read_text(encoding="utf-8"))
    manifest["entries"][0]["events_complete"] = True
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="event_parse"):
        load_manifest(path)


def test_derived_directory_without_receipt_censors(tmp_path):
    derived = tmp_path / "derived"
    derived.mkdir()
    (derived / "ticks.json").write_text((FIXTURE / "pattern_ticks.json").read_text(encoding="utf-8"), encoding="utf-8")
    (derived / "events.json").write_text((FIXTURE / "pattern_events.json").read_text(encoding="utf-8"), encoding="utf-8")
    (derived / "parse_meta.json").write_text(json.dumps({
        "map_name": "de_mirage",
        "event_names": ["player_death", "player_hurt"],
    }), encoding="utf-8")
    context = tmp_path / "context.json"
    context.write_text(json.dumps({
        "match_id": "local-dev",
        "series_id": "local-series",
        "demo_sha256": "b" * 64,
        "played_at": "2026-04-01T12:00:00+00:00",
        "split": "development",
        "source_kind": "real",
        "tick_rate": 64,
    }), encoding="utf-8")
    samples, _events, summary = build_samples([match_from_derived(derived, context)])
    assert samples[0]["map_revision"] == "cs2-mirage-experimental-geometry-v0"
    assert summary["matches"][0]["events_complete"] is False
    assert all(pair["label"] is None for row in samples for pair in row["pairs"])


def test_derived_and_manifest_resolve_relative_metadata_from_correct_base(tmp_path, monkeypatch, capsys):
    match = _pattern_match()
    monkeypatch.chdir(tmp_path)
    derived = Path("data/derived/match")
    derived.mkdir(parents=True)
    for table in ("ticks", "events"):
        (derived / f"{table}.json").write_text(json.dumps(match[table]), encoding="utf-8")
    (derived / "parse_meta.json").write_text(json.dumps({
        "map_name": "de_mirage", "event_parse": match["event_parse"],
    }), encoding="utf-8")
    context = {**match["context"], "tick_rate": match["tick_rate"]}
    Path("context.json").write_text(json.dumps(context), encoding="utf-8")
    manifest = derived.parent / "manifest.json"
    manifest.write_text(json.dumps({"schema_version": 1, "entries": [{
        **context, "ticks_path": "match/ticks.json", "events_path": "match/events.json",
        "parse_meta_path": "match/parse_meta.json",
    }]}), encoding="utf-8")

    results = []
    for i, args in enumerate((
        ["--derived", str(derived), "--context", "context.json"],
        ["--derived", str(derived.resolve()), "--context", "context.json"],
        ["--manifest", str(manifest)],
    )):
        output = Path(f"samples-{i}.jsonl")
        assert adapter_main([*args, "--out", str(output)]) == 0
        results.append((output.read_text(encoding="utf-8"), json.loads(capsys.readouterr().out)))
    assert results[0] == results[1] == results[2]
    assert results[0][1]["matches"][0]["events_complete"] is True


def test_parquet_tables_roundtrip(tmp_path):
    import polars as pl

    frame = pl.DataFrame(json.loads((FIXTURE / "pattern_ticks.json").read_text(encoding="utf-8")))
    path = tmp_path / "ticks.parquet"
    frame.write_parquet(path)
    rows = load_table(path)
    assert rows[0]["player_id"] == "T"
    assert rows[0]["x"] == pytest.approx(1250.0)


def test_round_bounds_and_duplicate_demo_fail_closed():
    match = _pattern_match("no-bounds")
    match["events"] = [row for row in match["events"] if row["type"] == "player_death"]
    with pytest.raises(ValueError, match="round_end"):
        build_samples([match])
    first = _pattern_match("dup-a")
    second = _pattern_match("dup-b", day=2)
    second["context"]["demo_sha256"] = first["context"]["demo_sha256"]
    with pytest.raises(ValueError, match="masquerade"):
        build_samples([first, second])


def test_live_director_does_not_reference_map_event_prior():
    # Offline research modules only. pair_scorer is the combined-scorer experiment.
    allowed = {"map_event_prior.py", "map_event_prior_adapter.py", "pair_scorer.py", "pair_scorer_v2.py"}
    offenders = []
    for path in SRC.rglob("*.py"):
        if path.name in allowed:
            continue
        text = path.read_text(encoding="utf-8")
        if "map_event_prior" in text or "pair_scorer" in text:
            offenders.append(str(path))
    assert offenders == []


def test_parse_demo_records_event_parse_receipt():
    source = (SRC / "parse_demo.py").read_text(encoding="utf-8")
    assert "event_parse" in source
    assert "Do not treat the request list as proof of a complete export." in source


@pytest.mark.parametrize("name", ["Karambit", "Butterfly Knife", "M9 Bayonet", "Falchion Knife", "Shadow Daggers", "weapon_knife_t"])
def test_knife_skin_display_names_are_knife(name):
    from agentob.map_event_prior_adapter import weapon_class
    assert weapon_class(name) == "knife"


def test_c4_display_name_is_c4():
    from agentob.map_event_prior_adapter import weapon_class
    assert weapon_class("C4 Explosive") == "c4"


def test_from_frames_infers_schema_past_first_hundred_rows():
    from agentob.state_builder import StateBuilder
    events = [{"tick": 10 + i, "type": "player_hurt", "reason": None} for i in range(150)]
    events.append({"tick": 500, "type": "round_end", "reason": "ct_killed"})
    builder = StateBuilder.from_frames([{"tick": 1, "player_id": "a"}], events, map_name="de_mirage")
    assert builder.events["reason"].to_list()[-1] == "ct_killed"


def test_duel_before_first_live_window_can_be_dropped_when_opted_in():
    match = _pattern_match("pre-live-opt-in")
    start = min(row["tick"] for row in match["events"] if row["type"] in ("round_freeze_end", "round_start"))
    match["events"] = [
        {"tick": max(start - 10, 0), "type": "player_death", "attacker_id": "T", "victim_id": "CT_near"},
    ] + list(match["events"])
    match["event_parse"]["player_death"]["rows"] = 2
    samples, events, summary = build_samples([match], drop_pre_live_duels=True)
    assert summary["matches"][0]["events_complete"] is True
    assert summary["matches"][0]["pre_live_duels_dropped"] == 1
    assert all(event["tick"] >= start for event in events)
    assert any(pair["label"] is not None for row in samples for pair in row["pairs"])
