"""Stage runner. Every stage writes its output under <out>/<match_id>/ and is
skipped when that output already exists (pass force=True to redo)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import numpy as np
import polars as pl

from agentob.pro_ob import calibrate as calmod
from agentob.pro_ob import ocr as ocrmod
from agentob.pro_ob import video
from agentob.pro_ob.demo_side import DemoFacts, load_parsed, map_roster_to_demo
from agentob.pro_ob.label import build_labels
from agentob.pro_ob.manifest import Manifest
from agentob.pro_ob.qa import load_golden, report

STAGES = ["fetch", "demo", "extract", "ocr", "calibrate", "label", "qa"]


class Run:
    def __init__(self, m: Manifest, out_root: Path, force: bool = False, workers: int = 8,
                 log=print):
        self.m = m
        self.dir = Path(out_root) / m.match_id
        self.dir.mkdir(parents=True, exist_ok=True)
        self.force = force
        self.workers = workers
        self.log = log
        self._facts: DemoFacts | None = None

    # ---------- paths
    @property
    def clip(self) -> Path:
        p = self.m.resolve(self.m.vod.path)
        return p if p is not None else self.dir / "vod_clip.mp4"

    def _p(self, name: str) -> Path:
        return self.dir / name

    def _done(self, name: str) -> bool:
        return self._p(name).exists() and not self.force

    # ---------- stages
    def fetch(self) -> None:
        if self.clip.exists():
            self.log(f"[fetch] clip present: {self.clip}")
            return
        v = self.m.vod
        if v.end_s is None:
            raise ValueError("vod.end_s required to fetch a segment")
        self.log(f"[fetch] {v.platform}:{v.id} {v.start_s:.0f}-{v.end_s:.0f}s → {self.clip}")
        video.fetch_segment(v.platform, str(v.id), v.start_s, v.end_s, self.clip)

    def demo(self) -> DemoFacts:
        if self._facts is not None:
            return self._facts
        pd = self.m.resolve(self.m.parsed_dir) or self._p("demo_parsed")
        if not (pd / "events.parquet").exists():
            dem = self.m.resolve(self.m.demo_path)
            if dem is None or not dem.exists():
                raise FileNotFoundError(f"need parsed demo at {pd} or demo.path")
            if self.m.demo_sha256:
                h = hashlib.sha256()
                with open(dem, "rb") as f:
                    for chunk in iter(lambda: f.read(1 << 22), b""):
                        h.update(chunk)
                if h.hexdigest() != self.m.demo_sha256:
                    raise ValueError(f"demo sha256 mismatch for {dem}")
            from agentob.parse_demo import parse_demo
            self.log(f"[demo] parsing {dem} → {pd}")
            parse_demo(dem, pd, tick_stride=8)
        self._facts = load_parsed(pd)
        self.log(f"[demo] {len(self._facts.rounds)} rounds, {len(self._facts.names)} players")
        return self._facts

    def extract(self) -> None:
        if self._done("frames.npz"):
            return
        info = video.probe(self.clip)
        hud = self.m.hud.scaled(info.width, info.height)
        origin = video.pts_origin(info, self.m.vod.start_s, self.m.vod.pts_origin_s)
        t0 = time.time()
        cs = video.extract_crops(self.clip, video.boxes_for(hud), self.m.sample_fps, self.dir / "work")
        np.savez_compressed(self._p("frames.npz"), pts=cs.pts, vod=cs.pts + origin,
                            **{f"crop_{k}": v for k, v in cs.frames.items()})
        self._p("clip_info.json").write_text(json.dumps(
            {"width": info.width, "height": info.height, "start_time": info.start_time,
             "duration": info.duration, "pts_origin_s": origin, "hud": hud.name,
             "boxes": video.boxes_for(hud), "frames": int(len(cs.pts))}, indent=1))
        for f in (self.dir / "work").glob("crop_*.gray"):
            f.unlink()
        self.log(f"[extract] {len(cs.pts)} samples @ {self.m.sample_fps} fps in {time.time() - t0:.0f}s")

    def _frames(self):
        return np.load(self._p("frames.npz"))

    def ocr(self) -> None:
        if self._done("ocr.parquet"):
            return
        z = self._frames()
        hud = self.m.hud
        names = sorted(k for k in z.files if k.startswith("crop_name"))
        matcher = ocrmod.RosterMatcher(self.m.roster, self.m.aliases)
        t0 = time.time()
        reads = ocrmod.read_names([z[k] for k in names], [hud.name_scale] * len(names), matcher, self.workers)
        cols = {"vod_s": z["vod"], "name": [r.name for r in reads], "score": [r.score for r in reads],
                "margin": [r.margin for r in reads], "raw": [r.raw for r in reads]}
        if "crop_timer" in z.files:
            tr = ocrmod.read_timers(z["crop_timer"], hud.timer_scale, self.workers)
            cols["timer_s"] = [t for t, _ in tr]
            cols["timer_raw"] = [r for _, r in tr]
        pl.DataFrame(cols, schema_overrides={"timer_s": pl.Float64}).write_parquet(self._p("ocr.parquet"))
        self.log(f"[ocr:{ocrmod.backend()}] {len(reads)} samples in {time.time() - t0:.0f}s")

    def calibrate(self) -> calmod.Calibration:
        p = self._p("calibration.json")
        c = self.m.calibration
        if self._done("calibration.json"):
            d = json.loads(p.read_text())
            return calmod.Calibration(d["mode"], d["tickrate"], d["global_offset_s"],
                                      {int(k): v for k, v in d["per_round_offset_s"].items()})
        if c.mode == "fixed":
            if c.offset_s is None:
                raise ValueError("calibration.mode=fixed needs offset_s")
            cal = calmod.fixed(c.offset_s, self.m.tickrate, c.per_round_offset_s)
        else:
            o = pl.read_parquet(self._p("ocr.parquet"))
            if "timer_s" not in o.columns:
                raise ValueError("auto calibration needs hud.timer_box (run locate-hud) or mode=fixed")
            o = o.filter(pl.col("timer_s").is_not_null())
            reads = list(zip(o["vod_s"].to_list(), o["timer_s"].to_list()))
            cal = calmod.fit_from_timer(reads, self.demo().rounds, self.m.tickrate, c.round_time_s,
                                        c.timer_convention, c.tolerance_s)
            if c.offset_s is not None and np.isfinite(cal.global_offset_s):
                cal.notes.append(f"manifest offset_s {c.offset_s} vs fitted {cal.global_offset_s:.3f}")
        p.write_text(json.dumps(cal.to_dict(), indent=1))
        self.log(f"[calibrate] {cal.mode}: global {cal.global_offset_s:.3f}s, {len(cal.per_round)} rounds own offset")
        return cal

    def label(self) -> None:
        if self._done("samples.parquet"):
            return
        facts = self.demo()
        cal = self.calibrate()
        o = pl.read_parquet(self._p("ocr.parquet"))
        reads = [ocrmod.NameMatch(n, s, mg, r) for n, s, mg, r in
                 zip(o["name"], o["score"], o["margin"], o["raw"])]
        r2d = map_roster_to_demo(self.m.roster, facts.names) if facts.names else {n: n for n in self.m.roster}
        res = build_labels(o["vod_s"].to_numpy(), reads, cal, facts, r2d, self.m.match_id)
        res.samples.write_parquet(self._p("samples.parquet"))
        res.segments.write_parquet(self._p("segments.parquet"))
        res.segments.write_csv(self._p("segments.csv"))
        self._p("roster_map.json").write_text(json.dumps(r2d, indent=1, ensure_ascii=False))
        self.log(f"[label] {res.samples.height} samples, {res.segments.height} segments")

    def qa(self) -> dict:
        s = pl.read_parquet(self._p("samples.parquet"))
        g = pl.read_parquet(self._p("segments.parquet"))
        golden = load_golden(self.m.resolve(self.m.golden_csv)) if self.m.golden_csv else None
        q = report(s, g, self.demo(), self.m.tickrate, golden=golden, fps=self.m.sample_fps)
        q["calibration"] = json.loads(self._p("calibration.json").read_text())
        q["match_id"] = self.m.match_id
        self._p("qa.json").write_text(json.dumps(q, indent=1, ensure_ascii=False))
        self.log("[qa] " + json.dumps({k: v for k, v in q.items() if k not in ("calibration", "golden")}))
        if "golden" in q:
            gq = q["golden"]
            self.log(f"[qa] golden agreement {gq['agree']}/{gq['n']}")
        return q

    def run(self, stages: list[str] | None = None) -> dict | None:
        stages = stages or STAGES
        out = None
        for st in STAGES:
            if st in stages:
                r = getattr(self, st)()
                if st == "qa":
                    out = r
        return out
