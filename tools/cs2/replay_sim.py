#!/usr/bin/env python3
"""Mac/no-CS2 stand-in: replay a parsed demo as live GSI pushes and let the
causal Rule director KEEP/SWITCH on it, with a simulated camera.

Examples (repo root):
  # no demo needed, synthetic round, virtual time (instant)
  python tools/cs2/replay_sim.py --synthetic --out /tmp/sim/decisions.jsonl
  # real parsed Mirage tables, 1x real time through the local HTTP probe
  python tools/cs2/replay_sim.py --derived data/derived/cs2-phase2-inputs/parsed \
      --start-tick 20000 --seconds 120 --http --realtime --out data/derived/cs2-sim-runs/r1.jsonl

Everything here is SIMULATION: demo tick is attached by the simulator and the
camera switch is executed by SimulatedSpectator. Passing here does not mean the
real CS2 clock or command channel works.
"""
import argparse
import json
from pathlib import Path
import secrets
import sys
import threading

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from agentob.cs2_realtime import CausalDemoFeed  # noqa: E402
from agentob.gsi_replay import (DirectTransport, GsiReplaySource, HttpTransport, SimClock,  # noqa: E402
                                SimulatedSpectator, run_replay, synthetic_tables)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--derived", type=Path, help="parsed dir with parse_meta.json/ticks.parquet/events.parquet")
    src.add_argument("--synthetic", action="store_true", help="built-in fake round, no demo needed")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--start-tick", type=int, default=None)
    ap.add_argument("--seconds", type=float, default=60.0, help="wall seconds to simulate")
    ap.add_argument("--speed", type=float, default=1.0)
    ap.add_argument("--step", type=float, default=0.1, help="GSI push period (CS2 throttle 0.1s)")
    ap.add_argument("--exec-latency", type=float, default=0.25, help="simulated camera switch latency")
    ap.add_argument("--drop-rate", type=float, default=0.0, help="simulated lost switch commands")
    ap.add_argument("--pause", action="append", default=[], metavar="WALL_S:DUR_S")
    ap.add_argument("--jump", action="append", default=[], metavar="WALL_S:TICK")
    ap.add_argument("--http", action="store_true", help="go through the real local GSI probe server")
    ap.add_argument("--realtime", action="store_true", help="sleep to wall clock instead of virtual time")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args(argv)

    if args.synthetic:
        ticks, events = synthetic_tables()
        feed = CausalDemoFeed(ticks, events)
    else:
        feed = CausalDemoFeed.from_parquet(args.derived)
        ticks = feed._ticks
    source = GsiReplaySource(ticks)
    start = args.start_tick if args.start_tick is not None else int(ticks["tick"].min())
    clock = SimClock(start, speed=args.speed,
                     pauses=[tuple(map(float, p.split(":"))) for p in args.pause],
                     jumps=[(float(j.split(":")[0]), int(j.split(":")[1])) for j in args.jump])
    spectator = SimulatedSpectator(latency_s=args.exec_latency, drop_rate=args.drop_rate)

    server = None
    if args.http:
        from phase2_probe import ProbeStore, make_server
        token = secrets.token_urlsafe(24)
        server = make_server(ProbeStore(args.out.with_suffix(".gsi.jsonl")), token, port=0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        transport = HttpTransport(f"http://127.0.0.1:{server.server_address[1]}", token)
        if not args.realtime:
            ap.error("--http needs --realtime (observation age uses the real clock)")
    else:
        transport = DirectTransport()

    args.out.parent.mkdir(parents=True, exist_ok=True)
    stream = args.out.open("w", encoding="utf-8")

    def emit(rec):
        stream.write(json.dumps(rec, ensure_ascii=False) + "\n")
        if not args.quiet and rec.get("status") not in {"keep_observed_camera", "same_tick_hold",
                                                        "awaiting_confirmation"}:
            target = rec.get("target_name") or rec.get("requested_target") or rec.get("actual_target") or ""
            print(f"[{rec['wall_s']:7.1f}s tick {rec['tick']:>7}] {rec['status']:<36} {target}")

    try:
        records, summary = run_replay(feed, source, clock=clock, spectator=spectator,
                                      duration_s=args.seconds, step_s=args.step, transport=transport,
                                      end_tick=int(ticks["tick"].max()), realtime=args.realtime,
                                      on_record=emit)
    finally:
        stream.close()
        if server:
            server.shutdown()
            server.server_close()
    summary["inputs"] = {"source": "synthetic" if args.synthetic else str(args.derived),
                         "transport": "http_probe" if args.http else "in_process"}
    args.out.with_suffix(".summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
