"""Feed a CSTV broadcast (the playcast stream) into the live directing service.

The broadcast is parsed by a small Go program, tools/cs2/cstv. This side checks
its lines and forwards them through Sender. See docs/cstv-feed.md.
  python -m agentob.cstv_feed --url <playcast URL> --match m1 --port 18432 --tap <tap binary>
"""
import argparse
import contextlib
import json
import subprocess
import sys

from agentob.live_sender import Sender
from agentob.stream_maps import STREAM_MAPS, check_map
from agentob.window_stream import PICKERS, STEP


def packets(lines):
    """Yield ("segment", info) and ("packet", packet), then return the end reason.

    A segment is one uninterrupted run of rounds. Ticks restart at zero in each.
    """
    expected = None
    segment = 0
    for line in lines:
        row = json.loads(line)
        if "segment" in row:
            if row["segment"] != segment + 1 or row["base"] % STEP:
                raise ValueError("unexpected broadcast segment")
            segment, expected = row["segment"], 0
            check_map(row["map_name"])
            yield "segment", row
        elif "end" in row:
            return row["end"]
        else:
            if expected is None or row["tick"] != expected:
                raise ValueError("broadcast steps are not contiguous")
            expected += STEP
            yield "packet", row
    raise ValueError("broadcast reader stopped without an end line")


@contextlib.contextmanager
def tap(command):
    proc = subprocess.Popen(command, stdout=subprocess.PIPE)
    try:
        yield proc.stdout
    finally:
        proc.terminate()
        proc.wait(timeout=10)
        proc.stdout.close()


def forward(lines, sender, emit):
    """Send every step. A new segment restarts the service under a new match name."""
    first = sender.match
    source = packets(lines)
    while True:
        try:
            kind, row = next(source)
        except StopIteration as stop:
            emit(dict(status="ended", match=sender.match, reason=stop.value))
            return stop.value
        if kind == "segment":
            if row["segment"] > 1:
                sender.restart(f"{first}#{row['segment']}")
            emit(dict(status="segment", match=sender.match, base=row["base"], map_name=row["map_name"]))
            map_name = row["map_name"]
        else:
            ack = sender.send(dict(tick=row["tick"], map_name=map_name, players=row["players"],
                                   events=row["events"]))
            emit(dict(ack, tick=row["tick"], src_tick=row["src_tick"], wall_ms=row["wall_ms"]))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", required=True, help="playcast URL. Use only broadcasts you may read")
    parser.add_argument("--match", required=True)
    parser.add_argument("--port", type=int, required=True, help="port of the running live_stream service")
    parser.add_argument("--tap", required=True, help="binary built from tools/cs2/cstv")
    parser.add_argument("--wait", default="30s", help="stop after this long without a new fragment")
    parser.add_argument("--picker", choices=PICKERS, default="planner", help="must match the service")
    args = parser.parse_args(argv)
    sender = Sender(args.port, args.match, picker=args.picker)
    try:
        with tap([args.tap, "-url", args.url, "-wait", args.wait]) as lines:
            reason = forward(lines, sender, lambda row: print(json.dumps(row), flush=True))
    except (ValueError, OSError) as error:
        raise SystemExit(f"CSTV feed stopped: {error}. Supported maps: {', '.join(STREAM_MAPS)}") from None
    finally:
        sender.close()
    return 1 if reason == "parser error" else 0


if __name__ == "__main__":
    sys.exit(main())
