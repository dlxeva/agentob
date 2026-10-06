#!/usr/bin/env python3
"""Independently count actual camera membership on frozen action windows."""
from __future__ import annotations

import bisect
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TRACKS = ("control_h0", "control_h5", "wait_h5", "defense_h5", "multiline_h5", "combined_h5")


def count(log, event):
    ticks = [r["tick"] for r in log]
    lo = max(event["event_start_tick"], ticks[0])
    hi = event["peak_tick"]
    party = {event["killer"], event["victim"]}
    points = [lo, *(t for t in ticks if lo < t < hi), hi] if lo < hi else []
    covered, exits = 0, 0
    for a, b in zip(points, points[1:]):
        at = bisect.bisect_right(ticks, a)-1
        player = log[at]["target_player_id"] if at >= 0 else None
        if player in party:
            covered += b-a
            if b < hi:
                following = log[bisect.bisect_right(ticks, b)-1]["target_player_id"]
                exits += following not in party
    return {"participant_ticks_during_action": covered,
            "participant_exits_during_action": exits,
            "action_window_ticks": max(0, hi-lo),
            "participant_held_entire_action": bool(hi > lo and covered == hi-lo)}


def run(root):
    results, facts, checks = {}, [], 0
    for ident in ("mouz", "liquid", "furia", "hltv106422", "hltv106559"):
        directory = root / "matches" / ident
        events_path = directory / "evaluation-events.json"
        events = json.loads(events_path.read_text())
        results[ident] = {}
        for key in TRACKS:
            path = directory / f"decisions_{key}.jsonl"
            log = [json.loads(s) for s in path.read_text().splitlines() if s]
            total, full, departure = 0, 0, 0
            for event in events[key].values():
                actual = count(log, event)
                for field, value in actual.items():
                    if value != event[field]: raise ValueError(f"Camera coverage drift {ident}:{key}:{event['event_id']}:{field}")
                total += actual["participant_ticks_during_action"]
                full += actual["participant_held_entire_action"]
                departure += bool(actual["participant_exits_during_action"])
                checks += 1
            results[ident][key] = {"events": len(events[key]), "covered_ticks": total,
                                   "full_actions": full, "actions_with_departure": departure}
            facts.append({"path": str(path.resolve()), "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        facts.append({"path": str(events_path.resolve()), "sha256": hashlib.sha256(events_path.read_bytes()).hexdigest()})
    out = root / "independent-coverage-audit-v1.json"
    if out.exists(): raise ValueError("Keep prior independent audits")
    output = {"kind": "actual_decision_interval_camera_coverage_v1", "checks": checks,
              "matches": results, "source_and_outputs": facts,
              "scope": "same frozen posthoc action windows; raw decision membership independently recounted; no visual-quality claim",
              "implementation": {"path": str(Path(__file__).resolve()), "sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}}
    out.write_text(json.dumps(output, ensure_ascii=False, indent=2)+"\n")
    return output


if __name__ == "__main__":
    result = run(ROOT / "data/derived/camera-task-study-20261005")
    print(json.dumps({"checks": result["checks"], "status": "actual_coverage_equal"}))
