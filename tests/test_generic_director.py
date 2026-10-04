"""Generic exports bind one actual demo to logs and recorded proxy results."""
from collections import Counter
import csv
import importlib.util
import json
from pathlib import Path

import polars as pl
import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("generic_director", ROOT / "player/generic_director.py")
EXPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EXPORT)


def write_json(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


@pytest.fixture
def sources(tmp_path):
    derived = tmp_path / "second-mirage"
    replay, evaluation, frozen_dir = (tmp_path / name for name in ("replay", "evaluation", "frozen"))
    for path in (derived, replay, evaluation, frozen_dir):
        path.mkdir()
    demo = tmp_path / "second-mirage.dem"
    demo.write_bytes(b"second independent raw demo fixture")
    names = [f"P{index}" for index in range(10)]
    ticks = [dict(tick=tick, round=1, name=name, steamid=str(100 + index), player_id=name,
                  X=float(tick + index * 100), Y=float(index * 10), health=100,
                  is_alive=True, yaw=float(index), active_weapon_name="ak47",
                  team_name="TERRORIST" if index < 5 else "CT")
             for tick in range(0, 65, 8) for index, name in enumerate(names)]
    pl.DataFrame(ticks).write_parquet(derived / "ticks.parquet")
    events = [dict(type="player_death", tick=32, attacker_name="P0", user_name="P1", weapon="ak47"),
              dict(type="player_death", tick=64, attacker_name="P2", user_name="P3", weapon="ak47")]
    pl.DataFrame(events).write_parquet(derived / "events.parquet")
    write_json(derived / "parse_meta.json", {"demo": str(demo.resolve()), "map_name": "de_mirage",
        "header": {"map_name": "de_mirage"}, "tick_rate": 64,
        "tick_rate_evidence": {"verified": True, "method": "sampled game_time deltas"},
        "ticks_rows": len(ticks), "events_rows": len(events), "tick_min": 0, "tick_max": 64})
    target = {key: EXPORT.fingerprint(path) for key, path in (
        ("demo", demo), ("ticks", derived / "ticks.parquet"), ("events", derived / "events.parquet"),
        ("parse_meta", derived / "parse_meta.json"))}
    frozen_path = frozen_dir / "manifest.json"
    write_json(frozen_path, {"kind": "frozen_causal_snapshot_ranking_inputs", "schema_version": 1,
        "status": "complete_inputs_native_capture_pending", "recipe": {"tick_rate": 64},
        "counts": {"target_decision_ticks": 9}, "target_inputs": target})
    targets_by_arm = {
        "rule_liveness_control": ["P0", "P2", "P2", "P2", "P2", "P2", "P2", "P2", "P2"],
        "own_menu_guarded": ["P0", "P4", "P0", "P2", "P2", "P2", "P2", "P2", "P2"],
    }
    outputs, replay_summaries, arm_summaries, evaluation_rows = {}, {}, {}, []
    for arm, targets in targets_by_arm.items():
        decisions = [dict(tick=tick, target_player_id=target, desired_target=target,
                          action="SWITCH" if index == 0 or target != targets[index - 1] else "KEEP",
                          winning_unit="initiative", reason_codes=["recorded_reason"])
                     for index, (tick, target) in enumerate(zip(range(0, 65, 8), targets))]
        path = replay / f"decisions_{arm}.jsonl"
        path.write_text("".join(json.dumps(row) + "\n" for row in decisions), encoding="utf-8")
        outputs[arm] = EXPORT.fingerprint(path)
        switches = sum(row["action"] == "SWITCH" for row in decisions)
        exits = 1 if arm == "rule_liveness_control" else 2
        replay_summaries[arm] = {"records": 9, "same_tick_grid": True, "switch_actions": switches}
        arm_summaries[arm] = {
            "n_events": 2, "state_counts": {"predict": 1, "pass_by": 0, "react": 0, "miss": 1},
            "switches": switches, "action_counts": {"SWITCH": switches, "KEEP": 9 - switches},
            "ping_pong": {"switches": switches, "ping_pong_pairs": 0 if arm == "rule_liveness_control" else 1},
            "action_window_continuity": {"participant_exit_count": exits, "events_with_participant_exit_count": 1},
            "peak_boundary_sensitivity": {"participant_one_tick_before_peak_count": 1},
        }
        for index, event in enumerate(events):
            state = "miss" if index == 0 else "predict"
            evaluation_rows.append({"event_id": f"{derived.name}:{event['tick']}:{event['user_name']}",
                "match": derived.name, "arm": arm, "killer": event["attacker_name"], "victim": event["user_name"],
                "event_tick": event["tick"], "event_start_tick": 0 if index == 0 else 40,
                "peak_tick": event["tick"], "in_coverage": True, "state": state,
                "participant_one_tick_before_peak": index == 1,
                "participant_exits_during_action": exits if index == 0 else 0,
                **{f"state_{label}": label == state for label in EXPORT._results.STATES}})
    manifest = {"kind": "controlled_frozen_value_continuous_replay", "schema_version": 1,
        "status": "completed", "menu_level": "engine", "selection_policy": "event_preserving",
        "match": derived.name, "baseline_acceptance": {"status": "accepted", "records": 9},
        "inputs": {"frozen_manifest": EXPORT.fingerprint(frozen_path), "ticks": target["ticks"], "events": target["events"]},
        "outputs": outputs, "summaries": replay_summaries}
    write_json(replay / "manifest.json", manifest)
    summary = {"kind": "frozen_policy_participant_proxy_evaluation", "source_event_count": 2,
        "covered_event_count": 2, "decision_count_per_arm": 9, "parameters": {"tick_rate": 64},
        "sources": {"events": target["events"], **outputs}, "arms": arm_summaries}
    write_json(evaluation / "summary.json", summary)
    with (evaluation / "events.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(evaluation_rows[0]))
        writer.writeheader()
        writer.writerows(evaluation_rows)
    return dict(derived=derived, replay=replay, evaluation=evaluation, demo=demo, out=tmp_path / "export")


def refresh_target(sources, name):
    replay_path = sources["replay"] / "manifest.json"
    replay = EXPORT.read_json(replay_path)
    frozen_path = Path(replay["inputs"]["frozen_manifest"]["path"])
    frozen = EXPORT.read_json(frozen_path)
    old = frozen["target_inputs"][name]
    fact = EXPORT.fingerprint(Path(old["path"]))
    frozen["target_inputs"][name] = fact
    write_json(frozen_path, frozen)
    replay["inputs"]["frozen_manifest"] = EXPORT.fingerprint(frozen_path)
    if name in replay["inputs"]:
        replay["inputs"][name] = fact
    write_json(replay_path, replay)


def test_export_second_demo_dynamic_denominators_and_real_navigation(sources):
    comparison = EXPORT.export_generic(**sources)
    assert comparison["meta"]["match"] == "second-mirage"
    assert comparison["meta"]["decision_count"] == 9
    assert comparison["meta"]["source_event_count"] == comparison["meta"]["common_event_count"] == 2
    assert comparison["meta"]["first_tick"] == 0
    assert comparison["meta"]["last_tick"] == 64
    assert set(comparison["tracks"]) == {"rule", "fixed_engine"}
    assert comparison["cases"] == [] and comparison["case_categories"] == {}
    evaluations = comparison["meta"]["source"]["evaluations"]
    assert evaluations["fixed_pid"] == evaluations["fixed_engine"]
    world = EXPORT.read_json(sources["out"] / "comparison-world.json")
    assert len(world["players"]) == 10
    assert len({player["steamid"] for player in world["players"]}) == 10
    assert len(world["frames"]) == 5
    assert all(len(values) == 71 for _, values in world["frames"])
    assert len(world["kills"]) == 2
    assert world["grenades"]["throws"] == world["grenades"]["trajs"] == world["grenades"]["effects"] == []
    assert world["grenades"]["freeze"]["loadout"] == {}
    assert world["grenades"]["c4_events"] == []
    assert all(player["util"] is None for player in world["stats"]["players"])
    navigation = comparison["navigation"]["model"]
    assert Counter(anchor["track"] for anchor in navigation["switches"]) == {"rule": 2, "fixed_engine": 4}
    assert [(anchor["track"], anchor["tick"]) for anchor in navigation["ping_pong"]] == [("fixed_engine", 16)]
    assert Counter(anchor["track"] for anchor in navigation["departures"]) == {"rule": 1, "fixed_engine": 2}
    assert EXPORT.read_json(sources["out"] / "comparison.json") == comparison
    result = EXPORT._results.load_results(EXPORT._build.prepare_page(comparison, world))
    assert len(result["tracks"]["rule"]["events"]) == 2


def test_existing_output_rejected_before_sources_are_read(tmp_path):
    with pytest.raises(ValueError, match="must be new"):
        EXPORT.export_generic(tmp_path / "missing", tmp_path / "missing", tmp_path / "missing", tmp_path / "missing", tmp_path)


def test_world_context_binds_to_same_demo_and_leaves_decision_tracks_unchanged(sources):
    world = EXPORT._world(pl.read_parquet(sources["derived"] / "ticks.parquet"),
                         pl.read_parquet(sources["derived"] / "events.parquet"), "fixture", "fixture")
    context = {"schema_version": 1, "sources": {key: EXPORT.fingerprint(path) for key, path in (
        ("demo", sources["demo"]), ("ticks", sources["derived"] / "ticks.parquet"),
        ("events", sources["derived"] / "events.parquet"))}, "grenades": world["grenades"], "counts": {}}
    context["grenades"]["effects"] = [{"tick": 16, "kind": "smoke", "x": 12, "y": 34,
                                          "end_tick": 48, "round": 1}]
    path = sources["derived"] / "world-context.json"
    write_json(path, context)
    comparison = EXPORT.export_generic(**sources)
    exported = EXPORT.read_json(sources["out"] / "comparison-world.json")
    assert comparison["meta"]["decorations_available"] is True
    assert exported["grenades"]["effects"] == context["grenades"]["effects"]
    for track, (arm, _) in EXPORT.TRACKS.items():
        rows = [json.loads(line) for line in (sources["replay"] / f"decisions_{arm}.jsonl").read_text().splitlines()]
        assert [r["target_player_id"] for r in comparison["tracks"][track]["rows"]] == [r["target_player_id"] for r in rows]
    assert comparison["meta"]["source"]["world_context"] == EXPORT.fingerprint(path)


def test_stale_world_context_is_rejected(sources):
    path = sources["derived"] / "world-context.json"
    different = sources["demo"].with_name("different.dem")
    different.write_bytes(b"different demo")
    write_json(path, {"schema_version": 1, "sources": {"demo": EXPORT.fingerprint(different)}, "grenades": {}})
    with pytest.raises(ValueError, match="World context/source mismatch: demo"):
        EXPORT.export_generic(**sources)
    assert not sources["out"].exists()


def test_source_raw_demo_tampering_fails_before_any_output(sources):
    sources["demo"].write_bytes(b"different raw demo")
    with pytest.raises(ValueError, match="SHA/bytes mismatch"):
        EXPORT.export_generic(**sources)
    assert not sources["out"].exists()


@pytest.mark.parametrize("field,value", [("map_name", "de_nuke"), ("tick_rate", 128), ("tick_rate", True)])
def test_unsupported_map_or_tick_rate_fails_closed(sources, field, value):
    path = sources["derived"] / "parse_meta.json"
    meta = EXPORT.read_json(path)
    meta[field] = value
    write_json(path, meta)
    refresh_target(sources, "parse_meta")
    with pytest.raises(ValueError, match="Mirage at 64"):
        EXPORT.export_generic(**sources)
    assert not sources["out"].exists()


def test_alias_steamid_is_rejected_even_with_updated_receipts(sources):
    path = sources["derived"] / "ticks.parquet"
    ticks = pl.read_parquet(path).with_columns(pl.lit("same-steamid").alias("steamid"))
    ticks.write_parquet(path)
    refresh_target(sources, "ticks")
    with pytest.raises(ValueError, match="one-to-one"):
        EXPORT.export_generic(**sources)


def test_missing_player_frame_is_rejected_instead_of_zero_filling(sources):
    path = sources["derived"] / "ticks.parquet"
    ticks = pl.read_parquet(path).filter(~((pl.col("tick") == 16) & (pl.col("name") == "P9")))
    ticks.write_parquet(path)
    refresh_target(sources, "ticks")
    path = sources["derived"] / "parse_meta.json"
    meta = EXPORT.read_json(path)
    meta["ticks_rows"] = ticks.height
    write_json(path, meta)
    refresh_target(sources, "parse_meta")
    with pytest.raises(ValueError, match="Incomplete ten-player"):
        EXPORT.export_generic(**sources)


def test_evaluation_death_identity_is_checked_against_parsed_source(sources):
    path = sources["evaluation"] / "events.csv"
    with path.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields, rows = reader.fieldnames, list(reader)
    rows[0]["killer"] = "P9"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(ValueError, match="source death identity"):
        EXPORT.export_generic(**sources)


def test_navigation_departure_count_retains_recorded_semantics(sources):
    path = sources["evaluation"] / "events.csv"
    with path.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields, rows = reader.fieldnames, list(reader)
    rows[0]["participant_exits_during_action"] = "0"
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    with pytest.raises(ValueError, match="source evaluation"):
        EXPORT.export_generic(**sources)


def test_evaluation_decision_denominator_comes_from_actual_logs(sources):
    path = sources["evaluation"] / "summary.json"
    summary = EXPORT.read_json(path)
    summary["decision_count_per_arm"] = 3902
    write_json(path, summary)
    with pytest.raises(ValueError, match="denominator mismatch"):
        EXPORT.export_generic(**sources)


def test_source_deaths_survive_when_only_one_event_is_in_decision_coverage(sources):
    replay_path = sources["replay"] / "manifest.json"
    replay = EXPORT.read_json(replay_path)
    summary_path = sources["evaluation"] / "summary.json"
    summary = EXPORT.read_json(summary_path)
    for arm, fact in replay["outputs"].items():
        path = Path(fact["path"])
        rows = [json.loads(line) for line in path.read_text().splitlines() if line]
        path.write_text("".join(json.dumps(row) + "\n" for row in rows[:5]))
        fact = EXPORT.fingerprint(path)
        replay["outputs"][arm] = fact
        summary["sources"][arm] = fact
        replay["summaries"][arm]["records"] = 5
        arm_summary = summary["arms"][arm]
        arm_summary["n_events"] = 1
        arm_summary["state_counts"]["predict"] = 0
        arm_summary["action_counts"]["KEEP"] = 5 - arm_summary["switches"]
        arm_summary["peak_boundary_sensitivity"]["participant_one_tick_before_peak_count"] = 0
    replay["baseline_acceptance"]["records"] = 5
    frozen_path = Path(replay["inputs"]["frozen_manifest"]["path"])
    frozen = EXPORT.read_json(frozen_path)
    frozen["counts"]["target_decision_ticks"] = 5
    write_json(frozen_path, frozen)
    replay["inputs"]["frozen_manifest"] = EXPORT.fingerprint(frozen_path)
    write_json(replay_path, replay)
    summary["covered_event_count"] = 1
    summary["decision_count_per_arm"] = 5
    summary["excluded_events"] = [{"event_id": "second-mirage:64:P3", "reason": "outside_common_decision_coverage"}]
    write_json(summary_path, summary)
    csv_path = sources["evaluation"] / "events.csv"
    with csv_path.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames
        rows = [row for row in reader if row["peak_tick"] == "32"]
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    comparison = EXPORT.export_generic(**sources)
    assert comparison["meta"]["source_event_count"] == 2
    assert comparison["meta"]["common_event_count"] == 1
    assert comparison["meta"]["decision_count"] == 5
    assert len(EXPORT.read_json(sources["out"] / "comparison-world.json")["kills"]) == 2


def test_mutated_covered_denominator_cannot_drop_an_in_range_source_death(sources):
    path = sources["evaluation"] / "summary.json"
    summary = EXPORT.read_json(path)
    summary["covered_event_count"] = 1
    write_json(path, summary)
    with pytest.raises(ValueError, match="common event identities/denominator"):
        EXPORT.export_generic(**sources)


def test_recorded_evaluator_subset_does_not_remove_raw_world_deaths(sources):
    summary_path = sources["evaluation"] / "summary.json"
    summary = EXPORT.read_json(summary_path)
    summary["source_event_count"] = summary["covered_event_count"] = 1
    for arm_summary in summary["arms"].values():
        arm_summary["n_events"] = 1
        arm_summary["state_counts"]["predict"] = 0
        arm_summary["peak_boundary_sensitivity"]["participant_one_tick_before_peak_count"] = 0
    write_json(summary_path, summary)
    path = sources["evaluation"] / "events.csv"
    with path.open(encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fields = reader.fieldnames
        rows = [row for row in reader if row["peak_tick"] == "32"]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    comparison = EXPORT.export_generic(**sources)
    assert comparison["meta"]["raw_death_event_count"] == 2
    assert comparison["meta"]["source_event_count"] == comparison["meta"]["common_event_count"] == 1
    assert comparison["meta"]["unevaluated_raw_death_event_ids"] == ["second-mirage:64:P3"]
    assert comparison["meta"]["decorations_available"] is False
    world = EXPORT.read_json(sources["out"] / "comparison-world.json")
    assert len(world["kills"]) == world["meta"]["rawDeathEventCount"] == 2
