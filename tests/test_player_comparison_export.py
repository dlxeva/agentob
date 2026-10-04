"""Source and synchronization checks for the existing-world comparison exporter."""
import copy
import importlib.util
import json
from pathlib import Path

import polars as pl
import pytest

SPEC = importlib.util.spec_from_file_location("player_comparison_export", Path(__file__).resolve().parents[1] / "player/prepare_comparison.py")
EXPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(EXPORT)


def fixture_world():
    rows, frames = [], []
    players = [{"name": "A", "team": "T"}, {"name": "B", "team": "CT"}]
    for tick in (0, 16):
        values = [tick]
        for i, player in enumerate(players):
            row = dict(tick=tick, round=1, name=player["name"], steamid=str(i + 1), player_id=player["name"],
                       X=float(i * 100 + tick), Y=1.2, health=100, is_alive=True, yaw=10.0,
                       active_weapon_name="ak47", team_name="TERRORIST" if i == 0 else "CT")
            rows.append(row)
            values.extend([round(row["X"]), 1, 100, 1, 10, 0, 1 if i == 0 else 0])
        frames.append([1, values])
    events = pl.DataFrame([dict(event_name="player_death", tick=8, attacker_name="A", user_name="B")])
    world = {"meta": {"demoSha": EXPORT.DEMO_SHA, "tickRate": 64, "stride": 16}, "players": players,
             "weapons": ["ak47"], "roundBounds": {"1": [0, 16]}, "frames": frames,
             "kills": [{"tick": 8, "a": "A", "v": "B"}]}
    return world, pl.DataFrame(rows), events


def log_rows(targets=("A", "B", "A"), clocks=(0, 8, 16)):
    return [dict(tick=t, target_player_id=p, player_index=0 if p == "A" else 1,
                 action="SWITCH", winning_unit="initiative", reason_codes=[])
            for t, p in zip(clocks, targets)]


def test_full_world_frame_association_and_unique_identities():
    world, ticks, events = fixture_world()
    result = EXPORT.validate_world(world, ticks, events)
    assert result["frames"] == 2
    assert result["player_frame_fields_checked"] == 28
    assert result["kill_identities"] == 1
    assert [p["steamid"] for p in result["identities"]] == ["1", "2"]


@pytest.mark.parametrize("mutation", ["demo", "rate", "player", "frame", "frame_grid", "bounds", "kills"])
def test_world_wrong_demo_mapping_or_source_fails_closed(mutation):
    world, ticks, events = fixture_world()
    if mutation == "demo":
        world["meta"]["demoSha"] = "wrong-demo"
    elif mutation == "rate":
        world["meta"]["tickRate"] = 128
    elif mutation == "player":
        world["players"][0]["name"] = "unknown"
    elif mutation == "frame":
        world["frames"][0][1][1] += 10
    elif mutation == "frame_grid":
        world["frames"].pop()
    elif mutation == "bounds":
        world["roundBounds"]["1"][1] += 1
    else:
        world["kills"][0]["a"] = "B"
    with pytest.raises(ValueError):
        EXPORT.validate_world(world, ticks, events)


def test_alias_steamid_mapping_fails_closed():
    world, ticks, events = fixture_world()
    ticks = ticks.with_columns(pl.lit("1").alias("steamid"))
    with pytest.raises(ValueError, match="one-to-one"):
        EXPORT.validate_world(world, ticks, events)


def test_sha_and_bytes_mismatch_fail_closed(tmp_path):
    path = tmp_path / "source.json"
    path.write_text("original")
    fact = EXPORT.fingerprint(path)
    assert EXPORT.checked_file(path, fact) == fact
    path.write_text("mutated")
    with pytest.raises(ValueError, match="SHA/bytes"):
        EXPORT.checked_file(path, fact)


@pytest.mark.parametrize("clock", [[0, 8, 16, 24], [0, 8, 8], [0, 16, 8], [False, 8, 16], [0, 9, 16]])
def test_wrong_grid_fails_closed(clock):
    rows = log_rows(targets=["A"] * len(clock), clocks=clock)
    with pytest.raises(ValueError):
        EXPORT.validate_track_rows(rows, [0, 8, 16])


def test_unknown_target_or_desired_player_fails_closed(tmp_path):
    for field in ("target_player_id", "desired_target"):
        row = dict(tick=0, action="KEEP", target_player_id="A", desired_target="A")
        row[field] = "unknown"
        path = tmp_path / "decision.jsonl"
        path.write_text(json.dumps(row) + "\n")
        with pytest.raises(ValueError, match="Unknown"):
            EXPORT.compact_rows(path, [{"name": "A"}])


def test_legacy_replacement_is_inferred_without_missing_trace_flag(tmp_path):
    path = tmp_path / "decision.jsonl"
    row = dict(tick=0, action="SWITCH", target_player_id="B", desired_target="B",
               meta={"frozen_value": {"original_choice": {"target": "A"}, "learned_selected": "B"}})
    path.write_text(json.dumps(row) + "\n")
    result = EXPORT.compact_rows(path, [{"name": "A"}, {"name": "B"}])
    assert result[0]["replacement_applied"] is True
    assert result[0]["p0_protected"] is False


def test_death_tick_is_excluded_from_departure_navigation():
    # Leaving the victim exactly at death is not an earlier participant exit.
    rows = log_rows(targets=("A", "A", "C"))
    event = dict(event_start_tick="0", peak_tick="16", killer="B", victim="A", participant_exits_during_action="0")
    assert EXPORT.departure_anchors(rows, {"event": event}, {1: (0, 16)}, "rule") == []
    rows = log_rows(targets=("A", "C", "C"))
    event["participant_exits_during_action"] = "1"
    anchors = EXPORT.departure_anchors(rows, {"event": event}, {1: (0, 16)}, "rule")
    assert [a["tick"] for a in anchors] == [8]


def test_departure_navigation_checks_source_counts():
    rows = log_rows(targets=("A", "C", "C"))
    event = dict(event_start_tick="0", peak_tick="16", killer="B", victim="A", participant_exits_during_action="0")
    with pytest.raises(ValueError, match="source evaluation"):
        EXPORT.departure_anchors(rows, {"event": event}, {1: (0, 16)}, "rule")


def test_missing_case_category_is_explicit_not_fabricated():
    tracks = {key: {"rows": log_rows(targets=("A", "A", "A"))} for key in EXPORT.TRACKS}
    evals = {key: {"event": dict(event_id="event", event_start_tick="8", peak_tick="16", state="predict")}
             for key in EXPORT.TRACKS}
    cases, categories = EXPORT.select_cases(tracks, evals, {1: (0, 16)}, 0, 16)
    assert cases == []
    assert categories["model_loss"] == {"eligible_events": 0, "selected": None}


def test_existing_output_directory_is_rejected_before_reading_sources(tmp_path):
    args = EXPORT.parser().parse_args(["--out", str(tmp_path)])
    with pytest.raises(ValueError, match="must be new"):
        EXPORT.export(args)


def test_unresolved_historical_code_sha_fails_closed(tmp_path):
    fact = {"path": str(EXPORT.ROOT / "src/agentob/engines/frozen_value.py"), "bytes": 1, "sha256": "wrong"}
    with pytest.raises(ValueError, match="fingerprint unresolved"):
        EXPORT.resolve_code(fact, tmp_path)
