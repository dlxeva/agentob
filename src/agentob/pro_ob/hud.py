"""Broadcast HUD geometry. Boxes are (x, y, w, h) in a 1920x1080 reference frame
and are scaled to the actual clip resolution.

Different tournament / co-stream overlays put the observed-player name bar and the
round timer in different places. Ship a profile per overlay; use
``python -m agentob.pro_ob locate-hud`` to find the boxes for a new one.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

Box = tuple[int, int, int, int]
REF_W, REF_H = 1920, 1080


@dataclass
class HudProfile:
    name: str
    name_boxes: list[Box]  # tried in order; first box that yields a roster match wins
    timer_box: Box | None = None
    name_scale: int = 4
    timer_scale: int = 4
    notes: str = ""
    extra: dict[str, Any] = field(default_factory=dict)

    def scaled(self, w: int, h: int) -> "HudProfile":
        if (w, h) == (REF_W, REF_H):
            return self
        sx, sy = w / REF_W, h / REF_H

        def sc(b: Box) -> Box:
            return (round(b[0] * sx), round(b[1] * sy), max(1, round(b[2] * sx)), max(1, round(b[3] * sy)))

        return HudProfile(
            name=self.name,
            name_boxes=[sc(b) for b in self.name_boxes],
            timer_box=sc(self.timer_box) if self.timer_box else None,
            name_scale=self.name_scale,
            timer_scale=self.timer_scale,
            notes=self.notes,
            extra=self.extra,
        )


PROFILES: dict[str, HudProfile] = {
    # fl0m co-stream, iBUYPOWER Masters FML 2026 (R1–R6 VOD eval). Name box verified
    # by two-channel agreement in docs/vod-eval-r1r6. Timer box measured on the
    # YouTube 1080p recording; it excludes the "Round N/24" line right above.
    "fl0m-ibp-2026": HudProfile(
        name="fl0m-ibp-2026",
        name_boxes=[(860, 1030, 160, 40), (840, 1030, 240, 40)],
        timer_box=(915, 42, 90, 36),
        name_scale=5,
        notes="bottom-centre player cam label = observed player",
    ),
    # Generic CS2 broadcast layout guess; verify with locate-hud before trusting.
    "cs2-default-1080": HudProfile(
        name="cs2-default-1080",
        name_boxes=[(760, 1000, 400, 50), (600, 990, 720, 70)],
        timer_box=(900, 0, 120, 50),
    ),
}


def _box(v: Any) -> Box:
    x, y, w, h = (int(round(float(t))) for t in v)
    return (x, y, w, h)


def resolve_hud(spec: str | dict[str, Any]) -> HudProfile:
    if isinstance(spec, str):
        if spec not in PROFILES:
            raise KeyError(f"unknown HUD profile {spec!r}; known: {sorted(PROFILES)}")
        return PROFILES[spec]
    base = PROFILES.get(spec.get("base", ""), None)
    name_boxes = [_box(b) for b in spec.get("name_boxes", [])] or (base.name_boxes if base else [])
    if not name_boxes:
        raise ValueError("HUD profile needs name_boxes")
    tb = spec.get("timer_box", base.timer_box if base else None)
    return HudProfile(
        name=spec.get("name", base.name if base else "custom"),
        name_boxes=name_boxes,
        timer_box=_box(tb) if tb else None,
        name_scale=int(spec.get("name_scale", base.name_scale if base else 4)),
        timer_scale=int(spec.get("timer_scale", base.timer_scale if base else 4)),
        notes=spec.get("notes", ""),
    )
