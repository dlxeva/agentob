"""Candidate Event Generator v0 uses only the supplied GameState."""

from agentob.candidates import generate_candidates
from agentob.models import Bomb, EventRecord, GameState, Player


def _player(pid: str, team: str, *, x: float = 0, y: float = 0, z: float = 0, alive: bool = True) -> Player:
    return Player(id=pid, team=team, alive=alive, x=x, y=y, z=z)


def test_approaching_contact_uses_distance_and_skips_unplaced_players():
    state = GameState(
        tick=100,
        t_sec=1.0,
        players=[
            _player("T1", "T", x=0, y=0, z=0),
            _player("CT1", "CT", x=0, y=0, z=0),
            _player("T2", "T", x=100, y=0, z=0),
            _player("CT2", "CT", x=400, y=0, z=0),
        ],
    )
    found = generate_candidates(state)
    contact = [c for c in found if c.type == "approaching_contact"]
    assert len(contact) == 1
    # T2 yaw=0 faces +x toward CT2; CT2 looks the same way — T2 expresses better.
    assert contact[0].player_id == "T2"
    assert set(contact[0].participants) == {"T2", "CT2"}
    assert contact[0].decision_unit == "approaching_contact"
    assert contact[0].priority == "P0-2"
    assert len(contact[0].pov_options) == 2
    assert contact[0].valid_from_tick == 100
    assert contact[0].valid_until_tick > 100
    assert contact[0].area == "proximity"
    assert any(bit.startswith("distance=") for bit in contact[0].evidence)


def test_trade_plant_defuse_and_clutch_windows():
    state = GameState(
        tick=500,
        t_sec=8.0,
        bomb=Bomb(state="defusing", defuser_id="CT1", site="A", plant_tick=200),
        players=[
            _player("CT1", "CT"),
            _player("T1", "T"),
            _player("T2", "T"),
        ],
        recent_events=[
            EventRecord(tick=400, type="player_death", player_id="T9", extra={"attacker_id": "CT1"}),
            EventRecord(tick=10, type="player_death", player_id="OLD"),
        ],
    )
    by_type = {c.type: c for c in generate_candidates(state)}
    assert by_type["clutch"].player_id == "CT1"
    assert "T1" in by_type["clutch"].participants
    trade = by_type["trade_window"]
    assert trade.valid_from_tick == 400
    assert trade.valid_until_tick == 400 + 128
    assert "CT1" in trade.participants
    assert "defuse" in by_type
    assert by_type["defuse"].player_id == "CT1"
    assert by_type["defuse"].area == "A"
    assert "OLD" not in trade.participants


def test_site_pressure_many_versus_one():
    state = GameState(
        tick=20,
        t_sec=0.3,
        players=[
            _player("CT1", "CT"),
            _player("T1", "T"),
            _player("T2", "T"),
            _player("T3", "T"),
        ],
    )
    found = {c.type: c for c in generate_candidates(state)}
    assert found["site_pressure"].player_id == "CT1"
    assert found["site_pressure"].area == "site"
    assert found["clutch"].player_id == "CT1"
    assert found["clutch"].decision_unit == "global_clutch"
    assert "local_anchor" not in found
