#!/usr/bin/env python3
"""Read-only, source-checked diagnosis of frozen-policy participant-proxy losses.

This does not run an engine, refit a model, relabel events, or certify pictures.
Only ordinary_choice is called, using the complete candidates already in the log.
"""
from __future__ import annotations

import argparse
import bisect
import csv
import hashlib
import html
import json
import math
import sys
from collections import Counter, defaultdict
from dataclasses import fields
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from agentob.candidates import GeneratedCandidate, PovOption
from agentob.engines.frozen_value import ordinary_choice, own_menus
from agentob.engines.rule_baseline import _Choice

MODEL_ARM = "own_menu_guarded"
RULE_ARM = "rule_liveness_control"
BOUNDARY = ("Single frozen demo; retrospective participant-membership diagnosis, not "
            "visible action, generalized improvement, human acceptance, or D completion. "
            "Future event identity/state selects cases only; every decision feature and "
            "known-death overlay is at or before that decision tick. No policy changes.")


def fingerprint(path: Path) -> dict[str, Any]:
    path = path.resolve()
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": h.hexdigest()}


IMPORTED_CODE = {str(ROOT / name): fingerprint(ROOT / name) for name in (
    "src/agentob/engines/frozen_value.py", "src/agentob/engines/rule_baseline.py",
    "src/agentob/candidates.py", "src/agentob/models.py")}


def checked_file(source: dict, sources: dict[str, dict] | None = None) -> Path:
    if not isinstance(source, dict) or not {"path", "bytes", "sha256"} <= source.keys():
        raise ValueError("source requires path, bytes and sha256")
    actual = fingerprint(Path(source["path"]))
    if actual["bytes"] != source["bytes"] or actual["sha256"] != source["sha256"]:
        raise ValueError(f"source fingerprint mismatch: {actual['path']}")
    if sources is not None:
        old = sources.get(actual["path"])
        if old is not None and old != actual:
            raise ValueError(f"conflicting source fingerprints: {actual['path']}")
        sources[actual["path"]] = actual
    return Path(actual["path"])


def read_json(path: Path) -> dict:
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise ValueError(f"expected object: {path}")
    return value


def read_log(path: Path) -> list[dict]:
    rows = []
    with path.open() as stream:
        for line, raw in enumerate(stream, 1):
            row = json.loads(raw)
            if rows and int(row["tick"]) <= int(rows[-1]["tick"]):
                raise ValueError(f"non-increasing/duplicate decision tick: {path}:{line}")
            row["source_line"] = line
            rows.append(row)
    return rows


def boolean(value: Any) -> bool:
    if value is True or value == "True":
        return True
    if value is False or value == "False":
        return False
    raise ValueError(f"expected explicit boolean, got {value!r}")


def event_id(match: str, peak: int, victim: str) -> str:
    return f"{match}:{peak}:{victim}"


def paired_events(rows: list[dict], summary: dict) -> list[dict]:
    arms: dict[str, dict[str, dict]] = {RULE_ARM: {}, MODEL_ARM: {}}
    for row in rows:
        if row["arm"] not in arms:
            continue
        arm = arms[row["arm"]]
        peak, start = int(row["peak_tick"]), int(row["event_start_tick"])
        eid = event_id(row["match"], peak, row["victim"])
        if row["event_id"] != eid or eid in arm:
            raise ValueError("non-canonical or duplicate event identity")
        if peak != int(row["event_tick"]) or start > peak:
            raise ValueError(f"invalid event window: {eid}")
        if row["state"] not in {"predict", "pass_by", "react", "miss"}:
            raise ValueError("unknown event state")
        if not boolean(row["in_coverage"]) or boolean(row["visual_visibility_verified"]):
            raise ValueError("unexpected coverage/visibility contract")
        for state in ("predict", "pass_by", "react", "miss"):
            if boolean(row[f"state_{state}"]) != (row["state"] == state):
                raise ValueError("CSV state flag mismatch")
        arm[eid] = dict(row, peak_tick=peak, event_start_tick=start)
    for name, arm in arms.items():
        expected = summary["arms"][name]
        actual_counts = Counter(r["state"] for r in arm.values())
        if len(arm) != expected["n_events"] or {state: actual_counts[state] for state in ("predict", "pass_by", "react", "miss")} != expected["state_counts"]:
            raise ValueError(f"CSV event count/state mismatch: {name}")
        if len(arm) != summary["covered_event_count"]:
            raise ValueError("CSV denominator mismatch")
    if arms[RULE_ARM].keys() != arms[MODEL_ARM].keys():
        raise ValueError("arms have different event identities")
    pairs = []
    for eid, model in arms[MODEL_ARM].items():
        rule = arms[RULE_ARM][eid]
        for key in ("match", "killer", "victim", "peak_tick", "event_start_tick", "start_source"):
            if model[key] != rule[key]:
                raise ValueError(f"paired event metadata mismatch: {eid}:{key}")
        pairs.append({"event_id": eid, "match": model["match"], "killer": model["killer"],
                      "victim": model["victim"], "peak_tick": model["peak_tick"],
                      "event_start_tick": model["event_start_tick"], "start_source": model["start_source"],
                      "rule_state": rule["state"], "model_state": model["state"],
                      "predict_change": int(model["state"] == "predict") - int(rule["state"] == "predict"),
                      "rule": rule, "model": model})
    return sorted(pairs, key=lambda r: (r["peak_tick"], r["victim"]))


