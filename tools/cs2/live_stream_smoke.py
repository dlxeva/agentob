"""Loopback smoke test using synthetic Mirage snapshots and the real monotonic clock."""
import asyncio
import json
import time

from agentob.live_stream import LiveSession, listen
from agentob.rule_stream import RuleStream
from agentob.window_stream import STEP, RATE


def snapshot(tick):
    players = [dict(tick=tick, round=1, player_id=name, steamid=str(i+1), team=team,
                    x=100.*i, y=0., z=0., health=100)
               for i, (name, team) in enumerate([("A", "CT"), ("B", "T")])]
    return dict(tick=tick, players=players, events=[])


async def main():
    session = LiveSession("synthetic")
    rule = RuleStream()
    async with await listen(session, 0) as server:
        port = server.sockets[0].getsockname()[1]
        async def send():
            reader, writer = await asyncio.open_connection("127.0.0.1", port)
            start = time.monotonic()
            # Drop snapshot 2, then reconnect and repair it after publication stalls.
            try:
                for i in range(70):
                    await asyncio.sleep(max(0, start+i*STEP/RATE-time.monotonic()))
                    packet = snapshot(i*STEP)
                    payload = dict(rule.accept(packet), events=packet["events"], match=session.match)
                    frame = json.dumps(payload).encode()+b"\n"
                    if i == 2:
                        missing = frame
                        continue
                    if i == 65:
                        writer.close()
                        await writer.wait_closed()
                        reader, writer = await asyncio.open_connection("127.0.0.1", port)
                    for data in ([missing, frame] if i == 65 else [frame]):
                        writer.write(data)
                        await writer.drain()
                        ack = json.loads(await reader.readline())
                        assert ack["status"] == "accepted"
                        if 2 < i < 65:
                            assert ack["next_tick"] == 2*STEP
            finally:
                writer.close()
                await writer.wait_closed()

        async def consume():
            rows = []
            while True:
                row = session.poll()
                if row:
                    rows.append(row)
                    print(json.dumps(row), flush=True)
                    if row.get("tick", -1) >= 4*RATE:
                        return rows
                await asyncio.sleep(.02)

        _, rows = await asyncio.wait_for(asyncio.gather(send(), consume()), timeout=40)
        assert any(r["status"] == "hold" for r in rows)
        assert any(r["status"] == "resumed" and r["skipped"] for r in rows)
        assert all(r["tick"] <= r["support"] <= r["cutoff"] <= r["tick"]+10*RATE
                   for r in rows if "tick" in r)


if __name__ == "__main__":
    asyncio.run(main())
