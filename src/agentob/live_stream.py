"""Local, single-match delayed planning service. Input is Rule output, never a demo."""
import argparse
import asyncio
import json
import time

from pydantic import BaseModel, ConfigDict, Field, model_validator

from agentob.engines.lookahead_input import normalize_event
from agentob.window_stream import HORIZONS, RATE, STEP, Relay, WindowStream

DELAY = 30 * RATE


class Frame(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    match: str = Field(min_length=1, max_length=128)
    tick: int = Field(ge=0, multiple_of=STEP)
    round: int = Field(ge=0)
    live: list[str] = Field(max_length=10)
    target_player_id: str | None
    events: list[dict] = Field(max_length=512)

    @model_validator(mode="after")
    def check_frame(self):
        if len(set(self.live)) != len(self.live) or not all(self.live):
            raise ValueError("ambiguous roster")
        if self.target_player_id not in (self.live or [None]):
            raise ValueError("invalid target")
        for event in self.events:
            tick = event.get("tick")
            if type(tick) is not int or not max(0, self.tick-STEP+1) <= tick <= self.tick:
                raise ValueError("event outside frame")
            normalize_event(event)
        return self


class LiveSession:
    def __init__(self, match, horizon=10, clock=time.monotonic):
        if not match or len(match) > 128:
            raise ValueError("invalid match")
        self.match = match
        self.clock = clock
        self.started = None
        self.relay = Relay(horizon)
        self.planner = WindowStream(horizon)
        self.holding = False

    def ingest(self, raw):
        frame = Frame.model_validate_json(raw)
        if frame.match != self.match:
            raise ValueError("wrong match")
        if self.started is None and frame.tick != 0:
            return dict(status="retry", next_tick=0)
        if frame.tick > self.relay.published + self.relay.limit * STEP:
            return dict(status="retry", next_tick=self.relay.arrived + STEP)
        accepted = self.relay.ingest(frame.model_dump(exclude={"match"}))
        if self.started is None:
            self.started = self.clock()
        return dict(status="accepted" if accepted else "duplicate", next_tick=self.relay.arrived + STEP)

    def poll(self):
        if self.started is None:
            return None
        due = (int((self.clock()-self.started)*RATE) - DELAY) // STEP * STEP
        tick = self.relay.published + STEP
        skipped = 0
        # Drain expired windows without committing historical camera choices.
        while tick < due and tick <= self.relay.arrived:
            self.planner.accept(dict(self.relay.release(tick), skip=True))
            tick += STEP
            skipped += 1
        if tick > due:
            return None
        if tick > self.relay.arrived:
            if self.holding and not skipped:
                return None
            self.holding = True
            return dict(status="hold", next_tick=tick, skipped=skipped)
        result = self.planner.accept(self.relay.release(tick))
        result.update(status="resumed" if self.holding else "decision", skipped=skipped)
        self.holding = False
        return result


async def receive(session, reader, writer):
    try:
        while raw := await asyncio.wait_for(reader.readline(), timeout=10):
            if not raw.endswith(b"\n"):
                break
            try:
                reply = session.ingest(raw)
            except (ValueError, OverflowError):
                reply = dict(status="rejected", next_tick=session.relay.arrived + STEP)
            writer.write(json.dumps(reply).encode() + b"\n")
            await asyncio.wait_for(writer.drain(), timeout=2)
    except (ConnectionError, TimeoutError, ValueError):
        pass
    finally:
        writer.close()


async def listen(session, port):
    return await asyncio.start_server(lambda r, w: receive(session, r, w),
                                      "127.0.0.1", port, limit=256*1024)


async def serve(args):
    session = LiveSession(args.match, args.horizon)
    async with await listen(session, args.port) as server:
        print(json.dumps(dict(status="ready", port=server.sockets[0].getsockname()[1],
                              match=args.match, horizon=args.horizon)), flush=True)
        while True:
            result = session.poll()
            if result:
                print(json.dumps(result, allow_nan=False), flush=True)
            await asyncio.sleep(.02)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match", required=True)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--horizon", type=int, choices=HORIZONS, default=10)
    asyncio.run(serve(parser.parse_args()))
