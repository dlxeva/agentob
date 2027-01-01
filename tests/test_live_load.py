import asyncio

import pytest

from tools.cs2.live_load import ROUND, STEP, run, snapshot, timings


def test_5v5_deaths_and_round_reset():
    alive = set()
    deaths = 0
    for tick in range(0, ROUND+STEP, STEP):
        packet = snapshot(tick)
        current = [p for p in packet["players"] if p["tick"] == tick]
        assert len(current) == len({p["player_id"] for p in current}) == 10
        assert sum(p["team"] == "CT" for p in current) == 5
        if tick % ROUND == 0:
            alive = {p["player_id"] for p in current}
        for e in packet["events"]:
            assert tick-STEP < e["tick"] <= tick
            if e["event_name"] == "player_death":
                assert e["attacker_name"] in alive
                alive.remove(e["user_name"])
                deaths += 1
        assert alive == {p["player_id"] for p in current if p["health"]}
    assert deaths == 8 and len(alive) == 10


def test_ten_player_tcp_cross_round():
    rows = []
    result = asyncio.run(run(2, 10, rows.append))
    assert rows[0]["status"] == "ready"
    assert result["decisions"] == 240
    assert result["within_round_switches"] > 0
    assert result["max_relay_queue_after_poll"] <= 60
    assert [r["tick"] for r in rows[1:]] == list(range(0, 2*ROUND, STEP))
    assert [r["round"] for r in rows[1:]] == [1]*120 + [2]*120
    assert all(r["cutoff"] == r["tick"]+640 for r in rows[1:])


def test_nearest_rank_and_invalid_duration():
    assert timings([i/1000 for i in range(100, 0, -1)]) == dict(p50=50, p95=95, p99=99, max=100)
    with pytest.raises(ValueError):
        asyncio.run(run(0, 10))
