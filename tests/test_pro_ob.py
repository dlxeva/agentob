"""Pro broadcast observer-label pipeline: unit tests + synthetic end-to-end run.

The end-to-end test renders a small broadcast-like video (name bar + round timer,
x264-compressed, 960x540 so HUD scaling is exercised), then runs every stage and
checks calibration error and label accuracy against the script that drew it.
"""

from __future__ import annotations

import json
import math
import shutil
import subprocess
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from agentob.pro_ob import vision
from agentob.pro_ob.calibrate import fit_from_timer
from agentob.pro_ob.demo_side import RoundWindow, map_roster_to_demo, rounds_from_events
from agentob.pro_ob.label import smooth
from agentob.pro_ob.ocr import NONE, UNKNOWN, RosterMatcher, parse_timer

ROSTER = ["Sonic", "Grim", "nitr0", "hallzerk", "jeorge", "NAF", "EliGE", "JT", "jorko", "malbsMd"]


def test_roster_matcher_rejects_invented_names():
    m = RosterMatcher(ROSTER)
    assert m.match("NAF").name == "NAF"
    assert m.match(" n1tr0 ").name == "nitr0"
    assert m.match("malbsMd 100").name == "malbsMd"
    assert m.match("EIiGE").name == "EliGE"
    assert m.match("skullz").name == UNKNOWN  # the hallucination seen in the R1–R6 eval
    assert m.match("").name == NONE


def test_parse_timer():
    assert parse_timer("1:55") == 115
    assert parse_timer("0.07") == 7
    assert parse_timer("12:99") is None
    assert parse_timer("") is None


def test_smooth_fills_flicker_but_keeps_real_cuts():
    seq = ["A"] * 5 + ["B"] + ["A"] * 5 + [UNKNOWN] + ["A"] * 3 + ["C"] * 4 + ["D"] * 4
    out = smooth(seq, min_run=2)
    assert out[:15] == ["A"] * 15
    assert out[15:19] == ["C"] * 4 and out[19:] == ["D"] * 4


def test_rounds_from_events_and_roster_map():
    ev = pl.DataFrame({"tick": [100, 1380, 5000, 5100, 6380, 9000],
                       "type": ["round_start", "round_freeze_end", "round_end",
                                "round_start", "round_freeze_end", "round_end"]})
    r = rounds_from_events(ev)
    assert [(x.round, x.freeze_end_tick, x.end_tick) for x in r] == [(1, 1380, 5000), (2, 6380, 9000)]
    mp = map_roster_to_demo(["jorko", "NAF"], ["Jorko", "NAF-FLY", "Grim"])
    assert mp == {"jorko": "Jorko", "NAF": "NAF-FLY"}


def _timer_reads(A, rounds, fps=4.0, tr=64, R=115.0, noise_frac=0.1, seed=0):
    rng = np.random.default_rng(seed)
    reads = []
    for r in rounds:
        t0 = r.freeze_end_tick / tr + A
        t1 = r.end_tick / tr + A
        v = t0 - 15.0
        while v < t1 + 5:
            el = v - t0
            if el < 0:  # freeze countdown: a different clock
                d = math.ceil(-el)
            elif v > t1:
                d = 0
            else:
                d = math.ceil(R - el)
            if rng.random() < noise_frac:
                d = int(rng.integers(0, 116))
            reads.append((v, float(d)))
            v += 1.0 / fps
    return reads


def test_calibration_recovers_offset_without_round_numbers():
    rounds = [RoundWindow(1, 1280, 1280 + 64 * 70), RoundWindow(2, 1280 + 64 * 100, 1280 + 64 * 190),
              RoundWindow(3, 1280 + 64 * 220, 1280 + 64 * 260)]
    A = 10912.37
    cal = fit_from_timer(_timer_reads(A, rounds), rounds)
    assert set(cal.per_round) == {1, 2, 3}
    for r in cal.per_round.values():
        assert abs(r - A) < 0.3
    # a stream cut between rounds 2 and 3 is absorbed per round
    reads = _timer_reads(A, rounds[:2]) + _timer_reads(A + 7.0, rounds[2:], seed=1)
    cal = fit_from_timer(reads, rounds)
    assert abs(cal.per_round[1] - A) < 0.3 and abs(cal.per_round[3] - (A + 7.0)) < 0.3


# ---------------------------------------------------------------- end to end

