"""Quality report for one labelled match."""

from __future__ import annotations

import csv
from pathlib import Path

import numpy as np
import polars as pl

from agentob.pro_ob.demo_side import DemoFacts
from agentob.pro_ob.ocr import NONE, UNKNOWN


def report(samples: pl.DataFrame, segments: pl.DataFrame, facts: DemoFacts, tickrate: int,
           death_grace_s: float = 3.0, golden: list[dict] | None = None, fps: float = 4.0) -> dict:
    live = samples.filter(pl.col("phase") == "live")
    n_live = live.height
    q: dict = {"samples": samples.height, "live_samples": n_live}
    if n_live:
        pp = live["pov_player"]
        q["live_named_frac"] = round(float((~pp.is_in([NONE, UNKNOWN])).mean()), 4)
        q["live_none_frac"] = round(float((pp == NONE).mean()), 4)
        q["live_unknown_frac"] = round(float((pp == UNKNOWN).mean()), 4)
        q["raw_unknown_frac"] = round(float((live["ocr_player"] == UNKNOWN).mean()), 4)
        q["smoothing_changed_frac"] = round(float((live["ocr_player"] != live["pov_player"]).mean()), 4)
    # POV on a dead player: beyond a short death-cam grace it means calibration or OCR is wrong.
    if facts.deaths is not None and n_live and "pov_alive" in live.columns:
        dead = live.filter(pl.col("pov_alive") == False)  # noqa: E712
        death_ticks: dict[str, list[int]] = {}
        for row in facts.deaths.iter_rows(named=True):
            death_ticks.setdefault(row["victim"], []).append(int(row["tick"]))
        grace = death_grace_s * tickrate
        cam = bad = 0
        for row in dead.iter_rows(named=True):
            dts = [row["tick"] - d for d in death_ticks.get(row["pov_demo_name"], []) if d <= row["tick"]]
            if dts and min(dts) <= grace:
                cam += 1
            else:
                bad += 1
        known = live.filter(pl.col("pov_alive").is_not_null()).height
        q["pov_alive_known"] = known
        q["pov_death_cam_frac"] = round(cam / known, 4) if known else None
        q["pov_dead_beyond_grace_frac"] = round(bad / known, 4) if known else None
    if segments.height:
        ls = segments.filter((pl.col("live_fraction") > 0.5) & ~pl.col("pov_player").is_in([NONE, UNKNOWN]))
        per = ls.group_by("round").agg(pl.len().alias("shots"), pl.col("duration_s").median().alias("med"))
        q["rounds_labelled"] = per.height
        q["shots_per_round_median"] = float(per["shots"].median()) if per.height else None
        q["shot_duration_median_s"] = float(ls["duration_s"].median()) if ls.height else None
    if golden:
        q["golden"] = golden_agreement(samples, golden, fps)
    return q


def golden_agreement(samples: pl.DataFrame, golden: list[dict], fps: float) -> dict:
    v = samples["vod_s"].to_numpy()
    p = samples["pov_player"].to_list()
    hit = total = 0
    misses = []
    for g in golden:
        gv = float(g["vod_s"])
        i = int(np.argmin(np.abs(v - gv))) if len(v) else -1
        if i < 0 or abs(v[i] - gv) > 1.0 / fps:
            continue
        total += 1
        exp = g["player"].lower()
        if p[i].lower() == exp:
            hit += 1
        else:
            misses.append({"vod_s": gv, "expected": g["player"], "got": p[i], "id": g.get("id")})
    return {"n": total, "agree": hit, "rate": round(hit / total, 4) if total else None, "misses": misses[:50]}


def load_golden(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        return [dict(r) for r in csv.DictReader(f)]
