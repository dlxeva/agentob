#!/usr/bin/env python3
"""Read-only diagnostics v2: nullable event support never bypasses frame/window checks.

Identity exposure is not visibility or overall viewing quality. Repeated recipes,
pair rows and decisions share match stories and are not independent samples.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from collections import Counter
import hashlib
import json
import math
from pathlib import Path
import sys

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
INPUT = ROOT / "data/derived/delayed-process-study-20261005"
HORIZONS = (0, 5, 10, 30)
MATCHES = ("mouz", "liquid", "furia")
SCOPES = ("live", "menu")
RECIPES = ("control", "handoff", "evidence_prior")


def fingerprint(path):
    path = Path(path).resolve()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def load_json(path):
    return json.loads(Path(path).read_text())


def read_rows(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def norm_side(value):
    return "T" if value in ("T", "TERRORIST") else "CT" if value == "CT" else None


def quantile(values, q):
    values = sorted(values)
    if not values:
        return None
    position = (len(values) - 1) * q
    low = int(position)
    high = min(low + 1, len(values) - 1)
    return values[low] + (values[high] - values[low]) * (position - low)


def describe(values):
    return {"n": len(values), "min": min(values) if values else None,
            "p50": quantile(values, .5), "p95": quantile(values, .95),
            "max": max(values) if values else None}


class Track:
    def __init__(self, rows, bounds):
        self.rows = rows
        self.ticks = [int(row["tick"]) for row in rows]
        if self.ticks != sorted(set(self.ticks)):
            raise ValueError("Decision ticks must be sorted and unique")
        self.segments = []
        for index, row in enumerate(rows):
            rn = int(row["round"])
            end = int(bounds[rn][1])
            if index + 1 < len(rows) and rows[index + 1]["round"] == rn:
                end = min(end, int(rows[index + 1]["tick"]))
            self.segments.append((int(row["tick"]), end, rn, row.get("target_player_id")))

    def at(self, tick, rn):
        index = bisect_right(self.ticks, tick) - 1
        if index < 0 or self.rows[index]["round"] != rn:
            return None
        return self.rows[index].get("target_player_id")

    def exposure(self, events, lo, hi, rn):
        # Sum a union of event-active intervals; overlapping events never double count.
        total = 0
        for start, end, round_id, target in self.segments:
            if round_id != rn or end <= lo or start >= hi:
                continue
            intervals = sorted((max(start, lo, e["start"]), min(end, hi, e["end"]))
                               for e in events if target in e["participants"]
                               and max(start, lo, e["start"]) < min(end, hi, e["end"]))
            last_end = None
            for a, b in intervals:
                total += max(0, b - max(a, last_end if last_end is not None else a))
                last_end = max(b, last_end if last_end is not None else b)
        return total


def fixed_events(evaluation, bounds, deaths):
    reference = evaluation["h0"]
    identity = lambda rows: {(key, r["killer"], r["victim"], r["event_start_tick"], r["peak_tick"])
                             for key, r in rows.items()}
    if any(identity(evaluation[f"h{h}"]) != identity(reference) for h in HORIZONS):
        raise ValueError("Event denominator/window changed between horizons")
    result = []
    for event_id, row in sorted(reference.items()):
        peak = int(row["peak_tick"])
        raw = deaths.get((peak, row["victim"]))
        if raw is None or raw.get("attacker_name") != row["killer"]:
            raise ValueError(f"Evaluation event has no matching raw death: {event_id}")
        rounds = [r for r, (lo, hi) in bounds.items() if lo <= peak <= hi]
        if len(rounds) != 1 or row["event_start_tick"] > peak:
            raise ValueError("Invalid or unbound action window")
        rn = rounds[0]
        result.append({"id": event_id, "round": rn,
                       "start": max(int(row["event_start_tick"]), bounds[rn][0]), "end": peak,
                       "start_clipped": row["event_start_tick"] < bounds[rn][0],
                       "participants": sorted({row["killer"], row["victim"]} - {None}),
                       "start_source": row.get("start_source")})
    return result


def story_groups(events):
    parents = list(range(len(events)))
    def find(i):
        while parents[i] != i:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i
    for i, a in enumerate(events):
        for j in range(i):
            b = events[j]
            if a["round"] == b["round"] and max(a["start"], b["start"]) <= min(a["end"], b["end"]) and set(a["participants"]) & set(b["participants"]):
                parents[find(i)] = find(j)
    groups = {}
    for i, event in enumerate(events):
        groups.setdefault(find(i), []).append(event)
    return [{"id": f"r{members[0]['round']}-story-{index:03d}", "round": members[0]["round"],
             "start": min(e["start"] for e in members), "end": max(e["end"] for e in members),
             "participants": sorted({p for e in members for p in e["participants"]}), "events": members}
            for index, members in enumerate(groups.values())]


def multi_line(events, tracks):
    groups = story_groups(events)
    pairs = []
    for i, a in enumerate(groups):
        for b in groups[:i]:
            lo, hi = max(a["start"], b["start"]), min(a["end"], b["end"])
            if a["round"] != b["round"] or lo >= hi or set(a["participants"]) & set(b["participants"]):
                continue
            metrics = {}
            for key, track in tracks.items():
                ea = track.exposure(a["events"], lo, hi, a["round"])
                eb = track.exposure(b["events"], lo, hi, a["round"])
                category = "both_partial" if ea and eb else "a_only" if ea else "b_only" if eb else "neither"
                members = a["events"] + b["events"]
                lost, peak_missed, partial = [], [], []
                for event in members:
                    amount = track.exposure([event], event["start"], event["end"], event["round"])
                    peak_hit = track.at(event["end"], event["round"]) in event["participants"]
                    if not peak_hit:
                        peak_missed.append(event["id"])
                    if amount == 0 and not peak_hit:
                        lost.append(event["id"])
                    if amount < event["end"] - event["start"]:
                        partial.append(event["id"])
                metrics[key] = {"choice": category, "a_exposure_ticks": ea, "b_exposure_ticks": eb,
                                "uncovered_overlap_ticks": hi - lo - ea - eb,
                                "lost_event_ids": lost, "peak_missed_event_ids": peak_missed,
                                "not_entire_action_event_ids": partial}
            pairs.append({"id": f"{b['id']}--{a['id']}", "round": a["round"], "a": a["id"], "b": b["id"],
                          "overlap_start_tick": lo, "overlap_end_tick": hi, "overlap_ticks": hi - lo,
                          "a_event_ids": [e["id"] for e in a["events"]], "b_event_ids": [e["id"] for e in b["events"]],
                          "horizons": metrics})
    # Connected overlapping pairs define an episode; pairs within it are coupled.
    components = []
    remaining = set(range(len(pairs)))
    while remaining:
        component = {remaining.pop()}
        stories = {p for i in component for p in (pairs[i]["a"], pairs[i]["b"])}
        changed = True
        while changed:
            changed = False
            for i in list(remaining):
                if stories & {pairs[i]["a"], pairs[i]["b"]}:
                    remaining.remove(i); component.add(i)
                    stories.update((pairs[i]["a"], pairs[i]["b"])); changed = True
        eid = f"multiline-{len(components):03d}"
        for i in component:
            pairs[i]["episode_id"] = eid
        components.append({"id": eid, "story_ids": sorted(stories), "pair_ids": sorted(pairs[i]["id"] for i in component),
                           "independent_pair_samples": False})
    summaries = {}
    for key in tracks:
        summaries[key] = {"pair_choice_counts": dict(Counter(p["horizons"][key]["choice"] for p in pairs)),
                          "unique_lost_event_ids": sorted({eid for p in pairs for eid in p["horizons"][key]["lost_event_ids"]})}
    return {"fixed_event_count": len(events), "story_count": len(groups), "multi_line_pair_count": len(pairs),
            "multi_line_episode_count": len(components), "stories": groups, "episodes": components,
            "pairs": pairs, "summary": summaries,
            "boundary": "Identity exposure in overlapping fixed action windows; no visibility/quality or independent-sample claim. Same events repeat across horizons/scopes/recipes."}


def timing(rows):
    values, actual, planning, events_support, frames_support = [], [], [], [], []
    missing = invalid = clipped = empty = validated = missing_event_support = 0
    records = []
    core = ("requested_horizon_ticks", "cutoff_tick", "publish_tick", "max_frame_support_tick")
    for row in rows:
        m = row.get("meta", {}).get("runner_measurement", {})
        value = m.get("decide_wall_ms")
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
            values.append(value)
        else:
            missing += 1
        p = int(row["tick"])
        missing_fields = [key for key in core if key not in m]
        null_core = [key for key in core if key in m and m[key] is None]
        if missing_fields or null_core:
            invalid += 1
            records.append({"publish_tick": p, "status": "unknown_window_measurement",
                            "missing_fields": missing_fields, "null_required_fields": null_core})
            continue
        cutoff = int(m["cutoff_tick"])
        lookahead = row.get("meta", {}).get("lookahead", {})
        pc = lookahead.get("planning_cutoff_tick")
        # Validate the non-event boundaries first. A legitimately empty event
        # collection must not allow unauthorized frame support to escape checking.
        if m["publish_tick"] != p or cutoff < p or cutoff > p + m["requested_horizon_ticks"] or not p <= m["max_frame_support_tick"] <= cutoff:
            raise ValueError("Unauthorized measurement window")
        if pc is not None and not p <= pc <= cutoff:
            raise ValueError("Unauthorized planning cutoff")
        validated += 1
        actual.append(cutoff - p)
        clipped += cutoff - p < m["requested_horizon_ticks"]
        if pc is not None:
            planning.append(pc - p)
        frames_support.append(m["max_frame_support_tick"] - p)
        event_span = None
        if "max_event_support_tick" not in m:
            invalid += 1
            missing_event_support += 1
            status = "unknown_event_support_field"
        elif m["max_event_support_tick"] is None:
            # Presence with a null value is the source's explicit empty-support
            # encoding. If the event count is recorded, require consistency.
            count = m.get("future_event_count")
            if count is not None and count != 0:
                raise ValueError("Null event support with nonempty future event count")
            empty += 1
            status = "validated_empty_event_window"
        else:
            if m["max_event_support_tick"] > cutoff:
                raise ValueError("Unauthorized event support window")
            event_span = max(0, m["max_event_support_tick"] - p)
            events_support.append(event_span)
            status = "validated_supported_event_window"
        records.append({"publish_tick": p, "round": row["round"], "status": status,
                        "requested_until_tick": p + m["requested_horizon_ticks"],
                        "input_cutoff_tick": cutoff, "planning_cutoff_tick": pc,
                        "max_event_support_tick": m.get("max_event_support_tick"),
                        "event_support_future_span_ticks": event_span,
                        "max_frame_support_tick": m["max_frame_support_tick"],
                        "decide_wall_ms": value})
    return {"decision_rows": len(rows), "decide_wall_ms": describe(values), "missing_or_invalid_timing_rows": missing,
            "input_future_span_ticks": describe(actual), "planning_future_span_ticks": describe(planning),
            "event_support_future_span_ticks": describe(events_support), "frame_support_future_span_ticks": describe(frames_support),
            "event_support_span_basis": "Only rows with numeric event support enter span quantiles; explicit null empty windows stay null and are counted separately, never replaced by zero.",
            "clipped_input_window_rows": clipped, "unknown_window_rows": invalid,
            "empty_event_window_rows": empty, "missing_event_support_field_rows": missing_event_support,
            "validated_core_window_rows": validated, "windows": records,
            "measurement_scope": "Recorded offline perf_counter around planner.decide only; excludes input/window preparation, I/O, client rendering, transport and live buffer.",
            "deployment_latency_verified": False, "actual_over_budget_fallback_verified": False,
            "boundary": "Requested future window is permitted information, not measured compute delay or an online SLA."}


def suspense(frames, raw_ticks, raw_events, teams_by_round, tracks, bounds):
    by_round = {}
    for row in raw_ticks:
        by_round.setdefault(int(row["round"]), {}).setdefault(int(row["tick"]), []).append(row)
    snapshot_ticks = {rn: sorted(values) for rn, values in by_round.items()}
    ends, starts, deaths = {}, {}, {}
    for row in raw_events:
        kind = row.get("type") or row.get("event_name")
        if kind in ("round_start", "round_end") and row.get("round") is not None:
            (starts if kind == "round_start" else ends).setdefault(int(row["round"]), []).append(row)
        if kind == "player_death":
            for rn, (lo, hi) in bounds.items():
                if lo <= row["tick"] <= hi:
                    deaths.setdefault(rn, []).append(row)
    candidate = []
    for frame in frames:
        live = frame["live_players"]
        if len(live) != 2:
            continue
        rn, p = int(frame["round"]), int(frame["tick"])
        sides = {name: norm_side(teams_by_round.get(str(rn), {}).get(name)) for name in live}
        reason = None
        if None in sides.values():
            reason = "unknown_roster_team"
        elif len(set(sides.values())) != 2:
            continue  # Two players of the same side do not form a 1v1.
        round_ends = [r for r in ends.get(rn, []) if r["tick"] >= p]
        round_starts = [r for r in starts.get(rn, []) if r["tick"] <= p]
        end_row = min(round_ends, key=lambda r: r["tick"]) if round_ends else None
        start = max((r["tick"] for r in round_starts), default=None)
        if end_row is None or start is None:
            reason = reason or "unknown_combat_round_boundary"
        winner_side = norm_side(end_row.get("winner")) if end_row else None
        if winner_side is None:
            reason = reason or "unknown_round_winner"
        available = snapshot_ticks.get(rn, [])
        index = bisect_right(available, p) - 1
        sample = by_round[rn][available[index]] if index >= 0 else []
        # Death events observed by P correct sampled alive flags; no future death is used for the roster.
        dead_at_p = {d.get("user_name") for d in deaths.get(rn, []) if d["tick"] <= p and (start is None or d["tick"] >= start)}
        if not sample or {r["name"] for r in sample} != set(teams_by_round.get(str(rn), {})) or (start is not None and available[index] < start):
            reason = reason or "unknown_or_incomplete_raw_roster"
        corrected = set()
        for row in sample:
            if row["name"] in dead_at_p:
                continue
            alive, health = row.get("is_alive"), row.get("health")
            if alive is None or health is None or bool(alive) != (health > 0):
                reason = reason or "unknown_or_conflicting_raw_alive_flags"
            if alive and health and health > 0:
                corrected.add(row["name"])
            if row["name"] in sides and norm_side(row.get("team_name")) != sides[row["name"]]:
                reason = reason or "unknown_or_conflicting_raw_team"
        if corrected != set(live):
            reason = reason or "raw_and_planning_roster_mismatch"
        candidate.append({"tick": p, "round": rn, "players": sorted(live), "sides": sides,
                          "status": "unknown" if reason else "verified_1v1", "unknown_reason": reason,
                          "source_round_end_tick": end_row["tick"] if end_row else None,
                          "winner": next((name for name in live if sides[name] == winner_side), None) if not reason else None,
                          "sample_tick": available[index] if index >= 0 else None})
    stages = []
    for fact in candidate:
        prior = stages[-1] if stages else None
        if prior is not None and prior["round"] == fact["round"] and prior["players"] == fact["players"] and prior["status"] == fact["status"] and prior["unknown_reason"] == fact["unknown_reason"]:
            prior["publish_facts"].append(fact)
        else:
            stage = {k: fact[k] for k in ("round", "players", "status", "unknown_reason", "winner", "source_round_end_tick")}
            stage.update(id=f"r{fact['round']}-1v1-{len(stages):03d}", start_tick=fact["tick"], publish_facts=[fact])
            stages.append(stage)
    for stage in stages:
        rn, lo = stage["round"], stage["start_tick"]
        next_death = min((d["tick"] for d in deaths.get(rn, []) if d["tick"] > lo and d.get("user_name") in stage["players"]), default=None)
        ends_at = [t for t in (next_death, stage["source_round_end_tick"], bounds[rn][1]) if t is not None]
        hi = min(ends_at)
        stage["end_tick"] = hi
        stage["horizons"] = {}
        if stage["status"] != "verified_1v1":
            continue
        loser = next(p for p in stage["players"] if p != stage["winner"])
        stage["loser"] = loser
        stage["winner_basis"] = "Player on the source round_end winning side among the two live opponents at P; not a claim of individual duel survival or suspense quality."
        for key, track in tracks.items():
            winner_ticks = track.exposure([{"start": lo, "end": hi, "participants": [stage["winner"]]}], lo, hi, rn)
            loser_ticks = track.exposure([{"start": lo, "end": hi, "participants": [loser]}], lo, hi, rn)
            choices = [track.at(f["tick"], rn) for f in stage["publish_facts"]]
            stage["horizons"][key] = {"first_publish_target": track.at(lo, rn),
                                      "selected_subsequent_winner_at_entry": track.at(lo, rn) == stage["winner"],
                                      "winner_publish_count": choices.count(stage["winner"]), "publish_count": len(choices),
                                      "winner_exposure_ticks": winner_ticks, "loser_exposure_ticks": loser_ticks,
                                      "loser_had_any_camera": loser_ticks > 0 or loser in choices}
    verified = [s for s in stages if s["status"] == "verified_1v1"]
    return {"two_opposing_player_publish_frames": len(candidate), "verified_stage_count": len(verified),
            "unknown_stage_count": len(stages) - len(verified), "stages": stages,
            "summary": {key: {"entry_selected_winner_stages": sum(s["horizons"][key]["selected_subsequent_winner_at_entry"] for s in verified),
                              "loser_without_camera_stages": sum(not s["horizons"][key]["loser_had_any_camera"] for s in verified),
                              "denominator_verified_stages": len(verified)} for key in tracks},
            "boundary": "Known-result calibration diagnostic. Winner-side bias does not imply poor suspense or viewing quality; first entry is first sampled P of a verified live 1v1, not a human suspense rating."}


def compare_group(current, prior):
    if current["demo_sha256"] != prior["demo_sha256"] or current["multi_line"]["stories"] != prior["multi_line"]["stories"]:
        raise ValueError("Old/new diagnostic fixed story denominator differs")
    before = {p["id"]: p for p in prior["multi_line"]["pairs"]}
    after = {p["id"]: p for p in current["multi_line"]["pairs"]}
    if set(before) != set(after):
        raise ValueError("Old/new multi-line overlap pair denominator differs")
    result = {}
    for key in (f"h{h}" for h in HORIZONS):
        old_lost = set(prior["multi_line"]["summary"][key]["unique_lost_event_ids"])
        new_lost = set(current["multi_line"]["summary"][key]["unique_lost_event_ids"])
        result[key] = {"lost_event_ids_added": sorted(new_lost - old_lost), "lost_event_ids_removed": sorted(old_lost - new_lost),
                       "old_unique_lost_event_count": len(old_lost), "new_unique_lost_event_count": len(new_lost),
                       "changed_overlap_pairs": [{"id": ident, "episode_id": after[ident]["episode_id"],
                                                   "round": after[ident]["round"],
                                                   "start_tick": after[ident]["overlap_start_tick"], "end_tick": after[ident]["overlap_end_tick"],
                                                   "before": before[ident]["horizons"][key], "after": after[ident]["horizons"][key]}
                                                  for ident in after if before[ident]["horizons"][key] != after[ident]["horizons"][key]],
                       "old_suspense": prior["suspense"]["summary"][key], "new_suspense": current["suspense"]["summary"][key],
                       "old_decide_wall_ms": prior["offline_timing"][key]["decide_wall_ms"],
                       "new_decide_wall_ms": current["offline_timing"][key]["decide_wall_ms"]}
    return result


def run(input_root=INPUT, out=None, *, verified_handoff_v2=False, comparison_v1=None):
    input_root = Path(input_root).resolve()
    out = Path(out or input_root / ("tradeoff-diagnostics-window-v2/accepted-v1/verified-handoff-v2" if verified_handoff_v2 else "tradeoff-diagnostics-window-v2/accepted-v1/original-process-v1")).resolve()
    if out.exists() and any(out.iterdir()):
        raise ValueError("Refusing to overwrite existing diagnostics")
    out.mkdir(parents=True, exist_ok=True)
    cache, inputs = {}, {}
    code_before = fingerprint(Path(__file__))
    def bind(path, expected=None):
        path = Path(path).resolve()
        if path not in cache:
            cache[path] = fingerprint(path)
        fact = cache[path]
        if expected and (fact["sha256"] != expected["sha256"] or fact["bytes"] != expected["bytes"]):
            raise ValueError(f"Receipt input changed: {path}")
        inputs[str(path)] = fact
        return path
    datasets = {}
    summaries, comparisons = {}, {}
    for match in MATCHES:
        for scope in SCOPES:
            denominator = None
            for recipe in (("handoff",) if verified_handoff_v2 else RECIPES):
                name = f"verified-{match}-{scope}-handoff-v2" if verified_handoff_v2 else f"{match}-{scope}-{recipe}-v1"
                directory = input_root / name
                receipt = load_json(bind(directory / "probe-receipt.json"))
                facts = {str(Path(f["path"]).resolve()): f for f in receipt["source_files"]}
                source = Path(receipt["source_study"])
                def source_file(path):
                    path = Path(path).resolve()
                    if str(path) not in facts:
                        raise ValueError(f"Source file not bound by probe receipt: {path}")
                    return bind(path, facts[str(path)])
                frames_path = source_file(source / "planning-frames.jsonl")
                raw_e = source_file(next(Path(f["path"]) for f in facts.values() if Path(f["path"]).name == "events.parquet"))
                raw_t = source_file(next(Path(f["path"]) for f in facts.values() if Path(f["path"]).name == "ticks.parquet"))
                source_file(source / "study-receipt.json")
                source_world = source_file(source / "study-world.json")
                dataset_key = (str(frames_path), str(raw_e), str(raw_t))
                if dataset_key not in datasets:
                    bound_world = load_json(source_world)
                    datasets[dataset_key] = (read_rows(frames_path), pl.read_parquet(raw_e).to_dicts(), pl.read_parquet(raw_t).select("tick", "round", "name", "team_name", "is_alive", "health").to_dicts(),
                                             {k: bound_world[k] for k in ("roundBounds", "teamByRound", "players")})
                frames, raw_events, raw_ticks, source_world_identity = datasets[dataset_key]
                world = load_json(bind(directory / "study-world.json"))
                if world["meta"]["demoSha"] != receipt["source_sha"]:
                    raise ValueError("Probe world/source demo mismatch")
                if any(world[k] != v for k, v in source_world_identity.items()):
                    raise ValueError("Probe world roster/bounds differ from source-verified world")
                bounds = {int(k): tuple(v) for k, v in world["roundBounds"].items()}
                rows = {f"h{h}": read_rows(bind(directory / f"decisions_h{h}.jsonl")) for h in HORIZONS}
                grid = [(f["tick"], f["round"]) for f in frames]
                if any([(r["tick"], r["round"]) for r in rs] != grid for rs in rows.values()):
                    raise ValueError("Four-horizon/planning grids differ")
                evaluation = load_json(bind(directory / "evaluation-events.json"))
                deaths = {}
                for raw in raw_events:
                    if (raw.get("type") or raw.get("event_name")) != "player_death":
                        continue
                    key = (int(raw["tick"]), raw.get("user_name"))
                    if key in deaths:
                        raise ValueError("Duplicate raw death identity makes window binding ambiguous")
                    deaths[key] = raw
                events = fixed_events(evaluation, bounds, deaths)
                signature = json.dumps(events, sort_keys=True)
                if denominator is None:
                    denominator = signature
                elif denominator != signature:
                    raise ValueError("Recipe changed fixed windows")
                tracks = {key: Track(rs, bounds) for key, rs in rows.items()}
                multi = multi_line(events, tracks)
                susp = suspense(frames, raw_ticks, raw_events, world["teamByRound"], tracks, bounds)
                clock = {key: timing(rs) for key, rs in rows.items()}
                result = {"schema": "delayed_tradeoff_diagnostics_window_v2", "input_generation": "verified-handoff-v2" if verified_handoff_v2 else "original-process-v1",
                          "group": name, "demo_sha256": receipt["source_sha"],
                          "source_probe_receipt": cache[(directory / "probe-receipt.json").resolve()],
                          "source_planner_implementation_recorded_by_probe": receipt["implementation"],
                          "multi_line": multi, "suspense": susp, "offline_timing": clock}
                (out / f"{name}.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
                summaries[name] = {"demo_sha256": receipt["source_sha"], "event_count": len(events),
                                   "multi_line_episode_count": multi["multi_line_episode_count"], "multi_line_pair_count": multi["multi_line_pair_count"],
                                   "multi_line": multi["summary"], "suspense": susp["summary"],
                                   "suspense_unknown_stages": susp["unknown_stage_count"],
                                   "offline_timing": {key: {k: v for k, v in value.items() if k != "windows"} for key, value in clock.items()}}
                if comparison_v1 is not None:
                    reference = Path(comparison_v1)
                    prior_receipt = load_json(bind(reference / "diagnostics-receipt.json"))
                    output_facts = {str(Path(f["path"]).resolve()): f for f in prior_receipt["outputs"]}
                    comparisons[name] = {}
                    for old_recipe in ("control", "handoff"):
                        old_path = (reference / f"{match}-{scope}-{old_recipe}-v1.json").resolve()
                        if str(old_path) not in output_facts:
                            raise ValueError("Old comparison result is not bound by frozen diagnostic receipt")
                        old = load_json(bind(old_path, output_facts[str(old_path)]))
                        comparisons[name][f"versus_original_{old_recipe}_v1"] = compare_group(result, old)
                print(json.dumps({"group": name, "episodes": multi["multi_line_episode_count"], "pairs": multi["multi_line_pair_count"], "verified_1v1": susp["verified_stage_count"], "unknown_1v1": susp["unknown_stage_count"]}), flush=True)
    summary = {"schema": "delayed_tradeoff_diagnostics_window_v2", "input_generation": "verified-handoff-v2" if verified_handoff_v2 else "original-process-v1", "groups": summaries,
               "group_count": len(summaries), "horizon_log_count": 4 * len(summaries),
               "boundaries": ["Posthoc calibration only; no policy/default/model changes or new trials.",
                              "Repeated recipes/scopes/horizons use the same matches and coupled stories; counts are descriptive, not independent sample evidence.",
                              "Identity proxies do not prove first-person visibility, suspense quality or overall camera quality.",
                              "No live buffer, deployment delay or actual over-budget fallback was exercised."]}
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n")
    if comparisons:
        (out / "comparison-to-original-v1.json").write_text(json.dumps({"groups": comparisons, "boundary": "Same stories/matches, correlated before-after diagnostic; additional recipe generations are not new independent samples."}, ensure_ascii=False, indent=2) + "\n")
    # Rehash consumed input paths after the read-only run; code and outputs are separately bound.
    for path, old in inputs.items():
        if fingerprint(path) != old:
            raise ValueError(f"Input mutated during diagnostics: {path}")
    if fingerprint(Path(__file__)) != code_before:
        raise ValueError("Diagnostic implementation mutated during run")
    manifest = {"kind": "delayed_tradeoff_diagnostics_window_receipt_v2", "status": "descriptive_offline_calibration",
                "code": [code_before], "tests": [fingerprint(ROOT / "tests/test_delayed_tradeoffs_v2.py")], "inputs": sorted(inputs.values(), key=lambda f: f["path"]),
                "outputs": [fingerprint(p) for p in sorted(out.glob("*.json"))],
                "python_version": sys.version, "polars_version": pl.__version__,
                "group_count": len(summaries), "horizon_log_count": 4 * len(summaries),
                "input_generation": summary["input_generation"],
                "command_arguments": sys.argv[1:],
                "input_sha_rechecked_after_run": True, "default_changed": False, "trained": False}
    (out / "diagnostics-receipt.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-root", type=Path, default=INPUT)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--verified-handoff-v2", action="store_true")
    parser.add_argument("--comparison-v1", type=Path)
    args = parser.parse_args()
    run(args.input_root, args.out, verified_handoff_v2=args.verified_handoff_v2, comparison_v1=args.comparison_v1)
