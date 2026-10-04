#!/usr/bin/env python3
"""Prepare local official-VOD reference clips; this does not render model POVs."""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import subprocess
from pathlib import Path

TICK_RATE = 64.0
VOD_OFFSET = 10912.95
SOURCE_VOD_START = 10800.0


def probe(path: Path) -> dict:
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries",
        "format=duration,start_time:stream=codec_type,width,height",
        "-of", "json", str(path)], text=True))


def select_cases(rows: list[dict]) -> list[dict]:
    """Six openings, one known empty-wait case, five other clusters."""
    selected = [r for r in rows if r["event_type"] == "first_blood"]
    selected += [r for r in rows if r["event_type"] == "proximity_false_contact"][:1]
    ticks = {r["demo_tick"] for r in selected}
    used_rounds: set[int] = set()
    for row in sorted(rows, key=lambda r: (r["demo_tick"], r["event_id"])):
        if row["event_type"] != "multi_kill_cluster":
            continue
        if row["demo_tick"] in ticks or row["round"] in used_rounds:
            continue
        selected.append(row)
        ticks.add(row["demo_tick"])
        used_rounds.add(row["round"])
        if len(selected) == 12:
            break
    if len(selected) != 12 or len({r["event_id"] for r in selected}) != 12:
        raise ValueError("Expected exactly 12 unique reference cases")
    return sorted(selected, key=lambda r: (r["demo_tick"], r["event_id"]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", type=Path, required=True)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--render", action="store_true")
    args = parser.parse_args()
    source = args.source.resolve()
    info = probe(source)
    duration = float(info["format"]["duration"])
    if abs(float(info["format"].get("start_time", 0))) > 0.05:
        raise ValueError("Source must start at PTS 0; current calibration is for the local 10800s excerpt")
    selected = select_cases([
        json.loads(line) for line in args.events.read_text().splitlines() if line.strip()
    ])
    args.out.mkdir(parents=True, exist_ok=True)
    previous_path = args.out / "manifest.json"
    if previous_path.exists():
        previous = json.loads(previous_path.read_text())
        expected_calibration = {"tick_rate": TICK_RATE, "vod_offset_s": VOD_OFFSET,
                                "source_vod_start_s": SOURCE_VOD_START,
                                "uncertainty_s": 0.4, "anchor": "kill or cluster start; not first visibility"}
        if (previous.get("source") != str(source)
                or previous.get("source_size_bytes") != source.stat().st_size
                or previous.get("source_mtime_ns") != source.stat().st_mtime_ns
                or previous.get("events_sha256") != hashlib.sha256(args.events.read_bytes()).hexdigest()
                or previous.get("calibration") != expected_calibration):
            raise ValueError("Inputs or calibration changed; use a new output directory")
    cases = []
    for row in selected:
        tick = int(row["demo_tick"])
        anchor = tick / TICK_RATE + VOD_OFFSET - SOURCE_VOD_START
        seek = anchor - 5
        length = 13.0
        if seek < 0 or seek + length > duration:
            raise ValueError(f"Case outside source clip: {row['event_id']}")
        target = args.out / f"{row['event_id']}.mp4"
        if target.exists() and not (args.out / "manifest.json").exists():
            raise ValueError(f"Unattributed existing clip: {target}")
        if args.render and not target.exists():
            subprocess.run([
                "ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
                "-ss", f"{seek:.6f}", "-i", str(source), "-t", str(length),
                "-map", "0:v:0", "-map", "0:a:0?", "-c:v", "libx264",
                "-preset", "veryfast", "-crf", "23", "-threads", "2",
                "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart",
                "-n", str(target)
            ], check=True)
        case = {
            "case_id": row["event_id"], "round": row["round"],
            "event_type": row["event_type"], "event_tick": tick,
            "participants": row.get("participants"),
            "event_anchor_in_output_s": 5.0,
            "clip_seek_in_source_s": seek, "duration_requested_s": length,
            "official_pov_readings_legacy": {
                k: v for k, v in row.items() if k.startswith("official_pov_")
            },
            "legacy_rule_pov_reference": {
                k: v for k, v in row.items() if k.startswith("rule_pov_")
            },
            "learned_pov": None,
            "evidence_type": "official_broadcast_reference_only",
            "native_pov_comparison_status": "not_rendered",
            "visual_rating": None, "failure_reason": None,
            "calibration_uncertainty_s": 0.4,
            "clip_file": target.name if target.exists() else None
        }
        if target.exists():
            clip_info = probe(target)
            actual_duration = float(clip_info["format"]["duration"])
            video = next(s for s in clip_info["streams"] if s["codec_type"] == "video")
            if abs(actual_duration - length) > 0.2 or (video["width"], video["height"]) != (1920, 1080):
                raise ValueError(f"Invalid output duration/resolution: {target}")
            case.update(actual_duration_s=actual_duration, width=video["width"],
                        height=video["height"],
                        sha256=hashlib.sha256(target.read_bytes()).hexdigest())
        cases.append(case)
        print(f"prepared {row['event_id']} ({'video' if target.exists() else 'queue only'})", flush=True)
    manifest = {
        "kind": "visual_eval_reference_pilot", "status": "awaiting_human_annotation",
        "boundary": "Official broadcast only. Rule/learned alternative POVs are not rendered. D is incomplete.",
        "source": str(source), "source_size_bytes": source.stat().st_size,
        "source_mtime_ns": source.stat().st_mtime_ns,
        "events_source": str(args.events.resolve()),
        "events_sha256": hashlib.sha256(args.events.read_bytes()).hexdigest(),
        "calibration": {"tick_rate": TICK_RATE, "vod_offset_s": VOD_OFFSET,
                        "source_vod_start_s": SOURCE_VOD_START,
                        "uncertainty_s": 0.4, "anchor": "kill or cluster start; not first visibility"},
        "cases": cases
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    annotation_path = args.out / "annotations.csv"
    if not annotation_path.exists():
        with annotation_path.open("w", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(["case_id", "evidence_type", "good_acceptable_bad_unclear",
                             "failure_reason", "first_visible_s", "first_shot_s",
                             "left_early", "empty_wait", "reviewer", "notes"])
            for case in cases:
                writer.writerow([case["case_id"], case["evidence_type"], "", "", "", "", "", "", "", ""])
    cards = []
    for case in cases:
        title = html.escape(case["case_id"])
        participants = html.escape(str(case["participants"] or ""))
        media = (f'<video controls preload="metadata" src="{html.escape(case["clip_file"])}"></video>'
                 if case["clip_file"] else "<p>待采集</p>")
        cards.append(f'<article><h2>{title}</h2><p>{participants}</p>{media}'
                     '<p>事件锚点约在第 5 秒，误差约 ±0.4 秒。只显示官方转播视角。</p></article>')
    page = ('<!doctype html><html lang="zh-CN"><meta charset="utf-8">'
            '<title>AgentOB · D 参考片段</title><style>'
            'body{background:#15171c;color:#eee;font:16px system-ui;margin:32px auto;max-width:1100px}'
            'article{padding:20px;margin:20px 0;background:#22262e;border-radius:12px}'
            'video{width:100%}p{line-height:1.6}h2{font-size:18px}'
            '</style><h1>D · 12 个参考片段</h1>'
            '<p>用于校准镜头评价。学习式 POV 尚未渲染；所有画面评价待人工填写，D 未完成。</p>'
            '<p>先看视频，再看 manifest.json。标注写入 annotations.csv，使用 good / acceptable / bad / unclear。</p>'
            + "".join(cards) + "</html>")
    (args.out / "index.html").write_text(page)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
