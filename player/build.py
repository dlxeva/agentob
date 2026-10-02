"""内联 player/data.json + 雷达底图 + 区域定义成单文件播放器页面。

  python player/extract.py   ->  player/data.json
  python player/build.py     ->  player/index.html
"""
from __future__ import annotations

import base64
import json
import re
import struct
from pathlib import Path

from agentob.mirage_zones import ZONE_BOXES

import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TEMPLATE = HERE / "index.template.html"
DATA = Path(sys.argv[1]) if len(sys.argv) > 1 else HERE / "data.json"
ASSETS = ROOT / "viz" / "assets"          # 复用雷达底图（Valve 资产，本地）
RADAR_PNG = ASSETS / "de_mirage.png"
RADAR_TXT = ASSETS / "de_mirage.txt"
OUT = Path(sys.argv[2]) if len(sys.argv) > 2 else HERE / "index.html"

CHECKS = (
    ("t_spawn", (1250.0, -150.0), ("TSpawn_x", "TSpawn_y")),
    ("a_site", (-289.30, -2173.16), ("bombA_x", "bombA_y")),
    ("b_site", (-2000.38, 374.64), ("bombB_x", "bombB_y")),
)


def png_size(path: Path) -> int:
    with path.open("rb") as handle:
        if handle.read(8) != b"\x89PNG\r\n\x1a\n":
            raise SystemExit(f"{path} is not a PNG")
        handle.read(4)
        if handle.read(4) != b"IHDR":
            raise SystemExit("missing IHDR")
        width, _height = struct.unpack(">II", handle.read(8))
    return width


def parse_overview(path: Path) -> dict[str, float]:
    text = path.read_text(encoding="utf-8", errors="replace")
    keys = ("pos_x", "pos_y", "scale", "TSpawn_x", "TSpawn_y", "bombA_x", "bombA_y",
            "bombB_x", "bombB_y", "CTSpawn_x", "CTSpawn_y")
    values = {}
    for key in keys:
        m = re.search(rf'"{key}"\s+"([-0-9.]+)"', text)
        if m:
            values[key] = float(m.group(1))
    return values


def main() -> int:
    payload = DATA.read_text(encoding="utf-8")
    if "</script" in payload:
        raise SystemExit("data.json contains a script terminator")
    overview = parse_overview(RADAR_TXT)
    size = png_size(RADAR_PNG)
    for name, (x, y), (hx, hy) in CHECKS:
        px = (x - overview["pos_x"]) / overview["scale"] / size
        py = (overview["pos_y"] - y) / overview["scale"] / size
        print(f"  {name:8s} -> ({px:.3f},{py:.3f})  hint ({overview[hx]:.2f},{overview[hy]:.2f})")

    radar = {
        "dataUri": "data:image/png;base64," + base64.b64encode(RADAR_PNG.read_bytes()).decode("ascii"),
        "pos_x": overview["pos_x"], "pos_y": overview["pos_y"], "scale": overview["scale"], "size": size,
    }
    html = TEMPLATE.read_text(encoding="utf-8")
    html = html.replace("__ZONES__", json.dumps([list(b) for b in ZONE_BOXES], separators=(",", ":")))
    html = html.replace("__RADAR__", json.dumps(radar, separators=(",", ":")))
    html = html.replace("__DATA__", payload)
    for token in ("__DATA__", "__ZONES__", "__RADAR__"):
        if token in html:
            raise SystemExit(f"placeholder {token} left")
    OUT.write_text(html, encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size/1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
