"""Audit observed POV changes in a local probe log, without printing identities."""
import argparse
import json
from pathlib import Path


def audit(lines, expected, map_name):
    counts = dict(messages=0, simulated=0, matching_roster=0, observed=0,
                  changes=0, longest_sequence_changes=0)
    previous = None
    seen = set()
    sequence = 0
    for line in lines:
        if not line.strip():
            continue
        record = json.loads(line)
        data = record["payload"]
        counts["messages"] += 1
        current = None
        if "agentob_sim" in data:
            counts["simulated"] += 1
        elif (data.get("map") or {}).get("name") == map_name:
            roster = data.get("allplayers") or {}
            if expected and set(roster) == expected:
                counts["matching_roster"] += 1
                sid = str((data.get("player") or {}).get("steamid"))
                if sid in expected:
                    current = sid
                    seen.add(sid)
                    counts["observed"] += 1
        now = record["received_monotonic"]
        if previous and current and 0 <= now - previous[1] <= 3:
            if previous[0] != current:
                counts["changes"] += 1
                sequence += 1
                counts["longest_sequence_changes"] = max(counts["longest_sequence_changes"], sequence)
        else:
            sequence = 0
        previous = (current, now) if current else None
    return dict(counts, distinct_observed=len(seen))


if __name__ == "__main__":
    import polars as pl
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("--derived", type=Path, required=True)
    args = parser.parse_args()
    meta = json.loads((args.derived / "parse_meta.json").read_text(encoding="utf-8"))
    ticks = pl.read_parquet(args.derived / "ticks.parquet", columns=["steamid"])
    ids = set(map(str, ticks["steamid"].drop_nulls().unique()))
    with args.log.open(encoding="utf-8") as stream:
        print(json.dumps(audit(stream, ids, meta.get("map_name") or meta["header"]["map_name"])))
