"""Validate recorded results without running or re-scoring a director policy."""
from __future__ import annotations

from collections import Counter
import copy
import csv
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("director_results", ROOT / "player/director_results.py")
results = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(results)

MATCH = "fixture-match"
FIELDS = sorted(results.CSV_FIELDS)


def fingerprint(path):
    payload = path.read_bytes()
    return {"path": str(path.resolve()), "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest()}


def csv_write(path, rows, fields=FIELDS):
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def facts_for(page, track):
    key, _ = results.TRACKS[track]
    return page["meta"]["source"]["evaluations"][key]


def rewrite_csv(page, track, change):
    fact = facts_for(page, track)["events_csv"]
    path = Path(fact["path"])
    with path.open(encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    change(rows)
    csv_write(path, rows)
    facts_for(page, track)["events_csv"] = fingerprint(path)


def rewrite_summary(page, track, change, *, update_inline=False):
    facts = facts_for(page, track)
    path = Path(facts["summary"]["path"])
    summary = json.loads(path.read_text())
    change(summary)
    path.write_text(json.dumps(summary))
    facts["summary"] = fingerprint(path)
    if update_inline:
        _, arm = results.TRACKS[track]
        page["tracks"][track]["summaries"]["evaluation"] = copy.deepcopy(summary["arms"][arm])


@pytest.fixture
def page(tmp_path):
    source_events = tmp_path / "source-events.parquet"
    source_events.write_bytes(b"frozen event source fingerprint")
    payload = {
        "meta": {"match": MATCH, "tick_rate": 64, "common_event_count": 146,
                 "first_tick": 100, "last_tick": 2000,
                 "source": {"events": fingerprint(source_events), "evaluations": {}}},
        "rounds": [{"round": 1, "start_tick": 100, "end_tick": 999},
                   {"round": 2, "start_tick": 1100, "end_tick": 2000}],
        "tracks": {}, "navigation": {"model": {kind: [] for kind in results.NAVIGATION}},
    }
    for track_index, (track, (key, arm)) in enumerate(results.TRACKS.items()):
        log = tmp_path / f"{track}-decisions.jsonl"
        log.write_text(json.dumps({"frozen": track}))
        log_source = fingerprint(log)
        rows = []
        departure_indices = (0, 80) if track == "rule" else (1, 81)
        for index in range(146):
            peak = 200 + index * 10 if index < 73 else 1200 + (index - 73) * 10
            state = results.STATES[(index + track_index) % 4]
            before = index % (3 + track_index) == 0
            exits = 2 if index == departure_indices[0] else 1 if index == departure_indices[1] else 0
            rows.append({
                "event_id": f"{MATCH}:{peak}:B", "match": MATCH, "arm": arm,
                "killer": "A", "victim": "B", "event_tick": str(peak),
                "event_start_tick": str(peak - 3), "peak_tick": str(peak),
                "in_coverage": "True", "state": state,
                "participant_one_tick_before_peak": str(before),
                "participant_exits_during_action": str(exits),
                **{f"state_{value}": str(value == state) for value in results.STATES},
            })
        switch_ticks = [150, 350, 1150] if track == "rule" else [150, 350, 550, 1150, 1350]
        for tick in switch_ticks:
            payload["navigation"]["model"]["switches"].append({
                "tick": tick, "round": 1 if tick < 1000 else 2, "track": track,
                "label": "recorded switch", "source": "decision action=SWITCH"})
        payload["navigation"]["model"]["ping_pong"].append({
            "tick": 350, "round": 1, "track": track, "label": "recorded return",
            "source": "recorded metric", "extra": {"retain": True}})
        for index in departure_indices:
            event = rows[index]
            for offset in range(int(event["participant_exits_during_action"])):
                tick = int(event["event_start_tick"]) + offset + 1
                payload["navigation"]["model"]["departures"].append({
                    "tick": tick, "round": 1 if tick < 1000 else 2, "track": track,
                    "event_id": event["event_id"], "label": "recorded departure",
                    "source": "participant exit"})
        counts = Counter(row["state"] for row in rows)
        arm_summary = {
            "n_events": 146, "state_counts": {state: counts[state] for state in results.STATES},
            "switches": len(switch_ticks),
            "ping_pong": {"switches": len(switch_ticks), "ping_pong_pairs": 1},
            "action_window_continuity": {"participant_exit_count": 3, "events_with_participant_exit_count": 2},
            "peak_boundary_sensitivity": {"participant_one_tick_before_peak_count": sum(
                row["participant_one_tick_before_peak"] == "True" for row in rows)},
        }
        summary = {
            "kind": "frozen_policy_participant_proxy_evaluation",
            "source_event_count": 146, "covered_event_count": 146,
            "parameters": {"tick_rate": 64},
            "sources": {arm: log_source, "events": fingerprint(source_events)},
            "arms": {arm: arm_summary},
        }
        summary_path = tmp_path / f"{key}-summary.json"
        csv_path = tmp_path / f"{key}-events.csv"
        summary_path.write_text(json.dumps(summary))
        # An unrelated arm is deliberately ignored; only the selected arm is loaded.
        csv_write(csv_path, rows + [{**rows[0], "arm": "baseline", "state": "ignored"}])
        payload["meta"]["source"]["evaluations"][key] = {
            "summary": fingerprint(summary_path), "events_csv": fingerprint(csv_path)}
        payload["tracks"][track] = {"source": log_source,
                                   "summaries": {"evaluation": copy.deepcopy(arm_summary)}}
    return payload


def test_load_all_recorded_events_and_preserve_navigation_and_inputs(page):
    original = copy.deepcopy(page)
    out = results.load_results(page)
    assert set(out["tracks"]) == {"rule", "fixed_engine"}
    assert len(out["sources"]) == 4
    for track in results.TRACKS:
        events = out["tracks"][track]["events"]
        assert len(events) == 146
        assert len({row["event_id"] for row in events}) == 146
        assert all(type(row["participant_one_tick_before_peak"]) is bool for row in events)
        assert Counter(row["state"] for row in events) == page["tracks"][track]["summaries"]["evaluation"]["state_counts"]
        expected = {kind: [row for row in page["navigation"]["model"][kind] if row["track"] == track]
                    for kind in results.NAVIGATION}
        assert out["tracks"][track]["navigation"] == expected
    assert page == original
    out["tracks"]["rule"]["navigation"]["ping_pong"][0]["extra"]["retain"] = False
    assert page == original


@pytest.mark.parametrize("field", ["sha256", "bytes"])
def test_reject_changed_summary_source_fingerprint(page, field):
    fact = facts_for(page, "rule")["summary"]
    fact[field] = "0" * 64 if field == "sha256" else fact["bytes"] + 1
    with pytest.raises(ValueError, match="Source SHA/bytes mismatch"):
        results.load_results(page)


def test_reject_unfrozen_csv_bytes(page):
    path = Path(facts_for(page, "fixed_engine")["events_csv"]["path"])
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="Source SHA/bytes mismatch"):
        results.load_results(page)


@pytest.mark.parametrize("change", ["fewer", "duplicate", "state", "match", "id", "flag"])
def test_reject_csv_identity_denominator_and_state_mismatches(page, change):
    def mutate(rows):
        if change == "fewer":
            rows.pop(0)
        elif change == "duplicate":
            rows[1] = dict(rows[0])
        elif change == "state":
            rows[0]["state"] = "miss"
            rows[0].update({f"state_{state}": str(state == "miss") for state in results.STATES})
        elif change == "match":
            rows[0]["match"] = "different-match"
        elif change == "id":
            rows[0]["event_id"] = "wrong-event"
        else:
            rows[0]["state_predict"] = "False"
    rewrite_csv(page, "rule", mutate)
    with pytest.raises(ValueError):
        results.load_results(page)


@pytest.mark.parametrize("change", ["arm_source", "event_source", "inline", "menu_arm"])
def test_reject_mismatched_evaluation_or_menu_source(page, change):
    _, arm = results.TRACKS["fixed_engine"]
    def mutate(summary):
        if change == "arm_source":
            summary["sources"][arm]["sha256"] = "0" * 64
        elif change == "event_source":
            summary["sources"]["events"]["sha256"] = "0" * 64
        elif change == "inline":
            summary["arms"][arm]["switches"] += 1
        else:
            summary["arms"]["different_menu"] = summary["arms"].pop(arm)
    rewrite_summary(page, "fixed_engine", mutate)
    with pytest.raises(ValueError):
        results.load_results(page)


@pytest.mark.parametrize("change", ["peak_outside", "round_gap", "start_other_round", "event_tick"])
def test_reject_event_ticks_outside_true_round_or_peak(page, change):
    def mutate(rows):
        row = rows[0]
        if change in {"peak_outside", "round_gap"}:
            peak = 2100 if change == "peak_outside" else 1050
            row.update(peak_tick=str(peak), event_tick=str(peak),
                       event_start_tick=str(peak - 3), event_id=f"{MATCH}:{peak}:B")
        elif change == "start_other_round":
            rows[73]["event_start_tick"] = "900"
        else:
            row["event_tick"] = str(int(row["peak_tick"]) + 1)
    rewrite_csv(page, "rule", mutate)
    with pytest.raises(ValueError):
        results.load_results(page)


@pytest.mark.parametrize("kind", results.NAVIGATION)
def test_reject_navigation_count_mismatch(page, kind):
    anchors = page["navigation"]["model"][kind]
    anchors.pop(next(index for index, row in enumerate(anchors) if row["track"] == "rule"))
    with pytest.raises(ValueError, match="Navigation/summary count mismatch"):
        results.load_results(page)


def test_reject_wrong_unique_departure_event_denominator(page):
    def mutate(summary):
        _, arm = results.TRACKS["rule"]
        summary["arms"][arm]["action_window_continuity"]["events_with_participant_exit_count"] = 3
    rewrite_summary(page, "rule", mutate, update_inline=True)
    with pytest.raises(ValueError, match="Unique departure-event count mismatch"):
        results.load_results(page)


def test_reject_departure_at_peak_instead_of_before_peak(page):
    anchor = next(row for row in page["navigation"]["model"]["departures"] if row["track"] == "rule")
    anchor["tick"] = int(anchor["event_id"].split(":")[1])
    with pytest.raises(ValueError, match="Departure event/window mismatch"):
        results.load_results(page)


def test_reject_departure_per_event_distribution_mismatch(page):
    def mutate(rows):
        rows[0]["participant_exits_during_action"] = "1"
        rows[80]["participant_exits_during_action"] = "2"
    rewrite_csv(page, "rule", mutate)
    with pytest.raises(ValueError, match="Per-event departure navigation/CSV count mismatch"):
        results.load_results(page)


def test_reject_duplicate_departure_anchor_even_when_counts_match(page):
    anchors = page["navigation"]["model"]["departures"]
    indices = [index for index, row in enumerate(anchors) if row["track"] == "rule"]
    anchors[indices[1]] = copy.deepcopy(anchors[indices[0]])
    with pytest.raises(ValueError, match="Duplicate departures navigation anchor"):
        results.load_results(page)


def test_reject_one_tick_before_peak_count_mismatch(page):
    rewrite_csv(page, "rule", lambda rows: rows[0].update(participant_one_tick_before_peak="False"))
    with pytest.raises(ValueError, match="Peak-before participant count mismatch"):
        results.load_results(page)


def test_reject_shared_event_identity_mismatch_between_tracks(page):
    # Counts/ID/coverage remain valid, but this would compare different action windows.
    rewrite_csv(page, "fixed_engine", lambda rows: rows[0].update(event_start_tick="196"))
    with pytest.raises(ValueError, match="same 146 source events"):
        results.load_results(page)


def test_reject_missing_required_schema_instead_of_guessing(page):
    def mutate(summary):
        _, arm = results.TRACKS["rule"]
        del summary["arms"][arm]["peak_boundary_sensitivity"]
    rewrite_summary(page, "rule", mutate, update_inline=True)
    with pytest.raises(ValueError, match="Missing required field"):
        results.load_results(page)


def test_real_comparison_inputs_when_available():
    base = ROOT / "data/derived/player-comparison-v0"
    files = [base / "comparison.json", base / "comparison-world.json"]
    if not all(path.is_file() for path in files):
        pytest.skip("Local frozen comparison fixtures are unavailable")
    spec = importlib.util.spec_from_file_location("director_comparison_fixture", ROOT / "player/build_comparison.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    page = builder.prepare_page(*(json.loads(path.read_text()) for path in files))
    out = results.load_results(page)
    for track, switches, predict in (("rule", 434, 44), ("fixed_engine", 465, 46)):
        data = out["tracks"][track]
        assert len(data["events"]) == 146
        states = Counter(row["state"] for row in data["events"])
        assert states["miss"] == 37 and states["predict"] == predict
        assert len(data["navigation"]["switches"]) == switches
        assert len(data["navigation"]["ping_pong"]) == 24
        assert len(data["navigation"]["departures"]) == 3
        assert len({row["event_id"] for row in data["navigation"]["departures"]}) == 3
        assert sum(row["participant_one_tick_before_peak"] for row in data["events"]) == 89
