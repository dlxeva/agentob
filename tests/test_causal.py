"""Causal integrity: at(T) must never expose events/ticks with tick > T."""

from __future__ import annotations

import pytest

from agentob.state_builder import CausalLeakError, StateBuilder


def test_at_filters_future_events():
    ticks = [
        {"tick": 100, "player_id": "P1", "team": "CT", "hp": 100, "alive": True, "x": 0, "y": 0, "z": 0},
        {"tick": 200, "player_id": "P1", "team": "CT", "hp": 80, "alive": True, "x": 10, "y": 0, "z": 0},
        {"tick": 300, "player_id": "P1", "team": "CT", "hp": 0, "alive": False, "x": 10, "y": 0, "z": 0},
    ]
    events = [
        {"tick": 150, "type": "weapon_fire", "player_id": "P1"},
        {"tick": 250, "type": "player_death", "player_id": "P1"},  # future relative to T=200
        {"tick": 350, "type": "bomb_planted", "player_id": "P2"},
    ]
    builder = StateBuilder.from_frames(ticks, events)
    state = builder.at(200)

    assert state.tick == 200
    assert all(e.tick <= 200 for e in state.recent_events)
    types = {e.type for e in state.recent_events}
    assert "weapon_fire" in types
    assert "player_death" not in types
    assert "bomb_planted" not in types
    # Player should reflect tick 200 snapshot, not death at 300
    p1 = state.player_by_id("P1")
    assert p1 is not None
    assert p1.alive is True
    assert p1.hp == 80


def test_filter_events_causal_helper():
    events = [
        {"tick": 10, "type": "a"},
        {"tick": 20, "type": "b"},
        {"tick": 30, "type": "c"},
    ]
    filtered = StateBuilder.filter_events_causal(events, 20)
    assert [e["type"] for e in filtered] == ["a", "b"]


def test_assert_no_future_raises_on_leak():
    builder = StateBuilder.from_frames(
        [{"tick": 100, "player_id": "P1", "team": "CT", "hp": 100, "alive": True}],
        [],
    )
    # Manually invoke assert with poisoned rows
    with pytest.raises(CausalLeakError):
        builder.assert_no_future(
            100,
            builder.ticks,  # ok
            [{"tick": 101, "type": "future_kill"}],
        )


def test_bomb_resets_on_next_round_start():
    ticks = [
        {"tick": 50, "player_id": "P1", "team": "T", "hp": 100, "alive": True},
        {"tick": 450, "player_id": "P1", "team": "T", "hp": 100, "alive": True},
    ]
    events = [
        {"tick": 10, "type": "round_start"},
        {"tick": 100, "type": "bomb_planted", "player_id": "P1", "site": "A"},
        {"tick": 200, "type": "round_end", "winner": "T"},
        {"tick": 300, "type": "round_start"},
    ]
    builder = StateBuilder.from_frames(ticks, events)
    during = builder.at(150)
    assert during.bomb.state == "planted"
    nxt = builder.at(450)
    assert nxt.bomb.state == "carried"
    assert nxt.bomb.defuser_id is None


def test_is_defusing_and_cancel_without_defused_event():
    ticks = [
        {"tick": 80, "player_id": "P1", "team": "CT", "hp": 100, "alive": True, "is_defusing": False},
        {"tick": 120, "player_id": "P1", "team": "CT", "hp": 100, "alive": True, "is_defusing": True},
        {"tick": 180, "player_id": "P1", "team": "CT", "hp": 100, "alive": True, "is_defusing": False},
    ]
    events = [
        {"tick": 50, "type": "bomb_planted", "player_id": "P2", "site": "B"},
        {"tick": 100, "type": "bomb_begindefuse", "player_id": "P1"},
    ]
    builder = StateBuilder.from_frames(ticks, events)
    active = builder.at(120)
    assert active.bomb.state == "defusing"
    assert active.bomb.defuser_id == "P1"
    assert active.player_by_id("P1").is_defusing is True
    cancelled = builder.at(180)
    assert cancelled.bomb.state == "planted"
    assert cancelled.bomb.defuser_id is None
    assert cancelled.player_by_id("P1").is_defusing is False


def test_begindefuse_sticks_when_is_defusing_column_absent():
    ticks = [{"tick": 120, "player_id": "P1", "team": "CT", "hp": 100, "alive": True}]
    events = [
        {"tick": 50, "type": "bomb_planted", "player_id": "P2"},
        {"tick": 100, "type": "bomb_begindefuse", "player_id": "P1"},
    ]
    state = StateBuilder.from_frames(ticks, events).at(120)
    assert state.bomb.state == "defusing"
    assert state.bomb.defuser_id == "P1"


def test_at_empty_frames():
    builder = StateBuilder.from_frames([], [])
    state = builder.at(0)
    assert state.tick == 0
    assert state.players == []
    assert state.recent_events == []
