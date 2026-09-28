"""Experimental Mirage zone schema v0. Coarse XY boxes, not navmesh or LOS.

Boxes are axis-aligned and half-open: ``xmin <= x < xmax`` and
``ymin <= y < ymax``. The first matching box wins. Coordinates are Source
units around the same public hold and spawn points already cited by
``tree_a`` (community Mirage hold config + CS2 spawn guide). They are not a
measured callout mesh, they do not encode visibility, and ``z`` does not
change the label in this schema.

Identity:
  map_revision = cs2-mirage-experimental-geometry-v0
  zone_schema  = mirage-coarse-aabb-v0
"""
from __future__ import annotations

import math
from typing import Any

MAP_NAME = "de_mirage"
MAP_REVISION = "cs2-mirage-experimental-geometry-v0"
ZONE_SCHEMA = "mirage-coarse-aabb-v0"

# (zone_id, xmin, xmax, ymin, ymax). Order is the priority.
ZONE_BOXES: tuple[tuple[str, float, float, float, float], ...] = (
    ("ct_spawn", -1600.0, -850.0, -2800.0, -1950.0),
    ("a_site", -950.0, 200.0, -2500.0, -1800.0),
    ("a_ramp", 0.0, 900.0, -1750.0, -850.0),
    ("jungle", -1700.0, -950.0, -1850.0, -1350.0),
    ("connector", -900.0, -200.0, -1650.0, -1050.0),
    ("t_spawn", 900.0, 1700.0, -550.0, 350.0),
    ("b_apps", -2500.0, -1400.0, 650.0, 1400.0),
    ("b_site", -2900.0, -1500.0, 0.0, 650.0),
    ("b_apartments", -2600.0, -1550.0, -900.0, 0.0),
    ("b_short", -1200.0, -400.0, -300.0, 350.0),
    ("mid", -1700.0, -750.0, -1150.0, -450.0),
)

# Points the schema must keep labeling. The first eleven match tree_a anchors.
CHECKED_POINTS: tuple[tuple[str, float, float], ...] = (
    ("t_spawn", 1250.0, -150.0),
    ("b_apps", -1952.03, 850.0),
    ("b_site", -2000.38, 374.64),
    ("b_site", -2502.77, 270.71),  # bench, folded into B site
    ("b_apartments", -2019.51, -471.64),  # kitchen
    ("b_short", -769.15, -16.39),
    ("mid", -1166.60, -763.03),  # window
    ("connector", -496.01, -1309.00),
    ("a_site", -289.30, -2173.16),
    ("ct_spawn", -1050.53, -2306.23),
    ("jungle", -1266.47, -1522.48),
    ("a_site", -709.65, -2119.64),  # triple / ticket, folded into A site
    ("a_ramp", 400.0, -1200.0),  # interior of the approach band, not a surveyed spot
    ("t_spawn", 1136.0, -352.0),  # spawn-guide cluster corner
    ("t_spawn", 1376.0, 32.0),
)


def zone_ids() -> tuple[str, ...]:
    seen: list[str] = []
    for zone_id, *_ in ZONE_BOXES:
        if zone_id not in seen:
            seen.append(zone_id)
    return tuple(seen)


def label_zone(x: float, y: float, z: float | None = None) -> str | None:
    """Return a coarse zone id, or None when the point is outside every box.

    ``z`` is accepted so callers can pass a full position. v0 ignores it.
    """
    for value in (x, y, z):
        if value is None:
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
            raise ValueError("zone coordinates must be finite numbers")
    for zone_id, xmin, xmax, ymin, ymax in ZONE_BOXES:
        if xmin <= float(x) < xmax and ymin <= float(y) < ymax:
            return zone_id
    return None


def zone_schema_record() -> dict[str, Any]:
    """Version stamp stored beside samples. Not a nav or visibility asset."""
    return {
        "map": MAP_NAME,
        "map_revision": MAP_REVISION,
        "zone_schema": ZONE_SCHEMA,
        "geometry": "experimental_xy_aabb",
        "z_used": False,
        "zone_ids": list(zone_ids()),
        "not": ["navmesh", "line_of_sight", "official_callout_mesh"],
    }
