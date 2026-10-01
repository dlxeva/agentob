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


# ---------------------------------------------------------------------------
# Zone schema v1: v0 boxes first, then a train-fitted fill for uncovered space.
#
# The fill is a k-means codebook over train-split positions that fall outside
# every v0 box (x, y, and z scaled by ``z_scale`` so stacked floors separate).
# A point outside every box gets the nearest centroid ``fill_NN`` when it lies
# within ``max_assign_units`` (scaled metric), else stays unknown. The
# codebook is a learned artifact: fit it on train matches only, store it as
# JSON, and stamp its own ``zone_schema``. Still not navmesh, LOS, or callouts.
# ---------------------------------------------------------------------------
FILL_SCHEMA_PREFIX = "mirage-aabb-v0-trainfill"


def _kmeans(points: Any, k: int, seed: int, iters: int = 50) -> Any:
    import numpy as np

    rng = np.random.default_rng(seed)
    n = points.shape[0]
    if n < k:
        raise ValueError(f"need at least k={k} points to fit a zone fill, got {n}")
    centers = [points[rng.integers(n)]]
    d2 = ((points - centers[0]) ** 2).sum(axis=1)
    for _ in range(1, k):
        probs = d2 / d2.sum() if d2.sum() > 0 else None
        centers.append(points[rng.choice(n, p=probs)])
        d2 = np.minimum(d2, ((points - centers[-1]) ** 2).sum(axis=1))
    c = np.array(centers, dtype=float)
    for _ in range(iters):
        dist = ((points[:, None, :] - c[None, :, :]) ** 2).sum(axis=2)
        assign = dist.argmin(axis=1)
        new = np.array([points[assign == j].mean(axis=0) if (assign == j).any() else c[j] for j in range(k)])
        if np.allclose(new, c):
            break
        c = new
    return c


def fit_zone_fill(points: list[tuple[float, float, float]], *, k: int = 16, z_scale: float = 2.0,
                  seed: int = 0, assign_quantile: float = 0.99,
                  train_match_ids: list[str] | None = None, tag: str | None = None) -> dict[str, Any]:
    """Fit the v1 fill codebook on TRAIN positions. Points inside v0 boxes are ignored.

    ``tag`` distinguishes codebooks refitted on a different train corpus so two
    different centroid sets never share one ``zone_schema`` name.
    """
    import numpy as np

    if k < 1 or z_scale <= 0 or not 0 < assign_quantile <= 1:
        raise ValueError("bad fill parameters")
    outside = [(x, y, z) for x, y, z in points if label_zone(x, y, z) is None]
    arr = np.array([(x, y, z * z_scale) for x, y, z in outside], dtype=float)
    centers = _kmeans(arr, k, seed)
    dist = np.sqrt(((arr[:, None, :] - centers[None, :, :]) ** 2).sum(axis=2)).min(axis=1)
    radius = float(np.quantile(dist, assign_quantile))
    if tag is not None and (not tag or not all(c.isalnum() or c in "-_" for c in tag)):
        raise ValueError("fill tag must be [A-Za-z0-9_-]+")
    schema = f"{FILL_SCHEMA_PREFIX}-k{k}-v1" + (f"-{tag}" if tag else "")
    return {
        "zone_schema": schema,
        "base_zone_schema": ZONE_SCHEMA,
        "map": MAP_NAME,
        "map_revision": MAP_REVISION,
        "geometry": "v0_xy_aabb_then_train_kmeans_xyz_fill",
        "z_scale": z_scale,
        "max_assign_units": radius,
        "centroids": [[float(v) for v in row] for row in centers],
        "fit": {"train_match_ids": sorted(train_match_ids or []), "points_total": len(points),
                "points_outside_v0": len(outside), "k": k, "seed": seed,
                "assign_quantile": assign_quantile},
        "not": ["navmesh", "line_of_sight", "official_callout_mesh"],
    }


def check_zone_fill(fill: dict[str, Any]) -> None:
    if not str(fill.get("zone_schema", "")).startswith(FILL_SCHEMA_PREFIX):
        raise ValueError("zone fill must carry a trainfill zone_schema")
    if fill.get("base_zone_schema") != ZONE_SCHEMA or fill.get("map_revision") != MAP_REVISION:
        raise ValueError("zone fill was fitted against a different base geometry")
    if not fill.get("centroids") or not fill.get("fit", {}).get("train_match_ids"):
        raise ValueError("zone fill needs centroids and its train match ids")


def label_zone_v1(x: float, y: float, z: float | None, fill: dict[str, Any]) -> str | None:
    """v0 box if any; else nearest train-fitted fill centroid within radius; else None."""
    zone = label_zone(x, y, z)
    if zone is not None or z is None:
        return zone
    scale = float(fill["z_scale"])
    best, best_d = None, float("inf")
    for index, (cx, cy, cz) in enumerate(fill["centroids"]):
        d = math.sqrt((float(x) - cx) ** 2 + (float(y) - cy) ** 2 + (float(z) * scale - cz) ** 2)
        if d < best_d:
            best, best_d = index, d
    if best is None or best_d > float(fill["max_assign_units"]):
        return None
    return f"fill_{best:02d}"

