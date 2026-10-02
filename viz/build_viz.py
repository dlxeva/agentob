"""Inline viz/data.json, the Mirage zone boxes and the radar底图 into a single-file page.

  python viz/extract_viz_data.py   ->  viz/data.json
  python viz/build_viz.py          ->  viz/ob-director.html

The radar底图 is a Valve CS2 asset: it stays in viz/assets/ on this machine and must not be
committed. Its calibration (pos_x / pos_y / scale) is read from the map's own overview file
(de_mirage.txt) rather than hardcoded, and cross-checked against the spawn/bomb hints in
that same file.
"""
from __future__ import annotations

import base64
import json
import re
import struct
from pathlib import Path

from agentob.mirage_zones import ZONE_BOXES

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "ob-director.template.html"
DATA = HERE / "data.json"
ASSETS = HERE / "assets"
RADAR_PNG = ASSETS / "de_mirage.png"
RADAR_TXT = ASSETS / "de_mirage.txt"
OUT = HERE / "ob-director.html"

# landmarks from the repo's own zone schema, with the matching hint in de_mirage.txt
CHECKS = (
    ("t_spawn", (1250.0, -150.0), ("TSpawn_x", "TSpawn_y")),
    ("a_site", (-289.30, -2173.16), ("bombA_x", "bombA_y")),
    ("b_site", (-2000.38, 374.64), ("bombB_x", "bombB_y")),
)


def png_size(path: Path) -> int:
    with path.open("rb") as handle:
        if handle.read(8) != b"\x89PNG\r\n\x1a\n":
            raise SystemExit(f"{path} is not a PNG")
        handle.read(4)  # IHDR chunk length
        if handle.read(4) != b"IHDR":
            raise SystemExit("missing IHDR")
        width, _height = struct.unpack(">II", handle.read(8))
    return width


def parse_overview(path: Path) -> dict[str, float]:
    text = path.read_text(encoding="utf-8", errors="replace")
    keys = ("pos_x", "pos_y", "scale", "TSpawn_x", "TSpawn_y", "bombA_x", "bombA_y",
            "bombB_x", "bombB_y", "CTSpawn_x", "CTSpawn_y")
    values: dict[str, float] = {}
    for key in keys:
        match = re.search(rf'"{key}"\s+"([-0-9.]+)"', text)
        if match:
            values[key] = float(match.group(1))
    for key in ("pos_x", "pos_y", "scale"):
        if key not in values:
            raise SystemExit(f"{path} has no {key}")
    return values


def main() -> int:
    payload = DATA.read_text(encoding="utf-8")
    if "</script" in payload:
        raise SystemExit("data.json contains a script terminator")
    if not RADAR_PNG.is_file():
        raise SystemExit(f"missing {RADAR_PNG} (Valve asset, kept local; see viz/README.md)")

    overview = parse_overview(RADAR_TXT)
    size = png_size(RADAR_PNG)

    print("calibration check (world -> radar pixel fraction vs the map's own hints):")
    for name, (x, y), (hx, hy) in CHECKS:
        px = (x - overview["pos_x"]) / overview["scale"] / size
        py = (overview["pos_y"] - y) / overview["scale"] / size
        print(f"  {name:8s} -> ({px:.3f},{py:.3f})   hint ({overview[hx]:.2f},{overview[hy]:.2f})"
              f"   d=({px-overview[hx]:+.3f},{py-overview[hy]:+.3f})")

    radar = {
        "dataUri": "data:image/png;base64,"
                   + base64.b64encode(RADAR_PNG.read_bytes()).decode("ascii"),
        "pos_x": overview["pos_x"],
        "pos_y": overview["pos_y"],
        "scale": overview["scale"],
        "size": size,
        "hints": {key: overview[key] for key in ("CTSpawn_x", "CTSpawn_y", "TSpawn_x",
                                                 "TSpawn_y", "bombA_x", "bombA_y",
                                                 "bombB_x", "bombB_y")},
    }

    html = TEMPLATE.read_text(encoding="utf-8")
    html = html.replace("__ZONES__", json.dumps([list(box) for box in ZONE_BOXES], separators=(",", ":")))
    html = html.replace("__RADAR__", json.dumps(radar, separators=(",", ":")))
    html = html.replace("__DATA__", payload)
    for token in ("__DATA__", "__ZONES__", "__RADAR__"):
        if token in html:
            raise SystemExit(f"placeholder {token} left in output")
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size/1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
