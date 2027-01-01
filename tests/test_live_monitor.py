from http.client import HTTPConnection
from io import BytesIO
import json
from threading import Thread

from tools.cs2.live_monitor import HISTORY, LIMIT, Monitor, listen


def feed(*rows):
    m = Monitor()
    m.read(BytesIO(b"".join(json.dumps(row).encode()+b"\n" for row in rows)))
    return m


READY = dict(status="ready", match="test", horizon=10, port=10000)
DECISION = dict(status="decision", tick=0, cutoff=640, support=320, round=1,
                target_player_id="<script>", skipped=0, short_window=False)


def test_counts_hold_and_clock():
    hold = dict(status="hold", next_tick=32, skipped=0)
    sample = dict(status="clock", match="test", paused=True, drift_ticks=-40, drift_warning=True)
    d = feed(READY, DECISION, hold, dict(hold, next_tick=64, skipped=1), sample,
             dict(DECISION, status="resumed", short_window=True, tick=96, skipped=1)).snapshot()
    assert d["stats"] == dict(decisions=2, holds=1, resumed=1, short=1, skipped=2, invalid=0)
    assert d["clock"] == dict(paused=True, drift_ticks=-40, drift_warning=True)
    assert d["history"][-1]["status"] == "resumed"
    assert d["closed"] and d["age"] >= 0


def test_new_match_and_bounded_history():
    d = feed(READY, DECISION, dict(READY, match="next"), *([DECISION]*(HISTORY+1))).snapshot()
    assert len(d["history"]) == HISTORY and d["stats"]["decisions"] == HISTORY+1
    assert d["match"] == "next"
    assert "port" not in d


def test_invalid_and_oversized_lines():
    m = Monitor()
    m.read(BytesIO(b"\xff\n"+b"X"*(2*LIMIT+10)+b"\n"+json.dumps(DECISION).encode()))
    assert m.snapshot()["stats"]["invalid"] == 2
    assert m.snapshot()["stats"]["decisions"] == 1
    d = feed(READY, dict(DECISION, cutoff=641), dict(DECISION, support=641),
             dict(DECISION, short_window=1), [], None, dict(status="ready", match="x")).snapshot()
    assert d["stats"]["invalid"] == 6 and not d["history"] and d["match"] == "test"


def test_readonly_http():
    m = feed(READY, dict(DECISION, unexpected="private_token"))
    with listen(m) as httpd:
        t = Thread(target=httpd.serve_forever, kwargs={"poll_interval": .01})
        t.start()
        try:
            assert httpd.server_address[0] == "127.0.0.1"

            def request(path, method="GET", **headers):
                client = HTTPConnection(*httpd.server_address, timeout=2)
                try:
                    client.request(method, path, headers=headers)
                    reply = client.getresponse()
                    return reply.status, reply.headers, reply.read()
                finally:
                    client.close()

            code, headers, page = request("/")
            assert code == 200 and b"__NONCE__" not in page and b"innerHTML" not in page
            assert "nonce-" in headers["Content-Security-Policy"] and b"<script>" not in page
            code, headers, body = request("/snapshot")
            assert code == 200 and headers["Cache-Control"] == "no-store"
            assert json.loads(body)["history"][0]["name"] == "<script>"
            assert b"private_token" not in body
            assert request("/snapshot", Host="foreign.invalid")[0] == 403
            assert request("/snapshot", Origin="http://foreign.invalid")[0] == 403
            assert request("/snapshot", **{"Sec-Fetch-Site": "cross-site"})[0] == 403
            assert request("/snapshot", "POST")[0] == 501
            assert request("/../live_monitor.py")[0] == 404
        finally:
            httpd.shutdown()
            t.join(2)
