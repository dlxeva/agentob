"""从 CS2 demo 导出语音（每段带 wav 头，可直接播放）。

前提：**demo 本身必须含语音**。
  - ❌ HLTV 公开 demo、Valve 匹配/Premier demo：默认不含（本机 37 场实测全为 0）
  - ✅ FACEIT demo（需登录 match room 下载）、自建服务器 + tv_relayvoice 1 / 插件

用法::

    python tools/voice_export.py <demo.dem> <out_dir>

输出::

    <out_dir>/voice/<steamid>/<tick>.wav
    <out_dir>/voice/index.csv          # tick, steamid, bytes, seconds
"""
from __future__ import annotations

import csv
import pathlib
import sys

import demoparser2


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    demo, out_root = sys.argv[1], pathlib.Path(sys.argv[2])
    voice_dir = out_root / "voice"
    voice_dir.mkdir(parents=True, exist_ok=True)

    parser = demoparser2.DemoParser(demo)
    chunks = parser.parse_voice()
    if not chunks:
        print(f"这份 demo 不含语音（parse_voice 返回 0 条）：{demo}")
        print("→ HLTV / Valve 匹配 demo 默认没有；需要 FACEIT 或自建 SourceTV 录的 demo。")
        return 3

    rows = []
    by_player: dict[int, int] = {}
    for c in chunks:
        sid = int(c["steamid"])
        tick = int(c["tick"])
        raw = c["bytes"]                       # 已含 wav 头
        d = voice_dir / str(sid)
        d.mkdir(parents=True, exist_ok=True)
        (d / f"{tick:09d}.wav").write_bytes(raw)
        rows.append((tick, sid, len(raw), round(len(raw) / 32000, 2)))   # 48k mono ~64kbps 粗估
        by_player[sid] = by_player.get(sid, 0) + 1

    with (voice_dir / "index.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["tick", "steamid", "bytes", "approx_seconds"])
        w.writerows(sorted(rows))

    print(f"导出 {len(rows)} 段语音 → {voice_dir}")
    print("按玩家：")
    for sid, n in sorted(by_player.items(), key=lambda kv: -kv[1]):
        print(f"  {sid}: {n} 段")
    return 0


if __name__ == "__main__":
    sys.exit(main())
