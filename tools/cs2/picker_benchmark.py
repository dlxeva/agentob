"""Compare Rule with the kill model on parsed demos, one packet at a time, no lookahead.

Both see the same packets. Existing H0/H10 tracks from stream_benchmark can be added.
  python tools/cs2/picker_benchmark.py --out result.json DIR [DIR ...]
"""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import polars as pl

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tools/cs2")]
from agentob.kill_picker import KillScorer  # noqa: E402
from agentob.rule_stream import RuleStream  # noqa: E402
from agentob.score_picker import MIN_DWELL, ScorePicker  # noqa: E402
from stream_benchmark import packets  # noqa: E402
from tools.judge.event_window import load_events  # noqa: E402
from tools.judge.stream_score import digest, score  # noqa: E402
from tools.judge.stream_score_v2 import score_v2  # noqa: E402


def drive(directory):
    """Returns the Rule and kill_model tracks and the number of held mid-round gaps."""
    meta = json.loads((directory / "parse_meta.json").read_text(encoding="utf8"))
    if meta.get("tick_rate") != 64:
        raise ValueError("verified 64 tick/s input is required")
    feed = SimpleNamespace(_ticks=pl.read_parquet(directory / "ticks.parquet"),
                           _events=pl.read_parquet(directory / "events.parquet"))
    rule, scorer, picker = RuleStream(meta["map_name"]), KillScorer(), ScorePicker()
    tracks, held = {"Rule": [], "kill_model": []}, 0
    for p in packets(feed):
        t = p["tick"]
        p["allow_empty_boundary"] = True
        boundary = t == 0 or any(e["event_name"] == "round_start" for e in p["events"])
        if not boundary and not any(r["tick"] == t for r in p["players"]):
            # Some demos lack single frames. Reuse the sample from 8 ticks earlier.
            p["players"] = [dict(r, tick=t) for r in p["players"]]
            held += 1
        frame = rule.accept(p)
        tracks["Rule"].append(frame)
        scores = {} if frame.get("empty_boundary") else scorer.accept(p)
        tracks["kill_model"].append(dict(frame, target_player_id=picker.decide(t, frame["round"], scores)))
    return feed, tracks, held


def short_shots(rows):
    """Cuts away from a living target before the dwell floor. D-025 wants none."""
    entered = rows[0]["tick"]
    n = 0
    for a, b in zip(rows, rows[1:]):
        if a["round"] != b["round"]:
            entered = b["tick"]
        elif a["target_player_id"] != b["target_player_id"]:
            n += a["target_player_id"] in b["live"] and b["tick"] - entered < MIN_DWELL
            entered = b["tick"]
    return n


def continuity(feed, rows):
    """score_v2 on real rounds. None when the demo breaks its input contract."""
    rosters = {}
    for r in feed._ticks.select("round", "player_id", "team_name").unique().iter_rows(named=True):
        rosters.setdefault(r["round"], {})[r["player_id"]] = r["team_name"]
    rows = [dict(r, teams=rosters.get(r["round"], {})) for r in rows if not r.get("empty_boundary")]
    at = {r["tick"]: r for r in rows}
    events = []
    for e in feed._events.sort("tick", maintain_order=True).iter_rows(named=True):
        row = at.get(e["tick"] // 32 * 32)
        if row is None or e["event_name"] == "player_death" and e["attacker_name"] in (None, e["user_name"]):
            continue
        events.append(dict(e, round=row["round"]))
    try:
        return score_v2(events, rows)
    except ValueError as error:
        return str(error)


def run(directory, bench=None):
    feed, tracks, held = drive(directory)
    for arm in ("H0", "H10"):
        path = bench and bench / directory.name / (arm + ".jsonl")
        if path and path.exists():
            extra = [json.loads(line) for line in path.open(encoding="utf8")]
            tracks[arm] = [dict(frame, target_player_id=r["target_player_id"])
                           for frame, r in zip(tracks["Rule"], extra, strict=True)]
    events = load_events(directory)
    arms = {}
    for name, rows in tracks.items():
        arms[name] = dict(score(events, rows), short_shots=short_shots(rows), v2=continuity(feed, rows))
        # The same choices reaching the screen one step late.
        late = [dict(r, target_player_id=q["target_player_id"]) for q, r in zip([rows[0], *rows], rows)]
        arms[name]["peak_half_second_late"] = score(events, late)["peak"]
    return dict(match=directory.name, held_gaps=held, arms=arms,
                inputs={n: digest(directory / n) for n in ("ticks.parquet", "events.parquet")})


def total(results):
    out = {}
    for name in results[0]["arms"]:
        rows = [r["arms"].get(name) for r in results]
        if None in rows:
            continue
        sums = Counter()
        for row in rows:
            sums.update({k: v for k, v in row.items() if type(v) is int})
        v2 = Counter()
        for r in results:  # continuity needs every arm scorable on the same matches
            if all(isinstance(a["v2"], dict) for a in r["arms"].values()):
                v2["matches"] += 1
                v2.update({k: v for k, v in r["arms"][name]["v2"].items() if type(v) is int})
        out[name] = dict(sums, v2=dict(v2))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--bench", type=Path, help="Parent of stream_benchmark output directories")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("derived", type=Path, nargs="+")
    a = ap.parse_args()
    with ProcessPoolExecutor(a.jobs) as pool:
        results = list(pool.map(run, a.derived, [a.bench] * len(a.derived)))
    report = dict(matches=results, total=total(results))
    a.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf8")
    for name, t in report["total"].items():
        print(name, {k: v for k, v in t.items() if k != "trace_sha256"})


if __name__ == "__main__":
    main()
