"""Deterministic default-output snapshot of the live director (no flags).

Used by contact-ranker / policy tests to prove that adding opt-in features
leaves default Rule / Passthrough / Jev (fake client) / Tree A / candidate
output byte-identical to commit f94eb1e (before the ranker existed). Snapshots
are fixed per platform because libm atan2 changes final float bits. See the
fixture README for historical-source provenance and the exact differences.
The original glibc golden was generated with::

    PYTHONPATH=src python tests/default_output_golden.py --write

Inputs are the committed DU fixtures, the committed Liquid–NRG R1 Tree A
fixture (Jev, fake client) and a seeded synthetic Mirage stream built here in
code (no demo data is committed).
"""

from __future__ import annotations

import hashlib
import json
import math
import platform
import random
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
GOLDEN_DIR = ROOT / "tests" / "fixtures" / "default_output_golden"


def golden_path(*, system: str | None = None, machine: str | None = None) -> Path:
    """Select a fixed historical snapshot, never one based on current output.

    Only the independently reproduced Darwin / arm64 variant is special-cased.
    Linux and other platforms retain the original glibc golden and fail loudly
    if a new numerical environment needs its own historical-source validation.
    """
    system = platform.system() if system is None else system
    machine = platform.machine() if machine is None else machine
    if (system, machine) == ("Darwin", "arm64"):
        return GOLDEN_DIR / "golden.darwin-arm64.json"
    return GOLDEN_DIR / "golden.json"


GOLDEN = golden_path()


def synthetic_stream(seed: int = 7, rounds: int = 2, stride: int = 32) -> tuple[list[dict], list[dict]]:
    """Seeded random-walk Mirage-like match: 10 players, rounds with deaths/hurts/fire."""
    rng = random.Random(seed)
    ticks: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    t_names = [f"t{i}" for i in range(5)]
    ct_names = [f"ct{i}" for i in range(5)]
    tick = 64
    for rnd in range(1, rounds + 1):
        start = tick
        freeze_end = start + 20 * 64
        end = freeze_end + 70 * 64
        events.append({"tick": start, "round": rnd, "type": "round_start"})
        events.append({"tick": freeze_end, "round": rnd, "type": "round_freeze_end"})
        pos = {}
        for i, n in enumerate(t_names):
            pos[n] = [1200.0 + 80 * i, -100.0 - 60 * i, -160.0]
        for i, n in enumerate(ct_names):
            pos[n] = [-1600.0 - 70 * i, -600.0 + 90 * i, -170.0]
        alive = {n: True for n in t_names + ct_names}
        hp = {n: 100.0 for n in t_names + ct_names}
        weapons = {n: rng.choice(["ak47", "awp", "galilar", "glock"]) for n in t_names}
        weapons.update({n: rng.choice(["m4a1", "awp", "famas", "usp_silencer"]) for n in ct_names})
        f = start
        while f <= end:
            live = f >= freeze_end
            for n in t_names + ct_names:
                if live and alive[n]:
                    tx, ty = (-400.0, -500.0)
                    p = pos[n]
                    dx, dy = tx - p[0], ty - p[1]
                    norm = math.hypot(dx, dy) or 1.0
                    step = rng.uniform(20, 90)
                    p[0] += step * dx / norm + rng.uniform(-40, 40)
                    p[1] += step * dy / norm + rng.uniform(-40, 40)
                    p[2] = -165.0 + rng.uniform(-8, 8)
                yaw = rng.uniform(-180, 180)
                ticks.append({
                    "tick": f, "round": rnd, "player_id": n, "name": n,
                    "team": "T" if n.startswith("t") else "CT", "alive": alive[n], "hp": hp[n] if alive[n] else 0.0,
                    "x": round(pos[n][0], 3), "y": round(pos[n][1], 3), "z": round(pos[n][2], 3),
                    "yaw": round(yaw, 3), "pitch": round(rng.uniform(-10, 10), 3),
                    "active_weapon_name": weapons[n], "phase": "live",
                })
            if live and f % 192 == 0:
                ts = [n for n in t_names if alive[n]]
                cs = [n for n in ct_names if alive[n]]
                if ts and cs:
                    a, b = rng.choice(ts), rng.choice(cs)
                    if rng.random() < 0.5:
                        a, b = b, a
                    events.append({"tick": f + 3, "round": rnd, "type": "weapon_fire", "user_name": a, "player_id": a})
                    dmg = rng.choice([27.0, 40.0, 100.0])
                    hp[b] = max(0.0, hp[b] - dmg)
                    events.append({"tick": f + 4, "round": rnd, "type": "player_hurt", "attacker_name": a,
                                   "user_name": b, "player_id": b, "dmg_health": dmg})
                    if hp[b] <= 0 and len(ts) > 1 and len(cs) > 1:
                        alive[b] = False
                        events.append({"tick": f + 5, "round": rnd, "type": "player_death", "attacker_name": a,
                                       "user_name": b, "player_id": b, "weapon": weapons[a]})
            f += stride
        events.append({"tick": end + 1, "round": rnd, "type": "round_end", "winner": "CT"})
        tick = end + 64
    events.sort(key=lambda e: e["tick"])
    return ticks, events


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _fake_client():
    sys.path.insert(0, str(ROOT / "tests"))
    from test_jev_editorial import FakeClient, _smoke_spec  # type: ignore

    return FakeClient(_smoke_spec())


