#!/usr/bin/env python3
"""Build event contact sheets: one image per event, N offset tiles.
Tile = full frame (downscaled) + bottom HUD band (native-ish) + label bar.
Usage: make_sheets.py <events.json spec>"""
import json, os, subprocess, sys
from PIL import Image, ImageDraw, ImageFont

ROOT = "/Users/hu/.hermes/cache/scratch/agentob-vod"
CLIP = "/Volumes/ORICO/Media/agentob-vod/map2_r1r6_1080.mp4"
OFF = 10800.0            # clip PTS base
A = 10912.95             # vod = tick/64 + A
TILE_W, TILE_H = 640, 360
FRAME_H, BAND_H, LABEL_H = 300, 42, 18
COLS, ROWS = 2, 3

def vod(tick): return A + tick / 64.0

def grab(vod_time, path):
    ss = max(0.0, vod_time - OFF)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{ss:.3f}",
                    "-i", CLIP, "-frames:v", "1", "-q:v", "2", "-y", path], check=True)

def tile(vod_time, label, tmp):
    f = f"{tmp}/f.png"
    grab(vod_time, f)
    im = Image.open(f).convert("RGB")
    top = im.resize((TILE_W, FRAME_H), Image.LANCZOS)
    band = im.crop((0, 950, 1920, 1080)).resize((TILE_W, BAND_H), Image.LANCZOS)
    t = Image.new("RGB", (TILE_W, TILE_H), (0, 0, 0))
    t.paste(top, (0, LABEL_H))
    t.paste(band, (0, LABEL_H + FRAME_H))
    d = ImageDraw.Draw(t)
    try: font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 15)
    except Exception: font = ImageFont.load_default()
    d.text((4, 1), label, fill=(255, 235, 120), font=font)
    return t

def sheet(name, items, tmp):
    """items: list of (vod_time, label)"""
    W, H = TILE_W * COLS, TILE_H * ROWS
    s = Image.new("RGB", (W, H), (20, 20, 20))
    for i, (vt, lab) in enumerate(items[:COLS * ROWS]):
        t = tile(vt, lab, tmp)
        s.paste(t, ((i % COLS) * TILE_W, (i // COLS) * TILE_H))
    out = f"{ROOT}/sheets/{name}.jpg"
    os.makedirs(f"{ROOT}/sheets", exist_ok=True)
    s.save(out, quality=92)
    print(out)
    return out

if __name__ == "__main__":
    spec = json.load(open(sys.argv[1]))
    tmp = f"{ROOT}/tmpwork"; os.makedirs(tmp, exist_ok=True)
    for ev in spec:
        items = [(vod(ev["tick"] + off * 64), f'{ev["id"]}  T{off:+d}s  vod={vod(ev["tick"]+off*64):.1f}') for off in ev["offsets"]]
        sheet(ev["id"], items, tmp)