class AliveIndex:
    """Sampled <=T state plus all raw deaths <=T, scoped to the current round."""
    def __init__(self, ticks: list[dict], events: list[dict]):
        self.snapshots: dict[int, dict] = {}
        for row in ticks:
            tick = int(row["tick"])
            frame = self.snapshots.setdefault(tick, {"round": int(row["round"]), "players": {}})
            if frame["round"] != int(row["round"]) or row["name"] in frame["players"]:
                raise ValueError("ambiguous raw snapshot")
            if not isinstance(row["is_alive"], bool):
                raise ValueError("raw sampled liveness is missing/unknown")
            frame["players"][row["name"]] = row["is_alive"]
        self.ticks = sorted(self.snapshots)
        self.deaths: dict[tuple[int, str], list[int]] = defaultdict(list)
        self.raw_deaths: dict[str, dict] = {}
        for row in events:
            if (row.get("event_name") or row.get("type")) != "player_death":
                continue
            tick, victim = int(row["tick"]), row.get("user_name")
            if not victim:
                raise ValueError("raw death has no victim")
            rnd = int(row["round"]) if row.get("round") is not None else self.round_at(tick)
            self.deaths[rnd, victim].append(tick)
            raw_id = event_id("raw", tick, victim)
            if raw_id in self.raw_deaths:
                raise ValueError("duplicate raw death identity")
            self.raw_deaths[raw_id] = row
        for deaths in self.deaths.values():
            deaths.sort()

    def snapshot_at(self, tick: int) -> tuple[int | None, dict | None]:
        at = bisect.bisect_right(self.ticks, tick) - 1
        if at < 0:
            return None, None
        snap = self.ticks[at]
        return snap, self.snapshots[snap]

    def round_at(self, tick: int) -> int:
        _, snap = self.snapshot_at(tick)
        if snap is None:
            raise ValueError(f"no round snapshot <= tick {tick}")
        return snap["round"]

    def status(self, player: str | None, tick: int, rnd: int) -> dict:
        snap_tick, snap = self.snapshot_at(tick)
        sampled = None if snap is None or snap["round"] != rnd else snap["players"].get(player)
        deaths = self.deaths.get((rnd, player), [])
        at = bisect.bisect_right(deaths, tick) - 1
        known = deaths[at] if at >= 0 else None
        alive = False if known is not None else sampled
        return {"snapshot_tick": snap_tick, "sampled_alive": sampled, "known_death_tick": known,
                "alive": alive, "status": "unknown" if alive is None else "alive" if alive else "dead",
                "boundary": "all raw deaths <=T; no sub-tick event ordering; same round"}


def generated_candidates(row: dict) -> list[GeneratedCandidate]:
    raw = row["meta"]["generated_candidates"]
    if not isinstance(raw, list):
        raise ValueError("generated_candidates must be present as a list")
    expected = {f.name for f in fields(GeneratedCandidate)}
    option_keys = {f.name for f in fields(PovOption)}
    result = []
    for item in raw:
        if set(item) != expected or any(set(opt) != option_keys for opt in item["pov_options"]):
            raise ValueError("incomplete or unknown generated candidate schema")
        result.append(GeneratedCandidate(**dict(item, pov_options=[PovOption(**opt) for opt in item["pov_options"]])))
    return result


def base_choice(row: dict) -> _Choice:
    trace = row["meta"]["frozen_value"]
    original = trace["original_choice"]
    # ordinary_choice reads only base.unit; these other fields retain the recorded choice.
    return _Choice(player_id=original["target"], score=trace["heuristic_choice_score"], reasons=[],
                   unit=original["unit"], clear_p0=original["clear_p0"], p0=original["p0"],
                   contact_override=original["contact_override"])


def player_evidence(player: str, row: dict, record: dict, features: dict[tuple[int, str], dict],
                    alive: AliveIndex, generated: list[GeneratedCandidate], base: _Choice) -> dict:
    tick, rnd = int(row["tick"]), int(row["round"])
    trace = row["meta"]["frozen_value"]
    live = alive.status(player, tick, rnd)
    rank = next((r for r in record["ranking"] if r["player"] == player), None)
    feature = features.get((tick, player))
    feature_status = "present" if feature is not None else "missing"
    if feature is not None and not all(isinstance(v, (int, float)) and math.isfinite(v) for v in feature.values()):
        feature_status = "nonfinite"
    supported = ordinary_choice(SimpleNamespace(tick=tick), generated, player, base)
    menu = player in trace["selected_menu"] if trace["menu_known"] else None
    retained = player == trace["original_choice"]["desired"]
    # Qualification is known only with all needed evidence. A missing feature isn't
    # ordinary non-support; even an ordinary-supported player may have no ranking.
    unknown = menu is None or live["alive"] is None or feature_status != "present"
    rejected = live["alive"] is False or menu is False or not (retained or supported)
    qualified = False if rejected else None if unknown else rank is not None
    protected = bool(trace["p0_protected"])
    return {"player": player, "liveness": live, "menu_membership": menu,
            "frozen_rank": None if rank is None else rank["rank"],
            "frozen_score": None if rank is None else rank["score"],
            "frozen_score_ties": [] if rank is None else [r["player"] for r in record["ranking"] if r["score"] == rank["score"]],
            "feature_status": feature_status, "features": feature,
            "ordinary_supported": supported is not None,
            "ordinary_binding": None if supported is None else supported[1],
            "original_rule_target_retained": retained,
            "qualified_before_protection": qualified,
            "replacement_allowed_by_protection": None if qualified is None else bool(qualified and not protected),
            "protected_same_tick": protected,
            "is_proposal": trace["proposal_target"] == player,
            "is_learned_selected": trace["learned_selected"] == player,
            "is_desired": row["desired_target"] == player,
            "is_final": row["target_player_id"] == player,
            "desired_but_guard_blocked": row["desired_target"] == player and row["target_player_id"] != player and bool(row["blocked_by"])}


