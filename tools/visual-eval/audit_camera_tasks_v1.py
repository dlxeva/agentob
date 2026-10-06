#!/usr/bin/env python3
"""Read actual camera-task outputs, source receipts and per-event tradeoffs.

This audit reports proxies and concrete paths, leaving quality adoption unknown.
It does not rewrite any planner, source, frozen study or human annotation.
"""
from __future__ import annotations

import argparse
import bisect
from collections import Counter
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRACKS = ("control_h0", "control_h5", "wait_h5", "defense_h5", "multiline_h5", "combined_h5")


def read(path):
    return json.loads(Path(path).read_text())


def rows(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def fingerprint(path):
    path = Path(path).resolve()
    return {"path": str(path), "bytes": path.stat().st_size,
            "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}


def verify(fact):
    actual = fingerprint(fact["path"])
    if actual != {key: fact[key] for key in actual}:
        raise ValueError(f"Source/output drift: {fact['path']}")


def segments(log, lo, hi, number=None):
    output = []
    for a, b in zip(log, log[1:]):
        if a["round"] != b["round"] or (number is not None and a["round"] != number):
            continue
        left, right = max(lo, a["tick"]), min(hi, b["tick"])
        if left >= right:
            continue
        player = a["target_player_id"]
        if output and output[-1]["player"] == player and output[-1]["end"] == left and output[-1]["round"] == a["round"]:
            output[-1]["end"] = right
        else:
            output.append({"start": left, "end": right, "player": player, "round": a["round"]})
    return output


def camera_at(log, ticks, tick):
    index = bisect.bisect_right(ticks, tick)-1
    return log[index]["target_player_id"] if index >= 0 else None


def event_delta(control, candidate):
    if set(control) != set(candidate):
        raise ValueError("Event denominator drift")
    report = {"full_gains": [], "full_losses": [], "miss_gains": [], "miss_losses": [],
              "coverage_gains": [], "coverage_losses": []}
    for key, new in candidate.items():
        old = control[key]
        if not old["participant_held_entire_action"] and new["participant_held_entire_action"]:
            report["full_gains"].append(key)
        if old["participant_held_entire_action"] and not new["participant_held_entire_action"]:
            report["full_losses"].append(key)
        if old["state"] == "miss" and new["state"] != "miss": report["miss_gains"].append(key)
        if old["state"] != "miss" and new["state"] == "miss": report["miss_losses"].append(key)
        delta = new["participant_ticks_during_action"]-old["participant_ticks_during_action"]
        if delta:
            report["coverage_gains" if delta > 0 else "coverage_losses"].append({"event_id": key, "delta_ticks": delta})
    report["counts"] = {key: len(value) for key, value in report.items()}
    return report


def verify_metrics(metric, events, log, contexts):
    """Recount event metrics and ordinary/emergency cuts from actual outputs."""
    actual = {"n_events": len(events), "miss": sum(e["state"] == "miss" for e in events.values()),
              "full_action_hold": sum(e["participant_held_entire_action"] for e in events.values()),
              "action_covered_ticks": sum(e["participant_ticks_during_action"] for e in events.values())}
    cuts = [r for r in log if r["action"] == "SWITCH"]
    ordinary, emergency = 0, 0
    for a, b in zip(cuts, cuts[1:]):
        if a["round"] == b["round"] and b["tick"]-a["tick"] < 128:
            live = {p["player_id"] for p in contexts[b["tick"]]["players"] if p["alive"]}
            if a["target_player_id"] in live: ordinary += 1
            else: emergency += 1
    actual.update(ordinary_short_shots=ordinary, emergency_short_shots=emergency)
    for key, count in actual.items():
        if metric[key] != count: raise ValueError(f"Actual output metric mismatch {key}: {count} != {metric[key]}")
    return actual


def verify_case_sources(directory):
    manifest = read(directory / "manifest.json")
    for fact in manifest["source_bindings"] + manifest["outputs"] + [manifest["builder"]]:
        verify(fact)
    cases = sorted(p for p in directory.glob("*.json") if p.name != "manifest.json")
    if len(cases) != manifest["case_count"]: raise ValueError("Case pool count drift")
    for path in cases:
        for fact in read(path)["source_bindings"]: verify(fact)
    return cases


def audit_match(directory):
    receipt = read(directory / "study-receipt.json")
    if receipt["smoke_only"] or not receipt["same_tick_grid"] or not receipt["same_event_ids"]:
        raise ValueError("Only full paired studies can be accepted")
    for fact in receipt["source_files"] + receipt["implementation"] + receipt["outputs"]:
        verify(fact)
    logs = {key: rows(directory / f"decisions_{key}.jsonl") for key in TRACKS}
    clock = [(r["tick"], r["round"]) for r in logs["control_h5"]]
    contexts = {r["tick"]: r for r in rows(directory / "context-frames.jsonl")}
    if set(contexts) != {tick for tick, _ in clock}: raise ValueError("Context clock mismatch")
    control = logs["control_h5"]
    control_ticks = [r["tick"] for r in control]
    branch_counts, actual_counts, paths = Counter(), Counter(), []
    checked = 0
    for key, log in logs.items():
        if [(r["tick"], r["round"]) for r in log] != clock: raise ValueError("Track clock mismatch")
        horizon = 0 if key == "control_h0" else 5
        for row in log:
            ctx = contexts[row["tick"]]
            if ctx["round_id"] != row["round"]: raise ValueError("Current context crossed round")
            live = {p["player_id"] for p in ctx["players"] if p["alive"]}
            if row["target_player_id"] not in live: raise ValueError("Dead current camera")
            audit = row["meta"]["camera_task"]
            cutoff = row["meta"]["runner_measurement"]["cutoff_tick"]
            if not row["tick"] <= cutoff <= row["tick"]+horizon*64: raise ValueError("Window violation")
            if audit["max_support_tick"] > cutoff: raise ValueError("Task support violation")
            for evidence in audit["task"]["evidence"]:
                if evidence["tick"] > cutoff: raise ValueError("Evidence violation")
            checked += 1
            for change in audit["adjustments"]:
                kind = change["kind"]
                branch_counts[f"{key}:{kind}"] += 1
                if change["max_support_tick"] > cutoff: raise ValueError("Adjustment violation")
                if kind == "wait_reference_released" and row["target_player_id"] != row["input_pov"]:
                    actual_counts[f"{key}:wait_actual_exit"] += 1
                    paths.append({"track": key, "tick": row["tick"], "round": row["round"],
                        "kind": "wait_actual_exit", "from": row["input_pov"], "to": row["target_player_id"],
                        "new_task": audit["task"], "control_camera": camera_at(control, control_ticks, row["tick"]),
                        "quality_verified": False})
                if kind == "defense_background_missing":
                    player = change["players"][0]
                    if next(p["team"] for p in ctx["players"] if p["player_id"] == player) != "CT":
                        raise ValueError("Defense subject isn't current CT")
                    end = change["background_end_tick"]
                    def exposure(track):
                        return sum(s["end"]-s["start"] for s in segments(track, row["tick"], end, row["round"]) if s["player"] == player)
                    old_ticks, new_ticks = exposure(control), exposure(log)
                    if new_ticks > old_ticks:
                        actual_counts[f"{key}:defense_added_exposure_decisions"] += 1
                        paths.append({"track": key, "tick": row["tick"], "round": row["round"],
                            "kind": "defense_added_exposure", "player": player,
                            "control_ticks": old_ticks, "candidate_ticks": new_ticks,
                            "note": "overlapping decision windows; not independent stories or quality annotations"})
                if kind == "unfinished_multiline_continuity":
                    status = "kept" if row["target_player_id"] == row["input_pov"] else "left"
                    actual_counts[f"{key}:multiline_{status}"] += 1
    full = read(directory / "evaluation-events.json")
    metrics = receipt["metrics"]
    if any(metrics[key]["ordinary_short_shots"] for key in TRACKS): raise ValueError("Ordinary flash reintroduced")
    differences = {key: event_delta(full["control_h5"], full[key]) for key in TRACKS}
    for key in TRACKS:
        verify_metrics(metrics[key], full[key], logs[key], contexts)
        expected = len(differences[key]["full_gains"])-len(differences[key]["full_losses"])
        if expected != metrics[key]["full_action_hold"]-metrics["control_h5"]["full_action_hold"]:
            raise ValueError("Full-action count mismatch")
        miss_net = len(differences[key]["miss_losses"])-len(differences[key]["miss_gains"])
        if miss_net != metrics[key]["miss"]-metrics["control_h5"]["miss"]:
            raise ValueError("Miss count mismatch")
    return {"match": receipt["match"], "match_id": receipt["match_id"], "source_sha": receipt["source_sha"],
            "metrics": metrics, "decisions_checked": checked, "branch_counts": dict(branch_counts),
            "actual_counts": dict(actual_counts), "actual_paths": paths, "event_deltas": differences,
            "adoption": "research_only_pending_process_quality_and_tradeoff_review"}, logs


def run(root):
    summaries, all_logs, bound = {}, {}, []
    for ident in ("mouz", "liquid", "furia", "hltv106422", "hltv106559"):
        directory = root / "matches" / ident
        summary, log = audit_match(directory)
        summaries[ident] = summary
        all_logs[summary["match"]] = log
        bound.extend(fingerprint(p) for p in directory.iterdir() if p.is_file())
    cases = []
    for path in verify_case_sources(root / "cases"):
        case = read(path)
        log = all_logs[case["match"]]
        lo, hi = case["window"]
        exposures = {key: segments(value, lo, hi, case["round"]) for key, value in log.items()}
        target = "Spinx" if case["case_id"] == "WAIT-SPINX-R5" else "soulfly" if case["case_id"] == "WAIT-CONTINUE-R3" else "JT" if case["case_id"] == "WAIT-QUIET-R3" else None
        longest = {key: max((s["end"]-s["start"] for s in segs if s["player"] == target), default=0)/64 for key, segs in exposures.items()} if target else None
        cases.append({"case_id": case["case_id"], "window": case["window"], "camera_segments": exposures,
                      "target_longest_seconds": longest, "human_acceptance": None,
                      "unknowns": case["unknowns"]})
    report = {"kind": "camera_task_actual_output_audit_v1", "matches": summaries, "case_paths": cases,
        "source_and_outputs": bound, "core_boundary_checks": sum(s["decisions_checked"] for s in summaries.values()),
        "default_changed": False, "human_quality_verified": False,
        "units": "match-level paired results; overlapping adjustment decisions are not independent samples"}
    output = root / "independent-audit-v1.json"
    if output.exists(): raise ValueError("Preserve old audit versions")
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n")
    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT / "data/derived/camera-task-study-20261005")
    args = parser.parse_args()
    report = run(args.root)
    print(json.dumps({"matches": len(report["matches"]), "checks": report["core_boundary_checks"]}))
