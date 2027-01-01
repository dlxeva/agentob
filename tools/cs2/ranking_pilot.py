"""Synthetic ten-player target ranking pilot, independent of live decisions."""
import json
import math
import random
from collections import Counter

import numpy as np

from agentob.engines.rule_baseline import RuleBaselineEngine
from agentob.models import GameState, Player


TRAIN = range(400)
HOLDOUT = range(1000, 1200)
PREVIOUS = 8  # ticks at 64 Hz


def scene(seed):
    """Two teams approaching in an open plane. No future rows in this object."""
    rng = random.Random(seed)
    players, history = [], {}
    for i in range(10):
        ct = i < 5
        x = rng.uniform(120, 950) * (-1 if ct else 1)
        y = rng.uniform(-1200, 1200)
        yaw = rng.uniform(-65, 65) + (0 if ct else 180)
        p = Player(id=f"P{i}", team="CT" if ct else "T", x=x, y=y, yaw=yaw)
        players.append(p)
        speed = rng.uniform(0, 245)
        heading = math.radians(yaw + rng.uniform(-25, 25))
        history[p.id] = dict(tick=3200-PREVIOUS, x=x-speed*math.cos(heading)*PREVIOUS/64,
                             y=y-speed*math.sin(heading)*PREVIOUS/64, z=0.)
    rng.shuffle(players)
    return GameState(tick=3200, t_sec=50., map="de_mirage", players=players,
                     meta=dict(prev_positions=history, tick_rate=64))


def motion(state, p):
    prev = state.meta["prev_positions"][p.id]
    dt = state.tick - prev["tick"]
    if dt <= 0:
        raise ValueError("history must precede snapshot")
    return complex(p.x-prev["x"], p.y-prev["y"]) * 64 / dt


def features(state):
    """Per-player proximity at present and projected from observed displacement."""
    def proximity(p, t):
        return complex(p.x, p.y) + t * motion(state, p)

    rows = []
    for p in state.players:
        row = [1.]
        for t in (0., .5, 1.):
            origin = proximity(p, t)
            distances = sorted(abs(origin-proximity(q, t)) for q in state.players if q.team != p.team)
            row.extend([math.exp(-distances[0]/300), math.exp(-distances[1]/300)])
        rows.append(row)
    return np.asarray(rows)


def outcome(state, seed, turn_rate):
    """Scoring-only proxy: closest opposing pair after one second of noisy motion."""
    rng = random.Random(50000 + seed)
    points = {}
    for p in state.players:
        angle = rng.uniform(-turn_rate, turn_rate)
        displacement = motion(state, p) * complex(math.cos(angle), math.sin(angle))
        points[p.id] = complex(p.x, p.y) + displacement
    _, a, b = min((abs(points[p.id]-points[q.id]), p.id, q.id)
                  for p in state.players if p.team == "CT"
                  for q in state.players if q.team == "T")
    return {a, b}


def fit(seeds):
    rows, labels = [], []
    for seed in seeds:
        state = scene(seed)
        rows.extend(features(state))
        pair = outcome(state, seed, .6)
        labels.extend(float(p.id in pair) for p in state.players)
    x = np.asarray(rows)
    # Pointwise ridge fit, with a fixed penalty and no tuning on evaluation seeds.
    return np.linalg.solve(x.T @ x + .1 * np.eye(x.shape[1]), x.T @ labels)


def choose(state, weights):
    x = features(state)
    return dict(rule=RuleBaselineEngine().decide(state).target_player_id,
                closest=state.players[np.argmax(x[:, 1])].id,
                projected=state.players[np.argmax(x[:, 5])].id,
                ridge=state.players[np.argmax(x @ weights)].id)


def run(train=TRAIN, test=HOLDOUT):
    train, test = tuple(train), tuple(test)
    if not train or not test or len(set(train+test)) != len(train)+len(test):
        raise ValueError("expected nonempty, unique and disjoint scene seeds")
    weights = fit(train)
    totals = dict(mild=Counter(), sharp=Counter())
    for seed in test:
        state = scene(seed)
        decisions = choose(state, weights)
        for name, turn_rate in (("mild", .6), ("sharp", math.pi)):
            pair = outcome(state, seed, turn_rate)
            hit = {k: int(v in pair) for k, v in decisions.items()}
            totals[name].update(hit)
            totals[name].update(gained=hit["ridge"] > hit["rule"], lost=hit["ridge"] < hit["rule"])
    return dict(metric="synthetic_nearest_pair_at_1s", train_scenes=len(train),
                paired_test_scenes=len(test), hits=totals)


if __name__ == "__main__":
    print(json.dumps(run(), indent=2))
