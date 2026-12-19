"""Turn per-frame name reads into tick-aligned POV labels and shot segments."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import polars as pl

from agentob.pro_ob.calibrate import Calibration
from agentob.pro_ob.demo_side import DemoFacts, alive_lookup
from agentob.pro_ob.ocr import NONE, UNKNOWN, NameMatch


def assign_round(vod: np.ndarray, cal: Calibration, facts: DemoFacts, post_s: float = 6.0
                 ) -> tuple[np.ndarray, np.ndarray, list[str]]:
    """→ (round or 0, tick, phase). phase: live | post | between."""
    tr = cal.tickrate
    rnd = np.zeros(len(vod), dtype=np.int64)
    tick = np.zeros(len(vod), dtype=np.int64)
    phase = ["between"] * len(vod)
    for i, v in enumerate(vod):
        best = None
        for r in facts.rounds:
            a = cal.offset(r.round)
            t = (v - a) * tr
            if r.freeze_end_tick <= t <= r.end_tick:
                best = (r.round, t, "live")
                break
            if r.end_tick < t <= r.end_tick + post_s * tr:
                best = (r.round, t, "post")
        if best is None:
            t = (v - cal.global_offset_s) * tr
            best = (0, t, "between")
        rnd[i], tick[i], phase[i] = best[0], int(round(best[1])), best[2]
    return rnd, tick, phase


def smooth(labels: list[str], min_run: int = 2) -> list[str]:
    """Fill UNKNOWN and drop runs shorter than min_run that sit between the same label.

    A genuine fast cut (A → B → A in < min_run samples) is rare in pro broadcasts;
    a one-frame OCR flip is common. Real A → B → C cuts are kept.
    """
    lab = list(labels)
    n = len(lab)
    # unknown → neighbour if both sides agree, else keep unknown
    for i in range(n):
        if lab[i] == UNKNOWN:
            j = i - 1
            while j >= 0 and lab[j] == UNKNOWN:
                j -= 1
            k = i + 1
            while k < n and lab[k] == UNKNOWN:
                k += 1
            if j >= 0 and k < n and lab[j] == lab[k]:
                lab[i] = lab[j]
    # short sandwiched runs
    changed = True
    while changed:
        changed = False
        runs = []
        s = 0
        for i in range(1, n + 1):
            if i == n or lab[i] != lab[s]:
                runs.append((s, i, lab[s]))
                s = i
        for idx in range(1, len(runs) - 1):
            a, b, l = runs[idx]
            if b - a < min_run and runs[idx - 1][2] == runs[idx + 1][2] and l != runs[idx - 1][2]:
                for q in range(a, b):
                    lab[q] = runs[idx - 1][2]
                changed = True
    return lab


@dataclass
class LabelResult:
    samples: pl.DataFrame
    segments: pl.DataFrame


def build_labels(vod: np.ndarray, reads: list[NameMatch], cal: Calibration, facts: DemoFacts,
                 roster_to_demo: dict[str, str | None], match_id: str, min_run: int = 2) -> LabelResult:
    rnd, tick, phase = assign_round(vod, cal, facts)
    raw = [m.name for m in reads]
    sm = smooth(raw, min_run=min_run)
    demo_name = [roster_to_demo.get(x) if x not in (NONE, UNKNOWN) else None for x in sm]
    alive: list[bool | None] = [None] * len(vod)
    if facts.alive is not None:
        alive = alive_lookup(facts.alive, tick, demo_name)
        alive = [a if dn is not None else None for a, dn in zip(alive, demo_name)]
    s = pl.DataFrame({
        "match_id": [match_id] * len(vod),
        "vod_s": np.round(vod, 3),
        "round": rnd,
        "tick": tick,
        "phase": phase,
        "ocr_raw": [m.raw for m in reads],
        "ocr_player": raw,
        "ocr_score": [m.score for m in reads],
        "ocr_margin": [m.margin for m in reads],
        "pov_player": sm,
        "pov_demo_name": demo_name,
        "pov_alive": alive,
    }, schema_overrides={"pov_alive": pl.Boolean, "pov_demo_name": pl.Utf8})
    return LabelResult(s, segments_from(s))


def segments_from(s: pl.DataFrame) -> pl.DataFrame:
    rows = []
    if s.height == 0:
        return pl.DataFrame()
    p = s["pov_player"].to_list()
    v = s["vod_s"].to_list()
    t = s["tick"].to_list()
    r = s["round"].to_list()
    ph = s["phase"].to_list()
    sc = s["ocr_score"].to_list()
    orig = s["ocr_player"].to_list()
    st = 0
    n = len(p)
    for i in range(1, n + 1):
        if i == n or p[i] != p[st] or r[i] != r[st]:
            seg = range(st, i)
            dt = (v[1] - v[0]) if n > 1 else 0.25
            agree = sum(1 for q in seg if orig[q] == p[st]) / len(seg)
            rows.append({
                "round": r[st], "pov_player": p[st],
                "start_vod_s": v[st], "end_vod_s": round(v[i - 1] + dt, 3),
                "start_tick": t[st], "end_tick": t[i - 1],
                "duration_s": round(v[i - 1] + dt - v[st], 3),
                "n_samples": len(seg), "raw_agreement": round(agree, 3),
                "mean_score": round(float(np.mean([sc[q] for q in seg])), 3),
                "live_fraction": round(sum(1 for q in seg if ph[q] == "live") / len(seg), 3),
            })
            st = i
    return pl.DataFrame(rows)
