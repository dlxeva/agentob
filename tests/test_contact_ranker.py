"""Opt-in contact ranker (--contact-ranker pair_gbdt_v3a): default unchanged, causal, parity with offline features."""

from __future__ import annotations

import hashlib
import json
import math
import pickle
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))

from default_output_golden import GOLDEN, compute_outputs, golden_path, synthetic_stream  # noqa: E402

from agentob import contact_ranker as cr  # noqa: E402
from agentob.candidates import generate_candidates, select_primary_event  # noqa: E402
from agentob.engines.rule_baseline import RuleBaselineEngine  # noqa: E402
from agentob.mirage_zones import fit_zone_fill  # noqa: E402
from agentob.models import GameState, Player  # noqa: E402
from agentob.state_builder import StateBuilder  # noqa: E402


# --------------------------------------------------------------------------- default byte-identity
@pytest.mark.parametrize("system,machine,filename", [
    ("Darwin", "arm64", "golden.darwin-arm64.json"),
    ("Linux", "x86_64", "golden.json"),
    ("Linux", "aarch64", "golden.json"),
    ("Darwin", "x86_64", "golden.json"),
    ("Windows", "AMD64", "golden.json"),
])
def test_golden_selection_keeps_original_for_unvalidated_platforms(system, machine, filename):
    assert golden_path(system=system, machine=machine).name == filename


def test_default_outputs_match_pre_ranker_golden():
    """Rule / Passthrough / Jev (fake client) / Tree A / candidates equal the f94eb1e snapshot."""
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert compute_outputs() == golden


def test_explicit_distance_ranker_equals_no_flag():
    ticks, events = synthetic_stream()
    builder = StateBuilder.from_frames(ticks, events, map_name="de_mirage")

    def run(meta: dict) -> str:
        engine = RuleBaselineEngine()
        engine.reset()
        out = []
        for t in sorted({row["tick"] for row in ticks}):
            state = builder.at(t)
            state.meta.update(meta)
            if out:
                state.current_pov = out[-1].target_player_id
            out.append(engine.decide(state))
        return "".join(d.model_dump_json() + "\n" for d in out)

    plain = run({})
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))["synthetic_rule"]["sha256"]
    assert hashlib.sha256(plain.encode()).hexdigest() == golden
    assert run({"contact_ranker": "distance"}) == plain


def test_state_builder_default_meta_has_no_lookback():
    ticks, events = synthetic_stream()
    state = StateBuilder.from_frames(ticks, events, map_name="de_mirage").at(64 + 20 * 64 + 320)
    assert not any(k.startswith("lookback") for k in state.meta)


def test_lookback_positions_are_exact_frame_minus_32_and_causal():
    ticks, events = synthetic_stream()
    builder = StateBuilder.from_frames(ticks, events, map_name="de_mirage", lookback_ticks=32)
    t = 64 + 20 * 64 + 640
    state = builder.at(t + 5)  # between frames: frame tick is t
    assert state.meta["lookback_frame_tick"] == t - 32 < state.tick
    want = {r["player_id"]: [r["x"], r["y"], r["z"]] for r in ticks if r["tick"] == t - 32 and r["alive"]}
    assert state.meta["lookback_positions"] == want


# --------------------------------------------------------------------------- weapon / feature parity with the offline path
@pytest.mark.parametrize("name", [None, "", "AK-47", "weapon_ak47", "AWP", "M4A1-S", "M4A4", "USP-S", "Glock-18", "Desert Eagle",
                                  "Galil AR", "P2000", "PP-Bizon", "CZ75-Auto", "R8 Revolver", "Dual Berettas", "Incendiary Grenade",
                                  "Decoy Grenade", "High Explosive Grenade", "Karambit", "M9 Bayonet", "Shadow Daggers",
                                  "C4 Explosive", "Zeus x27", "SSG 08", "MAC-10", "Negev", "Flashbang", "Smoke Grenade", "Molotov",
                                  "MP5-SD", "SG 553", "Sawed-Off", "Tec-9", "Five-SeveN", "something new"])
