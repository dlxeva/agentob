"""Match manifest: everything the pipeline needs to know about one map of one match."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agentob.pro_ob.hud import HudProfile, resolve_hud


@dataclass
class VodSpec:
    platform: str = "file"  # twitch | youtube | file
    id: str | None = None  # twitch video id / youtube id or url
    path: str | None = None  # local clip (relative to manifest dir or absolute)
    start_s: float = 0.0  # VOD-absolute second where the clip starts
    end_s: float | None = None
    # VOD-absolute second that corresponds to clip pts 0. None = auto (ffprobe start_time).
    pts_origin_s: float | None = None


@dataclass
class CalibrationSpec:
    mode: str = "auto"  # auto (round timer OCR) | fixed
    offset_s: float | None = None  # fixed: vod = tick / tickrate + offset_s
    per_round_offset_s: dict[int, float] = field(default_factory=dict)
    round_time_s: float = 115.0
    timer_convention: str = "ceil"  # displayed M:SS = ceil(remaining) | floor(remaining)
    tolerance_s: float = 3.0


@dataclass
class Manifest:
    match_id: str
    map: str
    roster: list[str]
    vod: VodSpec
    hud: HudProfile
    calibration: CalibrationSpec
    demo_path: str | None = None
    demo_sha256: str | None = None
    parsed_dir: str | None = None
    tickrate: int = 64
    sample_fps: float = 4.0
    aliases: dict[str, list[str]] = field(default_factory=dict)
    golden_csv: str | None = None
    base_dir: Path = Path(".")
    raw: dict[str, Any] = field(default_factory=dict)

    def resolve(self, p: str | None) -> Path | None:
        if p is None:
            return None
        pp = Path(p).expanduser()
        return pp if pp.is_absolute() else (self.base_dir / pp)


def manifest_from_dict(d: dict[str, Any], base_dir: Path | str = ".") -> Manifest:
    vod = VodSpec(**d.get("vod", {}))
    cal_d = dict(d.get("calibration", {}))
    if "per_round_offset_s" in cal_d:
        cal_d["per_round_offset_s"] = {int(k): float(v) for k, v in cal_d["per_round_offset_s"].items()}
    cal = CalibrationSpec(**cal_d)
    demo = d.get("demo", {}) or {}
    roster = list(d["roster"])
    if len(roster) < 2:
        raise ValueError("manifest.roster needs the players' on-screen names")
    return Manifest(
        match_id=d["match_id"],
        map=d.get("map", ""),
        roster=roster,
        vod=vod,
        hud=resolve_hud(d.get("hud", "cs2-default-1080")),
        calibration=cal,
        demo_path=demo.get("path"),
        demo_sha256=demo.get("sha256"),
        parsed_dir=demo.get("parsed_dir"),
        tickrate=int(d.get("tickrate", 64)),
        sample_fps=float(d.get("sample_fps", 4.0)),
        aliases={k: list(v) for k, v in (d.get("aliases") or {}).items()},
        golden_csv=d.get("golden_csv"),
        base_dir=Path(base_dir),
        raw=d,
    )


def load_manifest(path: str | Path) -> Manifest:
    path = Path(path)
    return manifest_from_dict(json.loads(path.read_text(encoding="utf-8")), base_dir=path.parent)