pytestmark_e2e = pytest.mark.skipif(not (shutil.which("ffmpeg") and (shutil.which("tesseract") or vision.available())),
                                    reason="needs ffmpeg + an OCR engine")

FONT = next((p for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                         "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
                         "/Library/Fonts/Arial Bold.ttf") if Path(p).exists()), None)


def _h264_args() -> list[str]:
    """LGPL ffmpeg builds have no libx264; use the macOS encoder there."""
    enc = subprocess.run(["ffmpeg", "-hide_banner", "-encoders"], capture_output=True, text=True).stdout
    if "libx264" in enc:
        return ["-c:v", "libx264", "-crf", "26"]
    return ["-c:v", "h264_videotoolbox", "-allow_sw", "1", "-b:v", "4M"]


def _render(tmp: Path):
    from PIL import Image, ImageDraw, ImageFont

    W, H, FPS, TR = 960, 540, 10, 64
    A = 100.37  # vod = tick/64 + A
    vod_start = 120.0
    rounds = [RoundWindow(1, 1600, 1600 + 64 * 40), RoundWindow(2, 6400, 6400 + 64 * 45),
              RoundWindow(3, 11500, 11500 + 64 * 35)]
    script = {1: [(0, "NAF"), (6.3, "nitr0"), (14.1, "EliGE"), (25.0, "jorko"), (33.2, "Grim")],
              2: [(0, "malbsMd"), (9.0, "JT"), (17.5, "Sonic"), (30.0, "hallzerk")],
              3: [(0, "jeorge"), (12.0, "Grim"), (22.0, "NAF")]}
    end_vod = rounds[-1].end_tick / TR + A + 4
    n = int((end_vod - vod_start) * FPS)
    font = ImageFont.truetype(FONT, 20) if FONT else ImageFont.load_default()
    tfont = ImageFont.truetype(FONT, 22) if FONT else ImageFont.load_default()
    clip = tmp / "clip.mp4"
    ff = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24",
                           "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", *_h264_args(),
                           "-pix_fmt", "yuv420p", "-y", str(clip)], stdin=subprocess.PIPE)
    truth = []
    yy, xx = np.mgrid[0:H, 0:W]
    rng = np.random.default_rng(0)
    for i in range(n):
        v = vod_start + i / FPS
        tick = (v - A) * TR
        base = ((xx * 0.2 + yy * 0.1 + i * 3) % 255).astype(np.uint8)
        arr = np.stack([base, (base // 2 + 40), 255 - base], -1)
        arr[100:400:7, :, :] = rng.integers(0, 255, (len(range(100, 400, 7)), W, 3), dtype=np.uint8)
        im = Image.fromarray(arr)
        d = ImageDraw.Draw(im)
        who, disp = None, None
        for r in rounds:
            if r.freeze_end_tick - 64 * 20 <= tick < r.freeze_end_tick:
                disp = math.ceil((r.freeze_end_tick - tick) / TR)
            elif r.freeze_end_tick <= tick <= r.end_tick:
                el = (tick - r.freeze_end_tick) / TR
                disp = math.ceil(115 - el)
                who = [p for s, p in script[r.round] if s <= el][-1]
        if disp is not None:
            d.rectangle([450, 0, 510, 25], fill=(20, 20, 20))
            d.text((455, 1), f"{disp // 60}:{disp % 60:02d}", fill=(240, 240, 240), font=tfont)
        if who:
            d.rectangle([380, 500, 580, 525], fill=(15, 15, 25))
            d.text((390, 501), who, fill=(250, 250, 250), font=font)
        ff.stdin.write(np.asarray(im).tobytes())
        truth.append((round(v, 3), who or NONE, tick))
    ff.stdin.close()
    ff.wait()
    # demo side
    ev_rows = []
    for r in rounds:
        ev_rows += [(r.freeze_end_tick, "round_freeze_end"), (r.end_tick, "round_end")]
    ev_rows.append((1600 + 64 * 8, "player_death"))  # nitr0 dies at 8 s in R1
    pd = tmp / "parsed"
    pd.mkdir()
    pl.DataFrame({"tick": [e[0] for e in ev_rows], "type": [e[1] for e in ev_rows],
                  "user_name": [("nitr0" if e[1] == "player_death" else None) for e in ev_rows]}
                 ).write_parquet(pd / "events.parquet")
    ticks = list(range(0, rounds[-1].end_tick + 64, 8))
    rows = {"tick": [], "name": [], "is_alive": []}
    for t in ticks:
        for p in ROSTER:
            rows["tick"].append(t)
            rows["name"].append(p)
            rows["is_alive"].append(not (p == "nitr0" and 1600 + 64 * 8 <= t <= rounds[0].end_tick))
    pl.DataFrame(rows).write_parquet(pd / "ticks.parquet")
    man = {
        "match_id": "synthetic", "map": "de_test", "roster": ROSTER,
        "vod": {"platform": "file", "path": "clip.mp4", "start_s": vod_start},
        "hud": {"name": "synthetic-1080", "name_boxes": [[760, 1000, 400, 50]], "timer_box": [900, 0, 120, 50],
                "name_scale": 3, "timer_scale": 3},
        "demo": {"parsed_dir": "parsed"},
        "calibration": {"mode": "auto"},
        "sample_fps": 4,
    }
    (tmp / "m.json").write_text(json.dumps(man))
    return A, truth


@pytestmark_e2e
def test_end_to_end_synthetic(tmp_path):
    from agentob.pro_ob.__main__ import main

    A, truth = _render(tmp_path)
    out = tmp_path / "out"
    assert main(["run", str(tmp_path / "m.json"), "--out", str(out), "--workers", "4"]) == 0
    d = out / "synthetic"
    cal = json.loads((d / "calibration.json").read_text())
    assert abs(cal["global_offset_s"] - A) < 0.3, cal
    assert len(cal["per_round_offset_s"]) == 3
    s = pl.read_parquet(d / "samples.parquet")
    tv = np.array([t[0] for t in truth])
    live = s.filter(pl.col("phase") == "live")
    ok = tot = 0
    for v, p in zip(live["vod_s"], live["pov_player"]):
        j = int(np.argmin(np.abs(tv - v)))
        exp = truth[j][1]
        # ignore samples within 0.3 s of a cut (frame grid vs cut instant)
        near_cut = any(truth[k][1] != exp for k in range(max(0, j - 3), min(len(truth), j + 4)))
        if near_cut:
            continue
        tot += 1
        ok += p == exp
    assert tot > 300 and ok / tot > 0.97, (ok, tot)
    q = json.loads((d / "qa.json").read_text())
    # nitr0 stays on screen ~3 s past death + grace in R1: the metric must catch it
    assert 0.01 < q["pov_dead_beyond_grace_frac"] < 0.06, q
    seg = pl.read_parquet(d / "segments.parquet")
    named = seg.filter(~pl.col("pov_player").is_in([NONE, UNKNOWN]))
    assert named.height >= 12  # 12 scripted shots


def test_sidx_fragment_ranges():
    import struct

    from agentob.pro_ob.video import _sidx_fragments

    def box(kind: bytes, body: bytes) -> bytes:
        return struct.pack(">I4s", 8 + len(body), kind) + body

    init = box(b"ftyp", b"x" * 8) + box(b"moov", b"y" * 20)
    refs = struct.pack(">III", 100, 5000, 0) + struct.pack(">III", 200, 4000, 0)
    sidx = box(b"sidx", struct.pack(">IIIIIHH", 0, 1, 1000, 0, 0, 0, 2) + refs)
    n, frags = _sidx_fragments(init + sidx + b"rest")
    base = len(init + sidx)
    assert n == len(init)
    assert frags == [(0.0, 5.0, base, 100), (5.0, 9.0, base + 100, 200)]


@pytest.mark.skipif(not shutil.which("ffmpeg"), reason="needs ffmpeg")
def test_grab_frame_on_clip_with_nonzero_start(tmp_path):
    from PIL import Image

    from agentob.pro_ob.video import grab_frame, probe

    clip = tmp_path / "c.mp4"
    # black for 2 s, then white; the timeline starts at 9000 s like a VOD cut
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "color=black:s=320x240:d=2:r=10",
                    "-f", "lavfi", "-i", "color=white:s=320x240:d=2:r=10", "-filter_complex", "[0][1]concat=n=2",
                    *_h264_args(), "-pix_fmt", "yuv420p", "-output_ts_offset", "9000", "-y", str(clip)], check=True)
    assert abs(probe(clip).start_time - 9000) < 0.5
    assert np.asarray(Image.open(grab_frame(clip, 9001, tmp_path / "a.png"))).mean() < 60
    assert np.asarray(Image.open(grab_frame(clip, 9003, tmp_path / "b.png"))).mean() > 190
