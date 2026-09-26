"""Smoke tests for pydantic models."""

from agentob.models import Decision, GameState, Player


def test_gamestate_alive_counts():
    state = GameState(
        tick=1,
        t_sec=0.0,
        players=[
            Player(id="P1", team="CT", alive=True),
            Player(id="P2", team="CT", alive=False),
            Player(id="P3", team="T", alive=True),
            Player(id="P4", team="T", alive=True),
        ],
    )
    assert state.alive_counts() == (1, 2)


def test_decision_roundtrip():
    d = Decision(tick=1, t_sec=0.0, action="KEEP", target_player_id="P1", reason_codes=["X"])
    raw = d.model_dump_json()
    d2 = Decision.model_validate_json(raw)
    assert d2.target_player_id == "P1"
