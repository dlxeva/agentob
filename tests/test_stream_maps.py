import asyncio
import io
import json

import pytest

from agentob.live_sender import Sender
from agentob.live_stream import LiveSession, listen
from agentob.rule_stream import RuleStream
from agentob.stream_maps import STREAM_MAPS
from tools.cs2.live_load import snapshot
from tools.cs2.live_monitor import Monitor


def test_map_change_rejected_before_state_advances():
    rule = RuleStream()
    rule.accept(snapshot(0))
    assert rule.map_name == "de_mirage"
    with pytest.raises(ValueError):
        rule.accept(dict(snapshot(32), map_name="de_nuke"))
    assert rule.last == 0
    rule.accept(snapshot(32))
    with pytest.raises(ValueError):
        RuleStream("unknown")
    fixed = RuleStream("de_dust2")
    with pytest.raises(ValueError):
        fixed.accept(dict(snapshot(0), map_name="de_mirage"))
    assert fixed.last == -1


def test_receiver_refuses_mixed_maps_then_resets():
    def wire(tick, match, world):
        return json.dumps(dict(match=match, tick=tick, map_name=world, round=1,
                               live=["A"], target_player_id="A", events=[]))
    session = LiveSession("one")
    session.ingest(wire(0, "one", "de_nuke"))
    with pytest.raises(ValueError):
        session.ingest(wire(32, "one", "de_dust2"))
    assert session.relay.arrived == 0
    session.ingest(json.dumps(dict(match="one", control="restart", new_match="two", seq=1)))
    session.ingest(wire(0, "two", "de_dust2"))
    assert session.map_name == "de_dust2"


@pytest.mark.parametrize("world", STREAM_MAPS)
def test_end_to_end_world(world, monkeypatch):
    seen = []
    from agentob.engines.rule_baseline import RuleBaselineEngine
    original = RuleBaselineEngine.decide

    def record(engine, state):
        seen.append(state.map)
        return original(engine, state)

    monkeypatch.setattr(RuleBaselineEngine, "decide", record)

    async def run():
        now = 0.
        s = LiveSession("m", clock=lambda: now)
        async with await listen(s, 0) as server:
            sender = Sender(server.sockets[0].getsockname()[1], "m")
            try:
                await asyncio.to_thread(sender.send, dict(snapshot(0), map_name=world))
                now = 30.
                row = s.poll()
                assert row["map_name"] == world
                assert seen == [world]
                monitor = Monitor()
                monitor.read(io.BytesIO(json.dumps(row).encode()))
                assert monitor.snapshot()["map_name"] == world
            finally:
                sender.close()
    asyncio.run(run())
