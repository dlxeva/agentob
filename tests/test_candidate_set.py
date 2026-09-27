"""Top-K spatially distinct contact events, and the R4 tick 21080 narrative.

R4 tick 21080 is a named regression, not a tuning target. Nearest pair was
NAF/Grim at ~1094 units, so distance/250 said ~4.4s and Rule cut to Grim on
approaching_contact. Real first damage and first blood were tick 21977
(~14s later): EliGE → Grim. Do not "fix" that early cut by lowering
CONTACT_DISTANCE under 1094 or by retuning CLEAR_P0_EXPRESSION. The miss is
the geometry-only proxy. LOS and nav stay empty until a later pass.
"""

from __future__ import annotations

import pytest

from agentob.candidates import (
    CLEAR_P0_EXPRESSION,
    CONTACT_DISTANCE,
    DEFAULT_CANDIDATE_K,
    DISTANCE_TIME_DIVISOR,
    generate_candidates,
    rank_contact_set,
)
from agentob.engines.rule_baseline import RuleBaselineEngine
from agentob.models import EventRecord, GameState, Player
from agentob.parse_demo import DEFAULT_EVENT_NAMES
from agentob.state_builder import StateBuilder
from agentob.tree_a import RUN_SPEED


def _player(
    pid: str,
    team: str,
    *,
    x: float,
    y: float = 0.0,
    z: float = 0.0,
    yaw: float = 0.0,
) -> Player:
    return Player(id=pid, team=team, alive=True, x=x, y=y, z=z, yaw=yaw, hp=100)


def _contacts(state: GameState):
    return [item for item in generate_candidates(state) if item.type == "approaching_contact"]


def test_top_k_keeps_three_spatially_distinct_fights_not_one_cluster():
    state = GameState(
        tick=1000,
        t_sec=16.0,
        players=[
            # (0, 0, 0) is "unplaced" and is ignored. Keep every body off the origin.
            _player("T_a", "T", x=100, y=100, yaw=0),
            _player("CT_a", "CT", x=300, y=100, yaw=180),
            _player("T_b", "T", x=3000, y=100, yaw=0),
            _player("CT_b", "CT", x=3300, y=100, yaw=180),
            _player("T_c", "T", x=100, y=3200, yaw=90),
            _player("CT_c", "CT", x=100, y=3600, yaw=270),
            # Same pocket as fight A: must not become a second candidate.
            _player("T_a2", "T", x=150, y=140, yaw=0),
            _player("CT_a2", "CT", x=420, y=160, yaw=180),
        ],
    )
    found = _contacts(state)
    assert len(found) == DEFAULT_CANDIDATE_K == 3
    pair_sets = [set(item.participants) for item in found]
    cluster_a = {"T_a", "CT_a", "T_a2", "CT_a2"}
    assert any(pair <= cluster_a for pair in pair_sets)
    assert {"T_b", "CT_b"} in pair_sets
    assert {"T_c", "CT_c"} in pair_sets
    # No two candidates share a player, and centroids are not the same fight.
    flat = [pid for pair in pair_sets for pid in pair]
    assert len(flat) == len(set(flat))
    areas = [item.extra["area_id"] for item in found]
    assert len(set(areas)) == 3
    for item in found:
        assert item.extra["distance_time_proxy"] == pytest.approx(
            item.extra["distance"] / DISTANCE_TIME_DIVISOR
        )
        assert item.extra["t_contact_s"] == item.extra["distance_time_proxy"]
        assert item.extra["los"] is None
        assert item.extra["nav_distance"] is None
        assert "local_numerical_pressure" in item.extra
        assert item.area == "proximity"


