import json

import pytest

from agentob.cs2_realtime import CausalDemoFeed
from agentob.gsi_replay import synthetic_tables
from agentob.live_stream import LiveSession, resolve_mode
from agentob.rule_stream import RuleStream
from agentob.stream_playback import Playback, ServicePlayback
from agentob.window_stream import STEP, WindowStream
from tools.cs2.service_sim import audit, main, packets, service, simulate


def raw(tick, **fields):
    return json.dumps(dict(dict(match="m", round=1, tick=tick, live=["A", "B"], target_player_id="A",
                                events=[]), **fields)).encode()


def show(tick, **fields):
    return json.dumps(dict(match="m", playout=tick, **fields)).encode()


def test_modes_never_look_past_the_delay():
    assert resolve_mode("delayed") == (30, 10)
    assert resolve_mode("nodelay") == (0, 0)
    with pytest.raises(ValueError):
        resolve_mode("nodelay", 10)
    with pytest.raises(ValueError):
        LiveSession("m", 10, delay=5)


def test_nodelay_wall_clock_publishes_current_frame_and_tolerates_jitter():
    now = [0.]
    s = LiveSession("m", 0, lambda: now[0], delay=0)
    s.ingest(raw(0))
    row = s.poll()
    assert row["tick"] == row["cutoff"] == 0
    now[0] = .6
    assert s.poll() is None  # in flight, not a hold
    s.ingest(raw(STEP))
    assert s.poll()["status"] == "decision"
    now[0] = 1.5
    assert s.poll()["status"] == "hold"
    s.ingest(raw(2*STEP))
    assert s.poll()["tick"] == 2*STEP


def test_external_clock_only_moves_on_playout_and_retries_are_idempotent():
    now = [0.]
    out = []
    s = LiveSession("m", 0, lambda: now[0], delay=0, external=True, emit=out.append)
    for t in range(0, 5*STEP, STEP):
        s.ingest(raw(t))
    now[0] = 1000.
    assert s.poll() is None
    assert s.ingest(show(STEP))["status"] == "advanced"
    ask = show(3*STEP, camera="A", since=0)
    row = s.ingest(ask)
    assert row["status"] == "decision" and row["skipped"] == 1
    assert row["support"] <= row["cutoff"] == 3*STEP < row["arrived"]
    assert s.ingest(ask) == row and len(out) == 1
    for bad in (show(2*STEP), show(4*STEP, camera="A"), show(4*STEP, camera="A", since=5*STEP), show(130)):
        with pytest.raises(ValueError):
            s.ingest(bad)
    assert s.ingest(show(9*STEP)) == dict(status="hold", next_tick=5*STEP)
    with pytest.raises(ValueError):
        LiveSession("m").ingest(show(0))


class Local:
    """Sender without the socket."""
    def __init__(self, session):
        self.session, self.rule = session, RuleStream()

    def send(self, packet):
        self.session.ingest(json.dumps(dict(self.rule.accept(packet), match="m", events=packet["events"])))

    def playout(self, tick, camera=None, since=None):
        return self.session.ingest(json.dumps(dict(match="m", playout=tick, camera=camera, since=since)))


@pytest.mark.parametrize("mode", ["delayed", "nodelay"])
def test_service_matches_in_process_playback(mode):
    delay, horizon = resolve_mode(mode)
    feed = CausalDemoFeed(*synthetic_tables())
    roster = {str(r["steamid"]): r["name"] for r in feed._ticks.iter_rows(named=True)}
    direct = Playback(packets(feed), RuleStream().accept, WindowStream(horizon).accept, horizon, roster)
    session = LiveSession("m", horizon, delay=delay, external=True)
    remote = ServicePlayback(packets(feed), Local(session), delay, horizon, roster)
    a, b = [simulate(feed, p, start=100, end=3800) for p in (direct, remote)]
    assert a == b
    report = audit(b, delay, horizon)
    assert report["max_lookahead_seconds"] == horizon
    assert report["statuses"]["confirmed_at_clock_sample"] > 1


def test_nodelay_feed_never_sends_the_future():
    feed = CausalDemoFeed(*synthetic_tables())
    roster = {str(r["steamid"]): r["name"] for r in feed._ticks.iter_rows(named=True)}
    session = LiveSession("m", 0, delay=0, external=True)
    playback = ServicePlayback(packets(feed), Local(session), 0, 0, roster)
    rows = simulate(feed, playback, start=0, end=1280)
    assert all(r["arrived"] == r["publish"] <= r["tick"] for r in rows)


def test_nodelay_persistently_late_source_still_publishes():
    now = [0.]
    s = LiveSession("m", 0, lambda: now[0], delay=0)
    s.ingest(raw(0))
    s.poll()
    for i in range(1, 6):
        now[0] = i*.5 + .8
        s.ingest(raw(i*STEP))
        assert s.poll()["tick"] == i*STEP


def test_sender_passes_an_empty_first_snapshot(tmp_path):
    with service("nodelay", 0, "m", tmp_path / "log") as sender:
        ack = sender.send(dict(tick=0, players=[], events=[], allow_empty_boundary=True))
        assert ack == dict(status="accepted", next_tick=STEP)


@pytest.mark.parametrize("mode", ["delayed", "nodelay"])
def test_end_to_end_over_tcp(tmp_path, mode):
    out = tmp_path / "run"
    report = main(["--synthetic", "--mode", mode, "--end", "1280", "--out", str(out)])
    assert report["audit"]["samples"] == 41
    log = [json.loads(line) for line in (out / "service.jsonl").read_text().splitlines()]
    assert log[0]["status"] == "ready" and log[0]["horizon"] == report["horizon_seconds"]
    assert sum(r["status"] == "decision" for r in log) == 41
