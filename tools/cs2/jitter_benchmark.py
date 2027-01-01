"""Synthetic Rule-to-planner transport checks. No game, files or wall clock."""
import json

from agentob.window_stream import RATE, STEP, Relay, WindowStream

DELAY = 30 * RATE
DURATION = 120 * RATE
FAULT = 60 * RATE


def schedule(lag_seconds=0, duplicate=False):
    """Arrival and source ticks. Only the frame at 60 seconds is perturbed."""
    arrivals = []
    for tick in range(0, DURATION + DELAY, STEP):
        if tick == FAULT and lag_seconds is None:
            continue
        arrival = tick + (lag_seconds * RATE if tick == FAULT else 0)
        arrivals.append((arrival, tick))
        if duplicate:
            arrivals.append((arrival + STEP, tick))
    return sorted(arrivals)


def measure(horizon, arrivals):
    relay = Relay(horizon)
    planner = WindowStream(horizon)
    cursor = short = duplicates = 0
    hold = None
    spans = []
    for publish in range(0, DURATION, STEP):
        deadline = publish + DELAY
        while cursor < len(arrivals) and arrivals[cursor][0] <= deadline:
            received, tick = arrivals[cursor]
            if received < tick or (cursor and received < arrivals[cursor-1][0]):
                raise ValueError("invalid arrival clock")
            frame = dict(tick=tick, round=1, live=["A", "B"], target_player_id="A", events=[])
            if not relay.ingest(frame):
                duplicates += 1
            cursor += 1
        try:
            batch = relay.release(publish)
        except BufferError:
            # Stop at the first missed deadline. No speculative gap filling.
            hold = publish / RATE
            break
        decision = planner.accept(batch)
        cutoff = decision["cutoff"]
        if not (publish <= decision["support"] <= cutoff <= min(deadline, publish + horizon * RATE)):
            raise ValueError("planner clock violation")
        spans.append((cutoff - publish) / RATE)
        short += decision["short_window"]
    return dict(horizon=horizon, decisions=len(spans), short=short,
                min_available_seconds=min(spans, default=None),
                first_hold_publish_seconds=hold, duplicates_ignored=duplicates)


if __name__ == "__main__":
    cases = {"clean": schedule(), "duplicates": schedule(duplicate=True),
             "late15": schedule(15), "late25": schedule(25),
             "late35": schedule(35), "loss": schedule(None)}
    print(json.dumps({k: [measure(h, a) for h in (0, 10, 20)] for k, a in cases.items()}, indent=2))
