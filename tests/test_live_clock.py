import asyncio
import json

import pytest

from agentob.live_stream import LiveSession, listen
from agentob.window_stream import RATE, STEP


def data(tick, match="a", target="A"):
    return json.dumps(dict(match=match, round=1, tick=tick, live=[target],
                           target_player_id=target, events=[]))


def command(control, seq, match="a", **kw):
    return json.dumps(dict(match=match, control=control, seq=seq, **kw))


def test_pauses_freeze_deadlines_and_preserve_window():
    now = [0.]
    emitted = []
    s = LiveSession("a", clock=lambda: now[0], emit=emitted.append)
    s.ingest(data(0))
    s.ingest(command("pause", 0))
    now[0] = 73.
    for t in range(STEP, RATE*11, STEP):
        s.ingest(data(t))
    assert s.clock_state()["elapsed_tick"] == 0 and s.poll() is None
    s.ingest(command("resume", 1))
    now[0] += 29.75
    assert s.poll() is None
    assert s.ingest(command("pause", 2))["paused"]
    now[0] += 120
    assert s.poll() is None
    s.ingest(command("resume", 3))
    now[0] += .25
    row = s.poll()
    assert (row["tick"], row["skipped"], row["cutoff"]) == (0, 0, 10*RATE)
    now[0] += .25
    s.ingest(command("pause", 4))
    now[0] += 15
    s.ingest(command("resume", 5))
    assert s.poll() is None
    now[0] += .25
    assert s.poll()["tick"] == STEP
    assert [event["paused"] for event in emitted] == [True, False]*3


@pytest.mark.parametrize("offset", [-33, -32, -31, 0, 31, 32, 33])
def test_external_offset_warns_without_retiming(offset):
    now = [1.]
    s = LiveSession("a", clock=lambda: now[0])
    s.ingest(data(0))
    now[0] += 29.75
    elapsed = int(29.75*RATE)
    result = s.ingest(command("sample", 9, tick=elapsed+offset))
    assert result["drift_ticks"] == offset
    assert result["drift_warning"] == (abs(offset) >= STEP)
    assert s.poll() is None
    now[0] += .25
    assert s.poll()["tick"] == 0
    now[0] += 1.
    assert not s.ingest(command("sample", 10, tick=31*RATE))["drift_warning"]


def test_bad_controls_and_retries_are_non_mutating():
    now = [0.]
    emitted = []
    s = LiveSession("a", clock=lambda: now[0], emit=emitted.append)
    with pytest.raises(ValueError):
        s.ingest(command("pause", 1))
    s.ingest(data(0))
    first = s.ingest(command("sample", 3, tick=50))
    now[0] += 10.
    assert s.ingest(command("sample", 3, tick=50)) == first
    state = s.clock_state()
    for raw in (command("sample", 4, tick=49), command("pause", 2), command("resume", 3),
                command("pause", True), command("pause", -1), command("sample", 4),
                command("sample", 4, tick=True), command("pause", 4, tick=0),
                command("restart", 4), command("restart", 4, new_match="a"),
                command("pause", 4, match="other")):
        with pytest.raises(ValueError):
            s.ingest(raw)
    assert s.clock_state() == state and emitted == [first]
    assert s.ingest(command("pause", 4))["paused"]


def test_paused_hold_recovery_never_skips_on_pause():
    now = [0.]
    s = LiveSession("a", clock=lambda: now[0])
    s.ingest(data(0))
    now[0] = 30.
    assert s.poll()["tick"] == 0
    now[0] += .5
    assert s.poll()["status"] == "hold"
    s.ingest(command("pause", 0))
    now[0] += 60.
    s.ingest(data(STEP))
    assert s.poll() is None
    s.ingest(command("resume", 1))
    row = s.poll()
    assert (row["status"], row["tick"], row["skipped"]) == ("resumed", STEP, 0)


def test_tcp_restart_isolates_queued_frames_and_old_connections():
    async def run():
        now = [0.]
        emitted = []
        s = LiveSession("a", 20, clock=lambda: now[0], emit=emitted.append)
        async with await listen(s, 0) as server:
            port = server.sockets[0].getsockname()[1]
            reader, writer = await asyncio.open_connection("127.0.0.1", port)

            async def send(text):
                writer.write(text.encode()+b"\n")
                await writer.drain()
                return json.loads(await reader.readline())

            try:
                await send(data(0))
                await send(data(STEP))
                now[0] += 30.
                assert s.poll()["target_player_id"] == "A"
                await send(command("sample", 1, tick=1))
                assert (await send(command("pause", 2)))["paused"]
                ready = await send(command("restart", 3, new_match="b"))
                assert ready == emitted[-1] == dict(status="ready", match="b", horizon=20)
                assert s.clock_state() == dict(match="b", paused=False, elapsed_tick=None,
                                               drift_ticks=None, drift_warning=False)
                assert (await send(data(STEP*2)))["status"] == "rejected"
                assert (await send(command("resume", 4)))["status"] == "rejected"
                assert (await send(command("restart", 5, "b", new_match="a")))["status"] == "rejected"
                assert (await send(data(STEP, "b", "B")))["next_tick"] == 0
                await send(data(0, "b", "B"))
                assert (await send(command("sample", 0, "b", tick=0)))["status"] == "clock"
                assert s.poll() is None
                now[0] += 30.
                row = s.poll()
                assert (row["tick"], row["cutoff"], row["target_player_id"]) == (0, 0, "B")
            finally:
                writer.close()
                await writer.wait_closed()
    asyncio.run(asyncio.wait_for(run(), 5))
