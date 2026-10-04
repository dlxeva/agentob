"""Build a local dual-view player from the verified comparison export."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def prepare_page(comparison: dict, world: dict) -> dict:
    """Reject mismatched exports or unsupported replay windows before building."""
    if comparison["meta"]["source_sha"] != world["meta"]["demoSha"]:
        raise ValueError("comparison/world demo SHA mismatch")
    if comparison["meta"]["players"] != world["players"]:
        raise ValueError("comparison/world player mapping mismatch")
    if comparison["meta"]["tick_rate"] != world["meta"]["tickRate"]:
        raise ValueError("comparison/world tick rate mismatch")
    tracks = comparison["tracks"]
    if set(tracks) != set(world["directorTracks"]):
        raise ValueError("comparison/world track mismatch")
    for key, track in tracks.items():
        if track != world["directorTracks"][key]:
            raise ValueError(f"comparison/world track differs: {key}")
    low, high = comparison["meta"]["first_tick"], comparison["meta"]["last_tick"]
    frame_ticks: dict[int, list[int]] = {}
    for number, frame in world["frames"]:
        frame_ticks.setdefault(number, []).append(frame[0])
    rounds = []
    for number, ticks in sorted(frame_ticks.items()):
        start, end = max(low, min(ticks)), min(high, max(ticks))
        if start <= end:
            rounds.append({"round": number, "start_tick": start, "end_tick": end})
    if not rounds or len({r["round"] for r in rounds}) != len(rounds):
        raise ValueError("invalid replay round coverage")
    by_round = {r["round"]: r for r in rounds}
    for case in comparison["cases"]:
        r = by_round[case["round"]]
        if not r["start_tick"] <= case["start_tick"] <= case["anchor_tick"] <= case["end_tick"] <= r["end_tick"]:
            raise ValueError(f"case outside replay frames: {case['id']}")
        if case["comparison"] not in comparison["comparisons"]:
            raise ValueError("unknown case comparison")
    for pair in comparison["comparisons"].values():
        if pair["left"] not in tracks or pair["right"] not in tracks:
            raise ValueError("unknown comparison track")
    for kinds in comparison["navigation"].values():
        for anchors in kinds.values():
            for anchor in anchors:
                r = by_round[anchor["round"]]
                if not r["start_tick"] <= anchor["tick"] <= r["end_tick"]:
                    raise ValueError("navigation anchor outside replay frames")
    return {**comparison, "rounds": rounds}


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data/derived/player-comparison-v0")
    parser.add_argument("--out", type=Path, default=HERE)
    parser.add_argument("--review", type=Path, help="Optional AI review JSON; source SHA and case IDs must match")
    args = parser.parse_args()
    comparison_path = args.input / "comparison.json"
    world_path = args.input / "comparison-world.json"
    page = prepare_page(json.loads(comparison_path.read_text()), json.loads(world_path.read_text()))
    if args.review:
        review = json.loads(args.review.read_text())
        if review["source_sha"] != page["meta"]["source_sha"]:
            raise ValueError("AI review demo SHA mismatch")
        cases = {c["id"]: c for c in page["cases"]}
        for item in review["cases"]:
            cases[item["id"]]["ai_review"] = item["ai_review"]
            if item.get("display_label"):
                cases[item["id"]]["selection_label"] = cases[item["id"]]["label"]
                cases[item["id"]]["label"] = item["display_label"]
    template = HERE / "comparison.template.html"
    html = template.read_text().replace("__COMPARISON__", json.dumps(page, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))
    args.out.mkdir(parents=True, exist_ok=True)
    child = args.out / "comparison-player.html"
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
    subprocess.run([sys.executable, str(HERE / "build.py"), "--demo", f"liquid-nrg={world_path.resolve()}", "-o", str(child)], env=env, cwd=ROOT, check=True)
    parent = args.out / "comparison.html"
    parent.write_text(html)
    files = [comparison_path, world_path, template, HERE / "index.template.html", HERE / "build.py", Path(__file__), parent, child]
    if args.review:
        files.append(args.review)
    receipt = {"schema_version": 1, "kind": "local_2d_comparison_build", "source_sha": page["meta"]["source_sha"], "rounds": len(page["rounds"]), "cases": len(page["cases"]), "files": {str(p.resolve()): digest(p) for p in files}, "native_fps": "not_run", "human_review": "blank"}
    (args.input / "build-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(f"wrote {parent}; {receipt['rounds']} rounds, {receipt['cases']} cases")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
