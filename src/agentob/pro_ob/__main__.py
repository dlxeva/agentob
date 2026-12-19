"""CLI: python -m agentob.pro_ob {run,batch,locate-hud} ..."""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

from agentob.pro_ob.manifest import load_manifest
from agentob.pro_ob.pipeline import STAGES, Run


def _words(img) -> list[tuple[str, float, float, float, float]]:
    """OCR words with pixel boxes, from whichever engine is active."""
    from agentob.pro_ob import ocr, vision
    if ocr.backend() == "vision":
        return [(t, r["x"], r["y"], r["w"], r["h"]) for r in vision.words(img) for t in r["t"].split()]
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "band.png"
        img.save(p)
        tsv = subprocess.run(["tesseract", str(p), "stdout", "--psm", "11", "tsv"],
                             capture_output=True, text=True, check=True).stdout
    rows = [ln.split("\t") for ln in tsv.splitlines()[1:]]
    return [(c[11].strip(), *map(float, c[6:10])) for c in rows if len(c) >= 12 and c[11].strip()]


def _locate(args) -> int:
    """Find name-bar / timer boxes on a new overlay by OCR word boxes over sample frames."""
    from PIL import Image

    from agentob.pro_ob import video
    m = load_manifest(args.manifest)
    clip = m.resolve(m.vod.path) or Path(args.out) / m.match_id / "vod_clip.mp4"
    info = video.probe(clip)
    roster = {re.sub(r"[^a-z0-9]", "", n.lower()) for n in m.roster}
    name_hits, timer_hits = [], []
    with tempfile.TemporaryDirectory() as td:
        for k in range(args.n):
            t = info.start_time + info.duration * (k + 0.5) / args.n
            f = video.grab_frame(clip, t, Path(td) / f"f{k}.png")
            im = Image.open(f).convert("L")
            W, H = im.size
            for band, y0, y1 in (("top", 0, int(H * 0.14)), ("bottom", int(H * 0.80), H)):
                crop = im.crop((0, y0, W, y1)).resize((W * 2, (y1 - y0) * 2))
                for word, bx, by, bw, bh in _words(crop):
                    x, y, w, h = int(bx) // 2, int(by) // 2 + y0, int(bw) // 2, int(bh) // 2
                    if re.fullmatch(r"\d{1,2}[:.]\d{2}", word) and band == "top":
                        timer_hits.append((x, y, w, h))
                    if re.sub(r"[^a-z0-9]", "", word.lower()) in roster:
                        name_hits.append((x, y, w, h, word, band))
    sx, sy = 1920 / info.width, 1080 / info.height
    out = {"clip": str(clip), "frames": args.n, "name_hits": name_hits[:60], "timer_hits": timer_hits[:30]}
    if timer_hits:
        import numpy as np
        a = np.array(timer_hits)
        x, y, w, h = np.median(a, axis=0)
        out["suggested_timer_box_1080"] = [int((x - 0.6 * w) * sx), int((y - 0.4 * h) * sy),
                                           int(2.2 * w * sx), int(1.8 * h * sy)]
    print(json.dumps(out, indent=1, ensure_ascii=False))
    print("Name hits appear at every HUD position (team panels too); the observed-player bar is the one "
          "whose name changes with the camera. Check boxes with `run --stages extract` before a full run.",
          file=sys.stderr)
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m agentob.pro_ob", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run stages for one manifest")
    r.add_argument("manifest")
    r.add_argument("--out", default="data/derived/pro_ob")
    r.add_argument("--stages", default=",".join(STAGES))
    r.add_argument("--force", action="store_true")
    r.add_argument("--workers", type=int, default=8)
    b = sub.add_parser("batch", help="run every *.json manifest in a directory; one failure doesn't stop the rest")
    b.add_argument("dir")
    b.add_argument("--out", default="data/derived/pro_ob")
    b.add_argument("--stages", default=",".join(STAGES))
    b.add_argument("--workers", type=int, default=8)
    lo = sub.add_parser("locate-hud", help="suggest HUD boxes for a new overlay")
    lo.add_argument("manifest")
    lo.add_argument("--out", default="data/derived/pro_ob")
    lo.add_argument("-n", type=int, default=8)
    a = ap.parse_args(argv)
    if a.cmd == "locate-hud":
        return _locate(a)
    if a.cmd == "run":
        Run(load_manifest(a.manifest), Path(a.out), a.force, a.workers).run(a.stages.split(","))
        return 0
    summary = []
    for mf in sorted(Path(a.dir).glob("*.json")):
        try:
            q = Run(load_manifest(mf), Path(a.out), False, a.workers).run(a.stages.split(","))
            summary.append({"manifest": mf.name, "ok": True,
                            "live_named_frac": (q or {}).get("live_named_frac"),
                            "dead_pov": (q or {}).get("pov_dead_beyond_grace_frac")})
        except Exception as e:  # keep the batch going
            summary.append({"manifest": mf.name, "ok": False, "error": f"{type(e).__name__}: {e}"})
            print(f"[batch] {mf.name} failed: {e}", file=sys.stderr)
    Path(a.out).mkdir(parents=True, exist_ok=True)
    (Path(a.out) / "batch_summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False))
    print(json.dumps(summary, indent=1, ensure_ascii=False))
    return 0 if all(s["ok"] for s in summary) else 1


if __name__ == "__main__":
    raise SystemExit(main())
