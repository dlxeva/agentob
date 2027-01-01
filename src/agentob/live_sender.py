"""Forward ordered, normalized Mirage snapshots from stdin to a local LiveSession."""
import argparse
import json
import socket
import sys
import time

from agentob.rule_stream import RuleStream
from agentob.window_stream import STEP


class Sender:
    """One outstanding frame. Retry transport failures without running Rule twice."""
    def __init__(self, port, match):
        self.port = port
        self.match = match
        self.rule = RuleStream()
        self.sock = None

    def close(self):
        if self.sock is not None:
            self.reader.close()
            self.sock.close()
            self.sock = None

    def send(self, packet):
        frame = self.rule.accept(packet)
        body = json.dumps(dict(frame, match=self.match, events=packet["events"]),
                          allow_nan=False).encode() + b"\n"
        if len(body) > 256*1024:
            raise ValueError("oversized frame")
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
                if ack["status"] in ("accepted", "duplicate") and ack["next_tick"] == frame["tick"] + STEP:
                    return ack
                if ack != dict(status="retry", next_tick=frame["tick"]):
                    raise ValueError("receiver rejected frame or lost session state")
            except OSError:
                self.close()
            time.sleep(backoff)
            backoff = min(1, backoff*2)
        raise TimeoutError("no acknowledgement for 60 seconds")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match", required=True)
    parser.add_argument("--port", type=int, required=True)
    args = parser.parse_args()
    sender = Sender(args.port, args.match)
    try:
        for line in sys.stdin.buffer:
            print(json.dumps(sender.send(json.loads(line))), flush=True)
    finally:
        sender.close()