def verify_selection(row: dict, record: dict, alive: AliveIndex,
                     generated: list[GeneratedCandidate], base: _Choice) -> None:
    """Reproduce only the logged ordinary selection, on this arm's frozen history."""
    trace = row["meta"]["frozen_value"]
    if trace["arm"] != MODEL_ARM or trace["menu_level"] != "engine" or trace["selection_policy"] != "event_preserving":
        raise ValueError("wrong policy arm/menu/selection policy")
    if trace["own_menus"] != own_menus(generated, trace["original_choice"]["desired"]):
        raise ValueError(f"own menu does not match generated candidates at {row['tick']}")
    if trace["selected_menu"] != trace["own_menus"]["engine"] or trace["menu_known"] != bool(generated):
        raise ValueError("selected menu/known status mismatch")
    if trace["reference_menus"] != record["menus"] or trace["reference_menu_known"] != record["menu_known"]:
        raise ValueError("reference menu mismatch")
    eligible = [r for r in record["ranking"] if r["player"] in trace["selected_menu"] and
                alive.status(r["player"], row["tick"], row["round"])["alive"] is True]
    proposal = eligible[0]["player"] if eligible else None
    if proposal != trace["proposal_target"]:
        raise ValueError(f"proposal mismatch at {row['tick']}")
    protected = base.p0 or base.clear_p0 or base.contact_override
    if protected != trace["p0_protected"]:
        raise ValueError("protection trace mismatch")
    selected, rejected = None, []
    if not protected:
        for item in eligible:
            player = item["player"]
            if player == trace["original_choice"]["desired"] or ordinary_choice(SimpleNamespace(tick=row["tick"]), generated, player, base):
                selected = player
                break
            rejected.append(player)
    if selected != trace["learned_selected"] or rejected != trace["rejected_unsupported_ordinary_players"]:
        raise ValueError(f"ordinary selection does not reproduce at {row['tick']}")
    final = row["meta"]["final_action"]
    if final["action"] != row["action"] or final["target"] != row["target_player_id"] or final["desired_target"] != row["desired_target"] or final["blocked_by"] != row["blocked_by"]:
        raise ValueError("row/final_action mismatch")


def compact_decision(row: dict) -> dict:
    return {key: row[key] for key in ("tick", "round", "source_line", "action", "input_pov", "input_story",
                                        "desired_target", "target_player_id", "winning_unit", "blocked_by", "reason_codes")} | {
        "editorial": row["meta"]["editorial"], "suggested_action": row["meta"]["suggested_action"],
        "switch_guard": row["meta"]["switch_guard"], "causal_liveness": row["causal_liveness"]}


def decision_evidence(row: dict, control: dict, record: dict, features: dict,
                      alive: AliveIndex, participants: list[str]) -> dict:
    if record["tick"] != row["tick"] or control["tick"] != row["tick"] or control["round"] != row["round"]:
        raise ValueError("decision/frozen/control time join mismatch")
    generated = generated_candidates(row)
    base = base_choice(row)
    verify_selection(row, record, alive, generated, base)
    return {"tick": row["tick"], "round": row["round"], "model": compact_decision(row),
            "rule": compact_decision(control), "model_frozen_value": row["meta"]["frozen_value"],
            "model_generated_candidates": row["meta"]["generated_candidates"],
            "rule_generated_candidates": control["meta"]["generated_candidates"],
            "ranking": record["ranking"], "frozen_record_status": record["status"],
            "frozen_record_line": record["source_line"], "feature_snapshot_tick": record["snapshot_tick"],
            "participants": [player_evidence(p, row, record, features, alive, generated, base) for p in participants]}


def carry_in(rows: list[dict], start: int, rnd: int, participants: list[str], alive: AliveIndex) -> dict:
    ticks = [r["tick"] for r in rows]
    at = bisect.bisect_left(ticks, start) - 1
    prior = rows[at] if at >= 0 and rows[at]["round"] == rnd else None
    # Strictly before the boundary; a boundary decision is represented among points.
    return {"boundary_tick": start, "source_decision_tick": None if prior is None else prior["tick"],
            "source_line": None if prior is None else prior["source_line"],
            "target": None if prior is None else prior["target_player_id"],
            "participant": None if prior is None else prior["target_player_id"] in participants,
            "target_liveness_at_boundary": None if prior is None else alive.status(prior["target_player_id"], start, rnd),
            "boundary": "last same-round decision strictly before start; no future backfill or candidate extrapolation"}


def camera_intervals(rows: list[dict], start: int, stop: int, rnd: int,
                     participants: list[str]) -> dict:
    """Piecewise membership including carry-in; do not backfill the first camera."""
    if start > stop:
        raise ValueError("reversed camera interval")
    prior = next((r for r in reversed(rows) if r["tick"] <= start and r["round"] == rnd), None)
    current = None if prior is None else prior["target_player_id"]
    source = None if prior is None else prior["source_line"]
    left, intervals = start, []
    changes = [r for r in rows if start < r["tick"] < stop and r["round"] == rnd]
    for row in changes:
        if row["tick"] > left:
            intervals.append({"start": left, "end_exclusive": row["tick"], "target": current,
                              "participant": None if current is None else current in participants,
                              "source_line": source})
        left, current, source = row["tick"], row["target_player_id"], row["source_line"]
    if left < stop:
        intervals.append({"start": left, "end_exclusive": stop, "target": current,
                          "participant": None if current is None else current in participants, "source_line": source})
    return {"intervals": intervals,
            "participant_ticks": sum(i["end_exclusive"] - i["start"] for i in intervals if i["participant"] is True),
            "unknown_ticks": sum(i["end_exclusive"] - i["start"] for i in intervals if i["participant"] is None),
            "boundary": "same-round logged camera identity, including carry-in; excludes death; not visibility"}


