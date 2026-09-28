"""Create synthetic exposures to exercise the map-prior CLI. No real CS claims."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from agentob.map_event_prior import make_sample, main as experiment_main


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    source = args.out_dir / "synthetic_samples.jsonl"
    report = args.out_dir / "synthetic_report.json"
    if source.exists() or report.exists():
        parser.error("choose a fresh output directory")
    samples = []
    for i in range(4):
        name = f"synthetic-match-{i}"
        context = {"match_id": name, "series_id": f"synthetic-series-{i}",
                   "demo_sha256": hashlib.sha256(name.encode()).hexdigest(),
                   "map": "synthetic_map", "map_revision": "synthetic-v1",
                   "zone_schema": "synthetic-zones-v1", "source_kind": "synthetic",
                   "played_at": f"2026-01-{i + 1:02d}T00:00:00Z",
                   "split": "train" if i < 3 else "validation"}
        snapshot = {"round": 1, "tick": 320, "round_elapsed_s": 5.0, "phase": "live",
                    "players": [
                        {"id": "T", "team": "T", "alive": True, "x": 0, "y": 0, "z": 0,
                         "zone_id": "sniper", "weapon_class": "sniper"},
                        {"id": "CT_near", "team": "CT", "alive": True, "x": 100, "y": 0, "z": 0,
                         "zone_id": "shelter", "weapon_class": "rifle"},
                        {"id": "CT_far", "team": "CT", "alive": True, "x": 3000, "y": 0, "z": 0,
                         "zone_id": "crossing", "weapon_class": "rifle"},
                    ]}
        events = [{"round": 1, "tick": 400, "type": "player_death",
                   "attacker_id": "T", "victim_id": "CT_far"}]
        samples.append(make_sample(context, snapshot, events, target="kill", horizon_s=3,
                                   tick_rate=64, observed_until_tick=640, round_end_tick=640,
                                   events_complete=True))
    with source.open("x", encoding="utf-8") as handle:
        handle.write("\n".join(json.dumps(row) for row in samples) + "\n")
    return experiment_main(["--samples", str(source), "--out", str(report)])


if __name__ == "__main__":
    raise SystemExit(main())
