"""Verify a completed demo run against its independent GSI packet log."""
import argparse
from collections import Counter
import json
from pathlib import Path
import statistics


def verify(directory):
    counts = Counter()
    rounds = set()
    clocks = Counter()
    tick = packet = 0
    pending = None
    delays = []
    gaps = []
    first = None
    with (directory / "live.jsonl").open(encoding="utf8") as records, (directory / "gsi.jsonl").open(encoding="utf8") as stream:
        for line in records:
            row = json.loads(line)
            if row["tick"] <= tick or row["packet"] <= packet:
                raise ValueError("Non-increasing tick or packet number")
            if tick:
                gaps.append(row["tick"] - tick)
            else:
                first = row["tick"]
            tick = row["tick"]
            while packet < row["packet"]:
                data = json.loads(next(stream))
                packet += 1
            payload = data["payload"]
            pov = payload["player"]
            if ("agentob_sim" in payload or payload["map"]["name"] != "de_mirage"
                    or pov["name"] != row["observed_name"] or pov["steamid"] not in payload["allplayers"]):
                raise ValueError(f"Unexpected GSI at packet {packet}")
            if row.get("release_cutoff_tick", tick) > tick:
                raise ValueError("Future cutoff")
            status = row["status"]
            counts[status] += 1
            rounds.add(row["round_number"])
            clocks[row["clock_source"]] += 1
            if status == "proposal_requires_manual_execution":
                if pending or row["target_steamid"] == pov["steamid"]:
                    raise ValueError("Invalid or overlapping request")
                pending = row["target_steamid"], tick
            elif status == "confirmed_at_clock_sample":
                if not pending or pending[0] != pov["steamid"]:
                    raise ValueError("Target does not match independently logged POV")
                delays.append((tick - pending[1]) / 64)
                pending = None
            elif status in ("target_lost_reset", "confirmation_timeout", "manual_takeover_reset"):
                pending = None
            elif status == "keep_observed_camera":
                if pending or row["target_steamid"] != pov["steamid"]:
                    raise ValueError("Invalid KEEP")
            elif status != "awaiting_confirmation" or not pending:
                raise ValueError(f"Unexpected state {status}")
    return dict(first_tick=first, last_tick=tick, rounds=sorted(rounds), samples=sum(counts.values()),
                statuses=dict(counts), clocks=dict(clocks), pending=pending is not None,
                max_sample_gap_ticks=max(gaps, default=None),
                median_confirmation_demo_seconds=statistics.median(delays) if delays else None)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    print(json.dumps(verify(parser.parse_args().directory), indent=2))