def flags(points: list[dict]) -> dict[str, bool]:
    evidence = [p for point in points for p in point["participants"]]
    return {
        "menu_seen": any(p["menu_membership"] is True for p in evidence),
        "ordinary_support_seen": any(p["ordinary_supported"] for p in evidence),
        "qualified_before_protection_seen": any(p["qualified_before_protection"] is True for p in evidence),
        "qualified_unprotected_seen": any(p["replacement_allowed_by_protection"] is True for p in evidence),
        "qualified_protected_same_tick_seen": any(p["qualified_before_protection"] is True and p["protected_same_tick"] for p in evidence),
        "ordinary_supported_protected_same_tick_seen": any(p["ordinary_supported"] and p["protected_same_tick"] for p in evidence),
        "learned_selected_participant_seen": any(p["is_learned_selected"] for p in evidence),
        "proposal_participant_seen": any(p["is_proposal"] for p in evidence),
        "desired_participant_seen": any(p["is_desired"] for p in evidence),
        "final_participant_seen": any(p["is_final"] for p in evidence),
        "desired_participant_guard_blocked_seen": any(p["desired_but_guard_blocked"] for p in evidence),
        "missing_or_nonfinite_feature_seen": any(p["feature_status"] != "present" for p in evidence),
        "unknown_menu_seen": any(p["menu_membership"] is None for p in evidence),
        "known_dead_participant_seen": any(p["liveness"]["known_death_tick"] is not None for p in evidence),
    }


def diagnose_case(event: dict, model_rows: list[dict], rule_rows: list[dict], ranks: dict[int, dict],
                  features: dict, alive: AliveIndex, search_ticks: int) -> dict:
    peak, start = event["peak_tick"], event["event_start_tick"]
    rnd = alive.round_at(peak)
    participants = list(dict.fromkeys([event["killer"], event["victim"]]))
    search_start = peak - search_ticks
    lower = min(search_start, start)
    rules = {r["tick"]: r for r in rule_rows}
    points = []
    for row in model_rows:
        if lower <= row["tick"] <= peak and row["round"] == rnd:
            point = decision_evidence(row, rules[row["tick"]], ranks[row["tick"]], features, alive, participants)
            point.update(in_search_predeath=search_start <= row["tick"] < peak,
                         in_action_predeath=start <= row["tick"] < peak, at_death_tick=row["tick"] == peak)
            points.append(point)
    search = [p for p in points if p["in_search_predeath"]]
    action = [p for p in points if p["in_action_predeath"]]
    death = [p for p in points if p["at_death_tick"]]
    intervals = {label: {"model": camera_intervals(model_rows, tick, peak, rnd, participants),
                         "rule": camera_intervals(rule_rows, tick, peak, rnd, participants)}
                 for label, tick in (("search", search_start), ("action", start))}
    for arm, rows in (("model", model_rows), ("rule", rule_rows)):
        prepeak = next((r for r in reversed(rows) if r["tick"] <= peak - 1 and r["round"] == rnd), None)
        if prepeak is None or (prepeak["target_player_id"] in participants) != boolean(event[arm]["participant_one_tick_before_peak"]):
            raise ValueError("frozen evaluation prepeak membership does not match camera history")
        if intervals["action"][arm]["participant_ticks"] != int(event[arm]["participant_ticks_during_action"]):
            raise ValueError("frozen evaluation action membership does not match camera intervals")
    return {"event_id": event["event_id"], "round": rnd, "killer": event["killer"], "victim": event["victim"],
            "peak_tick": peak, "event_start_tick": start, "start_source": event["start_source"],
            "rule_state": event["rule_state"], "model_state": event["model_state"],
            "player_link": "http://127.0.0.1:8796/player/director.html?" + urlencode({"tick": peak, "round": rnd}),
            "search_window": {"requested_start": search_start, "end_exclusive": peak, "seconds": search_ticks / 64,
                              "decision_count": len(search), "first_emitted_tick": search[0]["tick"] if search else None,
                              "boundary": "6-second predeath search; same round; no death-tick row"},
            "action_window": {"start_inclusive": start, "end_exclusive": peak, "ticks": peak - start,
                              "decision_count": len(action), "first_emitted_tick": action[0]["tick"] if action else None,
                              "boundary": "actual frozen event action start through death exclusive"},
            "carry_in": {label: {"model": carry_in(model_rows, tick, rnd, participants, alive),
                                 "rule": carry_in(rule_rows, tick, rnd, participants, alive)}
                         for label, tick in (("search", search_start), ("action", start))},
            "flags": {"search_predeath": flags(search), "action_predeath": flags(action), "death_tick": flags(death)},
            "camera_membership_intervals": intervals,
            "death_tick_decision_present": bool(death), "decision_points": points,
            "membership_at_peak_minus_one": {arm: event[arm]["participant_one_tick_before_peak"] for arm in ("model", "rule")},
            "frozen_event_records": {"model": event["model"], "rule": event["rule"]}}


def compare_event_sets(events: list[dict]) -> dict:
    rm = {e["event_id"] for e in events if e["rule_state"] == "miss"}
    mm = {e["event_id"] for e in events if e["model_state"] == "miss"}
    return {"n_events": len(events), "rule_miss": len(rm), "model_miss": len(mm),
            "shared_miss": sorted(rm & mm), "rule_only_miss": sorted(rm - mm), "model_only_miss": sorted(mm - rm),
            "predict_gained": [e["event_id"] for e in events if e["predict_change"] == 1],
            "predict_lost": [e["event_id"] for e in events if e["predict_change"] == -1],
            "predict_net": sum(e["predict_change"] for e in events),
            "state_transitions": dict(Counter(e["rule_state"] + " -> " + e["model_state"] for e in events))}


