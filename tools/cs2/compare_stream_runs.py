"""Compare real camera samples with matching Demo, separately from planned POV."""
import argparse
from bisect import bisect_right
import json
from pathlib import Path
import sys

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from tools.cs2.verify_demo_run import verify
from tools.judge.stream_score import digest, score
from tools.judge.event_window import load_events, pov_at


def read_run(directory, expected, roster):
    audit = verify(directory)
    if audit["pending"]:
        raise ValueError("unconfirmed switch at end of run")
    rows = []
    short = 0
    with (directory / "live.jsonl").open(encoding="utf8") as file:
        for line in file:
            row = json.loads(line)
            t, p = row["tick"], row["publish"]
            if row["horizon"] != expected or row["clock_source"] not in {"cs2_hud", "console_pair"}:
                raise ValueError("unexpected horizon or clock")
            late_ack = (p < t // 32 * 32 and row["support"] is None and
                        row["status"] in {"confirmed_at_clock_sample", "target_lost_reset",
                                          "manual_takeover_reset", "awaiting_confirmation"})
            if (not late_ack and p != (t // 32) * 32) or not p <= row["cutoff"] == min(row["arrived"], p + expected * 64):
                raise ValueError("incorrect cutoff")
            if row["support"] is not None and not p <= row["support"] <= row["cutoff"]:
                raise ValueError("unauthorized lookahead")
            if row["observed_name"] not in roster:
                raise ValueError("wrong roster")
            short += row["cutoff"] < p + expected * 64
            rows.append(dict(tick=t, round=row["round_number"], target_player_id=row["observed_name"]))
    recovery = directory / "live.recoveries.jsonl"
    audit["recovery_requests"] = len(recovery.read_text().splitlines()) if recovery.exists() else 0
    audit["short_windows"] = short
    return rows, audit


def flips(events, ref, arm):
    def flags(rows):
        pov = {r["tick"]: r["target_player_id"] for r in rows}
        ticks = sorted(pov)
        return [pov_at(pov, ticks, event.tick) in event.party for event in events]
    pairs = list(zip(flags(ref), flags(arm)))
    return dict(gained=pairs.count((False, True)), lost=pairs.count((True, False)),
                both=pairs.count((True, True)), neither=pairs.count((False, False)))


def compare(derived, h0, h20, horizon=20):
    events = load_events(derived)
    roster = set(pl.read_parquet(derived / "ticks.parquet", columns=["name"])["name"].unique())
    results = {}
    tracks = []
    for h, path in [(0, h0), (horizon, h20)]:
        meta = json.loads((derived / "parse_meta.json").read_text(encoding="utf8"))
        demo = Path(meta["raw_demo"]["path"])
        if digest(demo) != meta["raw_demo"]["sha256"]:
            raise ValueError("unexpected demo hash")
        with (path / "console.log").open(encoding="utf8", errors="replace") as file:
            if not any(f"playing demo from '{demo.name}'" in line for line in file):
                raise ValueError("CS2 did not log the expected demo")
        rows, audit = read_run(path, h, roster)
        if audit["rounds"][:21] != list(range(1, 22)):
            raise ValueError("expected all 21 Mirage rounds")
        tracks.append(rows)
        results[f"H{h}"] = dict(audit=audit)
    # At 4x the final HUD sample can straddle the last kill. Do not extrapolate.
    first = max(track[0]["tick"] for track in tracks)
    last = min(track[-1]["tick"] for track in tracks)
    paired = [e for e in events if first <= e.tick <= last]
    for arm, rows in zip(results.values(), tracks):
        ticks = [r["tick"] for r in rows]
        ages = [e.tick - ticks[bisect_right(ticks, e.tick)-1] for e in paired]
        arm["peaks_with_sample_older_than_1s"] = sum(a > 64 for a in ages)
        arm["sampled_pov"] = score(paired, rows)
    return dict(events_sha256=digest(derived / "events.parquet"), arms=results,
                outside_common_grid=[e.tick for e in events if e not in paired],
                paired_peak=flips(paired, *tracks))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("derived", "h0", "h20"):
        parser.add_argument("--"+key, type=Path, required=True)
    parser.add_argument("--horizon", type=int, choices=(5, 10, 20, 30), default=20,
                        help="Lookahead of the --h20 run, 10 for --mode delayed")
    print(json.dumps(compare(**vars(parser.parse_args())), indent=2))
