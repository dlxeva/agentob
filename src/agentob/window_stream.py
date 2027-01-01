"""Bounded stream relay and one rolling planner per authorized horizon."""
from collections import deque
from dataclasses import asdict, dataclass

from agentob.engines.delayed_director import PlannerConfig, PlanningFrame
from agentob.engines.delayed_terminal_safe import TerminalSafeKnownDeathPlanner
from agentob.engines.lookahead_input import EventWindowSource
from agentob.score_picker import ScorePicker

STEP = 32
RATE = 64
HORIZONS = (0, 5, 10, 20, 30)
PICKERS = ("planner", "kill_model")


@dataclass(frozen=True, slots=True)
class StreamConfig(PlannerConfig):
    """Extend only the horizon allowlist. Delegate all weight checks to v1."""
    def __post_init__(self):
        if type(self.horizon_seconds) is not int or self.horizon_seconds not in HORIZONS:
            raise ValueError("unknown horizon")
        values = asdict(self)
        if self.horizon_seconds == 20:
            values["horizon_seconds"] = 0
        PlannerConfig(**values)


def validate(frame, expected):
    tick = frame["tick"]
    if type(tick) is not int or tick != expected:
        raise ValueError("missing or unordered frame")
    if any(type(e["tick"]) is not int or not tick - STEP < e["tick"] <= tick
           or e["tick"] < 0 for e in frame["events"]):
        raise ValueError("event outside packet interval")
    if frame["live"] and frame["target_player_id"] not in frame["live"]:
        raise ValueError("inactive Rule POV")


class Relay:
    """Reorder within a finite queue. A gap never advances the arrival clock."""
    def __init__(self, horizon, limit=128):
        if type(horizon) is not int or horizon not in HORIZONS:
            raise ValueError("invalid horizon")
        self.horizon = horizon
        self.limit = limit
        self.queue = {}
        self.arrived = self.sent = self.published = -STEP

    def ingest(self, frame):
        tick = frame["tick"]
        if type(tick) is not int or tick < 0 or tick % STEP or tick > self.published + self.limit * STEP:
            raise ValueError("packet outside buffer")
        if tick <= self.sent:
            return False
        validate(frame, tick)
        if tick in self.queue:
            if self.queue[tick] != frame:
                raise ValueError("conflicting packet")
            return False
        self.queue[tick] = frame
        while self.arrived + STEP in self.queue:
            self.arrived += STEP
        return True

    def release(self, tick):
        if type(tick) is not int or tick != self.published + STEP:
            raise ValueError("unexpected publish tick")
        if tick > self.arrived:
            raise BufferError("hold: publication not yet available")
        cutoff = min(self.arrived, tick + self.horizon * RATE)
        batch = [self.queue.pop(t) for t in range(self.sent + STEP, cutoff + STEP, STEP)]
        self.published = tick
        self.sent = cutoff
        return dict(publish=tick, available=cutoff, frames=batch)


class WindowStream:
    """Stdin contains only authorized deltas, never the unreleased relay queue."""
    def __init__(self, horizon, picker="planner"):
        if picker not in PICKERS or picker != "planner" and horizon:
            raise ValueError("kill_model only chooses without lookahead")
        self.picker = ScorePicker() if picker == "kill_model" else None
        self.planner = TerminalSafeKnownDeathPlanner(StreamConfig(horizon_seconds=horizon, scope="live"))
        self.span = RATE * horizon
        self.frames = deque()
        self.events = deque()
        self.last = self.seen = -STEP

    def accept(self, message):
        p, end, batch = message["publish"], message["available"], message["frames"]
        if (type(p) is not int or type(end) is not int or p != self.last + STEP or
                not p <= end <= p + self.span or end != self.seen + STEP * len(batch)):
            raise ValueError("unauthorized or incomplete window")
        for i, frame in enumerate(batch, 1):
            validate(frame, self.seen + STEP * i)
        scores = None
        for frame in batch:
            if self.picker:
                scores = frame.get("scores")
                if scores is None or scores.keys() != set(frame["live"]):
                    raise ValueError("kill_model needs a score for every living player")
            live = tuple(frame["live"])
            self.frames.append(PlanningFrame(frame["tick"], frame["round"], live,
                                             frame["target_player_id"], live))
            self.events.extend(frame["events"])
        self.last, self.seen = p, end
        current = self.frames.popleft()
        if current.tick != p:
            raise ValueError("publish frame missing")
        while self.events and self.events[0]["tick"] < p - RATE * 3:
            self.events.popleft()
        if message.get("skip"):
            return {"tick": p}
        if "camera" in message:
            # In execution mode the proposal never becomes actual history on its own.
            # Seed every decision from the latest acknowledged observation.
            name, since = message["camera"]
            if type(since) is not int or not 0 <= since <= p:
                raise ValueError("invalid camera clock")
            self.planner.current = name
            self.planner.entered_tick = since
            self.planner.round_id = current.round_id
            if self.picker:
                self.picker.observe(name, since, current.round_id)
        if self.picker:
            target = self.picker.decide(p, current.round_id, scores)
            return dict(tick=p, round=current.round_id, target_player_id=target,
                        cutoff=end, support=p, short_window=False)
        source = EventWindowSource(self.events, data_end_tick=end)
        window = source.window(p, self.span, available_until_tick=end)
        future = [f for f in self.frames if f.round_id == current.round_id]
        result = self.planner.decide(current, future, window, source.observed(p, RATE * 3))
        support = result["meta"]["lookahead"]["max_support_tick"]
        target = result["target_player_id"]
        if support > end or (current.live_players and target not in current.live_players):
            raise ValueError("invalid support or camera")
        return dict(tick=p, round=current.round_id, target_player_id=target,
                    cutoff=end, support=support, short_window=end < p + self.span)