def load_inputs(replay_path: Path, comparison_path: Path) -> dict:
    import pyarrow.parquet as pq
    sources: dict[str, dict] = {}
    for path in (replay_path, comparison_path):
        sources[str(path.resolve())] = fingerprint(path)
    replay = read_json(replay_path)
    comparison = read_json(comparison_path)
    if replay["status"] != "completed" or replay["menu_level"] != "engine" or replay["selection_policy"] != "event_preserving":
        raise ValueError("diagnosis requires completed event-preserving engine replay")
    evaluation = comparison["meta"]["source"]["evaluations"]["fixed_engine"]
    summary = read_json(checked_file(evaluation["summary"], sources))
    csv_path = checked_file(evaluation["events_csv"], sources)
    if summary["sources"]["events"] != replay["inputs"]["events"]:
        raise ValueError("evaluation/replay event source mismatch")
    for source in replay["code"]:
        checked_file(source, sources)
    for key in ("contract_implementation", "evaluator"):
        checked_file(summary["sources"][key], sources)
    frozen = read_json(checked_file(replay["inputs"]["frozen_manifest"], sources))
    if frozen["status"] not in {"completed", "complete_inputs_native_capture_pending"}:
        raise ValueError("frozen ranking incomplete")
    for key in ("features.parquet", "predictions.jsonl", "model.joblib"):
        if frozen["outputs"][key] != replay["inputs"][key]:
            raise ValueError(f"frozen/replay source mismatch: {key}")
    for key in ("ticks", "events"):
        if frozen["target_inputs"][key] != replay["inputs"][key]:
            raise ValueError(f"frozen/replay target mismatch: {key}")
    for key in ("demo", "parse_meta", "rule_receipt"):
        checked_file(frozen["target_inputs"][key], sources)
    # Verify the models schema imported for the exact ordinary predicate too.
    code = frozen["code"]["tracked_code_sources"]
    checked_file(next(s for s in code if s["repo_path"] == "src/agentob/models.py"), sources)
    for source in IMPORTED_CODE.values():
        checked_file(source, sources)
    model_path = checked_file(replay["outputs"][MODEL_ARM], sources)
    rule_path = checked_file(replay["outputs"][RULE_ARM], sources)
    for arm in (MODEL_ARM, RULE_ARM):
        if replay["outputs"][arm] != summary["sources"][arm]:
            raise ValueError("evaluation/decision source mismatch")
    model_rows, rule_rows = read_log(model_path), read_log(rule_path)
    ranks_list = read_log(checked_file(replay["inputs"]["predictions.jsonl"], sources))
    if [r["tick"] for r in model_rows] != [r["tick"] for r in rule_rows] or [r["tick"] for r in model_rows] != [r["tick"] for r in ranks_list]:
        raise ValueError("unequal decision/frozen tick grids")
    if len(model_rows) != summary["decision_count_per_arm"]:
        raise ValueError("decision count mismatch")
    feature_names = frozen["recipe"]["features"]
    feature_rows = pq.read_table(checked_file(replay["inputs"]["features.parquet"], sources)).to_pylist()
    features = {}
    for row in feature_rows:
        key = (int(row["tick"]), row["player"])
        if row["match"] != replay["match"] or key in features:
            raise ValueError("mixed match/duplicate feature key")
        features[key] = {name: row[name] for name in feature_names}
    checked_file(replay["inputs"]["model.joblib"], sources)  # fingerprint only, no deserialization/inference
    ticks = pq.read_table(checked_file(replay["inputs"]["ticks"], sources)).to_pylist()
    raw_events = pq.read_table(checked_file(replay["inputs"]["events"], sources)).to_pylist()
    alive = AliveIndex(ticks, raw_events)
    for row, record in zip(model_rows, ranks_list):
        if record["match"] != replay["match"] or record["snapshot_tick"] is not None and record["snapshot_tick"] > row["tick"]:
            raise ValueError("frozen record match/future snapshot mismatch")
        ranked = record["ranking"]
        if sorted(ranked, key=lambda r: (-r["score"], r["player"])) != ranked or len({r["player"] for r in ranked}) != len(ranked):
            raise ValueError("ranking tie order/duplicate player mismatch")
        for rank, item in enumerate(ranked, 1):
            if item["rank"] != rank or not math.isfinite(item["score"]) or (row["tick"], item["player"]) not in features:
                raise ValueError("ranking/feature key mismatch")
        if row["round"] != alive.round_at(row["tick"]):
            raise ValueError("decision/raw snapshot round mismatch")
    with csv_path.open(newline="") as stream:
        events = paired_events(list(csv.DictReader(stream)), summary)
    if summary["parameters"]["tick_rate"] != 64:
        raise ValueError("this contract requires tick_rate64")
    for event in events:
        raw = alive.raw_deaths.get(event_id("raw", event["peak_tick"], event["victim"]))
        if raw is None or raw["attacker_name"] != event["killer"] or event["match"] != replay["match"]:
            raise ValueError("CSV event doesn't match raw death")
    return {"model_rows": model_rows, "rule_rows": rule_rows, "ranks": {r["tick"]: r for r in ranks_list},
            "features": features, "alive": alive, "events": events, "summary": summary,
            "replay": replay, "sources": sources, "feature_names": feature_names}