def test_one_cluster_of_near_duplicates_stays_a_single_candidate():
    state = GameState(
        tick=1000,
        t_sec=16.0,
        players=[
            _player("T1", "T", x=100, y=100, yaw=0),
            _player("T2", "T", x=130, y=110, yaw=0),
            _player("CT1", "CT", x=280, y=100, yaw=180),
            _player("CT2", "CT", x=300, y=140, yaw=180),
        ],
    )
    found = _contacts(state)
    assert len(found) == 1
    assert found[0].extra["set_index"] == 0


def test_candidate_k_is_configurable_without_touching_clear_p0():
    state = GameState(
        tick=1000,
        t_sec=16.0,
        meta={"candidate_set_k": 1},
        players=[
            _player("T_a", "T", x=100, y=100, yaw=0),
            _player("CT_a", "CT", x=300, y=100, yaw=180),
            _player("T_b", "T", x=3000, y=100, yaw=0),
            _player("CT_b", "CT", x=3400, y=100, yaw=180),
        ],
    )
    found = _contacts(state)
    assert len(found) == 1
    assert set(found[0].participants) == {"T_a", "CT_a"}
    assert CLEAR_P0_EXPRESSION == 0.40


def test_distance_time_proxy_alias_matches_tree_a_run_speed():
    assert RUN_SPEED == DISTANCE_TIME_DIVISOR == 250.0


def test_rule_can_prefer_a_distinct_pair_that_is_already_hurting():
    """Selection reads the set. A farther pair with player_hurt can beat a nearer silent pair.

    The credit is a structural prior inside the set, not a CLEAR_P0 change.
    """
    state = GameState(
        tick=8000,
        t_sec=125.0,
        current_pov=None,
        players=[
            _player("T_near", "T", x=100, y=100, yaw=0),
            _player("CT_near", "CT", x=450, y=100, yaw=180),
            _player("T_far", "T", x=2500, y=100, yaw=0),
            _player("CT_far", "CT", x=3100, y=100, yaw=180),
            _player("T_pad", "T", x=-4000, y=-4000, yaw=0),
            _player("CT_pad", "CT", x=4000, y=-4000, yaw=180),
        ],
        recent_events=[
            EventRecord(
                tick=7980,
                type="player_hurt",
                player_id="CT_far",
                extra={"attacker_id": "T_far", "dmg_health": 27},
            )
        ],
    )
    ranked = rank_contact_set(generate_candidates(state))
    assert len(ranked) >= 2
    assert set(ranked[0].participants) == {"T_far", "CT_far"}
    assert ranked[0].extra["recent_player_hurt"] is True
    assert ranked[0].extra["selection_distance"] < ranked[1].extra["selection_distance"]
    decision = RuleBaselineEngine().decide(state)
    assert decision.meta["editorial"]["winning_unit"] == "approaching_contact"
    assert decision.target_player_id in {"T_far", "CT_far"}
    assert decision.meta["editorial"]["jev_multi_event_choice"] is False
    assert len(decision.meta["editorial"]["candidate_event_set"]) >= 2


def test_closing_speed_comes_from_prev_positions_when_present():
    state = GameState(
        tick=164,
        t_sec=164 / 64,
        meta={
            "tick_rate": 64.0,
            "prev_positions": {
                "T": {"x": 0.0, "y": 0.0, "z": 0.0, "tick": 100},
                "CT": {"x": 500.0, "y": 0.0, "z": 0.0, "tick": 100},
            },
        },
        players=[
            _player("T", "T", x=100, y=0, yaw=0),
            _player("CT", "CT", x=400, y=0, yaw=180),
        ],
    )
    found = _contacts(state)
    assert len(found) == 1
    # Previous gap 500, now 300, one second later → closing at 200 u/s.
    assert found[0].extra["closing_speed"] == pytest.approx(200.0)
    assert found[0].extra["los"] is None
    assert found[0].extra["nav_distance"] is None