def compute_outputs() -> dict[str, dict[str, Any]]:
    from agentob.candidates import generate_candidates
    from agentob.engines.jev_editorial import JevEditorialEngine, game_state_from_tree_a
    from agentob.harness import load_fixture_dir, run_on_states
    from agentob.state_builder import StateBuilder
    from agentob.tree_a import build_tree_a

    out: dict[str, str] = {}
    fixtures = load_fixture_dir(ROOT / "tests" / "fixtures")
    states = [s for _, s, _ in fixtures]
    for engine in ("rule", "passthrough"):
        decisions = run_on_states([s.model_copy(deep=True) for s in states], engine)
        out[f"du_{engine}"] = "".join(d.model_dump_json() + "\n" for d in decisions)
    out["du_candidates"] = json.dumps(
        [[c.as_dict() for c in generate_candidates(s.model_copy(deep=True))] for s in states],
        sort_keys=True, default=str)

    ticks, events = synthetic_stream()
    builder = StateBuilder.from_frames(ticks, events, map_name="de_mirage")
    from agentob.engines.rule_baseline import RuleBaselineEngine

    engine = RuleBaselineEngine()
    engine.reset()
    decisions = []
    trees = []
    cands = []
    for i, t in enumerate(sorted({row["tick"] for row in ticks})):
        state = builder.at(t)
        if decisions:
            state.current_pov = decisions[-1].target_player_id
        cands.append([c.as_dict() for c in generate_candidates(state.model_copy(deep=True))])
        if i % 10 == 0:
            trees.append(build_tree_a(state.model_copy(deep=True), match_id="synthetic"))
        decisions.append(engine.decide(state))
    out["synthetic_rule"] = "".join(d.model_dump_json() + "\n" for d in decisions)
    out["synthetic_candidates"] = json.dumps(cands, sort_keys=True, default=str)
    out["synthetic_tree_a"] = json.dumps(trees, sort_keys=True, default=str)

    fixture_dir = ROOT / "data" / "fixtures" / "liquid-nrg-mirage-r1"
    tree_a = json.loads((fixture_dir / "tree_a_t10.json").read_text(encoding="utf-8"))
    tree_b = json.loads((fixture_dir / "tree_b_questions_t10.json").read_text(encoding="utf-8"))
    jev = JevEditorialEngine(client=_fake_client())
    jev.reset()
    decision = jev.decide(game_state_from_tree_a(tree_a, tree_b=tree_b))
    payload = decision.model_dump(mode="json")
    payload.get("meta", {}).pop("latency_ms", None)
    out["jev_fake_r1"] = json.dumps(payload, sort_keys=True, default=str)
    return {k: {"sha256": _sha(v), "bytes": len(v.encode("utf-8"))} for k, v in out.items()}


if __name__ == "__main__":
    result = compute_outputs()
    if "--write" in sys.argv:
        GOLDEN.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True))
