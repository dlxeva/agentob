"""Shared evaluation v1 metrics for offline camera intent, never screen quality."""
from collections import Counter
import hashlib
import json
from pathlib import Path

from tools.judge.event_window import STATES, classify_state, load_events, pov_at


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def score(events, rows):
    ticks = [r["tick"] for r in rows]
    if not ticks or any(b <= a for a, b in zip(ticks, ticks[1:])):
        raise ValueError("empty or unordered decision grid")
    pov = {r["tick"]: r["target_player_id"] for r in rows}
    states = Counter()
    peak = full = 0
    for event in events:
        result = classify_state(event, pov, ticks)
        if not result["in_coverage"]:
            raise ValueError("kill outside decision grid")
        states[result["state"]] += 1
        peak += result["stayed_through_event"]
        start = event.event_start_tick
        full += (pov_at(pov, ticks, start) in event.party and
                 all(pov[t] in event.party for t in ticks if start < t <= event.tick))
    changes = [b["tick"] for a, b in zip(rows, rows[1:])
               if a["round"] == b["round"] and a["target_player_id"] != b["target_player_id"]]
    trace = [(r["tick"], r["round"], r["target_player_id"]) for r in rows]
    return {"kills": len(events), "peak": peak, "full_action": full,
            "within_round_switches": len(changes), "samples": len(rows),
            "trace_sha256": hashlib.sha256(json.dumps(trace).encode()).hexdigest(),
            **{name: states[name] for name in STATES}}


def evaluate(derived, tracks):
    events = load_events(derived)
    grid = None
    result = {}
    for name, rows in tracks.items():
        current = [(r["tick"], r["round"]) for r in rows]
        if grid is not None and grid != current:
            raise ValueError("unpaired tracks")
        grid = current
        result[name] = score(events, rows)
    return result
