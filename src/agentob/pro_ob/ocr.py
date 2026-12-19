"""Tesseract OCR for HUD crops, with roster-constrained name matching.

Lesson from docs/vod-eval-r1r6: free-form reading of HUD text invents names.
Every read is therefore matched against the match roster; anything below the
threshold is ``unknown``, never a guess.
"""

from __future__ import annotations

import difflib
import hashlib
import io
import os
import re
import shutil
import subprocess
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

import numpy as np
from PIL import Image, ImageOps

from agentob.pro_ob import vision

NONE = "none"  # no readable name bar (replay, caster cam, break, scoreboard)
UNKNOWN = "unknown"  # text present but no roster match


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def prep(crop: np.ndarray, scale: int) -> Image.Image:
    """Upscale + Otsu binarise, dark text on light background."""
    im = Image.fromarray(crop).resize((crop.shape[1] * scale, crop.shape[0] * scale), Image.LANCZOS)
    a = np.asarray(ImageOps.autocontrast(im), dtype=np.uint8)
    hist = np.bincount(a.ravel(), minlength=256).astype(float)
    total = a.size
    sum_all = np.dot(np.arange(256), hist)
    wb = sb = 0.0
    best_t, best_v = 127, -1.0
    for t in range(256):
        wb += hist[t]
        if wb == 0 or wb == total:
            continue
        sb += t * hist[t]
        mb, mf = sb / wb, (sum_all - sb) / (total - wb)
        v = wb * (total - wb) * (mb - mf) ** 2
        if v > best_v:
            best_v, best_t = v, t
    b = (a > best_t).astype(np.uint8) * 255
    if b.mean() < 127:  # mostly dark → light text on dark bar; invert
        b = 255 - b
    return Image.fromarray(b)


def crop_key(crop: np.ndarray) -> str:
    """Dedup key robust to compression noise: 2x-downsampled, 4-level quantised."""
    small = crop[::2, ::2] // 64
    return hashlib.blake2b(small.tobytes(), digest_size=12).hexdigest()


# Tesseract's OpenMP threads thrash when several processes run in parallel.
_TESS_ENV = {**os.environ, "OMP_THREAD_LIMIT": "1"}


def backend() -> str:
    """AGENTOB_OCR=tesseract|vision, else tesseract if installed, else macOS Vision."""
    b = os.environ.get("AGENTOB_OCR")
    if b:
        if b not in ("tesseract", "vision"):
            raise ValueError(f"AGENTOB_OCR={b!r}; use tesseract or vision")
        return b
    if shutil.which("tesseract"):
        return "tesseract"
    if vision.available():
        return "vision"
    raise RuntimeError("no OCR engine: install tesseract (or run on macOS with swiftc)")


def name_text(crop: np.ndarray, scale: int, engine: str) -> str:
    if engine == "vision":  # reads the plain greyscale crop better than the binarised one
        im = Image.fromarray(crop)
        return vision.text(im.resize((im.width * 3, im.height * 3), Image.LANCZOS), fast=True)
    return tesseract(prep(crop, scale))


def timer_text(crop: np.ndarray, scale: int, engine: str) -> str:
    im = prep(crop, scale)
    return vision.text(im) if engine == "vision" else tesseract(im, whitelist="0123456789:.")


def tesseract(img: Image.Image, psm: int = 7, whitelist: str | None = None) -> str:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    cmd = ["tesseract", "stdin", "stdout", "--psm", str(psm)]
    if whitelist:
        cmd += ["-c", f"tessedit_char_whitelist={whitelist}"]
    r = subprocess.run(cmd, input=buf.getvalue(), capture_output=True, env=_TESS_ENV)
    return r.stdout.decode("utf-8", "replace").strip().replace("\n", " ")


def is_blank(crop: np.ndarray, min_std: float = 12.0) -> bool:
    return float(crop.std()) < min_std


