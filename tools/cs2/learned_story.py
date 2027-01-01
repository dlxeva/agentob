"""Offline ridge reward experiment. Synthetic supervision, no live model loading."""
import json
from pathlib import Path
import random
import sys

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from agentob.engines.delayed_terminal_safe import TerminalSafeKnownDeathPlanner
from agentob.window_stream import RATE, STEP
from tools.cs2.story_pilot import SCRIPTS, synthetic, track
from tools.judge.stream_score_v2 import score_v2


def script(seed):
    """Generate eight legal duels without using the evaluation scripts."""
    rng = random.Random(seed)
    sides = [0, 1]*4
    rng.shuffle(sides)
    alive = [list(range(5)), list(range(5, 10))]
    stars = [rng.choice(team) for team in alive]
    duels = []
    for second, side in zip(sorted(rng.sample(range(3, 28), 8)), sides):
        actor = stars[side]
        if actor not in alive[side] or rng.random() < .4:
            actor = rng.choice(alive[side])
        enemy = alive[1-side]
        victim = rng.choice(enemy)
        enemy.remove(victim)
        duels.append((second, actor, victim))
    return tuple(duels)


def features(times, t):
    """All times come from this planning call's authorized event slice."""
    recent = sum(t-3*RATE <= k <= t for k in times)
    soon = sum(t < k <= t+2*RATE for k in times)
    later = sum(t+2*RATE < k <= t+8*RATE for k in times)
    return (1, recent, soon, later, recent*soon, recent*later, soon*later, soon*(soon-1))


def fit(seeds=range(160)):
    x, y = [], []
    for seed in seeds:
        duels = script(seed)
        for actor in range(10):
            times = [s*RATE-4 for s, a, _ in duels if a == actor]
            for t in range(0, 30*RATE, STEP):
                x.append(features(times, t))
                # Proxy target: follow a multi-kill attacker from one second before
                # the first kill through the second. Labels are training-only.
                y.append(float(any(b-a <= 8*RATE and a-RATE <= t < b
                                   for a, b in zip(times, times[1:]))))
    if not x:
        raise ValueError("no training examples")
    x = np.asarray(x, dtype=float)
    return np.linalg.solve(x.T @ x + np.eye(x.shape[1]), x.T @ np.asarray(y))


class LearnedPlanner(TerminalSafeKnownDeathPlanner):
    def __init__(self, config, weights):
        super().__init__(config)
        self.weights = weights

    def _rewards(self, frames, facts, names, cutoff):
        if any(e.tick > cutoff for e in facts):
            raise ValueError("unauthorized event")
        rewards = super()._rewards(frames, facts, names, cutoff)
        for j, actor in enumerate(names):
            times = [e.tick for e in facts if e.kind == "player_death" and e.actor == actor]
            if not times:
                continue
            score = np.asarray([features(times, f.tick) for f in frames]) @ self.weights
            rewards[:, j] += .8 * np.clip(score, 0., 1.)
        return rewards


def evaluate(scripts, weights):
    events, frames = synthetic(scripts)
    metrics = {}
    for horizon in (10, 20):
        for name in ("Base", "Story", "Ridge"):
            factory = (lambda cfg: LearnedPlanner(cfg, weights)) if name == "Ridge" else None
            rows = track(frames, horizon, name == "Story", planner_factory=factory)
            metrics[f"{name}H{horizon}"] = score_v2(events, rows)
    return metrics


def run():
    weights = fit()
    holdout = tuple(script(seed) for seed in range(1000, 1012))
    if set(holdout + SCRIPTS).intersection(script(i) for i in range(160)):
        raise ValueError("overlapping training scripts")
    return dict(synthetic=True, training_rounds=160, scripted=evaluate(SCRIPTS, weights),
                random_holdout=evaluate(holdout, weights))


def confirm():
    """Frozen H10 check on 100 additional scripts, scored in ten batches."""
    weights = fit()
    scripts = [script(i) for i in range(2000, 2100)]
    known = set(SCRIPTS).union(script(i) for i in (*range(160), *range(1000, 1012)))
    if len(set(scripts)) != len(scripts) or known.intersection(scripts):
        raise ValueError("non-independent scripts")
    keys = ("kills", "peak", "full_action", "multikills", "multikills_full", "clutches",
            "clutches_full", "switches", "unproductive_switches", "conflicts", "conflicts_both")
    totals = {arm: dict.fromkeys(keys, 0) for arm in ("Base", "Story", "Ridge")}
    batches = []
    for begin in range(0, len(scripts), 10):
        events, frames = synthetic(scripts[begin:begin+10])
        peak = {}
        for arm in totals:
            factory = (lambda cfg: LearnedPlanner(cfg, weights)) if arm == "Ridge" else None
            metrics = score_v2(events, track(frames, 10, arm == "Story", planner_factory=factory))
            for key in keys:
                totals[arm][key] += metrics[key]
            peak[arm] = metrics["peak"]
        batches.append(peak)
    return dict(horizon=10, synthetic=True, rounds=len(scripts), totals=totals, batch_peak=batches)


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm", action="store_true")
    print(json.dumps(confirm() if parser.parse_args().confirm else run(), indent=2))