def test_weapon_bucket_matches_offline(name):
    from agentob.map_event_prior_adapter import weapon_class

    assert cr.weapon_bucket(name) == weapon_class(name)


def _fill():
    pts = [(-2000.0 + 37 * i, -1500.0 + 23 * (i % 50), -160.0) for i in range(200)]
    return fit_zone_fill(pts, k=4, train_match_ids=["tr-x"])


def test_live_features_match_offline_adapter_kernel_and_matrix():
    """Same snapshot through adapter._snapshot_at + kernel pair_features + scorer _matrix vs the live module."""
    import numpy as np
    import polars as pl

    from agentob import map_event_prior as kernel
    from agentob import map_event_prior_adapter as adapter
    from agentob import pair_scorer_v2 as ps

    fill = _fill()
    ticks, events = synthetic_stream()
    off_builder = StateBuilder.from_frames(ticks, events, map_name="de_mirage", tick_rate=64.0)
    live_builder = StateBuilder.from_frames(ticks, events, map_name="de_mirage", tick_rate=64.0, lookback_ticks=32)
    motion = adapter._motion_index(ticks, [])
    zone_of = adapter._zone_fn(fill)
    freeze_end = 64 + 20 * 64
    kind, numeric, cats = ps.VARIANTS["gbdt_full_nodmg"]
    spec = {"numeric": list(numeric), "categorical": list(cats), "dist_fill": 4000.0,
            "move_scale": {c: list(ps.MOVE_SCALE[c]) for c in ps.MOVE_COLUMNS if c not in ps.DAMAGE_COLUMNS},
            "vocab": {c: {} for c in cats}, "zone_fill": fill}
    checked = 0
    for t in range(freeze_end + 32, freeze_end + 64 * 60, 160):
        window = {"round": 1, "live_start": freeze_end, "round_end": freeze_end + 70 * 64}
        snap = adapter._snapshot_at(off_builder, t, window, 64, "m", zone_of, None, motion)
        if snap is None:
            continue
        pairs = kernel.pair_features(snap)
        cols = ps._rows_of([{**{k: "x" for k in ("match_id", "series_id", "demo_sha256", "split", "played_at", "zone_schema")},
                             "target": "kill", "horizon_s": 3, "tick_rate": 64, "round": 1, "tick": t,
                             "alive_t_ids": sorted({p["t_id"] for p in pairs}), "alive_ct_ids": sorted({p["ct_id"] for p in pairs}),
                             "pairs": [{**p, "label": 0} for p in pairs]}], 0)
        df = pl.DataFrame(cols, infer_schema_length=None)
        X_off = ps._matrix(df, numeric, spec["dist_fill"])
        state = live_builder.at(t)
        by = {p.id: p for p in state.players}
        for i, p in enumerate(pairs):
            raw = cr.pair_features(state, by[p["t_id"]], by[p["ct_id"]], fill)
            for c in cats:
                assert raw[c] == p["features"][c], c
            row = cr.design_row(raw, spec)[: len(numeric)]
            assert np.allclose(row, X_off[i], atol=1e-9), (t, p["t_id"], p["ct_id"])
            checked += 1
    assert checked > 100


# --------------------------------------------------------------------------- wiring with a stub model
class _StubModel:
    """p = 1 for the pair whose T id is t_far (the farther pair), small otherwise."""

    def __init__(self, favour_distance_k: float) -> None:
        self.k = favour_distance_k

    def predict_proba(self, X):
        import numpy as np

        p = np.where(np.isclose(X[:, 0], self.k), 0.9, 0.1)
        return np.column_stack([1 - p, p])


def _two_pair_state(meta: dict) -> GameState:
    def pl(pid, team, x, y, yaw):
        return Player(id=pid, team=team, alive=True, hp=100, x=x, y=y, z=0.0, yaw=yaw, pitch=0.0, weapon="ak47")

    players = [pl("t_near", "T", 100, 100, 0.0), pl("ct_near", "CT", 400, 100, 180.0),
               pl("t_far", "T", 3000, 3000, 0.0), pl("ct_far", "CT", 3900, 3000, 180.0),
               pl("t_out", "T", -3000, -3000, 0.0), pl("ct_out", "CT", -3000, -1500, 90.0)]
    return GameState(tick=5000, t_sec=5000 / 64, map="de_mirage", round=1, phase="live", players=players,
                     meta={"since_freeze_end": 640, "tick_rate": 64.0, **meta})


