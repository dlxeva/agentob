"""Local, single-match delayed planning service. Input is Rule output, never a demo."""
import argparse
import asyncio
import json
import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat, TypeAdapter, model_validator

from agentob.engines.lookahead_input import normalize_event
from agentob.stream_maps import DEFAULT_MAP, check_map
from agentob.window_stream import HORIZONS, PICKERS, RATE, STEP, Relay, WindowStream

DELAY = 30 * RATE
# Broadcast delay seconds and default lookahead. "nodelay" is both the control
# group and the mode for matches published without any delay.
MODES = {"delayed": (30, 10), "nodelay": (0, 0)}


def resolve_mode(mode, horizon=None):
    delay, default = MODES[mode]
    horizon = default if horizon is None else horizon
    if horizon > delay:
        raise ValueError("lookahead cannot exceed the broadcast delay")
    return delay, horizon


class Frame(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    match: str = Field(min_length=1, max_length=128)
    map_name: str = DEFAULT_MAP
    tick: int = Field(ge=0, multiple_of=STEP)
    round: int = Field(ge=0)
    live: list[str] = Field(max_length=10)
    target_player_id: str | None
    events: list[dict] = Field(max_length=512)
    scores: dict[str, FiniteFloat] | None = None

    @model_validator(mode="after")
    def check_frame(self):
        check_map(self.map_name)
        if len(set(self.live)) != len(self.live) or not all(self.live):
            raise ValueError("ambiguous roster")
        if self.target_player_id not in (self.live or [None]):
            raise ValueError("invalid target")
        if self.scores is not None and self.scores.keys() != set(self.live):
            raise ValueError("scores do not match the living players")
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


class Playout(BaseModel):
    """What is on screen now: grid tick and, once known, the observed camera."""
    model_config = ConfigDict(strict=True, extra="forbid")
    match: str = Field(min_length=1, max_length=128)
    playout: int = Field(ge=0, multiple_of=STEP)
    camera: str | None = Field(default=None, min_length=1, max_length=128)
    since: int | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def check_camera(self):
        if (self.camera is None) != (self.since is None) or (self.since or 0) > self.playout:
            raise ValueError("incorrect camera observation")
        return self


MESSAGE = TypeAdapter(Frame | ClockControl | Playout)


class LiveSession:
    def __init__(self, match, horizon=10, clock=time.monotonic, *, emit=None,
                 delay=DELAY // RATE, external=False, picker="planner"):
        if not match or len(match) > 128:
            raise ValueError("invalid match")
        if type(delay) is not int or delay < 0 or horizon > delay:
            raise ValueError("lookahead cannot exceed the broadcast delay")
        self.delay = delay * RATE
        self.external = external
        self.picker = picker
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
        self.planner = WindowStream(horizon, self.picker)
        self.holding = False
        self.last_playout = self.last_row = None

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

    def _playout(self, msg):
        """External clock: publish exactly the grid tick the player reports."""
        if not self.external:
            raise ValueError("session uses its own clock")
        if msg == self.last_playout:
            return self.last_row.copy()
        p = msg.playout
        if p <= self.relay.published:
            raise ValueError("playout moved backwards")
        if p > self.relay.arrived:
            return dict(status="hold", next_tick=self.relay.arrived + STEP)
        skipped = 0
        while self.relay.published + STEP < p:
            self.planner.accept(dict(self.relay.release(self.relay.published + STEP), skip=True))
            skipped += 1
        batch = self.relay.release(p)
        if msg.camera is None:
            self.planner.accept(dict(batch, skip=True))
            row = dict(status="advanced", tick=p, cutoff=self.relay.sent)
        else:
            row = dict(self.planner.accept(dict(batch, camera=[msg.camera, msg.since])),
                       status="decision", camera=msg.camera, map_name=self.map_name)
        row.update(arrived=self.relay.arrived, skipped=skipped)
        self.last_playout, self.last_row = msg, row
        if self.emit is not None and msg.camera is not None:
            self.emit(row)
        return row.copy()

    def ingest(self, raw):
        frame = MESSAGE.validate_json(raw)
        if frame.match != self.match:
            raise ValueError("wrong match")
        if isinstance(frame, ClockControl):
            return self._control(frame)
        if isinstance(frame, Playout):
            return self._playout(frame)
        if self.map_name is not None and frame.map_name != self.map_name:
            raise ValueError("map changed within a match")
        if self.started is None and frame.tick != 0:
            return dict(status="retry", next_tick=0)
        if frame.tick > self.relay.published + self.relay.limit * STEP:
            return dict(status="retry", next_tick=self.relay.arrived + STEP)
        if self.picker == "kill_model" and frame.scores is None:
            raise ValueError("sender does not provide scores")
        accepted = self.relay.ingest(frame.model_dump(exclude={"match"}))
        if self.started is None:
            self.map_name = frame.map_name
            self.started = self.clock()
        return dict(status="accepted" if accepted else "duplicate", next_tick=self.relay.arrived + STEP)

    def poll(self):
        if self.external or self.started is None or self.paused_at is not None:
            return None
        due = (self._elapsed() - self.delay) // STEP * STEP
        tick = self.relay.published + STEP
        if not self.delay and tick <= self.relay.arrived:
            # Nothing is buffered: the newest frame here is the best available,
            # even when it arrives after its own deadline.
            due = min(due, self.relay.arrived)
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
            # Without a buffer the current frame is always still in flight when it
            # falls due. Report a hold only once it is a whole step late.
            if not self.delay and self._elapsed() < tick + STEP:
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
    delay, horizon = resolve_mode(args.mode, args.horizon)
    session = LiveSession(args.match, horizon, delay=delay, external=args.clock == "external",
                          picker=args.picker)
    async with await listen(session, args.port) as server:
        def emit(row):
            if row["status"] == "ready":
                row = dict(row, port=server.sockets[0].getsockname()[1])
            print(json.dumps(row, allow_nan=False), flush=True)

        session.emit = emit
        emit(dict(status="ready", match=args.match, horizon=horizon))
        while True:
            result = session.poll()
            if result:
                emit(result)
            await asyncio.sleep(.02)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match", required=True)
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--horizon", type=int, choices=HORIZONS, help="Default: 10 delayed, 0 nodelay")
    parser.add_argument("--mode", choices=MODES, default="delayed")
    parser.add_argument("--picker", choices=PICKERS, default="planner",
                        help="kill_model: causal kill scores from the sender, only without lookahead")
    parser.add_argument("--clock", choices=("wall", "external"), default="wall",
                        help="external: publish only when the player reports its playout tick")
    asyncio.run(serve(parser.parse_args()))
