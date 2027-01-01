"""Score externally aligned spectator JSONL on a shared grid, after input ends."""
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from agentob.rule_stream import RuleStream
from agentob.spectator_feed import SpectatorFeed
from agentob.window_stream import STEP
from tools.cs2.story_pilot import track
from tools.judge.stream_score_v2 import score_v2


def benchmark(envelopes):
    feed, rule = SpectatorFeed(), RuleStream()
    events, frames, baseline = [], [], []
    for envelope in envelopes:
        packet = feed.accept(envelope)
        decision = rule.accept(packet)
        teams = {p["player_id"]: p["team"] for p in packet["players"]}
        baseline.append(dict(decision, teams=teams))
        frames.append(dict(decision, events=packet["events"]))
        for event in packet["events"]:
            rnd = baseline[event["tick"] // STEP]["round"]
            if event["event_name"] == "round_start" and rnd != decision["round"]:
                raise ValueError("round boundary between samples requires upstream alignment")
            events.append(dict(event, round=rnd))
    # A snapshot at T confirms events through T only. The decision interval
    # [T,T+STEP) is incomplete. Keep the frame as planner support, not a score row.
    if len(baseline) < 2:
        raise ValueError("no complete decision interval")
    end = baseline[-1]["tick"]
    tail = [e for e in events if e["tick"] == end]
    events = [e for e in events if e["tick"] < end]
    metrics = {"Rule": score_v2(events, baseline[:-1])}
    short = {}
    for h in (0, 10, 20):
        rows = track(frames, h, team_grid=[r["teams"] for r in baseline])[:-1]
        key = f"H{h}"
        metrics[key] = score_v2(events, rows)
        short[key] = sum(row["short_window"] for row in rows)
    return dict(map_name=rule.map_name, snapshots=len(frames), scored_steps=len(frames)-1,
                exclusive_end_tick=end, excluded_tail_events=len(tail),
                excluded_tail_kills=sum(e["event_name"] == "player_death" for e in tail),
                short_windows=short, metrics=metrics)


if __name__ == "__main__":
    try:
        print(json.dumps(benchmark(json.loads(line) for line in sys.stdin.buffer), indent=2,
                         allow_nan=False))
    except (KeyError, TypeError, ValueError, OverflowError, RecursionError):
        raise SystemExit("Invalid spectator stream or scoring grid") from None
