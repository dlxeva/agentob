import json

import polars as pl
import pytest

from agentob.cs2_realtime import CausalDemoFeed
from agentob.stream_maps import STREAM_MAPS
from tools.cs2.stream_benchmark import packets


def feed(ticks, events=(), world="de_nuke"):
    return CausalDemoFeed(pl.DataFrame([dict(tick=t, name="A", X=float(t)) for t in ticks]),
                          pl.DataFrame(list(events) or [dict(tick=0, event_name="round_start")]),
                          map_name=world, maps=STREAM_MAPS)


def test_gap_reuses_only_the_previous_sample():
    held = []
    got = list(packets(feed([0, 24, 40, 56, 64]), held))
    assert held == [32]
    assert [(r["tick"], r["X"]) for r in got[1]["players"]] == [(24, 24.), (32, 24.)]
    assert [r["tick"] for r in got[2]["players"]] == [56, 64]
    assert {p["map_name"] for p in got} == {"de_nuke"}


def test_gap_is_left_alone_by_default_and_at_round_start():
    assert [r["tick"] for r in list(packets(feed([0, 24, 56, 64])))[1]["players"]] == [24]
    held = []
    events = [dict(tick=0, event_name="round_start"), dict(tick=31, event_name="round_start")]
    got = list(packets(feed([0, 24, 56, 64], events), held))
    assert held == [] and [r["tick"] for r in got[1]["players"]] == [24]


def test_other_maps_need_explicit_opt_in(tmp_path):
    pl.DataFrame(dict(tick=[0])).write_parquet(tmp_path / "ticks.parquet")
    pl.DataFrame(dict(tick=[0])).write_parquet(tmp_path / "events.parquet")
    samples = [dict(tick=t, game_time=t / 64) for t in (64, 128, 192)]
    meta = dict(map_name="de_nuke", tick_rate=64, tick_rate_evidence=dict(samples=samples))
    (tmp_path / "parse_meta.json").write_text(json.dumps(meta))
    with pytest.raises(ValueError, match="de_mirage"):
        CausalDemoFeed.from_parquet(tmp_path)
    assert CausalDemoFeed.from_parquet(tmp_path, maps=STREAM_MAPS).map_name == "de_nuke"
