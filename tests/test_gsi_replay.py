import polars as pl

from agentob.cs2_realtime import CausalDemoFeed
from agentob.gsi_replay import (GsiReplaySource, SimClock, SimulatedSpectator, run_replay,
                                synthetic_tables)


def _run(**kw):
    ticks, events = synthetic_tables()
    spectator = SimulatedSpectator(latency_s=kw.pop("latency", 0.25), drop_rate=kw.pop("drop", 0.0))
    clock = kw.pop("clock", SimClock(0))
    records, summary = run_replay(CausalDemoFeed(ticks, events), GsiReplaySource(ticks),
                                  clock=clock, spectator=spectator,
                                  duration_s=kw.pop("seconds", 55), **kw)
    return records, summary, spectator


def test_payload_is_causal():
    ticks, _ = synthetic_tables()
    a = GsiReplaySource(ticks).payload_at(640, None, wall_time=0)
    future = ticks.with_columns(pl.when(pl.col("tick") > 640).then(-9999.0).otherwise(pl.col("X")).alias("X"))
    b = GsiReplaySource(future).payload_at(640, None, wall_time=0)
    assert a == b
    assert a["agentob_sim"]["tick"] == 640 and len(a["allplayers"]) == 10


def test_loop_switches_only_after_simulated_confirmation():
    records, summary, spectator = _run()
    assert summary["status_counts"]["confirmed_at_clock_sample"] >= 1
    for i, r in enumerate(records):
        if r["status"] == "proposal_requires_manual_execution":
            assert r["observed"] != r["target_steamid"]
    assert summary["camera_change_causes"].get("executed", 0) == summary["status_counts"]["confirmed_at_clock_sample"]


def test_dropped_command_times_out_instead_of_hanging():
    _, summary, _ = _run(drop=1.0, seconds=30)
    assert summary["status_counts"].get("confirmation_timeout", 0) >= 1
    assert summary["camera_change_causes"].get("executed", 0) == 0


def test_pause_freezes_and_jump_resets_session():
    records, _, _ = _run(clock=SimClock(0, pauses=[(2.0, 1.0)], jumps=[(5.0, 2000)]), seconds=8)
    paused = [r for r in records if r["status"] == "paused"]
    assert paused and len({r["tick"] for r in paused}) == 1
    jumped = next(r for r in records if r["wall_s"] == 5.0)
    assert jumped["tick"] == 2000 and jumped["session_reset"] is True


def test_camera_leaves_dead_player():
    ticks, _ = synthetic_tables()
    src = GsiReplaySource(ticks)
    dead = "76561190000000007"  # dies at 22 s in the synthetic round
    spec = SimulatedSpectator(observed=dead)
    alive = [str(r["steamid"]) for r in src.roster_at(23 * 64) if r["is_alive"]]
    spec.update(0.0, alive)
    assert spec.observed != dead and spec.log[-1][0] == "auto_dead_switch"
