"""Load verified, existing participant-proxy results for the director page.

This module only validates and exports recorded evaluation fields and navigation.
It does not run a policy, classify an event, or infer native visibility.
"""
from __future__ import annotations

from collections import Counter
import copy
import csv
import hashlib
import io
import json
from pathlib import Path
from typing import Any

# Deliberately independent of engine/dependency imports; matches prepare_comparison.
TRACKS = {
    "rule": ("fixed_pid", "rule_liveness_control"),
    "fixed_engine": ("fixed_engine", "own_menu_guarded"),
}
EVENT_COUNT = 146
STATES = ("predict", "pass_by", "react", "miss")
NAVIGATION = ("switches", "ping_pong", "departures")
CSV_FIELDS = {
    "event_id", "match", "arm", "killer", "victim", "event_tick",
    "event_start_tick", "peak_tick", "in_coverage", "state",
    "participant_one_tick_before_peak", "participant_exits_during_action",
    *(f"state_{state}" for state in STATES),
}


def _required(obj: dict, key: str, label: str) -> Any:
    if not isinstance(obj, dict) or key not in obj:
        raise ValueError(f"Missing required field: {label}.{key}")
    return obj[key]


def _integer(value: Any, label: str, *, csv_value: bool = False) -> int:
    if csv_value:
        if not isinstance(value, str) or not value or not value.isdigit():
            raise ValueError(f"Invalid integer: {label}")
        return int(value)
    if type(value) is not int or value < 0:
        raise ValueError(f"Invalid nonnegative integer: {label}")
    return value


def _boolean(value: Any, label: str) -> bool:
    if value not in ("True", "False"):
        raise ValueError(f"Invalid CSV boolean: {label}")
    return value == "True"


