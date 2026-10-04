"""内联 player/data.json + 雷达底图 + 区域定义成单文件播放器页面。

  python player/extract.py   ->  player/data.json
  python player/build.py     ->  player/index.html
"""
from __future__ import annotations

import base64
import hashlib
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
RADARS_DIR = ASSETS / "radars"          # 主流赛事地图的雷达底图 + Valve 标定（同 overviews 格式）
RADAR_PNG = ASSETS / "de_mirage.png"    # 兼容旧路径
RADAR_TXT = ASSETS / "de_mirage.txt"
OUT = HERE / "index.html"
LABELS = {"liquid-nrg": "Liquid vs NRG（HLTV·无语音）",
          "faceit": "FACEIT 样本（含语音字幕）"}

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


def verify_summary_binding(data: dict, summary: dict) -> None:
    """Refuse mixing a round summary with another parse or stale loadout."""
    data_sources=data.get("meta", {}).get("sources") or {}
    summary_sources=summary.get("sources") or {}
    for key in ("ticks", "events", "loadout", "demo"):
        fact=summary_sources.get(key) or {}
        reference=data_sources.get(key) or {}
        if not fact.get("available") or not reference.get("available"):
            raise SystemExit(f"摘要来源未核对：{key}")
        if (fact.get("sha256"),fact.get("bytes")) != (reference.get("sha256"),reference.get("bytes")):
            raise SystemExit(f"摘要与播放数据来源不一致：{key}")
        path=Path(fact["path"])
        if not path.is_file() or path.stat().st_size!=fact["bytes"]:
            raise SystemExit(f"摘要来源已改变：{key}")
        digest=hashlib.sha256()
        with path.open("rb") as stream:
            for block in iter(lambda:stream.read(1024*1024),b""):
                digest.update(block)
        if digest.hexdigest()!=fact["sha256"]:
            raise SystemExit(f"摘要来源指纹已改变：{key}")
    numbers=[row["round"] for row in summary.get("rounds", [])]
    if numbers!=data["meta"]["rounds"]:
        raise SystemExit("摘要与播放数据的回合范围不一致")
    stats={r["r"]:r for r in (data.get("stats") or {}).get("rounds", [])}
    for row in summary["rounds"]:
        if row["round"] in stats and row["kills"]!=stats[row["round"]]["kills"]:
            raise SystemExit(f"摘要与战绩击杀口径不一致：R{row['round']}")


def main() -> int:
    # 支持多 demo：--demo <名字>=<json路径> 可重复；不给就退回单 demo（player/data.json）
    # --summary <名字>=<summary.json路径> 可重复：回合摘要（分析台首页数据），可选
    specs, out_path, default_id = [], OUT, None
    summaries: dict[str, dict] = {}
    a = sys.argv[1:]
    k = 0
    while k < len(a):
        if a[k] == "--demo" and k + 1 < len(a):
            nm, _, pth = a[k + 1].partition("=")
            specs.append((nm, Path(pth))); k += 2
        elif a[k] == "--summary" and k + 1 < len(a):
            nm, _, pth = a[k + 1].partition("=")
            summaries[nm] = json.loads(Path(pth).read_text(encoding="utf-8")); k += 2
        elif a[k] == "--default" and k + 1 < len(a):
            default_id = a[k + 1]; k += 2
        elif a[k] == "-o" and k + 1 < len(a):
            out_path = Path(a[k + 1]); k += 2
        else:
            k += 1
    if not specs:
        specs = [("liquid-nrg", DATA)]

    blobs = {}
    for nm, pth in specs:
        txt = pth.read_text(encoding="utf-8")
        if "</script" in txt:
            raise SystemExit(f"{pth} 含 script 终止符")
        blobs[nm] = txt          # 直接塞原文，避免二次序列化
    for nm, summary in summaries.items():
        if nm not in blobs:
            raise SystemExit(f"摘要 {nm} 没有对应 demo")
        data = json.loads(blobs[nm])
        verify_summary_binding(data, summary)
    overview = parse_overview(RADAR_TXT)
    size = png_size(RADAR_PNG)
    for name, (x, y), (hx, hy) in CHECKS:
        px = (x - overview["pos_x"]) / overview["scale"] / size
        py = (overview["pos_y"] - y) / overview["scale"] / size
        print(f"  {name:8s} -> ({px:.3f},{py:.3f})  hint ({overview[hx]:.2f},{overview[hy]:.2f})")

    # 收集全部地图的雷达底图 + 标定；播放器按 D.meta.map 选
    radars = {}
    if RADARS_DIR.is_dir():
        for png in sorted(RADARS_DIR.glob("*.png")):
            mp = png.stem
            txt = RADARS_DIR / f"{mp}.txt"
            if not txt.is_file():
                continue
            try:
                ov = parse_overview(txt)
                sz = png_size(png)
            except Exception as e:
                print(f"  ! 跳过 {mp}: {e}")
                continue
            radars[mp] = {
                "dataUri": "data:image/png;base64," + base64.b64encode(png.read_bytes()).decode("ascii"),
                "pos_x": ov["pos_x"], "pos_y": ov["pos_y"], "scale": ov["scale"], "size": sz,
            }
    if not radars:
        radars = {"de_mirage": {
            "dataUri": "data:image/png;base64," + base64.b64encode(RADAR_PNG.read_bytes()).decode("ascii"),
            "pos_x": overview["pos_x"], "pos_y": overview["pos_y"], "scale": overview["scale"], "size": size}}
    print(f"  雷达底图 {len(radars)} 张: {', '.join(sorted(radars))}")
    radar = radars["de_mirage"]
    html = TEMPLATE.read_text(encoding="utf-8")
    html = html.replace("__ZONES__", json.dumps([list(b) for b in ZONE_BOXES], separators=(",", ":")))
    html = html.replace("__RADARS__", json.dumps(radars, separators=(",", ":")))
    html = html.replace("__DEMOS__", "{" + ",".join(f'"{k}":{v}' for k, v in blobs.items()) + "}")
    if default_id is None or default_id not in blobs:
        default_id = specs[0][0]
    html = html.replace("__DEFAULT__", json.dumps(default_id))
    html = html.replace("__DEMO_LIST__", json.dumps([{"id": k, "label": LABELS.get(k, k)} for k, _ in specs],
                                                    ensure_ascii=False, separators=(",", ":")))
    # 回合摘要（可选）。转义 "</" 以免正文里出现 script 终止符。
    sum_json = json.dumps(summaries, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = html.replace("__SUMMARIES__", sum_json)
    for token in ("__DEMOS__", "__DEMO_LIST__", "__DEFAULT__", "__ZONES__", "__RADARS__", "__SUMMARIES__"):
        if token in html:
            raise SystemExit(f"placeholder {token} left")
    out_path.write_text(html, encoding="utf-8")
    print(f"wrote {out_path} ({out_path.stat().st_size/1024:.0f} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
