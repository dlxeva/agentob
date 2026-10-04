#!/usr/bin/env python3
"""Select reproducible posthoc diagnostics and prepare native POV requests.

This tool consumes frozen predictions; it never trains, predicts, or controls CS2.
Future labels classify diagnostic cases only. Native and human results stay blank.
"""
from __future__ import annotations

import argparse
import bisect
import hashlib
import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

BUCKETS = ("same_menu_gain", "same_menu_loss", "same_pick", "menu_expansion_change")
REQUESTED = {"width": 1920, "height": 1080, "fps": 60, "game_audio_if_available": True}
BOUNDARY = (
    "Posthoc diagnostic selection from one demo, not an independent test set or a visual success rate. "
    "The newly frozen snapshot ranker has no learned KEEP/SWITCH policy. "
    "Native capture has not run; all human visual judgments are blank."
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def fingerprint(path: Path) -> dict[str, Any]:
    return {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": sha256(path)}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    if any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"Expected JSON objects: {path}")
    return rows


def unique_ticks(rows: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    result = {}
    for row in rows:
        tick = row.get("tick")
        if isinstance(tick, bool) or not isinstance(tick, int) or tick in result:
            raise ValueError("Ticks must be unique integers")
        result[tick] = row
    return dict(sorted(result.items()))


def event_kind(row: dict[str, Any]) -> str | None:
    return row.get("event_name") or row.get("type")


def round_windows(
    events: list[dict[str, Any]], ticks: list[dict[str, Any]],
) -> list[dict[str, int]]:
    """Use actual freeze/end events; no synthetic or ordinal round-bound fallback."""
    snapshot_rounds: dict[int, set[int]] = defaultdict(set)
    for row in ticks:
        if row.get("round") is not None:
            snapshot_rounds[int(row["tick"])].add(int(row["round"]))
    times = sorted(snapshot_rounds)
    freezes = sorted({int(row["tick"]) for row in events if event_kind(row) == "round_freeze_end"})
    ends = sorted({int(row["tick"]) for row in events if event_kind(row) == "round_end"})
    result = []
    seen = set()
    for index, start in enumerate(freezes):
        stop_before = freezes[index + 1] if index + 1 < len(freezes) else math.inf
        candidates = [end for end in ends if start < end < stop_before]
        pos = bisect.bisect_right(times, start) - 1
        if not candidates or pos < 0 or len(snapshot_rounds[times[pos]]) != 1:
            continue
        round_id = next(iter(snapshot_rounds[times[pos]]))
        if round_id in seen:
            raise ValueError(f"Ambiguous live windows for round {round_id}")
        seen.add(round_id)
        result.append({"round": round_id, "freeze_end_tick": start, "round_end_tick": candidates[0]})
    if not result:
        raise ValueError("No source-verified round_freeze_end / round_end windows")
    return result


def window_at(tick: int, rounds: list[dict[str, int]]) -> dict[str, int] | None:
    return next((row for row in rounds if row["freeze_end_tick"] <= tick <= row["round_end_tick"]), None)


def normalize_events(
    events: list[dict[str, Any]], rounds: list[dict[str, int]], near_ticks: int,
) -> list[dict[str, Any]]:
    """Group nearby hurt/death events for the same unordered pair in one round."""
    unique: dict[str, dict[str, Any]] = {}
    for row in events:
        kind = event_kind(row)
        if kind not in {"player_death", "player_hurt"}:
            continue
        if kind == "player_hurt" and not (row.get("dmg_health") or 0) > 0:
            continue
        tick = int(row["tick"])
        span = window_at(tick, rounds)
        actor, victim = row.get("attacker_name"), row.get("user_name")
        if span is None or not actor or not victim or actor == victim:
            continue
        key = f"r{span['round']}:{kind}:{tick}:{actor}>{victim}"
        if key in unique:
            unique[key]["source_occurrences"] += 1
            continue
        unique[key] = {
            "event_key": key, "tick": tick, "round": span["round"], "type": kind,
            "actor": actor, "victim": victim, "damage": row.get("dmg_health"),
            "source_occurrences": 1,
        }
    rows = sorted(unique.values(), key=lambda r: (r["round"], r["tick"], r["type"], r["actor"], r["victim"]))
    previous: dict[tuple[Any, ...], dict[str, Any]] = {}
    for row in rows:
        pair = tuple(sorted((row["actor"], row["victim"])))
        pair_key = (row["round"], *pair)
        prev = previous.get(pair_key)
        row["engagement_group"] = (
            prev["engagement_group"] if prev and row["tick"] - prev["tick"] <= near_ticks
            else f"r{row['round']}:pair:{pair[0]}:{pair[1]}:t{row['tick']}"
        )
        previous[pair_key] = row
    return rows


def anchor_for(
    events: list[dict[str, Any]], tick: int, players: set[str], round_id: int, horizon_ticks: int,
) -> dict[str, Any] | None:
    relevant = [
        row for row in events if row["round"] == round_id and tick < row["tick"] <= tick + horizon_ticks
        and players.intersection({row["actor"], row["victim"]})
    ]
    return min(relevant, key=lambda row: (
        0 if row["type"] == "player_death" else 1, row["tick"], row["actor"], row["victim"], row["event_key"],
    )) if relevant else None


class Identities:
    def __init__(
        self, ticks: list[dict[str, Any]], events: list[dict[str, Any]] | None = None,
        rounds: list[dict[str, int]] | None = None,
    ):
        self.rows: dict[str, list[dict[str, Any]]] = defaultdict(list)
        self.ids: dict[str, set[tuple[Any, Any]]] = defaultdict(set)
        for row in ticks:
            if row.get("name"):
                name = str(row["name"])
                self.rows[name].append(row)
                self.ids[name].add((row.get("steamid"), row.get("player_id")))
        for rows in self.rows.values():
            rows.sort(key=lambda row: int(row["tick"]))
        self.times = {name: [int(row["tick"]) for row in rows] for name, rows in self.rows.items()}
        self.folded: dict[str, list[str]] = defaultdict(list)
        for name in self.rows:
            self.folded[name.casefold()].append(name)
        # A sampled alive flag can precede a known death inside the sampling gap.
        # Index raw deaths independently of diagnostic combat normalization: world
        # and self-inflicted deaths still invalidate a fixed first-person target.
        self.deaths: dict[tuple[int, str], list[int]] = defaultdict(list)
        for event in events or []:
            if event_kind(event) != "player_death":
                continue
            victim = event.get("victim") or event.get("user_name")
            tick = int(event["tick"])
            span = window_at(tick, rounds or [])
            round_id = span["round"] if span else event.get("round")
            if victim and round_id is not None:
                self.deaths[(int(round_id), str(victim))].append(tick)
        for times in self.deaths.values():
            times.sort()

    def death_tick(self, name: str, round_id: int) -> int | None:
        times = self.deaths.get((round_id, name), [])
        return times[0] if times else None

    def life_status(self, name: str, tick: int, round_id: int) -> dict[str, Any]:
        snap = self.snapshot(name, tick, round_id)
        death = self.death_tick(name, round_id)
        known_dead = death is not None and death <= tick
        sampled_alive = bool(snap["is_alive"]) if snap else None
        return {
            "alive": False if known_dead else sampled_alive,
            "snapshot_alive": sampled_alive,
            "snapshot_tick": int(snap["tick"]) if snap else None,
            "known_death_tick": death,
            "actual_known_dead": known_dead,
        }

    def snapshot(self, name: str, tick: int, round_id: int) -> dict[str, Any] | None:
        pos = bisect.bisect_right(self.times.get(name, []), tick) - 1
        if pos < 0:
            return None
        row = self.rows[name][pos]
        return row if row.get("round") == round_id else None

    def identity(self, name: str) -> dict[str, Any]:
        if not isinstance(name, str) or len(self.folded.get(name.casefold(), [])) != 1:
            raise ValueError("player_name_missing_or_ambiguous")
        canonical = self.folded[name.casefold()][0]
        if canonical != name or len(self.ids[canonical]) != 1:
            raise ValueError("player_identity_not_unique")
        steamid, player_id = next(iter(self.ids[canonical]))
        if not isinstance(steamid, str) or not steamid.isdigit() or not player_id:
            raise ValueError("player_identity_invalid")
        return {"name": canonical, "steamid": steamid, "source_player_id": player_id}

    def verify(self, name: str, tick: int, round_id: int) -> dict[str, Any]:
        identity = self.identity(name)
        life = self.life_status(name, tick, round_id)
        if life["actual_known_dead"]:
            raise ValueError("player_death_at_or_before_T")
        if life["snapshot_tick"] is None:
            raise ValueError("player_snapshot_missing_before_T")
        if life["alive"] is not True:
            raise ValueError("player_not_alive_at_T")
        return identity | {
            "alive_at_T": True, "alive_snapshot_tick": life["snapshot_tick"],
            "snapshot_alive_at_T": life["snapshot_alive"],
            "known_death_tick_in_round": life["known_death_tick"],
            "identity_valid_from_tick": tick,
            "identity_valid_until_death_tick_exclusive": life["known_death_tick"],
        }


def clip_window(anchor_tick: int, span: dict[str, int], tick_rate: int) -> dict[str, Any]:
    nominal_start, nominal_end = anchor_tick - 5 * tick_rate, anchor_tick + 8 * tick_rate
    start, end = max(nominal_start, span["freeze_end_tick"]), min(nominal_end, span["round_end_tick"])
    reasons = []
    if start != nominal_start:
        reasons.append("start_clipped_to_round_freeze_end")
    if end != nominal_end:
        reasons.append("end_clipped_to_round_end")
    return {
        "nominal_start_tick": nominal_start, "nominal_end_tick": nominal_end,
        "start_tick": start, "end_tick": end, "duration_seconds": (end - start) / tick_rate,
        "anchor_seconds_from_start": (anchor_tick - start) / tick_rate,
        "round_freeze_end_tick": span["freeze_end_tick"], "round_end_tick": span["round_end_tick"],
        "clipping_reasons": reasons,
    }


def rule_sequence(
    decisions: dict[int, dict[str, Any]], start: int, end: int,
) -> dict[str, Any]:
    """Inherit the latest preceding camera; never backfill from a future record."""
    times = sorted(decisions)
    before = [tick for tick in times if tick < start]
    initial_tick = before[-1] if before else start if start in decisions else None
    if initial_tick is None:
        raise ValueError("rule_initial_camera_unknown")
    initial = decisions[initial_tick]
    if initial.get("error") or not initial.get("target_player_id") or initial.get("action") not in {"KEEP", "SWITCH"}:
        raise ValueError("rule_initial_camera_invalid")
    within = [decisions[tick] for tick in times if start <= tick <= end]
    if any(row.get("error") or not row.get("target_player_id")
           or row.get("action") not in {"KEEP", "SWITCH"} for row in within):
        raise ValueError("rule_sequence_contains_invalid_record")
    fields = ("tick", "action", "target_player_id", "reason_codes")
    def compact(row: dict[str, Any]) -> dict[str, Any]:
        return {key: row[key] for key in fields if key in row}
    return {
        "initial_camera_record": compact(initial),
        "initial_record_precedes_window": initial_tick < start,
        "initial_camera_effective_from_tick": start,
        "records_in_window": [compact(row) for row in within],
        "boundary": "Full supplied Rule decisions, including KEEP, replayed at their source ticks. "
                    "A future decision is never used as the initial camera. Learned snapshots have no equivalent temporal policy.",
    }


def make_candidates(
    predictions: list[dict[str, Any]], feature_keys: set[tuple[str, int, str]],
    labels: dict[tuple[str, int, str], float], decisions: dict[int, dict[str, Any]],
    rounds: list[dict[str, int]], events: list[dict[str, Any]], identities: Identities,
    *, tick_rate: int = 64, horizon_ticks: int = 64,
) -> list[dict[str, Any]]:
    candidates = []
    for pred in sorted(predictions, key=lambda row: (row["tick"], row.get("match", ""), row.get("rule_target") or "")):
        tick, match = pred["tick"], pred["match"]
        base = {"candidate_id": f"t{tick}:ineligible", "match": match, "tick": tick,
                "bucket": None, "rule_player": pred.get("rule_target"), "status": "ineligible"}
        try:
            if pred.get("status") != "ok":
                raise ValueError(f"prediction_status_{pred.get('status')}")
            if pred.get("menu_known") is not True:
                raise ValueError("menu_unknown")
            menus = pred.get("menus") or {}
            sets = {level: set(menus.get(level) or []) for level in ("pid", "contact", "engine")}
            if not sets["pid"] or not sets["pid"] <= sets["contact"] <= sets["engine"]:
                raise ValueError("menu_empty_or_non_nested")
            picks = pred.get("top1") or {}
            rule, pid, engine = pred.get("rule_target"), picks.get("pid"), picks.get("engine")
            if not rule or rule not in sets["pid"] or not pid or pid not in sets["pid"] or not engine or engine not in sets["engine"]:
                raise ValueError("targets_missing_from_required_menus")
            decision = decisions.get(tick)
            if decision is None or decision.get("error") or decision.get("target_player_id") != rule or decision.get("action") != pred.get("rule_action"):
                raise ValueError("prediction_rule_log_mismatch")
            ranked = {row["player"] for row in pred.get("ranking") or []}
            if not {rule, pid, engine} <= ranked or not all((match, tick, player) in feature_keys for player in ranked):
                raise ValueError("ranking_or_target_not_feature_compliant")
            span = window_at(tick, rounds)
            if span is None or tick + horizon_ticks > span["round_end_tick"]:
                raise ValueError("T_or_label_horizon_outside_live_round")
            verified = {player: identities.verify(player, tick, span["round"]) for player in {rule, pid, engine}}
            y = {player: labels.get((match, tick, player)) for player in {rule, pid, engine}}
            if any(value is None or not math.isfinite(value) for value in y.values()):
                raise ValueError("posthoc_label_missing_or_invalid")
            main_bucket = "same_pick" if pid == rule else "same_menu_gain" if y[pid] > y[rule] else "same_menu_loss" if y[pid] < y[rule] else None
            buckets = ([main_bucket] if main_bucket else []) + (["menu_expansion_change"] if engine != pid else [])
            if not buckets:
                raise ValueError("changed_pick_equal_posthoc_value_unbucketed")
        except (ValueError, TypeError, KeyError) as exc:
            candidates.append(base | {"skip_reason": str(exc)})
            continue
        for bucket in buckets:
            row = base | {
                "candidate_id": f"t{tick}:{bucket}", "bucket": bucket, "status": "eligible",
                "round": span["round"], "learned_pid_player": pid, "learned_engine_player": engine,
                "rule_action_at_T": pred.get("rule_action"), "posthoc_values": y,
                "posthoc_pid_minus_rule": y[pid] - y[rule],
                "posthoc_engine_minus_pid": y[engine] - y[pid],
                "expansion_posthoc_effect": "gain" if y[engine] > y[pid] else "loss" if y[engine] < y[pid] else "tie",
                "menus": menus, "snapshot_tick": pred.get("snapshot_tick"),
                "selection_label_boundary": "Isolated future labels used only to choose/classify diagnostics after frozen inference.",
            }
            selected_players = {rule, pid} | ({engine} if bucket == "menu_expansion_change" else set())
            anchor = anchor_for(events, tick, selected_players, span["round"], horizon_ticks)
            if anchor is None:
                candidates.append(row | {"status": "ineligible", "skip_reason": "no_selected_player_related_future_H1_event"})
                continue
            window = clip_window(anchor["tick"], span, tick_rate)
            try:
                if not window["start_tick"] <= tick <= window["end_tick"]:
                    raise ValueError("T_not_in_capture_window")
                # This is a readiness condition for fixed POV context, not a new prediction filter.
                for player in selected_players:
                    life = identities.life_status(player, window["start_tick"], span["round"])
                    if life["actual_known_dead"]:
                        raise ValueError("fixed_player_death_at_or_before_capture_start")
                    if life["alive"] is not True:
                        raise ValueError("fixed_player_not_alive_at_capture_start")
                rule_sequence(decisions, window["start_tick"], window["end_tick"])
            except ValueError as exc:
                candidates.append(row | {"anchor": anchor, "status": "ineligible", "skip_reason": str(exc)})
                continue
            candidates.append(row | {"anchor": anchor, "window": window,
                                     "players": {player: verified[player] for player in sorted(selected_players)}})
    return candidates


def select_cases(
    candidates: list[dict[str, Any]], quota_per_bucket: int = 3,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Deterministic bucket round-robin, then chronological order; no value sorting."""
    if quota_per_bucket < 1:
        raise ValueError("quota-per-bucket must be positive")
    order = lambda row: (row["tick"], row.get("match", ""), row.get("rule_player") or "",
                         row.get("learned_pid_player") or "", row["candidate_id"])
    queues = {bucket: sorted([r for r in candidates if r.get("bucket") == bucket and r["status"] == "eligible"], key=order)
              for bucket in BUCKETS}
    positions = dict.fromkeys(BUCKETS, 0)
    counts = dict.fromkeys(BUCKETS, 0)
    used_events, used_groups = set(), set()
    selected = []
    while True:
        changed = False
        for bucket in BUCKETS:
            if counts[bucket] >= quota_per_bucket:
                continue
            queue = queues[bucket]
            while positions[bucket] < len(queue):
                row = queue[positions[bucket]]
                positions[bucket] += 1
                anchor = row["anchor"]
                if anchor["event_key"] in used_events or anchor["engagement_group"] in used_groups:
                    row.update(status="skipped", skip_reason="event_or_nearby_same_pair_engagement_already_selected")
                    continue
                row.update(status="selected", selection_order=len(selected) + 1)
                selected.append(row)
                used_events.add(anchor["event_key"])
                used_groups.add(anchor["engagement_group"])
                counts[bucket] += 1
                changed = True
                break
        if not changed:
            break
    for bucket in BUCKETS:
        for row in queues[bucket]:
            if row["status"] == "eligible":
                row.update(status="skipped", skip_reason="bucket_quota_filled")
    report = {
        "quota_per_bucket": quota_per_bucket, "requested_cases": quota_per_bucket * len(BUCKETS),
        "selected_cases": len(selected), "bucket_counts": counts,
        "bucket_shortfalls": {bucket: quota_per_bucket - counts[bucket] for bucket in BUCKETS},
        "eligible_candidates_per_bucket": {bucket: len(queues[bucket]) for bucket in BUCKETS},
        "order": "Fixed bucket round-robin; within each bucket tick, match, Rule name, PID name ascending. No posthoc-value magnitude sorting; no RNG.",
        "event_deduplication": "One selected anchor event and near-neighbor same-round unordered-pair engagement group at most once.",
        "menu_expansion_candidate_effect_counts": dict(Counter(r["expansion_posthoc_effect"] for r in queues["menu_expansion_change"])),
        "menu_expansion_selected_effect_counts": dict(Counter(r["expansion_posthoc_effect"] for r in selected if r["bucket"] == "menu_expansion_change")),
        "shortfall_boundary": "Shortfalls stay explicit. No replacement bucket or fabricated cases.",
    }
    return selected, report


def overlap_groups(cases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups = []
    for row in sorted(cases, key=lambda r: (r["round"], r["window"]["start_tick"], r["case_id"])):
        start, end = row["window"]["start_tick"], row["window"]["end_tick"]
        if groups and groups[-1]["round"] == row["round"] and start <= groups[-1]["end_tick"]:
            group = groups[-1]
            group["end_tick"] = max(group["end_tick"], end)
        else:
            group = {"group_id": f"overlap-{len(groups) + 1:02d}", "round": row["round"],
                     "start_tick": start, "end_tick": end, "case_ids": []}
            groups.append(group)
        group["case_ids"].append(row["case_id"])
        row["overlap_group_id"] = group["group_id"]
    return groups


def capture_jobs(cases: list[dict[str, Any]], tick_rate: int) -> list[dict[str, Any]]:
    """Merge equivalent fixed-player recordings, preserving every case role."""
    jobs: list[dict[str, Any]] = []
    fixed: dict[tuple[int, int, str], dict[str, Any]] = {}
    for case in cases:
        window = case["window"]
        role_players = [("rule_fixed_at_T", case["rule_player"]),
                        ("learned_fixed_same_pid", case["learned_pid_player"])]
        if case["bucket"] == "menu_expansion_change":
            role_players.append(("learned_fixed_engine", case["learned_engine_player"]))
        case["role_mapping"] = {}
        for role, player in role_players:
            identity = case["players"][player]
            key = (window["start_tick"], window["end_tick"], identity["steamid"])
            if key not in fixed:
                job = {
                    "job_id": f"capture-{len(jobs) + 1:03d}", "requested_camera": "fixed_first_person",
                    "demo_start_tick": window["start_tick"], "demo_end_tick": window["end_tick"],
                    "duration_seconds_requested": window["duration_seconds"], "player": identity,
                    "identity_until_death": {
                        "death_tick_in_window": identity.get("death_tick_in_window"),
                        "identity_valid_until_death_tick_exclusive": identity.get(
                            "identity_valid_until_death_tick_exclusive", identity.get("death_tick_in_window")
                        ),
                        "boundary": "Intended live-player POV is valid strictly before death. Actual camera behavior at and after death requires the capture receipt.",
                    },
                    "client_observer_entity_selector": None, "roles": [],
                    "requested": REQUESTED.copy(), "actual": None, "execution_status": "native_not_run",
                }
                job["output_filename_requested"] = job["job_id"] + ".mp4"
                fixed[key] = job
                jobs.append(job)
            job = fixed[key]
            mapping = {
                "case_id": case["case_id"], "role": role,
                "applies_from_tick": case["tick"],
                "T_seconds_from_capture_start": (case["tick"] - window["start_tick"]) / tick_rate,
                "pre_T_context_only": True, "post_T_valid_until_death_tick": identity.get("death_tick_in_window"),
                "post_T_valid_until_death_tick_exclusive": identity.get(
                    "identity_valid_until_death_tick_exclusive", identity.get("death_tick_in_window")
                ),
                "ranking_kind": "fixed_snapshot_ranking",
            }
            job["roles"].append(mapping)
            case["role_mapping"][role] = job["job_id"]
        sequence_job = {
            "job_id": f"capture-{len(jobs) + 1:03d}", "requested_camera": "rule_actual_sequence",
            "demo_start_tick": window["start_tick"], "demo_end_tick": window["end_tick"],
            "duration_seconds_requested": window["duration_seconds"],
            "rule_sequence": case["rule_actual_sequence"],
            "roles": [{"case_id": case["case_id"], "role": "rule_actual_sequence"}],
            "requested": REQUESTED.copy(), "actual": None, "execution_status": "native_not_run",
            "client_observer_entity_selector": None,
            "boundary": "Rule temporal sequence is a separate diagnostic arm. Fixed learned snapshots are not a learned continuous camera policy.",
        }
        sequence_job["output_filename_requested"] = sequence_job["job_id"] + ".mp4"
        jobs.append(sequence_job)
        case["role_mapping"]["rule_actual_sequence"] = sequence_job["job_id"]
    return jobs


def validate_frozen(
    frozen: Path, decisions: Path, derived: Path, demo: Path,
) -> tuple[dict[str, Any], dict[str, Any]]:
    manifest_path = frozen / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    if (frozen / "INCOMPLETE.json").exists() or manifest.get("status") != "complete_inputs_native_capture_pending":
        raise ValueError("Frozen export is incomplete")
    if manifest.get("kind") != "frozen_causal_snapshot_ranking_inputs" or manifest.get("schema_version") != 1:
        raise ValueError("Unsupported frozen manifest")
    if manifest.get("recipe", {}).get("horizon_seconds") != 1:
        raise ValueError("This diagnostic contract requires H=1")
    tick_rate = manifest.get("recipe", {}).get("tick_rate")
    if isinstance(tick_rate, bool) or not isinstance(tick_rate, int) or tick_rate <= 0:
        raise ValueError("Frozen tick rate must be a positive integer")
    required_outputs = {"features.parquet", "predictions.jsonl", "posthoc_labels.parquet", "model.joblib"}
    outputs = manifest.get("outputs", {})
    if not required_outputs <= set(outputs):
        raise ValueError("Frozen output fingerprint missing")
    sources = {"manifest": fingerprint(manifest_path)}
    for name, source in sorted(outputs.items()):
        path = frozen / name
        if path.resolve() != Path(source["path"]).resolve() or sha256(path) != source["sha256"]:
            raise ValueError(f"Frozen output changed: {name}")
        sources[name] = fingerprint(path)
    actual = {"decisions": decisions, "ticks": derived / "ticks.parquet",
              "events": derived / "events.parquet", "demo": demo}
    if "parse_meta" in manifest.get("target_inputs", {}):
        actual["parse_meta"] = derived / "parse_meta.json"
    for name, path in actual.items():
        expected = manifest.get("target_inputs", {}).get(name)
        if expected is None or path.resolve() != Path(expected["path"]).resolve() or sha256(path) != expected["sha256"]:
            raise ValueError(f"Target input differs from frozen export: {name}")
        sources[name] = fingerprint(path)
    return manifest, sources


def build(args: argparse.Namespace) -> dict[str, Any]:
    if args.out.exists():
        raise ValueError("Output exists; choose a fresh --out and preserve prior artifacts")
    manifest, sources = validate_frozen(args.frozen, args.rule_decisions, args.target_derived, args.demo)
    tick_rate = manifest["recipe"]["tick_rate"]
    predictions = list(unique_ticks(read_jsonl(args.frozen / "predictions.jsonl")).values())
    decisions = unique_ticks(read_jsonl(args.rule_decisions))
    if set(decisions) != {row["tick"] for row in predictions}:
        raise ValueError("Frozen predictions do not cover the complete supplied Rule log")
    features = pq.read_table(args.frozen / "features.parquet").to_pylist()
    if set(pq.read_schema(args.frozen / "features.parquet").names) != {"match", "tick", "player", *manifest["recipe"]["features"]}:
        raise ValueError("Feature artifact contains extra/missing columns")
    feature_keys = {(row["match"], int(row["tick"]), row["player"]) for row in features}
    if len(feature_keys) != len(features):
        raise ValueError("Duplicate feature key")
    for row in features:
        if not all(math.isfinite(float(row[column])) for column in manifest["recipe"]["features"]):
            raise ValueError("Nonfinite frozen causal feature")
    label_rows = pq.read_table(args.frozen / "posthoc_labels.parquet").to_pylist()
    labels = {(row["match"], int(row["tick"]), row["player"]): float(row["y"]) for row in label_rows}
    if set(labels) != feature_keys or len(labels) != len(label_rows):
        raise ValueError("Posthoc label keys do not exactly match frozen feature keys")
    ticks = pq.read_table(args.target_derived / "ticks.parquet",
                          columns=["tick", "round", "name", "steamid", "player_id", "is_alive"]).to_pylist()
    raw_events = pq.read_table(args.target_derived / "events.parquet").to_pylist()
    rounds = round_windows(raw_events, ticks)
    events = normalize_events(raw_events, rounds, tick_rate)
    identities = Identities(ticks, raw_events, rounds)
    candidates = make_candidates(predictions, feature_keys, labels, decisions, rounds, events,
                                 identities, tick_rate=tick_rate, horizon_ticks=tick_rate)
    chosen, selection = select_cases(candidates, args.quota_per_bucket)
    cases = []
    for index, row in enumerate(chosen, 1):
        case = {key: value for key, value in row.items() if key not in {"status", "selection_label_boundary"}}
        case["case_id"] = f"case-{index:02d}-t{case['tick']}-{case['bucket']}"
        case["status"] = "input_ready"
        case["native_status"], case["human_status"], case["D_status"] = "native_not_run", "human_blank", "D_incomplete"
        case["T_seconds_from_capture_start"] = (case["tick"] - case["window"]["start_tick"]) / tick_rate
        case["context_before_T"] = "Visual context only; no claim that the snapshot model selected or predicted this view before T."
        for player, identity in case["players"].items():
            life = identities.life_status(player, case["window"]["start_tick"], case["round"])
            identity["alive_at_capture_start"] = life["alive"]
            identity["snapshot_alive_at_capture_start"] = life["snapshot_alive"]
            identity["capture_start_snapshot_tick"] = life["snapshot_tick"]
            death_tick = life["known_death_tick"]
            identity["death_tick_in_window"] = (
                death_tick if death_tick is not None
                and case["window"]["start_tick"] <= death_tick <= case["window"]["end_tick"] else None
            )
        case["rule_actual_sequence"] = rule_sequence(decisions, case["window"]["start_tick"], case["window"]["end_tick"])
        sequence = case["rule_actual_sequence"]
        for record in [sequence["initial_camera_record"], *sequence["records_in_window"]]:
            player = record["target_player_id"]
            effective_tick = max(record["tick"], case["window"]["start_tick"])
            identity = identities.identity(player)
            life = identities.life_status(player, effective_tick, case["round"])
            record["player_identity"] = identity
            record["alive_at_effective_tick"] = life["alive"]
            record["snapshot_alive_at_effective_tick"] = life["snapshot_alive"]
            record["alive_snapshot_tick"] = life["snapshot_tick"]
            record["known_death_tick"] = life["known_death_tick"]
            record["actual_known_dead"] = life["actual_known_dead"]
        case["human_annotation"] = {"visual_rating": None, "failure_reason": None, "reviewer": None, "reviewed_at": None}
        cases.append(case)
        row["case_id"] = case["case_id"]
    groups = overlap_groups(cases)
    jobs = capture_jobs(cases, tick_rate)
    sources["selector_source"] = fingerprint(Path(__file__))
    for source in sources.values():
        if sha256(Path(source["path"])) != source["sha256"]:
            raise ValueError("Source changed during case preparation")
    meta_path = args.target_derived / "parse_meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    result = {
        "schema_version": 1, "kind": "algorithm_snapshot_visual_diagnostics",
        "status": "input_ready", "native_status": "native_not_run", "human_status": "human_blank", "D_status": "D_incomplete",
        "boundary": BOUNDARY, "sources": sources, "selection": selection, "cases": cases,
        "overlap_groups": groups, "tick_rate": tick_rate, "label_horizon": f"(T,T+{tick_rate}] source demo ticks",
        "model_identity": {"model_sha256": sources["model.joblib"]["sha256"], "manifest_sha256": sources["manifest"]["sha256"],
                           "recipe": manifest["recipe"], "boundary": "Frozen in this export. Archived summary percentages do not measure this model's visual quality."},
        "non_independence": "All cases are curated diagnostics from one demo. Distinct event/engagement groups and overlap tags do not imply independent samples.",
    }
    queue = {
        "schema_version": 1, "kind": "native_algorithm_diagnostic_capture_queue",
        "status": "input_ready", "execution_status": "native_not_run", "human_status": "human_blank", "D_status": "D_incomplete",
        "boundary": BOUNDARY, "sources": sources,
        "demo": sources["demo"] | {"map_name_recorded": meta.get("map_name"),
                                   "patch_version_recorded": meta.get("header", {}).get("patch_version"),
                                   "tick_rate": tick_rate, "source_tick_snapshot_stride": meta.get("tick_stride")},
        "jobs": jobs, "counts": {"cases": len(cases), "capture_jobs": len(jobs)},
        "target_readiness": {"machine_available_user_reported": True, "activation_requested_now": False,
                             "os": None, "connection_method": None, "client_build": None,
                             "map_build": None, "playback_compatible": None, "recording_backend": None,
                             "observer_identity_mapping": None, "automated_recording_verified": False},
        "gate_before_batch": "First complete the existing native fixed dual-POV readiness probe. If playback or identity fails, retain failure and stop.",
        "capture_receipt_required": [
            "demo_sha256", "actual_client_build", "actual_map_build", "actual_pov_steamid_by_frame",
            "actual_start_tick", "actual_end_tick", "capture_fps_measured", "audio_status",
            "anchor_frame_pts", "T_frame_pts", "synchronization_error_measured", "actual_camera_changes_after_death",
            "output_sha256", "rule_actual_sequence_applied_ticks_if_relevant",
        ],
        "stop_conditions": ["No guessed CS2 control commands.", "No silent replacement of demo, model, players, or time windows.",
                            "No native or human success claim without measured capture receipts and actual review."],
    }
    args.out.mkdir(parents=True)
    def write(name: str, payload: Any) -> None:
        path = args.out / name
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
        if json.loads(path.read_text(encoding="utf-8")) != payload:
            raise ValueError(f"JSON readback failed: {name}")
    write("cases.json", result)
    write("capture-queue.json", queue)
    with (args.out / "candidate-selection.jsonl").open("w", encoding="utf-8") as output:
        for row in candidates:
            output.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
    brief = [
        "# 算法 POV 诊断案例采集输入", "",
        f"冻结模型输入已核验。目标 {selection['requested_cases']} 个案例，实际选择 {len(cases)} 个，原生采集任务 {len(jobs)} 个。",
        "状态：input_ready / native_not_run / human_blank / D_incomplete。", "",
        "这批案例来自同一份本地 demo，未来 H1 标签只用于分类与选取诊断案例。排序使用固定类别轮询、T 与玩家名，未按收益大小挑选。模型预测已先冻结。",
        "每个击杀或伤害事件最多被选一次，同一 round、同一双方间隔不超过 1 秒的伤害和击杀合并去重。片段重叠组见 cases.json；这些案例不能当作独立测试样本。",
        "扩大菜单的变化保留收益、退化与持平候选，不承诺扩大菜单会提高画面效果。",
        "", "类别配额：",
        *[f"- {bucket}: {selection['bucket_counts'][bucket]}/{args.quota_per_bucket}，短缺 {selection['bucket_shortfalls'][bucket]}。" for bucket in BUCKETS],
        "", "固定 Rule 与 learned PID 镜头从 T 起比较。T 以前画面仅作上下文，不计为模型提前预测。菜单变化案例另加 learned engine 固定镜头。",
        "Rule 真实 KEEP/SWITCH 序列独立保存，从窗口前最后一条决策继承初始镜头。它与固定 learned 快照的采集职责不同。",
        "固定玩家死亡后镜头可能改变，采集回执须记录实际视角、玩家身份和切镜时间。请求的 1080p、60 fps 与游戏音频仍待实测。",
        "先通过既有 13 秒原生双 POV 探针，再运行本队列。客户端选择器、版本、回放兼容性、录屏与同步均未验证，当前没有已验证的 CS2 控制命令。",
        "", "文件：",
        "- cases.json：案例、来源、配额短缺、时间窗、身份、生存状态、重叠分组和空白真人评价。",
        "- candidate-selection.jsonl：全部候选，包括选中与跳过理由。",
        "- capture-queue.json：采集请求与每个固定镜头任务的角色映射。相同窗口与玩家的固定镜头任务已合并。",
        "", "本次冻结重新生成了模型输入。归档排名百分比不代表本模型的视觉效果。", "",
    ]
    (args.out / "README.md").write_text("\n".join(brief), encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frozen", type=Path, required=True)
    parser.add_argument("--rule-decisions", type=Path, required=True)
    parser.add_argument("--target-derived", type=Path, required=True)
    parser.add_argument("--demo", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--quota-per-bucket", type=int, default=3)
    args = parser.parse_args()
    try:
        result = build(args)
    except (ValueError, OSError, KeyError, TypeError) as exc:
        print(f"Case preparation refused: {exc}")
        return 1
    print(json.dumps({"out": str(args.out.resolve()), "cases": len(result["cases"]),
                      "shortfalls": result["selection"]["bucket_shortfalls"], "native_status": "native_not_run"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
