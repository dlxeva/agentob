"""Synthetic, offline story continuity ablation. No changes to live planners."""
from collections import defaultdict
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from agentob.engines.delayed_terminal_safe import TerminalSafeKnownDeathPlanner
from agentob.rule_stream import RuleStream
from agentob.window_stream import RATE, STEP, Relay, WindowStream


class StoryPlanner(TerminalSafeKnownDeathPlanner):
    """Change only the objective inside the existing permission and dwell guards."""

    def _rewards(self, frames, facts, names, cutoff):
        rewards = super()._rewards(frames, facts, names, cutoff)
        kills = defaultdict(list)
        for event in facts:
            if event.tick > cutoff:
                raise ValueError("story event beyond cutoff")
            if event.kind == "player_death" and event.actor in names:
                kills[event.actor].append(event.tick)
        for actor, ticks in kills.items():
            for first, second in zip(ticks, ticks[1:]):
                if second-first > 8*RATE:
                    continue
                # Credit only the bridge between two visible kills. Earlier
                # facts naturally age out of WindowStream's three-second history.
                for i, frame in enumerate(frames):
                    end = frames[i+1].tick if i+1 < len(frames) else cutoff
                    overlap = min(second, end) - max(first, frame.tick)
                    if overlap > 0:
                        rewards[i, names.index(actor)] += 2 * overlap / RATE
        return rewards


ROUND = 30*RATE
TEAMS = {f"P{i}": "CT" if i < 5 else "T" for i in range(10)}
# Player 9 strings together kills while 4 works the opposite side.
# Final two deaths leave a 1v1. Each list is a different ordering of duels.
SCRIPTS = (
    ((4, 9, 0), (5, 4, 5), (8, 9, 1), (10, 4, 6), (12, 9, 2), (16, 4, 7),
     (20, 3, 8), (23, 9, 3)),
    ((3, 4, 5), (5, 9, 0), (10, 4, 6), (11, 9, 1), (16, 4, 7), (18, 9, 2),
     (21, 9, 3), (25, 4, 8)),
    ((5, 9, 0), (6, 4, 5), (7, 9, 1), (8, 4, 6), (9, 9, 2), (10, 4, 7),
     (15, 4, 8), (18, 9, 3)),
    ((3, 0, 5), (5, 1, 6), (7, 2, 7), (9, 3, 8), (12, 9, 0), (16, 9, 1),
     (20, 9, 2), (24, 9, 3)),
    ((4, 9, 0), (7, 4, 5), (10, 9, 1), (13, 3, 6), (16, 9, 2), (19, 4, 7),
     (22, 9, 3), (25, 4, 8)),
    ((3, 5, 0), (5, 1, 5), (7, 6, 1), (9, 2, 6), (11, 7, 2), (13, 3, 7),
     (15, 8, 3), (17, 4, 8)),
)


def synthetic(scripts=SCRIPTS):
    """Generate one causal Rule trace. Event labels stay separate from input snapshots."""
    rule = RuleStream()
    events, frames = [], []
    for rnd, script in enumerate(scripts):
        seconds = [s for s, _, _ in script]
        if any(type(s) is not int or not 0 < s < 30 for s in seconds) or seconds != sorted(set(seconds)):
            raise ValueError("duels must use increasing whole seconds 1 through 29")
        start = rnd*ROUND

        def name(i):
            if type(i) is not int or i not in range(10):
                raise ValueError("invalid participant")
            return f"P{(i//5*5 + (i+rnd)%5 + 5*(rnd%2))%10}"

        live = set(TEAMS)
        for t in range(0, ROUND, STEP):
            tick = start+t
            batch = []
            if not t:
                batch.append(dict(event_name="round_start", tick=tick))
            for second, a, b in script:
                if second*RATE != t:
                    continue
                attacker, victim = name(a), name(b)
                if attacker not in live or victim not in live or TEAMS[attacker] == TEAMS[victim]:
                    raise ValueError("impossible duel")
                live.remove(victim)
                batch.extend([dict(event_name="weapon_fire", tick=tick-20, user_name=attacker, weapon="ak47"),
                              dict(event_name="player_death", tick=tick-4,
                                   attacker_name=attacker, user_name=victim)])
            players = [dict(tick=tick, round=rnd+1, player_id=p, steamid=str(i+1), team=team,
                            health=100 if p in live else 0, x=200. if i < 5 else -200.,
                            y=float(i%5)*100, z=0.) for i, (p, team) in enumerate(TEAMS.items())]
            decision = rule.accept(dict(tick=tick, players=players, events=batch))
            frames.append(dict(decision, events=batch))
            events.extend(dict(event, round=rnd+1) for event in batch)
    return events, frames


def track(frames, horizon, story=False, *, planner_factory=None, team_grid=None):
    """Pass only Relay releases to each worker, including truncated windows at EOF."""
    relay, worker = Relay(horizon), WindowStream(horizon)
    if story and planner_factory is not None:
        raise ValueError("choose a single objective")
    factory = StoryPlanner if story else planner_factory
    if factory is not None:
        worker.planner = factory(worker.planner.config)
    if team_grid is not None and len(team_grid) != len(frames):
        raise ValueError("team grid length mismatch")
    rows = []
    cursor = 0
    for frame in frames:
        tick = frame["tick"]
        while cursor < len(frames) and frames[cursor]["tick"] <= tick+30*RATE:
            relay.ingest(frames[cursor])
            cursor += 1
        result = worker.accept(relay.release(tick))
        if not tick <= result["support"] <= result["cutoff"] <= tick+horizon*RATE:
            raise ValueError("unauthorized planning support")
        teams = TEAMS if team_grid is None else team_grid[len(rows)]
        rows.append(dict(result, live=frame["live"], teams=teams))
    return rows


def run():
    from tools.judge.stream_score_v2 import score_v2
    events, frames = synthetic()
    arms = {"Rule": [dict(f, teams=TEAMS) for f in frames]}
    for story in (False, True):
        for horizon in (10, 20):
            key = ("Story" if story else "") + f"H{horizon}"
            arms[key] = track(frames, horizon, story)
    return dict(rounds=len(SCRIPTS), synthetic=True, objective="heuristic",
                metrics={name: score_v2(events, rows) for name, rows in arms.items()})


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
