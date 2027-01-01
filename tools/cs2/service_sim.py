"""Run the demo director loop against the real live_stream service, without CS2.

The service, TCP connection, Rule, planner and confirmation logic are the ones the
Windows probe uses. Only the game is simulated: clock, camera, command latency.
  python tools/cs2/service_sim.py --synthetic --mode nodelay --out /tmp/sim-nodelay
  python tools/cs2/service_sim.py --derived <parsed dir> --mode delayed --out <new dir>
  python tools/cs2/service_sim.py --cstv <tap output.jsonl> --mode delayed --out <new dir>
"""
import argparse
from collections import Counter
import contextlib
import json
from pathlib import Path
import subprocess
import sys
import time

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "tools/cs2")]
from agentob.cs2_realtime import CausalDemoFeed  # noqa: E402
from agentob.gsi_replay import SimulatedSpectator, synthetic_tables  # noqa: E402
from agentob.live_sender import Sender  # noqa: E402
from agentob.live_stream import MODES, resolve_mode  # noqa: E402
from agentob.stream_playback import ServicePlayback  # noqa: E402
from agentob.window_stream import PICKERS, RATE, STEP  # noqa: E402
from stream_benchmark import packets  # noqa: E402


@contextlib.contextmanager
def service(mode, horizon, match, log, picker="planner"):
    """Start live_stream with an external clock. Its decisions are kept in log."""
    with log.open("x", encoding="utf8") as out:
        proc = subprocess.Popen([sys.executable, "-B", "-m", "agentob.live_stream", "--match", match,
                                 "--mode", mode, "--horizon", str(horizon), "--clock", "external", "--picker", picker], stdout=out)
    sender = None
    try:
        deadline = time.monotonic() + 30
        while not (first := log.read_text(encoding="utf8")).endswith("\n"):
            if proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("live_stream did not start")
            time.sleep(.05)
        sender = Sender(json.loads(first.splitlines()[0])["port"], match, picker=picker)
        yield sender
    finally:
        if sender is not None:
            sender.close()
        proc.terminate()
        proc.wait(timeout=10)


def simulate(feed, playback, *, start, end, step_s=.5, latency_s=.25, drop_rate=0., emit=None):
    """Virtual time. The camera moves only after the simulated command latency."""
    grid = feed._ticks.filter(pl.col("tick") % STEP == 0)
    frames = {}
    for row in grid.iter_rows(named=True):
        frames.setdefault(row["tick"], {})[str(row["steamid"])] = row
    camera = SimulatedSpectator(latency_s=latency_s, drop_rate=drop_rate)
    playback.pump(start // STEP * STEP - STEP)
    rows = []
    for i in range(int((end - start) / RATE / step_s) + 1):
        now = i * step_s
        tick = start + round(now * RATE)
        world = frames.get(tick // STEP * STEP)
        if not world:
            continue
        alive = [sid for sid, r in world.items() if (r.get("health") or 0) > 0]
        if not alive:
            continue
        camera.update(now, alive)
        names = {sid: r["name"] for sid, r in world.items()}
        rnd = int(next(iter(world.values()))["round"])
        row = playback.step(tick, camera.observed, names, rnd, set(alive), now)
        row.update(clock_source="simulated", round_number=rnd, observed_name=names[camera.observed])
        if row["status"] == "proposal_requires_manual_execution":
            camera.request(row["target_steamid"], now)
        rows.append(row)
        if emit:
            emit(row)
    return rows


def cstv_tables(path):
    """Last segment of a saved tools/cs2/cstv tap output as parsed tables."""
    from agentob.cstv_feed import packets as read
    ticks, events = [], []
    with path.open("rb") as lines:
        for kind, row in read(lines):
            if kind == "segment":
                ticks, events, map_name = [], [], row["map_name"]
            else:
                ticks += row["players"]
                events += [dict(e, player_id=e.get("user_name"), type=e["event_name"]) for e in row["events"]]
    return CausalDemoFeed(pl.DataFrame(ticks, infer_schema_length=None),
                          pl.DataFrame(events, infer_schema_length=None), map_name=map_name)


def audit(rows, delay, horizon):
    for row in rows:
        if row["support"] is not None and not row["publish"] <= row["support"] <= row["cutoff"]:
            raise ValueError("decision used data outside its window")
        if row["cutoff"] > row["publish"] + horizon * RATE or row["arrived"] > row["publish"] + delay * RATE:
            raise ValueError("service saw the future beyond its mode")
    return dict(samples=len(rows), statuses=dict(Counter(r["status"] for r in rows)),
                max_lookahead_seconds=max((r["cutoff"] - r["publish"]) / RATE for r in rows),
                short_windows=sum(r["cutoff"] < r["publish"] + horizon * RATE for r in rows))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--derived", type=Path)
    src.add_argument("--synthetic", action="store_true")
    src.add_argument("--cstv", type=Path)
    ap.add_argument("--mode", choices=MODES, required=True)
    ap.add_argument("--horizon", type=int, choices=(0, 5, 10, 20, 30))
    ap.add_argument("--picker", choices=PICKERS, default="planner")
    ap.add_argument("--start", type=int, default=0)
    ap.add_argument("--end", type=int)
    ap.add_argument("--latency", type=float, default=.25)
    ap.add_argument("--drop-rate", type=float, default=0.)
    ap.add_argument("--out", type=Path, required=True)
    a = ap.parse_args(argv)
    delay, horizon = resolve_mode(a.mode, a.horizon)
    if a.cstv:
        feed = cstv_tables(a.cstv)
    else:
        feed = CausalDemoFeed(*synthetic_tables()) if a.synthetic else CausalDemoFeed.from_parquet(a.derived)
    end = min(a.end or 2**53, int(feed._ticks["tick"].max()))
    roster = {str(r["steamid"]): r["name"] for r in
              feed._ticks.select("steamid", "name").unique().iter_rows(named=True)}
    a.out.mkdir(parents=True)
    with service(a.mode, horizon, "sim", a.out / "service.jsonl", a.picker) as sender, \
            (a.out / "live.jsonl").open("x", encoding="utf8") as log:
        rows = simulate(feed, ServicePlayback(packets(feed), sender, delay, horizon, roster),
                        start=a.start, end=end, latency_s=a.latency, drop_rate=a.drop_rate,
                        emit=lambda r: print(json.dumps(r, ensure_ascii=False), file=log))
    report = dict(mode=a.mode, picker=a.picker, delay_seconds=delay, horizon_seconds=horizon, simulated_camera=True,
                  audit=audit(rows, delay, horizon))
    if a.cstv:
        feed._events.write_parquet(a.out / "events.parquet")  # what load_events reads
    scored = a.out if a.cstv else a.derived
    if scored:
        from tools.judge.event_window import load_events
        from tools.judge.stream_score import score
        events = [e for e in load_events(scored) if rows[0]["tick"] <= e.tick <= rows[-1]["tick"]]
        report["on_screen"] = score(events, [dict(tick=r["tick"], round=r["round_number"],
                                                  target_player_id=r["observed_name"]) for r in rows])
    text = json.dumps(report, indent=2, ensure_ascii=False)
    (a.out / "summary.json").write_text(text, encoding="utf8")
    print(text)
    return report


if __name__ == "__main__":
    main()
