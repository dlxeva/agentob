import asyncio
import json

import pytest

from agentob.live_stream import LiveSession, listen
from agentob.window_stream import STEP, RATE


def raw(tick, **fields):
    frame = dict(match="test", round=1, tick=tick, live=["A", "B"], target_player_id="A", events=[])
    return json.dumps(dict(frame, **fields)).encode()+b"\n"


@pytest.mark.parametrize("h", [0, 5, 10, 20, 30])
def test_first_deadline_and_exact_cutoff(h):
    clock = [100.]
    s = LiveSession("test", h, lambda: clock[0])
    assert s.ingest(raw(STEP)) == dict(status="retry", next_tick=0)
    for t in range(0, 31*RATE, STEP):
        s.ingest(raw(t))
    clock[0] += 29.999
    assert s.poll() is None
    clock[0] = 130
    row = s.poll()
    assert row["tick"] == 0 and row["support"] <= row["cutoff"] == h*RATE
    assert s.poll() is None


def test_backpressure_and_resync_without_stale_output():
    now = [0.]
    s = LiveSession("test", clock=lambda: now[0])
    s.ingest(raw(0))
    for i in range(2, 128):
        assert s.ingest(raw(i*STEP))["next_tick"] == STEP
    assert s.ingest(raw(128*STEP)) == dict(status="retry", next_tick=STEP)
    now[0] = 30.
    assert s.poll()["short_window"]
    now[0] = 30.5
    assert s.poll() == dict(status="hold", next_tick=STEP, skipped=0)
    assert s.poll() is None
    now[0] = 36.
    assert s.ingest(raw(STEP))["next_tick"] == 128*STEP
    row = s.poll()
    assert row["status"] == "resumed" and row["tick"] == 6*RATE
    assert row["skipped"] == 11 and row["cutoff"] == 16*RATE
    assert s.ingest(raw(STEP))["status"] == "duplicate"
    assert s.poll() is None


@pytest.mark.parametrize("change", [
    dict(match="other"), dict(live=["A","A"]), dict(target_player_id="B2"),
    dict(events=[dict(tick=1, event_name="player_death")]), dict(round=-1),
    dict(events=[dict(tick=0, event_name="player_hurt", dmg_health=-1)]),
])
def test_invalid_frame_does_not_start_clock(change):
    s = LiveSession("test")
    with pytest.raises(ValueError):
        s.ingest(raw(0, **change))
    assert s.started is None and s.relay.arrived == -STEP


def test_loopback_reconnect_and_duplicates():
    async def run():
        s = LiveSession("test")
        async with await listen(s, 0) as server:
            port = server.sockets[0].getsockname()[1]
            for frames, statuses in [
                ([raw(0), raw(64)], ["accepted", "accepted"]),
                ([b"bad\n", raw(64), raw(64, round=2), raw(32)],
                 ["rejected", "duplicate", "rejected", "accepted"]),
            ]:
                reader, writer = await asyncio.open_connection("127.0.0.1", port)
                writer.writelines(frames)
                await writer.drain()
                for status in statuses:
                    ack = json.loads(await reader.readline())
                    assert ack["status"] == status
                writer.close()
                await writer.wait_closed()
            assert ack["next_tick"] == 96
    asyncio.run(asyncio.wait_for(run(), 5))


def test_sender_reconnects_after_lost_ack_without_rescoring():
    from agentob.live_sender import Sender
    from tools.cs2.live_stream_smoke import snapshot

    async def run():
        session = LiveSession("test")
        replies = []

        async def handle(reader, writer):
            try:
                while data := await reader.readline():
                    ack = session.ingest(data)
                    replies.append(ack["status"])
                    if len(replies) == 1:
                        return
                    writer.write(json.dumps(ack).encode()+b"\n")
                    await writer.drain()
            finally:
                writer.close()

        async with await asyncio.start_server(handle, "127.0.0.1", 0) as server:
            sender = Sender(server.sockets[0].getsockname()[1], "test")
            try:
                for tick in (0, STEP):
                    ack = await asyncio.to_thread(sender.send, snapshot(tick))
                    assert ack["next_tick"] == tick + STEP
            finally:
                sender.close()
            assert replies == ["accepted", "duplicate", "accepted"]
            assert session.relay.arrived == STEP
    asyncio.run(run())
