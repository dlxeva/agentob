"""Local, single-match delayed planning service. Input is Rule output, never a demo."""
import argparse
import asyncio
import json
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from agentob.engines.lookahead_input import normalize_event
from agentob.stream_maps import DEFAULT_MAP, check_map
from agentob.window_stream import HORIZONS, RATE, STEP, Relay, WindowStream

DELAY = 30 * RATE


class Frame(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    match: str = Field(min_length=1, max_length=128)
    map_name: str = DEFAULT_MAP
    tick: int = Field(ge=0, multiple_of=STEP)
    round: int = Field(ge=0)
    live: list[str] = Field(max_length=10)
    target_player_id: str | None
    events: list[dict] = Field(max_length=512)

    @model_validator(mode="after")
    def check_frame(self):
        check_map(self.map_name)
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


class ClockControl(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    match: str = Field(min_length=1, max_length=128)
    control: Literal["pause", "resume", "sample", "restart"]
    seq: int = Field(ge=0)
    tick: int | None = Field(default=None, ge=0)
    new_match: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def check_fields(self):
        if ((self.control == "sample") != (self.tick is not None)
                or (self.control == "restart") != (self.new_match is not None)):
            raise ValueError("incorrect clock control fields")
        return self


MESSAGE = TypeAdapter(Frame | ClockControl)


class LiveSession:
    def __init__(self, match, horizon=10, clock=time.monotonic, *, emit=None):
        if not match or len(match) > 128:
            raise ValueError("invalid match")
        self.clock = clock
        self.emit = emit
        self.used_matches = set()
        self._reset(match, horizon)

    def _reset(self, match, horizon):
        self.used_matches.add(match)
        self.match = match
        self.map_name = None
        self.paused_at = None
        self.pause_duration = 0.
        self.last_control = self.last_reply = None
        self.sample_tick = self.drift = None
        self.started = None
        self.relay = Relay(horizon)
        self.planner = WindowStream(horizon)
        self.holding = False

    def _elapsed(self):
        if self.started is None:
            return None
        now = self.clock() if self.paused_at is None else self.paused_at
        return int((now - self.started - self.pause_duration) * RATE)

    def clock_state(self):
        return dict(match=self.match, paused=self.paused_at is not None,
                    elapsed_tick=self._elapsed(), drift_ticks=self.drift,
                    drift_warning=self.drift is not None and abs(self.drift) >= STEP)

    def _control(self, msg):
        if self.last_control is not None:
            if msg == self.last_control:
                return self.last_reply.copy()
            if msg.seq <= self.last_control.seq:
                raise ValueError("stale clock control")
        if msg.control == "restart":
            if msg.new_match in self.used_matches:
                raise ValueError("match identifier already used")
            self._reset(msg.new_match, self.relay.horizon)
            reply = dict(status="ready", match=self.match, horizon=self.relay.horizon)
        else:
            if self.started is None:
                raise ValueError("clock not started")
            if msg.control == "pause":
                if self.paused_at is None:
                    self.paused_at = self.clock()
            elif msg.control == "resume":
                if self.paused_at is not None:
                    self.pause_duration += self.clock() - self.paused_at
                    self.paused_at = None
            else:
                if self.sample_tick is not None and msg.tick < self.sample_tick:
                    raise ValueError("clock sample moved backwards")
                self.sample_tick = msg.tick
                self.drift = msg.tick - self._elapsed()
            reply = dict(status="clock", control=msg.control, seq=msg.seq, **self.clock_state())
            self.last_control, self.last_reply = msg, reply.copy()
        if self.emit is not None:
            self.emit(reply)
        return reply

    def ingest(self, raw):
        frame = MESSAGE.validate_json(raw)
        if frame.match != self.match:
            raise ValueError("wrong match")
        if isinstance(frame, ClockControl):
            return self._control(frame)
        if self.map_name is not None and frame.map_name != self.map_name:
            raise ValueError("map changed within a match")
        if self.started is None and frame.tick != 0:
            return dict(status="retry", next_tick=0)
        if frame.tick > self.relay.published + self.relay.limit * STEP:
            return dict(status="retry", next_tick=self.relay.arrived + STEP)
        accepted = self.relay.ingest(frame.model_dump(exclude={"match"}))
        if self.started is None:
            self.map_name = frame.map_name
            self.started = self.clock()
        return dict(status="accepted" if accepted else "duplicate", next_tick=self.relay.arrived + STEP)

    def poll(self):
        if self.started is None or self.paused_at is not None:
            return None
        due = (self._elapsed() - DELAY) // STEP * STEP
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
        result.update(map_name=self.map_name, status="resumed" if self.holding else "decision", skipped=skipped)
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
        def emit(row):
            if row["status"] == "ready":
                row = dict(row, port=server.sockets[0].getsockname()[1])
            print(json.dumps(row, allow_nan=False), flush=True)

        session.emit = emit
        emit(dict(status="ready", match=args.match, horizon=args.horizon))
        while True:
            result = session.poll()
            if result:
                emit(result)
            await asyncio.sleep(.02)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match", required=True)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--horizon", type=int, choices=HORIZONS, default=10)
    asyncio.run(serve(parser.parse_args()))