def case_summary(case: dict) -> dict:
    row = {key: case[key] for key in ("event_id", "round", "killer", "victim", "event_start_tick", "peak_tick", "rule_state", "model_state", "player_link")}
    for window, flag_set in case["flags"].items():
        row.update({window + "." + key: value for key, value in flag_set.items()})
    row["search_decisions"] = case["search_window"]["decision_count"]
    row["action_decisions"] = case["action_window"]["decision_count"]
    row["death_decision_present"] = case["death_tick_decision_present"]
    row["action_carry_in_model_participant"] = case["carry_in"]["action"]["model"]["participant"]
    row["action_model_participant_ticks_including_carry"] = case["camera_membership_intervals"]["action"]["model"]["participant_ticks"]
    return row


def write_csv(path: Path, rows: list[dict]) -> None:
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]) if rows else [])
        writer.writeheader()
        writer.writerows(rows)


def report_markdown(result: dict) -> str:
    sets, counts = result["event_comparison"], result["overlapping_case_counts"]
    lines = ["# 冻结模型 miss 逐时点诊断 v1", "", "".join(["当前单场 ", str(sets["n_events"]), " 个事件：Rule 与模型各 miss ", str(sets["model_miss"]), "；共同 miss ", str(len(sets["shared_miss"])), "。模型 predict 新增 ", str(len(sets["predict_gained"])), "、丢失 ", str(len(sets["predict_lost"])), "，净变化 ", str(sets["predict_net"]), "。"]), "", BOUNDARY, "",
             "每条记录来自冻结日志，使用真实 ordinary_choice 检查当前事件绑定，未重新评分。GBDT 值只排序，guard 的 margin 使用原事件启发式分数。死亡原事件 <=T 覆盖稀疏存活快照；同 tick 不推断子 tick 顺序。", "",
             "搜索窗为 [death−384, death)，动作窗为 [event_start, death)，死亡当刻单列。carry-in 只取窗开始前的同回合镜头，不把之前的候选延长至窗内。下面计数可重叠，只表示机制出现；候选支持、存活/feature/menu资格、保护许可、最终镜头和真实可见性是不同层。", "",
             "|标记（事件数）|6秒死亡前搜索|实际动作窗|死亡当刻|", "|---|---:|---:|---:|"]
    for key in counts["search_predeath"]:
        lines.append(f"|{key}|{counts['search_predeath'][key]}|{counts['action_predeath'][key]}|{counts['death_tick'][key]}|")
    lines += ["", "## 三个具体诊断问题", ""]
    for issue in result["issues"]:
        lines += [f"- {issue}"]
    lines += ["", "## 一个隔离诊断建议", "", result["isolated_diagnostic_suggestion"], "", "## miss 身份与 predict 变动", "",
              "Rule 独有 miss：" + ", ".join(sets["rule_only_miss"]),
              "模型独有 miss：" + ", ".join(sets["model_only_miss"]),
              "predict 新增：" + ", ".join(sets["predict_gained"]),
              "predict 丢失：" + ", ".join(sets["predict_lost"]), "",
              "## 37 例索引", "", "播放器源码支持 `?tick=&round=`，以下链接在本地产物已由源码核对；未做浏览器打开验证。播放器不支持 hash 定位。JSON 保留完整逐点 ranking/features、两臂日志行号、候选与保护/guard 证据。", "",
              "|事件|回合|动作窗|6秒支持/未保护资格|动作支持/未保护资格|到播放器|", "|---|---:|---|---|---|---|"]
    for case in result["cases"]:
        s, a = case["flags"]["search_predeath"], case["flags"]["action_predeath"]
        lines.append(f"|{case['event_id']}|{case['round']}|[{case['event_start_tick']},{case['peak_tick']})|{s['ordinary_support_seen']}/{s['qualified_unprotected_seen']}|{a['ordinary_support_seen']}/{a['qualified_unprotected_seen']}|[tick {case['peak_tick']}]({case['player_link']})|")
    lines += ["", "## 来源", "", "所有实际读取输入、精确候选逻辑与冻结模型内容均检查 SHA256/bytes，运行末再次检查未发生漂移。训练/validation/holdout 数据未读取，模型只校验文件指纹，没有加载或推理。", "", "|文件|bytes|SHA256|", "|---|---:|---|"]
    for source in result["sources"]:
        lines.append(f"|{source['path']}|{source['bytes']}|{source['sha256']}|")
    return "\n".join(lines) + "\n"