@dataclass
class NameMatch:
    name: str  # roster name, NONE or UNKNOWN
    score: float
    margin: float  # best - second best (ambiguity)
    raw: str


class RosterMatcher:
    def __init__(self, roster: list[str], aliases: dict[str, list[str]] | None = None, threshold: float = 0.72):
        self.threshold = threshold
        self.forms: list[tuple[str, str]] = []
        for n in roster:
            self.forms.append((_norm(n), n))
            for a in (aliases or {}).get(n, []):
                self.forms.append((_norm(a), n))

    def match(self, raw: str) -> NameMatch:
        toks = [_norm(t) for t in re.findall(r"[A-Za-z0-9_.\-]{2,}", raw)]
        toks = [t for t in toks if len(t) >= 2]
        joined = _norm(raw)
        cands = set(toks)
        if joined:
            cands.add(joined)
        if not cands:
            return NameMatch(NONE, 0.0, 0.0, raw)
        per: dict[str, float] = {}
        for c in cands:
            for f, n in self.forms:
                r = difflib.SequenceMatcher(None, c, f).ratio()
                if len(f) >= 3 and f in c and len(c) <= len(f) + 4:
                    r = max(r, 0.9)
                per[n] = max(per.get(n, 0.0), r)
        ranked = sorted(per.items(), key=lambda kv: -kv[1])
        best, bs = ranked[0]
        second = ranked[1][1] if len(ranked) > 1 else 0.0
        if bs < self.threshold or bs - second < 0.05:
            return NameMatch(UNKNOWN, round(bs, 3), round(bs - second, 3), raw)
        return NameMatch(best, round(bs, 3), round(bs - second, 3), raw)


def read_names(stacks: list[np.ndarray], scales: list[int], matcher: RosterMatcher,
               workers: int = 8) -> list[NameMatch]:
    """stacks: one (n,h,w) array per name box, tried in order per frame."""
    n = stacks[0].shape[0]
    cache: dict[tuple[int, str], str] = {}
    jobs: dict[tuple[int, str], np.ndarray] = {}
    keys = []
    for i in range(n):
        row = []
        for bi, st in enumerate(stacks):
            c = st[i]
            k = (bi, "BLANK" if is_blank(c) else crop_key(c))
            if k[1] != "BLANK" and k not in jobs:
                jobs[k] = c
            row.append(k)
        keys.append(row)
    engine = backend()
    with ThreadPoolExecutor(workers) as ex:
        texts = ex.map(lambda kv: (kv[0], name_text(kv[1], scales[kv[0][0]], engine)), jobs.items())
        cache.update(texts)
    out = []
    for row in keys:
        best: NameMatch | None = None
        for k in row:
            if k[1] == "BLANK":
                m = NameMatch(NONE, 0.0, 0.0, "")
            else:
                m = matcher.match(cache[k])
            if m.name not in (NONE, UNKNOWN):
                best = m
                break
            if best is None or (best.name == NONE and m.name == UNKNOWN):
                best = m
        out.append(best)  # type: ignore[arg-type]
    return out


_TIMER = re.compile(r"(\d{1,2})\s*[:.]\s*(\d{2})")


def parse_timer(raw: str) -> float | None:
    m = _TIMER.search(raw)
    if not m:
        return None
    mm, ss = int(m.group(1)), int(m.group(2))
    if ss >= 60 or mm > 3:
        return None
    return mm * 60 + ss


def read_timers(stack: np.ndarray, scale: int, workers: int = 8) -> list[tuple[float | None, str]]:
    keys = ["BLANK" if is_blank(c, 8.0) else crop_key(c) for c in stack]
    jobs = {k: stack[i] for i, k in enumerate(keys) if k != "BLANK"}
    engine = backend()
    with ThreadPoolExecutor(workers) as ex:
        res = dict(ex.map(lambda kv: (kv[0], timer_text(kv[1], scale, engine)),
                          jobs.items()))
    return [(None, "") if k == "BLANK" else (parse_timer(res[k]), res[k]) for k in keys]