def _stub_ranker(scored: list) -> cr.ContactRanker:
    spec = {"numeric": ["distance_k", "log_distance", "distance_missing", "dz", "dz_missing", "alive_t", "alive_ct",
                        "time_bucket"],
            "categorical": [], "vocab": {}, "dist_fill": 4000.0, "move_scale": {}, "zone_fill": _fill()}
    ranker = cr.ContactRanker(name="pair_gbdt_v3a", model=_StubModel(0.9), spec=spec, sha256="stub")
    orig = ranker.score_pairs

    def spy(state, pairs):
        scored.extend((a.id, b.id) for a, b in pairs)
        return orig(state, pairs)

    ranker.score_pairs = spy  # type: ignore[method-assign]
    return ranker


def test_ranker_reorders_contact_set_and_keeps_gate_and_clear_p0():
    scored: list = []
    cr.register(_stub_ranker(scored))
    try:
        base = [c for c in generate_candidates(_two_pair_state({})) if c.type == "approaching_contact"]
        on = [c for c in generate_candidates(_two_pair_state({"contact_ranker": "pair_gbdt_v3a"}))
              if c.type == "approaching_contact"]
    finally:
        cr.unregister("pair_gbdt_v3a")
    assert [c.participants for c in base] == [["t_near", "ct_near"], ["t_far", "ct_far"]]
    assert [c.participants for c in on] == [["t_far", "ct_far"], ["t_near", "ct_near"]]
    assert on[0].extra["contact_rank_score"] == pytest.approx(0.9)
    assert "contact_rank_score" not in base[0].extra
    # gate unchanged: the 1500u pair is never scored or emitted
    assert ("t_out", "ct_out") not in scored and set(scored) == {("t_near", "ct_near"), ("t_far", "ct_far")}
    # clear_p0 is the same per pair with or without the ranker
    by_pair = {tuple(c.participants): c.clear_p0 for c in base}
    assert all(by_pair[tuple(c.participants)] == c.clear_p0 for c in on)
    primary_on = select_primary_event(on)
    assert primary_on is not None


def test_unloaded_ranker_name_raises():
    with pytest.raises(RuntimeError):
        generate_candidates(_two_pair_state({"contact_ranker": "pair_gbdt_v3a"}))


def test_loader_refuses_hash_mismatch(tmp_path):
    bad = tmp_path / "pair_gbdt_v3a.pkl"
    bad.write_bytes(pickle.dumps({"name": "pair_gbdt_v3a"}))
    with pytest.raises(ValueError, match="sha256"):
        cr.load_contact_ranker(bad)


def test_model_card_pins_artifact():
    card = cr.card()
    assert card["name"] == "pair_gbdt_v3a" and len(card["artifact_sha256"]) == 64
    assert card["artifact_committed"] is False
    assert card["features"]["lookback_ticks"] == cr.LOOKBACK_TICKS


def test_harness_ranker_flag_requires_model_and_ticks(capsys):
    from agentob.harness import main

    assert main(["--contact-ranker", "pair_gbdt_v3a", "--quiet"]) == 2


@pytest.mark.skipif(not Path("/workspace/agentob-corpus/models/pair_gbdt_v3a.pkl").is_file(), reason="local artifact not present")
def test_real_artifact_loads_and_scores():
    ranker = cr.load_contact_ranker("/workspace/agentob-corpus/models/pair_gbdt_v3a.pkl")
    try:
        state = _two_pair_state({"contact_ranker": "pair_gbdt_v3a"})
        pairs = [(state.player_by_id("t_near"), state.player_by_id("ct_near"))]
        p = ranker.score_pairs(state, pairs)
        assert len(p) == 1 and 0.0 <= p[0] <= 1.0
    finally:
        cr.unregister("pair_gbdt_v3a")