def report_html(result: dict) -> str:
    esc = lambda value: html.escape(str(value))
    blocks = ["<!doctype html><html lang=zh><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>Policy loss diagnosis v1</title><style>body{font:14px system-ui;background:#15191f;color:#e5edf6;margin:24px;max-width:1600px}a{color:#8fc9ff}table{border-collapse:collapse;width:100%;margin:16px 0}td,th{border:1px solid #46515d;padding:6px;text-align:left}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}details{margin:14px 0;padding:12px;background:#202731}summary{cursor:pointer}small{color:#b1bdcb}</style>",
              "<h1>冻结模型 miss 逐时点诊断 v1</h1><p>" + esc(BOUNDARY) + "</p>",
              "<p>6秒搜索窗与实际动作窗均排除死亡当刻；死亡当刻单列。候选支持不等于保护许可、可拍或可修复。链接使用播放器实际支持的 query，未做浏览器验证。</p>",
              "<pre>" + esc(json.dumps(result["event_comparison"], ensure_ascii=False, indent=2)) + "</pre>",
              "<pre>" + esc(json.dumps(result["overlapping_case_counts"], ensure_ascii=False, indent=2)) + "</pre>",
              "<ul>" + "".join("<li>" + esc(issue) + "</li>" for issue in result["issues"]) + "</ul><p>" + esc(result["isolated_diagnostic_suggestion"]) + "</p>",
              "<nav>" + " · ".join(f"<a href='#case-{i}'>{esc(case['event_id'])}</a>" for i, case in enumerate(result["cases"], 1)) + "</nav>"]
    for i, case in enumerate(result["cases"], 1):
        blocks.append(f"<section id='case-{i}'><h2>{i}. {esc(case['event_id'])} · R{case['round']}</h2><a href='{esc(case['player_link'])}'>播放器 tick {case['peak_tick']}</a>")
        blocks.append("<pre>" + esc(json.dumps({k: v for k, v in case.items() if k != "decision_points"}, ensure_ascii=False, indent=2)) + "</pre>")
        blocks.append("<table><tr><th>T / 窗口</th><th>原Rule→desired→final / guard</th><th>冻结参与者证据</th><th>来源/完整证据</th></tr>")
        for point in case["decision_points"]:
            model = point["model"]
            window = "death" if point["at_death_tick"] else "/".join(label for label, key in (("search", "in_search_predeath"), ("action", "in_action_predeath")) if point[key])
            party = [{k: p[k] for k in ("player", "liveness", "frozen_rank", "frozen_score", "feature_status", "menu_membership", "ordinary_supported", "qualified_before_protection", "replacement_allowed_by_protection", "desired_but_guard_blocked")} for p in point["participants"]]
            blocks.append(f"<tr><td>{point['tick']} {window}</td><td>{esc(point['model_frozen_value']['original_choice']['desired'])} → {esc(model['desired_target'])} → {esc(model['target_player_id'])}<br>{esc(model['blocked_by'])}</td><td><pre>{esc(json.dumps(party,ensure_ascii=False,indent=2))}</pre></td><td><details><summary>model:{model['source_line']} / rule:{point['rule']['source_line']} / rank:{point['frozen_record_line']}</summary><pre>{esc(json.dumps(point,ensure_ascii=False,indent=2))}</pre></details></td></tr>")
        blocks.append("</table></section>")
    blocks.append("<details><summary>所有来源 SHA256 / bytes</summary><pre>" + esc(json.dumps(result["sources"], indent=2)) + "</pre></details></html>")
    return "\n".join(blocks)