def _checked_bytes(expected: dict) -> tuple[bytes, dict]:
    raw_path = _required(expected, "path", "source")
    if not isinstance(raw_path, str) or not Path(raw_path).is_absolute():
        raise ValueError("Source path must be an absolute path")
    expected_size = _integer(_required(expected, "bytes", "source"), "source.bytes")
    expected_sha = _required(expected, "sha256", "source")
    path = Path(raw_path)
    payload = path.read_bytes()
    fact = {"path": str(path.resolve()), "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest()}
    if fact["bytes"] != expected_size or fact["sha256"] != expected_sha:
        raise ValueError(f"Source SHA/bytes mismatch: {path}")
    return payload, fact


def _rounds(page: dict) -> list[dict]:
    meta = _required(page, "meta", "page")
    low = _integer(_required(meta, "first_tick", "meta"), "first_tick")
    high = _integer(_required(meta, "last_tick", "meta"), "last_tick")
    if low > high:
        raise ValueError("Invalid page tick bounds")
    rows = _required(page, "rounds", "page")
    if not isinstance(rows, list) or not rows:
        raise ValueError("Missing replay rounds")
    result = []
    seen = set()
    for row in rows:
        number = _integer(_required(row, "round", "round"), "round")
        start = _integer(_required(row, "start_tick", "round"), "round.start_tick")
        end = _integer(_required(row, "end_tick", "round"), "round.end_tick")
        if number in seen or not low <= start <= end <= high:
            raise ValueError("Invalid/duplicate replay round bounds")
        seen.add(number)
        result.append({"round": number, "start_tick": start, "end_tick": end})
    result.sort(key=lambda row: row["start_tick"])
    if any(a["end_tick"] >= b["start_tick"] for a, b in zip(result, result[1:])):
        raise ValueError("Overlapping replay round bounds")
    return result


def _round_at(tick: int, rounds: list[dict]) -> int:
    matches = [row["round"] for row in rounds if row["start_tick"] <= tick <= row["end_tick"]]
    if len(matches) != 1:
        raise ValueError(f"Tick outside unique replay round coverage: {tick}")
    return matches[0]


def _count(obj: dict, key: str, label: str) -> int:
    return _integer(_required(obj, key, label), f"{label}.{key}")


def _load_track(page: dict, track: str, rounds: list[dict]) -> tuple[dict, list[dict]]:
    evaluation_key, arm = TRACKS[track]
    meta = page["meta"]
    match = _required(meta, "match", "meta")
    if not isinstance(match, str) or not match:
        raise ValueError("Invalid match identity")
    source = _required(meta, "source", "meta")
    evaluations = _required(source, "evaluations", "meta.source")
    facts = _required(evaluations, evaluation_key, "evaluations")
    summary_data, summary_fact = _checked_bytes(_required(facts, "summary", "evaluation"))
    csv_data, csv_fact = _checked_bytes(_required(facts, "events_csv", "evaluation"))
    summary = json.loads(summary_data)
    if _required(summary, "kind", "summary") != "frozen_policy_participant_proxy_evaluation":
        raise ValueError("Unsupported evaluation kind")
    event_count = _count(meta, "common_event_count", "meta")
    source_count = _count(summary, "source_event_count", "summary")
    if (_count(summary, "covered_event_count", "summary") != event_count
            or source_count < event_count
            or source_count != meta.get("source_event_count", event_count)):
        raise ValueError("Evaluation event denominator differs from this demo")
    if _required(_required(summary, "parameters", "summary"), "tick_rate", "parameters") != _required(meta, "tick_rate", "meta"):
        raise ValueError("Evaluation/page tick rate mismatch")
    track_data = _required(_required(page, "tracks", "page"), track, "tracks")
    arm_source = _required(_required(summary, "sources", "summary"), arm, "summary.sources")
    track_source = _required(track_data, "source", "track")
    if (_required(arm_source, "sha256", "arm.source") != _required(track_source, "sha256", "track.source")
            or _required(arm_source, "bytes", "arm.source") != _required(track_source, "bytes", "track.source")):
        raise ValueError(f"Evaluation/track decision source mismatch: {track}")
    event_source = _required(summary["sources"], "events", "summary.sources")
    if _required(event_source, "sha256", "evaluation.events") != _required(_required(source, "events", "meta.source"), "sha256", "page.events"):
        raise ValueError("Evaluation/page event source mismatch")
    arm_summary = _required(_required(summary, "arms", "summary"), arm, "summary.arms")
    inline = _required(_required(track_data, "summaries", "track"), "evaluation", "track.summaries")
    if arm_summary != inline:
        raise ValueError(f"Evaluation/inline summary mismatch: {track}")
    if _count(arm_summary, "n_events", "arm") != event_count:
        raise ValueError("Arm event denominator differs from this demo")
    state_counts = _required(arm_summary, "state_counts", "arm")
    if not isinstance(state_counts, dict) or set(state_counts) != set(STATES):
        raise ValueError("Required evaluation states are missing or unknown")
    expected_states = {state: _count(state_counts, state, "state_counts") for state in STATES}
    if sum(expected_states.values()) != event_count:
        raise ValueError("Summary state counts do not sum to this demo denominator")

    reader = csv.DictReader(io.StringIO(csv_data.decode("utf-8-sig")))
    if not reader.fieldnames or not CSV_FIELDS <= set(reader.fieldnames) or len(set(reader.fieldnames)) != len(reader.fieldnames):
        raise ValueError("Required evaluation CSV fields are missing or duplicated")
    events, exits = [], {}
    for row in reader:
        if row["arm"] != arm:
            continue
        identity = row["event_id"]
        if row["match"] != match or row["in_coverage"] != "True":
            raise ValueError("Evaluation CSV match/coverage mismatch")
        if not identity or identity in exits:
            raise ValueError("Duplicate or missing evaluation event ID")
        peak = _integer(row["peak_tick"], "peak_tick", csv_value=True)
        start = _integer(row["event_start_tick"], "event_start_tick", csv_value=True)
        event_tick = _integer(row["event_tick"], "event_tick", csv_value=True)
        round_id = _round_at(peak, rounds)
        if event_tick != peak or start > peak or _round_at(start, rounds) != round_id:
            raise ValueError("Event peak/start range or round mismatch")
        if not row["killer"] or not row["victim"] or identity != f"{match}:{peak}:{row['victim']}":
            raise ValueError("Evaluation event identity/peak mismatch")
        state = row["state"]
        if state not in STATES:
            raise ValueError("Unknown evaluation state")
        for flag in STATES:
            if _boolean(row[f"state_{flag}"], f"state_{flag}") != (state == flag):
                raise ValueError("Evaluation state flag mismatch")
        before_peak = _boolean(row["participant_one_tick_before_peak"], "participant_one_tick_before_peak")
        exits[identity] = _integer(row["participant_exits_during_action"], "participant_exits_during_action", csv_value=True)
        events.append({"event_id": identity, "tick": peak, "round": round_id,
                       "event_start_tick": start, "killer": row["killer"], "victim": row["victim"],
                       "state": state, "participant_one_tick_before_peak": before_peak})
    if len(events) != event_count:
        raise ValueError(f"Evaluation CSV event count differs from this demo: {track}")
    actual_states = Counter(row["state"] for row in events)
    if any(actual_states[state] != count for state, count in expected_states.items()):
        raise ValueError("Evaluation CSV/summary state counts mismatch")
    sensitivity = _required(arm_summary, "peak_boundary_sensitivity", "arm")
    if sum(row["participant_one_tick_before_peak"] for row in events) != _count(sensitivity, "participant_one_tick_before_peak_count", "peak_boundary_sensitivity"):
        raise ValueError("Peak-before participant count mismatch")

    model_navigation = _required(_required(page, "navigation", "page"), "model", "navigation")
    navigation = {}
    by_event = {row["event_id"]: row for row in events}
    for kind in NAVIGATION:
        anchors = _required(model_navigation, kind, "navigation.model")
        if not isinstance(anchors, list):
            raise ValueError("Navigation anchors must be lists")
        chosen = []
        for anchor in anchors:
            if _required(anchor, "track", "navigation.anchor") != track:
                continue
            tick = _integer(_required(anchor, "tick", "navigation.anchor"), "navigation.tick")
            number = _integer(_required(anchor, "round", "navigation.anchor"), "navigation.round")
            if _round_at(tick, rounds) != number:
                raise ValueError("Navigation tick/round mismatch")
            if kind == "departures":
                identity = _required(anchor, "event_id", "departure")
                event = by_event.get(identity)
                if event is None or number != event["round"] or not event["event_start_tick"] <= tick < event["tick"]:
                    raise ValueError("Departure event/window mismatch")
            chosen.append(copy.deepcopy(anchor))
        navigation[kind] = chosen
    continuity = _required(arm_summary, "action_window_continuity", "arm")
    ping_pong = _required(arm_summary, "ping_pong", "arm")
    expected_nav = {
        "switches": _count(arm_summary, "switches", "arm"),
        "ping_pong": _count(ping_pong, "ping_pong_pairs", "ping_pong"),
        "departures": _count(continuity, "participant_exit_count", "action_window_continuity"),
    }
    if any(len(navigation[kind]) != count for kind, count in expected_nav.items()):
        raise ValueError(f"Navigation/summary count mismatch: {track}")
    if _count(ping_pong, "switches", "ping_pong") != expected_nav["switches"]:
        raise ValueError("Ping-pong SWITCH denominator mismatch")
    switches = {(row["tick"], row["round"]) for row in navigation["switches"]}
    if len(switches) != len(navigation["switches"]):
        raise ValueError("Duplicate SWITCH navigation anchor")
    if any((row["tick"], row["round"]) not in switches for row in navigation["ping_pong"]):
        raise ValueError("Ping-pong anchor is not a SWITCH")
    for kind in ("ping_pong", "departures"):
        keys = {(row["tick"], row["round"], row.get("event_id")) for row in navigation[kind]}
        if len(keys) != len(navigation[kind]):
            raise ValueError(f"Duplicate {kind} navigation anchor")
    departure_counts = Counter(row["event_id"] for row in navigation["departures"])
    if len(departure_counts) != _count(continuity, "events_with_participant_exit_count", "action_window_continuity"):
        raise ValueError("Unique departure-event count mismatch")
    if any(departure_counts[event_id] != count for event_id, count in exits.items()):
        raise ValueError("Per-event departure navigation/CSV count mismatch")
    return {"events": sorted(events, key=lambda row: (row["tick"], row["event_id"])),
            "navigation": navigation}, [summary_fact, csv_fact]


def load_results(page: dict) -> dict:
    """Export this demo's recorded events for Rule and the full-menu model.

    The caller controls playback cutoffs. States and peak-minus-one membership
    remain separate fields, retaining their existing evaluation definitions.
    """
    _count(_required(page, "meta", "page"), "common_event_count", "meta")
    rounds = _rounds(page)
    tracks, sources = {}, []
    for track in TRACKS:
        tracks[track], facts = _load_track(page, track, rounds)
        sources.extend(facts)
    def identities(rows: list[dict]) -> set[tuple]:
        return {(row["event_id"], row["tick"], row["round"], row["event_start_tick"],
                 row["killer"], row["victim"]) for row in rows}
    if identities(tracks["rule"]["events"]) != identities(tracks["fixed_engine"]["events"]):
        raise ValueError(f"Tracks do not share the same {page['meta']['common_event_count']} source events")
    for fact in sources:
        _checked_bytes(fact)
    return {"tracks": tracks, "sources": sources}
