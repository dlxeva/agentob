"""Fixture-backed Mirage adapter smoke. Proves the chain, not watch quality."""
from __future__ import annotations

import argparse
from pathlib import Path

from agentob.map_event_prior import main as experiment_main
from agentob.map_event_prior_adapter import main as adapter_main


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, required=True)
    args = parser.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parents[1]
    manifest = root / "tests" / "fixtures" / "map_event_prior" / "manifest.json"
    samples = args.out_dir / "samples.jsonl"
    events = args.out_dir / "events.jsonl"
    report = args.out_dir / "report.json"
    if samples.exists() or events.exists() or report.exists():
        parser.error("choose a fresh output directory")
    status = adapter_main([
        "--manifest", str(manifest),
        "--out", str(samples),
        "--events-out", str(events),
        "--cadence-s", "0.5",
        "--targets", "kill",
        "--horizons", "3",
    ])
    if status != 0:
        return status
    return experiment_main([
        "--samples", str(samples),
        "--events", str(events),
        "--eval-split", "validation",
        "--min-matches", "3",
        "--out", str(report),
    ])


if __name__ == "__main__":
    raise SystemExit(main())