def test_weapon_fire_marks_the_pair_that_shot():
    state = GameState(
        tick=500,
        t_sec=8.0,
        players=[
            _player("T", "T", x=100, y=100, yaw=0),
            _player("CT", "CT", x=500, y=100, yaw=180),
        ],
        recent_events=[EventRecord(tick=490, type="weapon_fire", player_id="T")],
    )
    found = _contacts(state)
    assert found[0].extra["recent_weapon_fire"] is True
    assert found[0].extra["recent_player_hurt"] is False


def test_r4_tick_21080_proxy_is_not_a_threshold_fix():
    """Freeze the R4 early-cut narrative. See module docstring.

    NAF/Grim at 1094u must remain inside CONTACT_DISTANCE, with
    distance_time_proxy ≈ 4.38s, while the real first blood is 897 ticks
    (~14.0s) later. CLEAR_P0 stays 0.40; this pair is not clear_p0.
    """
    assert CONTACT_DISTANCE >= 1094.0
    assert CLEAR_P0_EXPRESSION == 0.40
    lead_s = (21977 - 21080) / 64.0
    assert lead_s == pytest.approx(14.0, abs=0.05)

    state = GameState(
        tick=21080,
        t_sec=21080 / 64,
        map="de_mirage",
        round=4,
        players=[
            _player("NAF", "T", x=1000, y=2000, yaw=0),
            _player("Grim", "CT", x=2094, y=2000, yaw=180),
            # A second, farther, spatially distinct pair. It must not erase NAF/Grim.
            _player("EliGE", "T", x=5000, y=2000, yaw=0),
            _player("jeorge", "CT", x=6150, y=2000, yaw=180),
            _player("T_pad", "T", x=-4000, y=-3000, yaw=0),
            _player("CT_pad", "CT", x=-4000, y=3000, yaw=180),
        ],
    )
    found = _contacts(state)
    grim = next(item for item in found if set(item.participants) == {"NAF", "Grim"})
    proxy = grim.extra["distance_time_proxy"]
    assert proxy == pytest.approx(1094.0 / 250.0, rel=1e-6)
    assert proxy == grim.extra["t_contact_s"]
    assert proxy < 8.0
    assert proxy != pytest.approx(lead_s, abs=1.0)
    assert grim.clear_p0 is False
    assert grim.extra["los"] is None
    assert grim.extra["nav_distance"] is None
    assert grim.extra["closing_speed"] is None
    assert any("distance_time_proxy=" in bit for bit in grim.evidence)


def test_state_builder_prev_positions_and_hurt_extra_feed_closing_speed():
    ticks = [
        {"tick": 100, "player_id": "T", "team": "T", "hp": 100, "alive": True, "x": 0, "y": 0, "z": 0},
        {"tick": 100, "player_id": "CT", "team": "CT", "hp": 100, "alive": True, "x": 500, "y": 0, "z": 0},
        {"tick": 164, "player_id": "T", "team": "T", "hp": 100, "alive": True, "x": 100, "y": 0, "z": 0},
        {"tick": 164, "player_id": "CT", "team": "CT", "hp": 100, "alive": True, "x": 400, "y": 0, "z": 0},
    ]
    events = [
        {"tick": 150, "type": "player_hurt", "player_id": "CT", "attacker_name": "T", "dmg_health": 27},
    ]
    state = StateBuilder.from_frames(ticks, events, tick_rate=64).at(164)
    assert state.meta["prev_positions"]["T"]["x"] == 0
    assert state.meta["prev_positions"]["T"]["tick"] == 100
    hurt = next(ev for ev in state.recent_events if ev.type == "player_hurt")
    assert hurt.extra["attacker_id"] == "T"
    found = _contacts(state)
    assert found[0].extra["recent_player_hurt"] is True
    assert found[0].extra["closing_speed"] == pytest.approx(200.0)


def test_parse_demo_requests_hurt_and_fire_events():
    assert "player_hurt" in DEFAULT_EVENT_NAMES
    assert "weapon_fire" in DEFAULT_EVENT_NAMES
    assert "player_death" in DEFAULT_EVENT_NAMES
