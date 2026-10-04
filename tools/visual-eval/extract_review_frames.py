#!/usr/bin/env python3
"""Export sparse review frames and contact sheets without assigning visual ratings.

Uses existing local ffmpeg/ffprobe and Pillow. Original clips and annotations are
read-only. Frame selection is the first decoded video frame whose clip PTS is at
or after each requested time; both requested and actual times are recorded.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left
import hashlib
import json
from pathlib import Path
import shutil
import subprocess

from PIL import Image, ImageDraw, ImageFont, ImageOps

TIMES = (0.5, 2.0, 3.0, 4.0, 4.5, 5.0, 5.5, 6.0, 7.0, 8.0, 10.0, 12.0)
DEFAULT_MANIFEST = Path("/Volumes/ORICO/Media/agentob-vod/visual-eval-reference-v0/manifest.json")
CELL = (640, 360)
GRID = (4, 3)
BOUNDARY = (
    "Sparse still frames support an initial review only. They cannot establish "
    "continuous visibility, first visibility, shot timing, switch quality, or "
    "empty-wait duration between samples. Official broadcast reference only; "
    "rule/learned alternative POVs are not rendered. No visual ratings assigned."
)


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for block in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def decoded_frames(clip: Path) -> list[dict]:
    payload = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0", "-show_frames",
        "-show_entries", "frame=best_effort_timestamp_time,width,height",
        "-of", "json", str(clip),
    ], text=True))
    frames = payload["frames"]
    if not frames or any("best_effort_timestamp_time" not in f for f in frames):
        raise ValueError(f"Missing decoded frame timestamps: {clip}")
    timestamps = [float(f["best_effort_timestamp_time"]) for f in frames]
    if timestamps != sorted(timestamps):
        raise ValueError(f"Unsorted video frame timestamps: {clip}")
    return frames


def make_sheet(frames: list[dict], output: Path) -> None:
    sheet = Image.new("RGB", (CELL[0] * GRID[0], CELL[1] * GRID[1]), "black")
    font = ImageFont.load_default(size=18)
    for index, frame in enumerate(frames):
        with Image.open(frame["path"]) as image:
            cell = ImageOps.pad(image.convert("RGB"), CELL, method=Image.Resampling.LANCZOS)
        draw = ImageDraw.Draw(cell)
        draw.rectangle((0, 0, CELL[0], 47), fill="black")
        requested = frame["requested_clip_time_s"]
        relative = frame["requested_event_relative_s"]
        actual = frame["actual_clip_pts_s"]
        draw.text((8, 3), f"clip {requested:g}s | event {relative:+g}s", font=font, fill="white")
        draw.text((8, 25), f"decoded PTS {actual:.6f}s", font=font, fill="#cbd5e1")
        sheet.paste(cell, ((index % GRID[0]) * CELL[0], (index // GRID[0]) * CELL[1]))
    sheet.save(output, "JPEG", quality=92, subsampling=0)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--out", type=Path, help="Fresh output directory; defaults to manifest-parent/frames")
    args = parser.parse_args()
    if not Path("/Volumes/ORICO").is_mount():
        raise ValueError("ORICO must be mounted before exporting media")
    for executable in ("ffmpeg", "ffprobe"):
        if shutil.which(executable) is None:
            raise ValueError(f"Existing {executable} executable is required")
    manifest_path = args.manifest.resolve()
    original_manifest_bytes = manifest_path.read_bytes()
    source = json.loads(original_manifest_bytes)
    cases = source["cases"]
    if len(cases) != 12 or len({c["case_id"] for c in cases}) != 12:
        raise ValueError("Expected exactly 12 unique reference cases")
    output = (args.out or manifest_path.parent / "frames").resolve()
    if output.exists():
        raise ValueError(f"Output already exists; preserve it and use a fresh --out: {output}")
    prepared = []
    for case in cases:
        case_id = case["case_id"]
        if Path(case_id).name != case_id or case_id in (".", ".."):
            raise ValueError(f"Unsafe case ID: {case_id}")
        clip = (manifest_path.parent / case["clip_file"]).resolve()
        if clip.parent != manifest_path.parent:
            raise ValueError(f"Clip must be within the input directory: {clip}")
        digest = sha256(clip)
        if digest != case["sha256"]:
            raise ValueError(f"Source clip SHA-256 differs from manifest: {clip}")
        decoded = decoded_frames(clip)
        timestamps = [float(f["best_effort_timestamp_time"]) for f in decoded]
        selected = [bisect_left(timestamps, requested) for requested in TIMES]
        if any(i >= len(decoded) for i in selected) or len(set(selected)) != len(TIMES):
            raise ValueError(f"Cannot select 12 distinct requested frames: {clip}")
        size = (case["width"], case["height"])
        if any((decoded[i]["width"], decoded[i]["height"]) != size for i in selected):
            raise ValueError(f"Source frame dimensions differ from manifest: {clip}")
        prepared.append((case, clip, digest, decoded, selected))
    output.mkdir(parents=True)
    result_cases = []
    for case, clip, digest, decoded, selected in prepared:
        case_dir = output / case["case_id"]
        case_dir.mkdir()
        expression = "+".join(f"eq(n\\,{i})" for i in selected)
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-noautorotate",
            "-i", str(clip), "-map", "0:v:0", "-vf", f"select={expression}",
            "-frames:v", str(len(TIMES)), "-fps_mode", "vfr", "-q:v", "2",
            "-threads", "2", "-n", str(case_dir / "frame_%02d.jpg"),
        ], check=True)
        paths = sorted(case_dir.glob("frame_*.jpg"))
        if len(paths) != len(TIMES):
            raise ValueError(f"Expected 12 exported frames: {case_dir}")
        anchor = float(case["event_anchor_in_output_s"])
        rows = []
        for ordinal, (path, requested, frame_index) in enumerate(zip(paths, TIMES, selected), start=1):
            actual = float(decoded[frame_index]["best_effort_timestamp_time"])
            with Image.open(path) as image:
                image.verify()
                width, height = image.size
            if (width, height) != (case["width"], case["height"]):
                raise ValueError(f"Export changed original frame dimensions: {path}")
            rows.append({
                "ordinal": ordinal, "path": str(path), "sha256": sha256(path),
                "requested_clip_time_s": requested, "actual_clip_pts_s": actual,
                "request_to_frame_offset_s": actual - requested,
                "requested_event_relative_s": requested - anchor,
                "actual_event_relative_s": actual - anchor,
                "source_decoded_frame_index": frame_index,
                "width": width, "height": height,
            })
        contact_path = case_dir / "contact_4x3.jpg"
        make_sheet(rows, contact_path)
        with Image.open(contact_path) as contact:
            contact.verify()
            contact_size = contact.size
        if contact_size != (2560, 1080):
            raise ValueError(f"Unexpected contact sheet dimensions: {contact_path}")
        if sha256(clip) != digest:
            raise ValueError(f"Input clip changed during export: {clip}")
        result_cases.append({
            "case_id": case["case_id"], "clip_path": str(clip), "clip_sha256": digest,
            "event_anchor_in_clip_s": anchor,
            "calibration_uncertainty_s": case.get("calibration_uncertainty_s"),
            "frames": rows,
            "contact_sheet": {
                "path": str(contact_path), "sha256": sha256(contact_path),
                "width": contact_size[0], "height": contact_size[1],
                "columns": GRID[0], "rows": GRID[1], "cell_width": CELL[0],
                "cell_height": CELL[1], "frame_ordinals": list(range(1, 13)),
                "time_labels": "requested clip time, event-relative time, actual decoded PTS",
            },
        })
        print(f"exported {case['case_id']}: 12 native frames + 1 contact sheet", flush=True)
    if manifest_path.read_bytes() != original_manifest_bytes:
        raise ValueError("Input manifest changed during export")
    frame_count = sum(len(c["frames"]) for c in result_cases)
    if frame_count != 144 or len(list(output.glob("*/contact_4x3.jpg"))) != 12:
        raise ValueError("Expected exactly 144 original frames and 12 contact sheets")
    result = {
        "kind": "visual_eval_sparse_review_frames", "status": "mechanical_export_verified",
        "boundary": BOUNDARY, "visual_ratings_assigned": False,
        "continuous_visibility_established": False,
        "source_manifest": str(manifest_path),
        "source_manifest_sha256": hashlib.sha256(original_manifest_bytes).hexdigest(),
        "tool_path": str(Path(__file__).resolve()), "tool_sha256": sha256(Path(__file__)),
        "requested_clip_times_s": list(TIMES),
        "selection_method": "first decoded frame with best_effort_timestamp_time >= requested clip time",
        "case_count": len(result_cases), "frame_count": frame_count, "contact_sheet_count": 12,
        "cases": result_cases,
    }
    (output / "manifest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print(f"verified 12 cases / 144 native JPEG frames / 12 contact sheets: {output}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
