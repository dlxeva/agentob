"""Read the delayed planner's JSON lines and serve a read-only loopback monitor."""
import argparse
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import sys
from threading import Lock, Thread
import time

LIMIT = 65536
HISTORY = 120
HOST = "127.0.0.1"


def integer(value, low=0):
    if type(value) is not int or not low <= value < 2**53:
        raise ValueError("invalid integer")
    return value


def flag(value):
    if type(value) is not bool:
        raise ValueError("invalid flag")
    return value


def label(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 128:
        raise ValueError("invalid label")
    return value


class Monitor:
    def __init__(self):
        self.lock = Lock()
        self.closed = False
        self._start(None, None)

    def _start(self, match, horizon):
        self.match, self.horizon = match, horizon
        self.map_name = None
        self.history = deque(maxlen=HISTORY)
        self.stats = dict(decisions=0, short=0, skipped=0, holds=0, resumed=0, invalid=0)
        self.clock = dict(paused=False, drift_ticks=None, drift_warning=False)
        self.updated = None

    def _apply(self, row):
        status = row["status"]
        if status == "ready":
            h = integer(row["horizon"])
            if h not in (0, 5, 10, 20, 30):
                raise ValueError("invalid horizon")
            self._start(label(row["match"]), h)
            return
        if status == "clock":
            if row["match"] != self.match:
                raise ValueError("wrong match")
            drift = row["drift_ticks"]
            self.clock = dict(paused=flag(row["paused"]), drift_warning=flag(row["drift_warning"]),
                              drift_ticks=None if drift is None else integer(drift, -2**53+1))
            return
        skipped = integer(row["skipped"])
        if status == "hold":
            item = dict(status=status, tick=integer(row["next_tick"]), skipped=skipped)
            if not self.history or self.history[-1]["status"] != "hold":
                self.stats["holds"] += 1
        elif status in ("decision", "resumed"):
            tick, support, cutoff = (integer(row[key]) for key in ("tick", "support", "cutoff"))
            if not tick <= support <= cutoff <= tick + 64*(30 if self.horizon is None else self.horizon):
                raise ValueError("bad timing")
            name = row["target_player_id"]
            item = dict(status=status, tick=tick, skipped=skipped, round=integer(row["round"]),
                        name=None if name is None else label(name), short=flag(row["short_window"]),
                        cutoff=cutoff, support=support)
            if "map_name" in row:
                world = label(row["map_name"])
                if self.map_name is not None and self.map_name != world:
                    raise ValueError("unexpected map change")
                self.map_name = world
            self.stats["decisions"] += 1
            self.stats["short"] += item["short"]
            self.stats["resumed"] += status == "resumed"
        else:
            raise ValueError("unexpected status")
        self.stats["skipped"] += skipped
        self.history.append(item)
        self.updated = time.monotonic()

    def read(self, stream):
        try:
            while line := stream.readline(LIMIT + 1):
                if len(line) > LIMIT:
                    while line and not line.endswith(b"\n"):
                        line = stream.readline(LIMIT + 1)
                    line = b""
                with self.lock:
                    try:
                        self._apply(json.loads(line.decode("utf-8-sig")))
                    except (ValueError, KeyError, TypeError, RecursionError):
                        self.stats["invalid"] += 1
        finally:
            with self.lock:
                self.closed = True

    def snapshot(self):
        with self.lock:
            return dict(match=self.match, map_name=self.map_name, horizon=self.horizon, clock=self.clock.copy(),
                        stats=self.stats.copy(), closed=self.closed, history=list(self.history),
                        age=None if self.updated is None else round(time.monotonic()-self.updated, 1))


def listen(monitor, port=0):
    template = Path(__file__).with_name("live_monitor.html").read_text(encoding="utf-8-sig")

    class Handler(BaseHTTPRequestHandler):
        timeout = 3

        def log_message(self, *args):
            pass

        def do_GET(self):
            host = f"{HOST}:{self.server.server_port}"
            if (self.headers.get("Host") != host or self.headers.get("Origin", "http://"+host) != "http://"+host
                    or self.headers.get("Sec-Fetch-Site") not in (None, "none", "same-origin")):
                self.send_error(403)
                return
            nonce = secrets.token_hex(16)
            if self.path == "/":
                content = template.replace("__NONCE__", nonce).encode("utf8")
                mime = "text/html"
            elif self.path == "/snapshot":
                content = json.dumps(monitor.snapshot(), allow_nan=False).encode()
                mime = "application/json"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             f"default-src 'none'; connect-src 'self'; script-src 'nonce-{nonce}'; "
                             f"style-src 'nonce-{nonce}'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(content)

    return ThreadingHTTPServer((HOST, port), Handler)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0)
    monitor = Monitor()
    with listen(monitor, parser.parse_args().port) as httpd:
        print(f"Monitor http://{HOST}:{httpd.server_port}/", file=sys.stderr, flush=True)
        # A blocked daemon reader must not hold stdin's buffer lock at shutdown.
        Thread(target=monitor.read, args=(sys.stdin.buffer.raw,), daemon=True).start()
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
