#!/usr/bin/env python3
"""Mechanically export five targeted 4.0-6.0s review windows at 0.1s steps.

Uses native clip resolution and the first decoded frame with PTS >= requested
clip time. Each case has 21 original JPEGs, a 12-frame sheet and a 9-frame
sheet with three black cells. This tool does not assign visual ratings.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

sys.dont_write_bytecode = True
from PIL import Image
from extract_review_frames import CELL, GRID, decoded_frames, make_sheet, sha256

CASE_IDS = (
    "FB_R1_3628_nitr0", "CL2_t4172", "FB_R4_21977_EliGE",
    "FB_R5_25668_malbsMd", "FB_R6_35930_EliGE",
)
TIMES = tuple(tenth / 10 for tenth in range(40, 61))
BASE = Path("/Volumes/ORICO/Media/agentob-vod/visual-eval-reference-v0")
BOUNDARY = (
    "Mechanical 10Hz still-frame extraction of official broadcast reference only. "
    "No visual ratings assigned. Sampled stills cannot establish continuous "
    "visibility, precise first visibility, shot or switch timing between samples. "
    "Rule/learned alternate POVs remain unrendered."
)


def image_size(path: Path) -> tuple[int, int]:
    with Image.open(path) as image:
        image.verify()
        return image.size


def verify_black_cells(path: Path, occupied: int) -> None:
    with Image.open(path) as image:
        rgb = image.convert("RGB")
        for index in range(occupied, GRID[0] * GRID[1]):
            left = (index % GRID[0]) * CELL[0]
            top = (index // GRID[0]) * CELL[1]
            cell = rgb.crop((left, top, left + CELL[0], top + CELL[1]))
            if cell.getextrema() != ((0, 0), (0, 0), (0, 0)):
                raise ValueError(f"Unused contact-sheet cell is not black: {path}, cell {index}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=BASE / "manifest.json")
    parser.add_argument("--out", type=Path, default=BASE / "dense-frames-v1")
    args = parser.parse_args()
    if not Path("/Volumes/ORICO").is_mount():
        raise ValueError("ORICO must be mounted before media export")
    if any(shutil.which(name) is None for name in ("ffmpeg", "ffprobe")):
        raise ValueError("Existing ffmpeg and ffprobe are required")
    source_path = args.manifest.resolve()
    source_bytes = source_path.read_bytes()
    source = json.loads(source_bytes)
    by_id = {case["case_id"]: case for case in source["cases"]}
    if len(by_id) != len(source["cases"]) or not set(CASE_IDS).issubset(by_id):
        raise ValueError("Source manifest must contain all five unique target cases")
    output = args.out.resolve()
    if output.exists():
        raise ValueError(f"Preserve existing output and use a fresh --out: {output}")
    prepared = []
    for case_id in CASE_IDS:
        case = by_id[case_id]
        clip = (source_path.parent / case["clip_file"]).resolve()
        if clip.parent != source_path.parent:
            raise ValueError(f"Clip must be inside the input directory: {clip}")
        digest = sha256(clip)
        if digest != case["sha256"]:
            raise ValueError(f"Input clip SHA differs from source manifest: {clip}")
        decoded = decoded_frames(clip)
        timestamps = [float(frame["best_effort_timestamp_time"]) for frame in decoded]
        selected = [bisect_left(timestamps, requested) for requested in TIMES]
        if any(i >= len(decoded) for i in selected) or len(set(selected)) != 21:
            raise ValueError(f"Cannot select 21 distinct requested frames: {clip}")
        expected = (1920, 1080)
        if (case["width"], case["height"]) != expected or any(
            (decoded[i]["width"], decoded[i]["height"]) != expected for i in selected
        ):
            raise ValueError(f"Expected native 1080p input: {clip}")
        prepared.append((case, clip, digest, decoded, selected))
    output.mkdir(parents=True)
    cases = []
    for case, clip, digest, decoded, selected in prepared:
        case_dir = output / case["case_id"]
        case_dir.mkdir()
        expression = "+".join(f"eq(n\\,{index})" for index in selected)
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-noautorotate",
            "-i", str(clip), "-map", "0:v:0", "-vf", f"select={expression}",
            "-frames:v", "21", "-fps_mode", "vfr", "-q:v", "2", "-threads", "2",
            "-n", str(case_dir / "frame_%02d.jpg"),
        ], check=True)
        images = sorted(case_dir.glob("frame_*.jpg"))
        if len(images) != 21:
            raise ValueError(f"Expected exactly 21 original frames: {case_dir}")
        anchor = float(case["event_anchor_in_output_s"])
        rows = []
        for ordinal, (image, requested, index) in enumerate(zip(images, TIMES, selected), 1):
            if image_size(image) != (1920, 1080):
                raise ValueError(f"Native frame dimensions changed: {image}")
            actual = float(decoded[index]["best_effort_timestamp_time"])
            if actual < requested or (index and float(decoded[index - 1]["best_effort_timestamp_time"]) >= requested):
                raise ValueError(f"Frame selection is not first PTS >= request: {image}")
            rows.append({
                "ordinal": ordinal, "path": str(image), "sha256": sha256(image),
                "requested_clip_time_s": requested, "actual_clip_pts_s": actual,
                "request_to_frame_offset_s": actual - requested,
                "requested_event_relative_s": requested - anchor,
                "actual_event_relative_s": actual - anchor,
                "source_decoded_frame_index": index, "width": 1920, "height": 1080,
            })
        sheets = []
        for page, subset in enumerate((rows[:12], rows[12:]), 1):
            sheet = case_dir / f"contact_{page:02d}_4x3.jpg"
            make_sheet(subset, sheet)
            if image_size(sheet) != (2560, 1080):
                raise ValueError(f"Contact-sheet dimensions changed: {sheet}")
            verify_black_cells(sheet, len(subset))
            sheets.append({
                "path": str(sheet), "sha256": sha256(sheet), "page": page,
                "width": 2560, "height": 1080, "columns": 4, "rows": 3,
                "cell_width": 640, "cell_height": 360,
                "frame_ordinals": [row["ordinal"] for row in subset],
                "requested_clip_times_s": [row["requested_clip_time_s"] for row in subset],
                "actual_clip_pts_s": [row["actual_clip_pts_s"] for row in subset],
                "occupied_cell_count": len(subset), "black_cell_count": 12 - len(subset),
                "black_cell_indexes_zero_based": list(range(len(subset), 12)),
                "time_labels": "requested clip time, event-relative time, actual decoded PTS",
            })
        if sha256(clip) != digest:
            raise ValueError(f"Input clip changed during export: {clip}")
        cases.append({
            "case_id": case["case_id"], "clip_path": str(clip), "clip_sha256": digest,
            "event_anchor_in_clip_s": anchor,
            "calibration_uncertainty_s": case.get("calibration_uncertainty_s"),
            "frames": rows, "contact_sheets": sheets,
        })
        for sheet in sheets:
            print(f"READY {sheet['path']}", flush=True)
    if source_path.read_bytes() != source_bytes:
        raise ValueError("Input manifest changed during export")
    if len(list(output.glob("*/frame_*.jpg"))) != 105 or len(list(output.glob("*/contact_*.jpg"))) != 10:
        raise ValueError("Expected exactly 105 original frames and 10 contact sheets")
    result = {
        "kind": "visual_eval_targeted_dense_frames", "status": "mechanical_export_verified",
        "boundary": BOUNDARY, "visual_ratings_assigned": False,
        "continuous_visibility_established": False,
        "source_manifest": str(source_path),
        "source_manifest_sha256": hashlib.sha256(source_bytes).hexdigest(),
        "tool_path": str(Path(__file__).resolve()), "tool_sha256": sha256(Path(__file__)),
        "helper_path": str(Path(__file__).with_name("extract_review_frames.py").resolve()),
        "helper_sha256": sha256(Path(__file__).with_name("extract_review_frames.py")),
        "requested_clip_times_s": list(TIMES), "sample_interval_s": 0.1,
        "selection_method": "first decoded frame with best_effort_timestamp_time >= requested clip time",
        "case_count": 5, "frame_count": 105, "contact_sheet_count": 10,
        "black_cell_count": 15, "cases": cases,
    }
    (output / "manifest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(f"VERIFIED 5 cases / 105 native frames / 10 contact sheets: {output}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
