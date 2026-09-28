#!/usr/bin/env python3
"""Bulk observed-player (official OB POV) OCR over event sample frames.

For each event we sample offsets around the event tick, grab one frame from the
1080p VOD clip, and OCR the bottom-centre player-cam label (the observed player).
Two crop boxes are tried; results are written to official_pov_ocr.json.

Calibration: vod = tick/64 + A  (A fitted from the in-video round clock, 6 rounds)
"""
import json, os, subprocess, re, difflib

ROOT = "/Users/hu/.hermes/cache/scratch/agentob-vod"
CLIP = "/Volumes/ORICO/Media/agentob-vod/map2_r1r6_1080.mp4"
A = 10912.95
NAMES = ["Sonic", "Grim", "nitr0", "hallzerk", "jeorge", "NAF", "EliGE", "JT", "jorko", "malbsMd"]
TMP = f"{ROOT}/tmpwork"; os.makedirs(TMP, exist_ok=True)
FR = f"{ROOT}/evframes"; os.makedirs(FR, exist_ok=True)

BOXES = [("tight", (860, 1030, 160, 40), 5), ("wide", (700, 1025, 560, 55), 3)]


def vod(tick):
    return A + tick / 64.0


def grab(v, p):
    if os.path.exists(p):
        return p
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{v - 10800:.3f}",
                    "-i", CLIP, "-frames:v", "1", "-y", p], check=True)
    return p


def ocr_box(frame, ev, off, tag, box, sc, psm="7"):
    x, y, w, h = box
    q = f"{TMP}/o_{ev}_{off}_{tag}.png"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", frame, "-vf",
                    f"crop={w}:{h}:{x}:{y},scale=iw*{sc}:ih*{sc}:flags=lanczos", "-y", q], check=True)
    return subprocess.run(["tesseract", q, "stdout", "--psm", psm],
                          capture_output=True, text=True).stdout.strip().replace("\n", " ")


def match_name(txt):
    if not txt:
        return None, 0.0
    chunks = re.findall(r"[A-Za-z0-9_]{3,}", txt)
    best, bestr = None, 0.0
    for cand in chunks:
        for n in NAMES:
            r = difflib.SequenceMatcher(None, cand.lower(), n.lower()).ratio()
            if r > bestr:
                best, bestr = n, r
    return (best, round(bestr, 2)) if bestr >= 0.70 else (None, round(bestr, 2))


def read_at(ev, off, tick):
    v = vod(tick + off * 64)
    p = grab(v, f"{FR}/{ev}_{off:+d}.png")
    out = {}
    for tag, box, sc in BOXES:
        raw = ocr_box(p, ev, f"{off:+d}".replace("+", "p").replace("-", "m"), tag, box, sc)
        n, r = match_name(raw)
        if n:
            out["name"] = n; out["ratio"] = r; out["box"] = tag; out["raw"] = raw
            break
        out.setdefault("raws", {})[tag] = raw
    out["vod"] = round(v, 1)
    return out


if __name__ == "__main__":
    spec = json.load(open(f"{ROOT}/event_spec.json"))
    res = {}
    for ev in spec:
        key = ev["id"]; tick = ev["tick"]
        res[key] = {}
        for off in ev["offsets"]:
            res[key][off] = read_at(key, off, tick)
    json.dump(res, open(f"{ROOT}/official_pov_ocr.json", "w"), indent=1)
    for k, v in res.items():
        line = {o: (d.get("name") or "unclear") for o, d in sorted(v.items())}
        print(k, line)
