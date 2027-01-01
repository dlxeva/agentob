"""Cross-component checks using loopback only and an injected clock."""
import asyncio
import io
import json

import pytest

from agentob.live_sender import Sender
from agentob.live_stream import ClockControl, LiveSession, listen
from tools.cs2.live_control import request
from tools.cs2.live_load import snapshot
from tools.cs2.live_monitor import Monitor


def test_clock_to_monitor():
    async def run():
        rows = []
        now = 0.
        session = LiveSession("first", clock=lambda: now, emit=rows.append)
        async with await listen(session, 0) as server:
            port = server.sockets[0].getsockname()[1]
            rows.append(dict(status="ready", match="first", horizon=10, port=port))
            sender = Sender(port, "first")

            async def control(seq, kind, **kw):
                msg = ClockControl(match="first", seq=seq, control=kind, **kw)
                return await asyncio.to_thread(request, port, msg)

            try:
                await asyncio.to_thread(sender.send, snapshot(0))
                now = 29.
                await control(1, "pause")
                now = 60.
                assert session.poll() is None
                await control(2, "resume")
                now = 61.
                rows.append(session.poll())
                await control(3, "sample", tick=1800)
                first = inspect_rows(rows)
                assert first["clock"]["drift_warning"]
                assert first["history"][0]["tick"] == 0
                await control(4, "restart", new_match="second")
                with pytest.raises(ValueError):
                    await control(5, "pause")
                with pytest.raises(ValueError):
                    await asyncio.to_thread(sender.send, snapshot(32))
                second = inspect_rows(rows)
                assert second["match"] == "second" and not second["history"]
                assert not second["clock"]["drift_warning"]
            finally:
                sender.close()
    asyncio.run(run())


def inspect_rows(rows):
    monitor = Monitor()
    monitor.read(io.BytesIO(b"".join(json.dumps(r).encode()+b"\n" for r in rows)))
    view = monitor.snapshot()
    assert view["stats"]["invalid"] == 0
    return view
