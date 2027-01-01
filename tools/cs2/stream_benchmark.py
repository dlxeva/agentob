"""Replay a local parsed match table as incremental packets, then judge the resulting intent."""
import argparse
import contextlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.judge.stream_score import digest, evaluate
from agentob.cs2_realtime import CausalDemoFeed
from agentob.stream_maps import STREAM_MAPS


@contextlib.contextmanager
def worker(kind):
    with tempfile.TemporaryDirectory() as cwd:
        env = dict(os.environ, POLARS_MAX_THREADS="2", PYTHONUTF8="1")
        proc = subprocess.Popen([sys.executable, "-I", "-B", "-u", "-m", "agentob.stream_worker", str(kind)],
                                cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                text=True, encoding="utf8")

        def ask(message):
            proc.stdin.write(json.dumps(message, allow_nan=False) + "\n")
            proc.stdin.flush()
            line = proc.stdout.readline()
            if not line:
                raise RuntimeError(f"{kind} worker stopped")
            return json.loads(line)
        try:
            yield ask
        finally:
            proc.stdin.close()
            proc.stdout.close()
            if proc.wait(timeout=10):
                raise RuntimeError(f"{kind} exited with {proc.returncode}")


def hold_gap(batch, t, events):
    """Restamp the t-8 sample when the recording has no frame at t. Past data only."""
    if (not batch or any(r["tick"] == t for r in batch) or
            any(e["event_name"] == "round_start" for e in events)):
        return batch, False
    return batch + [dict(r, tick=t) for r in batch if r["tick"] == t - 8], True


def packets(feed, held_ticks=None):
    ticks = feed._ticks
    events = iter(feed._events.sort("tick", maintain_order=True).iter_rows(named=True))
    event = next(events, None)
    groups = ticks.filter((pl.col("tick") % 32).is_in([0, 24])).sort("tick", maintain_order=True)
    players = iter(groups.iter_rows(named=True))
    player = next(players, None)
    for t in range(0, int(ticks["tick"].max()) + 1, 32):
        batch, delta = [], []
        while player is not None and player["tick"] <= t:
            batch.append(player)
            player = next(players, None)
        while event is not None and event["tick"] <= t:
            delta.append(event)
            event = next(events, None)
        if held_ticks is not None:
            batch, held = hold_gap(batch, t, delta)
            if held:
                held_ticks.append(t)
        yield dict(tick=t, map_name=feed.map_name, players=batch, events=delta)


def drive(feed, horizons, delay, tracks, allow_empty_boundary=False, held_ticks=None):
    from agentob.window_stream import Relay
    with contextlib.ExitStack() as stack:
        rule = stack.enter_context(worker("rule"))
        lanes = {}
        for h in horizons:
            tracks[f"H{h}"] = []
            lanes[h] = (Relay(h), stack.enter_context(worker(h)))

        def publish(t):
            for h, (relay, ask) in lanes.items():
                row = ask(relay.release(t))
                row["arrived"] = relay.arrived
                if row["support"] > row["cutoff"] or row["cutoff"] != min(relay.arrived, t + h*64):
                    raise ValueError("window audit failed")
                tracks[f"H{h}"].append(row)

        next_tick = 0
        for packet in packets(feed, held_ticks):
            if allow_empty_boundary:
                packet["allow_empty_boundary"] = True
            frame = rule(packet)
            tracks["Rule"].append(frame)
            for relay, _ in lanes.values():
                relay.ingest(dict(frame, events=packet["events"]))
            if frame["tick"] >= next_tick + delay * 64:
                publish(next_tick)
                next_tick += 32
        while next_tick <= tracks["Rule"][-1]["tick"]:
            publish(next_tick)
            next_tick += 32


def run(args):
    directory = args.derived.resolve()
    feed = CausalDemoFeed.from_parquet(directory, maps=STREAM_MAPS)
    files = {name: digest(directory / name) for name in ("ticks.parquet", "events.parquet", "parse_meta.json")}
    args.out.mkdir(parents=True, exist_ok=False)
    tracks = {"Rule": []}
    started = time.monotonic()
    if len(set(args.horizons)) != len(args.horizons):
        raise ValueError("duplicate horizon")
    held_ticks = [] if args.hold_gaps else None
    drive(feed, args.horizons, args.delay, tracks, args.allow_empty_boundary, held_ticks)
    summary = dict(map_name=feed.map_name, inputs=files, simulated_delay_seconds=args.delay, grid_ticks=32, tick_rate=64, scope="live",
                   metrics=evaluate(directory, tracks))
    summary["held_gap_ticks"] = held_ticks or []
    summary["empty_boundary_ticks"] = [r["tick"] for r in tracks["Rule"] if r.get("empty_boundary")]
    frozen = json.loads((ROOT / "tools/judge/vitality_mirage_rule_v1.json").read_text())
    if all(files[k] == frozen["inputs"][k] for k in ("ticks.parquet", "events.parquet")):
        if summary["metrics"]["Rule"] != frozen["metrics"]["Rule"]:
            raise ValueError("Rule regression against frozen trace")
    if "H0" in tracks:
        from tools.cs2.compare_stream_runs import flips
        from tools.judge.event_window import load_events
        events = load_events(directory)
        summary["peak_vs_H0"] = {name: flips(events, tracks["H0"], rows)
                                 for name, rows in tracks.items() if name != "H0"}
    for name, rows in tracks.items():
        with (args.out / (name + ".jsonl")).open("x", encoding="utf8") as output:
            for row in rows:
                print(json.dumps(row), file=output)
    report = json.dumps(summary, indent=2)
    (args.out / "summary.json").write_text(report, encoding="utf8")
    print(report, flush=True)
    print("Wall seconds", round(time.monotonic() - started, 2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--derived", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--allow-empty-boundary", action="store_true",
                        help="Emit no POV at missing initial or round-start frames only")
    parser.add_argument("--hold-gaps", action="store_true",
                        help="Reuse the sample 8 ticks earlier when a mid-round frame is absent")
    parser.add_argument("--delay", type=int, choices=range(31), default=30)
    parser.add_argument("--horizons", type=int, nargs="*", choices=(0, 5, 10, 20, 30), default=[0, 5, 10, 20, 30])
    run(parser.parse_args())
