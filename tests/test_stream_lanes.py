import copy
from pathlib import Path

import pytest

from agentob.rule_stream import RuleStream
from agentob.stream_worker import guard
from agentob.window_stream import Relay, WindowStream, StreamConfig
from tools.judge.stream_score import score
from tools.judge.event_window import KillEvent


def frame(t, name="A"):
    return dict(tick=t, round=1, live=["A", "B"], target_player_id=name, events=[])


def test_reorder_duplicate_gap_and_resume():
    r = Relay(20)
    assert r.ingest(frame(32))
    assert not r.ingest(frame(32))
    with pytest.raises(ValueError):
        r.ingest(frame(32, "B"))
    with pytest.raises(BufferError):
        r.release(0)
    r.ingest(frame(0))
    assert r.release(0)["available"] == 32
    assert not r.ingest(frame(0))
    assert r.release(32)["frames"] == []
    with pytest.raises(BufferError):
        r.release(64)
    with pytest.raises(ValueError):
        r.ingest(frame(99999))


@pytest.mark.parametrize("h", [0, 5, 10, 20, 30])
def test_cutoff_and_tail_invariance(h):
    def replay(replace_after):
        relay = Relay(h)
        for i in range(62):
            t = i * 32
            relay.ingest(frame(t, "B" if t > replace_after else "A"))
        message = relay.release(0)
        worker = WindowStream(h)
        row = worker.accept(message)
        assert row["support"] <= row["cutoff"] == h * 64
        return message, row
    assert replay(h * 64) == replay(99999)


def test_starved_h20_matches_h0():
    lanes = [(Relay(h), WindowStream(h)) for h in (0, 20)]
    for t in range(0, 512, 32):
        actions = []
        for relay, planner in lanes:
            relay.ingest(frame(t, "A" if t < 160 else "B"))
            row = planner.accept(relay.release(t))
            assert row["support"] == row["cutoff"] == t
            actions.append(row["target_player_id"])
        assert actions[0] == actions[1]


def test_bad_packet_fails_before_advancing():
    w = WindowStream(0)
    ok = dict(publish=0, available=0, frames=[frame(0)])
    bad = copy.deepcopy(ok)
    bad["frames"][0]["events"].append(dict(tick=1, event_name="player_death"))
    with pytest.raises(ValueError):
        w.accept(bad)
    with pytest.raises(ValueError):
        w.accept(dict(publish=0, available=32, frames=[frame(0), frame(32)]))
    assert w.accept(ok)["tick"] == 0


def test_rule_stops_at_bad_input():
    for packet in [dict(tick=32, players=[], events=[]),
                   dict(tick=0, players=[dict(tick=8)], events=[]),
                   dict(tick=0, players=[dict(tick=0)], events=[dict(tick=10)])]:
        with pytest.raises(ValueError):
            RuleStream().accept(packet)


@pytest.mark.parametrize("suffix", ["DEM", "parquet", "jsonl"])
def test_worker_file_guard(suffix):
    with pytest.raises(PermissionError):
        guard("open", (Path("data." + suffix),))


def test_config_and_bad_weights():
    assert StreamConfig(horizon_seconds=20).switch_cost == .35
    for kw in (dict(horizon_seconds=20, switch_cost=-1), dict(horizon_seconds=21)):
        with pytest.raises(ValueError):
            StreamConfig(**kw)


def test_no_silent_event_exclusion_and_no_using_peak_as_full_action():
    event = KillEvent(128, "B", "C", 64, "weapon_fire")
    with pytest.raises(ValueError):
        score([event], [frame(0)])
    result = score([event], [frame(0), frame(96, "B"), frame(128, "B")])
    assert result["peak"] == 1 and result["full_action"] == 0


def test_missing_boundary_opt_in_only_and_no_future_fill():
    rule = RuleStream()
    first = dict(tick=0, players=[], events=[])
    with pytest.raises(ValueError):
        rule.accept(first)
    empty = rule.accept(dict(first, allow_empty_boundary=True))
    assert empty["live"] == [] and empty["target_player_id"] is None
    assert WindowStream(0).accept(dict(publish=0, available=0, frames=[
        dict(empty, events=[])]))["target_player_id"] is None
    gap = dict(tick=32, players=[dict(tick=24)], events=[], allow_empty_boundary=True)
    with pytest.raises(ValueError):
        rule.accept(gap)
    with pytest.raises(ValueError):
        rule.accept(dict(gap, events=[dict(tick=33, event_name="round_start")]))
    boundary = rule.accept(dict(gap, events=[dict(tick=31, event_name="round_start")]))
    assert boundary["empty_boundary"] and boundary["target_player_id"] is None
