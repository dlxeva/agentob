"""Build single-view automatic directing on the existing verified 2D player."""
from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
import subprocess
import sys

from build_comparison import digest, prepare_page
from director_results import load_results

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent


def human_reference(path: Path, players: list[dict]) -> dict:
    """Discrete official HUD observations, never a full-match quality score."""
    with path.open() as handle:
        rows = [r for r in csv.DictReader(handle) if r["event_type"] == "first_blood"]
    if len(rows) != 6 or sorted(int(r["round"]) for r in rows) != list(range(1, 7)):
        raise ValueError("Unexpected official first-blood reference scope")
    names = {p["name"].casefold() for p in players}
    offsets = {}
    for tag, offset in (("t3", 3), ("t2", 2), ("t1", 1)):
        readable = [r for r in rows if r[f"official_pov_t-{offset}"].casefold() in names]
        hits = sum(r[f"official_pov_t-{offset}"].casefold() in {r["killer"].casefold(), r["victim"].casefold()} for r in readable)
        offsets[tag] = {"hits": hits, "readable": len(readable), "unclear": len(rows) - len(readable)}
    return {"scope": "same-match R1-R6 six first-blood discrete official POV samples", "offsets": offsets,
            "full_match_miss": None, "full_match_ping_pong": None, "human_quality_score": None,
            "source": {"path": str(path.resolve()), "sha256": digest(path)}}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=ROOT / "data/derived/player-comparison-v1")
    parser.add_argument("--out", type=Path, default=HERE)
    parser.add_argument("--human-reference", type=Path, help="Official reference CSV for this exact demo only")
    parser.add_argument("--without-human-reference", action="store_true", help="Do not attach the Liquid–NRG reference")
    args = parser.parse_args()
    comparison = args.input / "comparison.json"
    world = args.input / "comparison-world.json"
    data = prepare_page(json.loads(comparison.read_text()), json.loads(world.read_text()))
    results = load_results(data)
    reference_path = args.human_reference
    liquid_sha = "d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f"
    if reference_path is None and not args.without_human_reference and data["meta"]["source_sha"] == liquid_sha:
        reference_path = ROOT / "docs/vod-eval-r1r6/deliverable_A_events.csv"
    if reference_path is not None and data["meta"]["source_sha"] != liquid_sha:
        raise ValueError("Current official-reference adapter is Liquid–NRG only")
    results["human_reference"] = human_reference(reference_path, data["meta"]["players"]) if reference_path else None
    # These are separate selectable policies, never a comparison of unlike menus.
    data["meta"]["comparison_available"] = (args.out / "comparison.html").is_file()
    data = {"meta": data["meta"], "rounds": data["rounds"], "results": results,
            "tracks": {key: data["tracks"][key] for key in ("rule", "fixed_engine")}}
    data["tracks"]["rule"]["label"] = "规则导播"
    data["tracks"]["fixed_engine"]["label"] = "模型导播（实验）"
    template = HERE / "director.template.html"
    clock = HERE / "playback_clock.js"
    html = template.read_text().replace("__DIRECTOR_DATA__", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))
    html = html.replace("__PLAYBACK_CLOCK__", clock.read_text())
    args.out.mkdir(parents=True, exist_ok=True)
    child = args.out / "director-player.html"
    subprocess.run([sys.executable, str(HERE / "build.py"), "--demo", f"match={world.resolve()}", "-o", str(child)],
                   cwd=ROOT, env={**os.environ, "PYTHONPATH": str(ROOT / "src")}, check=True)
    parent = args.out / "director.html"
    parent.write_text(html)
    files = [comparison, world, template, clock, Path(__file__), HERE / "director_results.py", HERE / "build_comparison.py", HERE / "index.template.html", HERE / "build.py", parent, child]
    files.extend(Path(item["path"]) for item in results["sources"])
    if reference_path:
        files.append(reference_path)
    receipt = {"schema_version": 1, "kind": "single_view_2d_director_build", "source_sha": data["meta"]["source_sha"],
               "rounds": len(data["rounds"]), "default_track": "rule", "native_cs2": "not_run",
               "decision_source": "precomputed independent policy logs; no re-ranking during browser playback",
               "files": {str(p.resolve()): digest(p) for p in files}}
    (args.out / "director-build-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(f"wrote {parent}; auto-advance over {len(data['rounds'])} rounds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