def diagnose(inputs: dict, expected_misses: int = 37) -> dict:
    misses = [e for e in inputs["events"] if e["model_state"] == "miss"]
    if len(misses) != expected_misses:
        raise ValueError(f"expected {expected_misses} model misses, got {len(misses)}")
    cases = [diagnose_case(e, inputs["model_rows"], inputs["rule_rows"], inputs["ranks"], inputs["features"], inputs["alive"],
                           inputs["summary"]["parameters"]["lead_search_ticks"]) for e in misses]
    counts = {window: {key: sum(c["flags"][window][key] for c in cases) for key in flags([])}
              for window in ("search_predeath", "action_predeath", "death_tick")}
    search, action, death = (counts[k] for k in ("search_predeath", "action_predeath", "death_tick"))
    unprotected_ids = [c["event_id"] for c in cases if c["flags"]["search_predeath"]["qualified_unprotected_seen"]]
    guarded_ids = [c["event_id"] for c in cases if c["flags"]["action_predeath"]["desired_participant_guard_blocked_seen"]]
    protection_units = Counter()
    guard_examples = []
    for case in cases:
        for point in case["decision_points"]:
            if not point["in_action_predeath"]:
                continue
            if any(p["qualified_before_protection"] is True and p["protected_same_tick"] for p in point["participants"]):
                protection_units[point["model_frozen_value"]["original_choice"]["unit"]] += 1
            if any(p["desired_but_guard_blocked"] for p in point["participants"]):
                trace = point["model_frozen_value"]
                guard_examples.append({"event_id": case["event_id"], "tick": point["tick"],
                                       "desired": point["model"]["desired_target"], "final": point["model"]["target_player_id"],
                                       "blocked_by": point["model"]["blocked_by"],
                                       "applied_heuristic_choice_score": trace["applied_heuristic_choice_score"],
                                       "heuristic_current_score": trace["heuristic_current_score"],
                                       "model_log_line": point["model"]["source_line"]})
    issues = [
        f"参与者的排序落后仍是可定位的机制：6秒死亡前只有 {search['qualified_unprotected_seen']} 例出现未保护资格（{', '.join(unprotected_ids)}），均未被 learned_selected 选中；这些时刻都在实际动作开始前。{search['ordinary_support_seen']}例普通支持不能当作同数量可替换：实际动作窗普通支持 {action['ordinary_support_seen']} 例，未保护资格 {action['qualified_unprotected_seen']} 例，死亡行另列支持 {death['ordinary_support_seen']} 例。",
        f"实际动作窗的同tick保护覆盖：{action['qualified_protected_same_tick_seen']} 例具备存活/feature/menu与普通绑定或原Rule目标资格时受保护，保护点原unit计数为 {dict(protection_units)}（按时点、非独立事件）。其中普通事件支持 {action['ordinary_supported_protected_same_tick_seen']} 例。需要核对被保护故事的当刻表达证据；未来击杀标签不能证明保护错误，也不能直接放开P0。",
        f"已选desired仍被guard挡住：6秒窗 {search['desired_participant_guard_blocked_seen']} 例，动作窗 {action['desired_participant_guard_blocked_seen']} 例（{', '.join(guarded_ids)}），记录的阻断为SWITCH_COST/MIN_DWELL/SOFT_BLOCKED_P0；动作窗示例当前启发式分数均0.75，而desired约0.26—0.39。GBDT只负责排序，没有进入这个guard分差；仅改排名不会消除这层阻断。",
    ]
    result = {"schema_version": 1, "kind": "frozen_policy_loss_diagnosis", "status": "completed",
              "created_at_utc": datetime.now(timezone.utc).isoformat(), "boundary": BOUNDARY,
              "match": inputs["replay"]["match"], "model_arm": MODEL_ARM, "rule_arm": RULE_ARM,
              "ordinary_predicate": "exact agentob.engines.frozen_value.ordinary_choice; base reasons not reconstructed (predicate only reads base.unit)",
              "no_policy_replay_or_rescoring": True, "native_picture_status": "not_verified", "human_acceptance": "not_verified", "D_complete": False,
              "input_boundaries": {"features": "manifest-frozen exact (match,tick,player) join; snapshot_tick<=T",
                                   "future_labels": "evaluation event identity/state only selects/describes retrospective cases; no target y or training rows read",
                                   "carry_in": "strictly before boundary, same round; no prior candidate eligibility extrapolation",
                                   "qualification": "menu known AND ranked with feature AND raw<=T live AND (ordinary support OR original Rule target); protection/guards separate; original base retention is not an ordinary replacement",
                                   "unknown": "missing/nonfinite feature, unknown menu or liveness yields qualified=null unless another known criterion already rejects; not ordinary unsupported",
                                   "flags": "flags summarize emitted decision points only; camera intervals separately include carry-in and are checked against frozen action membership",
                                   "links": "director.template.html supports ?tick=&round=; hash unsupported; browser not opened"},
              "event_comparison": compare_event_sets(inputs["events"]), "overlapping_case_counts": counts,
              "mechanism_examples": {"search_unprotected_case_ids": unprotected_ids,
                                     "action_guard_case_ids": guarded_ids,
                                     "action_qualified_protected_point_units": dict(protection_units),
                                     "action_guard_points": guard_examples,
                                     "counts_boundary": "point unit counts can repeat within one event; qualification includes original Rule retention, not just ordinary replacement"},
              "issues": issues, "isolated_diagnostic_suggestion": "优先建议保护窗口诊断，唯一因素聚焦 engagement_lock 最后接触证据年龄/剩余保护寿命：在冻结同历史的受保护时点核对 <=T 原始接触事件与当前候选证据，区分仍在续接的原故事与证据已陈旧的延续；保留其余P0、menu、guard与全部历史，不切镜头、不直接缩短保护、不用未来y选目标。当前被保护故事合理性保持unknown，43个engagement_lock时点也不是43个独立事件。low-margin abstain适合后续隔离检验额外切镜，当前动作窗未保护资格为0，尚无它能改善这些miss的证据。本报告仅提出建议，未执行这项诊断或policy实验。", 
              "guard_config": inputs["replay"]["guard_config"], "feature_names": inputs["feature_names"],
              "cases": cases, "all_event_comparisons": [{k: v for k, v in e.items() if k not in ("rule", "model")} for e in inputs["events"]],
              "sources": list(inputs["sources"].values())}
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replay-manifest", type=Path, default=ROOT / "data/derived/continuous-frozen-policy-v3-p0-engine/manifest.json")
    parser.add_argument("--comparison", type=Path, default=ROOT / "data/derived/player-comparison-v0/comparison.json")
    parser.add_argument("--out", type=Path, default=ROOT / "data/derived/policy-loss-diagnosis-v1")
    parser.add_argument("--report-prefix", type=Path, default=ROOT / "docs/visual-eval-v0/policy-loss-diagnosis-v1")
    parser.add_argument("--expected-misses", type=int, default=37)
    args = parser.parse_args()
    if not Path("/Volumes/ORICO").is_mount():
        raise RuntimeError("ORICO not mounted")
    inputs = load_inputs(args.replay_manifest, args.comparison)
    template = ROOT / "player/director.template.html"
    text = template.read_text()
    if "query.has('tick')" not in text or "clock.locate(requestedTick)" not in text:
        raise ValueError("player query locator contract changed; update diagnosis links explicitly")
    inputs["sources"][str(template)] = fingerprint(template)
    inputs["sources"][str(Path(__file__).resolve())] = fingerprint(Path(__file__))
    result = diagnose(inputs, args.expected_misses)
    for source in result["sources"]:
        checked_file(source)  # reject concurrent mutation before writing a completed report
    args.out.mkdir(parents=True, exist_ok=True)
    args.report_prefix.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    markdown, page = report_markdown(result), report_html(result)
    summaries = [case_summary(case) for case in result["cases"]]
    (args.out / "diagnosis.json").write_text(payload)
    (args.out / "README.md").write_text(markdown)
    (args.out / "index.html").write_text(page)
    write_csv(args.out / "case-summary.csv", summaries)
    write_csv(args.out / "event-comparison.csv", result["all_event_comparisons"])
    args.report_prefix.with_suffix(".json").write_text(payload)
    args.report_prefix.with_suffix(".md").write_text(markdown)
    args.report_prefix.with_suffix(".html").write_text(page)
    write_csv(args.report_prefix.with_suffix(".csv"), summaries)
    manifest = {"kind": result["kind"], "status": "completed", "sources": result["sources"],
                "n_model_miss_cases": len(result["cases"]), "n_all_event_comparisons": len(result["all_event_comparisons"]),
                "outputs": [fingerprint(p) for p in sorted(args.out.iterdir()) if p.is_file() and p.name != "manifest.json"],
                "boundary": BOUNDARY, "policy_changed": False, "D_complete": False}
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"status": "completed", "cases": len(result["cases"]), "event_comparison": result["event_comparison"],
                      "overlapping_case_counts": result["overlapping_case_counts"], "out": str(args.out)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
