"""Forward ordered, normalized CS2 snapshots from stdin to a local LiveSession."""
import argparse
import json
import socket
import sys
import time

from agentob.rule_stream import RuleStream
from agentob.stream_maps import STREAM_MAPS
from agentob.window_stream import PICKERS, STEP


class Sender:
    """One outstanding frame. Retry transport failures without running Rule twice."""
    def __init__(self, port, match, map_name=None, picker="planner"):
        self.port = port
        self.match = match
        self.map_name = map_name
        self.picker = picker
        self.sock = None
        self._reset()

    def _reset(self):
        """Everything that remembers earlier packets. Must be fresh for each match."""
        self.rule = RuleStream(self.map_name)
        self.scorer = None
        if self.picker == "kill_model":
            from agentob.kill_picker import KillScorer  # needs numpy, the default does not
            self.scorer = KillScorer()

    def close(self):
        if self.sock is not None:
            self.reader.close()
            self.sock.close()
            self.sock = None

    def send(self, packet):
        frame = self.rule.accept(packet)
        frame.pop("empty_boundary", None)  # local audit flag, not part of the wire format
        if self.scorer:
            frame["scores"] = self.scorer.accept(packet)
        body = json.dumps(dict(frame, match=self.match, map_name=self.rule.map_name,
                               events=packet["events"]),
                          allow_nan=False).encode() + b"\n"
        if len(body) > 256*1024:
            raise ValueError("oversized frame")
        def accept(ack):
            if ack["status"] in ("accepted", "duplicate") and ack["next_tick"] == frame["tick"] + STEP:
                return True
            if ack != dict(status="retry", next_tick=frame["tick"]):
                raise ValueError("receiver rejected frame or lost session state")
            return False
        return self._ask(body, accept)

    def playout(self, tick, camera=None, since=None):
        """Report the tick on screen, get the decision for it. Safe to resend."""
        body = json.dumps(dict(match=self.match, playout=tick, camera=camera, since=since)).encode() + b"\n"

        def accept(reply):
            if reply["status"] not in ("decision", "advanced") or reply["tick"] != tick:
                raise ValueError(f"no decision for playout {tick}: {reply['status']}")
            return True
        return self._ask(body, accept)

    def restart(self, match):
        """Begin a new match on the same service. Ticks, Rule and scores start over."""
        body = json.dumps(dict(match=self.match, control="restart", seq=0, new_match=match)).encode() + b"\n"

        def accept(reply):
            if reply.get("status") != "ready" or reply.get("match") != match:
                raise ValueError("receiver did not restart")
            return True
        self._ask(body, accept)
        self.match = match
        self._reset()

    def _ask(self, body, accept):
        deadline = time.monotonic() + 60
        backoff = .1
        while time.monotonic() < deadline:
            try:
                if self.sock is None:
                    self.sock = socket.create_connection(("127.0.0.1", self.port), timeout=2)
                    self.reader = self.sock.makefile("rb")
                self.sock.sendall(body)
                line = self.reader.readline(4096)
                if not line.endswith(b"\n"):
                    raise ConnectionError("incomplete acknowledgement")
                ack = json.loads(line)
                if accept(ack):
                    return ack
            except OSError:
                self.close()
            time.sleep(backoff)
            backoff = min(1, backoff*2)
        raise TimeoutError("no acknowledgement for 60 seconds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match", required=True)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--map-name", choices=STREAM_MAPS)
    parser.add_argument("--picker", choices=PICKERS, default="planner", help="Must match the receiver")
    args = parser.parse_args()
    sender = Sender(args.port, args.match, args.map_name, args.picker)
    try:
        for line in sys.stdin.buffer:
            print(json.dumps(sender.send(json.loads(line))), flush=True)
    finally:
        sender.close()
