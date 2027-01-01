"""Aggregate finished stream_benchmark runs for the frozen cross-map selection."""
import argparse
import json
from pathlib import Path
import sys

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.judge.event_window import load_events, pov_at

ARMS = ("Rule", "H0", "H5", "H10", "H20")


def flags(events, path):
    rows = [json.loads(line) for line in path.open(encoding="utf8")]
    pov = {r["tick"]: r["target_player_id"] for r in rows}
    ticks = sorted(pov)
    return [pov_at(pov, ticks, e.tick) in e.party for e in events]


def main(args):
    picked = [r for r in json.loads(args.selection.read_text(encoding="utf8"))["rows"] if r["role"] == "selected"]
    official = pl.concat([pl.read_parquet(f, columns=["file_name", "kills"]) for f in sorted(args.meta.glob("*.parquet"))],
                         how="vertical_relaxed").unique("file_name")
    out = []
    for r in picked:
        name = Path(r["file_name"]).stem
        run = json.loads((args.bench / name / "summary.json").read_text())
        meta = json.loads((args.derived / name / "parse_meta.json").read_text())
        events = load_events(args.derived / name)
        known = {(k["tick"], k["victim_name"]) for k in
                 official.filter(pl.col("file_name") == r["file_name"])["kills"][0].to_list()}
        keep = [(e.tick, e.victim) in known and e.killer not in ("", "None", e.victim) for e in events]
        hit = {a: flags(events, args.bench / name / (a + ".jsonl")) for a in ARMS}
        assert all(sum(hit[a]) == run["metrics"][a]["peak"] for a in ARMS)
        out.append(dict(match=name, map=r["map_name"], stars=r["stars"], file=r["file_name"],
                        sha256=meta["raw_demo"]["sha256"], held=run.get("held_gap_ticks", []),
                        empty=run["empty_boundary_ticks"], kills=len(events),
                        arms={a: [run["metrics"][a][k] for k in ("peak", "full_action", "miss", "within_round_switches")]
                              for a in ARMS},
                        h10_vs={b: [sum(x and not y for x, y in zip(hit["H10"], hit[b])),
                                    sum(y and not x for x, y in zip(hit["H10"], hit[b]))] for b in ("Rule", "H0")},
                        h10_same_as_h20=run["metrics"]["H10"]["trace_sha256"] == run["metrics"]["H20"]["trace_sha256"],
                        official_kills=sum(keep),
                        official_peak={a: sum(x and k for x, k in zip(hit[a], keep)) for a in ARMS}))
    total = {}
    for group in ("de_dust2", "de_inferno", "de_nuke", "all"):
        rows = [o for o in out if group in (o["map"], "all")]
        total[group] = dict(kills=sum(o["kills"] for o in rows), official_kills=sum(o["official_kills"] for o in rows),
                            arms={a: [sum(o["arms"][a][i] for o in rows) for i in range(4)] for a in ARMS},
                            h10_vs={b: [sum(o["h10_vs"][b][i] for o in rows) for i in (0, 1)] for b in ("Rule", "H0")},
                            official_peak={a: sum(o["official_peak"][a] for o in rows) for a in ARMS})
    args.out.write_text(json.dumps(dict(matches=out, totals=total), indent=1, ensure_ascii=False) + "\n", encoding="utf8")
    for o in out:
        print(o["match"], o["kills"], {a: v[:2] for a, v in o["arms"].items()}, o["h10_vs"], o["h10_same_as_h20"],
              o["official_kills"], o["official_peak"])
    for g, t in total.items():
        print(g, t, {a: round(v[0] / t["kills"] * 100, 1) for a, v in t["arms"].items()},
              {a: round(v[1] / t["kills"] * 100, 1) for a, v in t["arms"].items()})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("selection", "meta", "derived", "bench", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    main(parser.parse_args())
