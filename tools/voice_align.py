"""把 whisper 的 SRT 转写换回 tick / 回合 / 击杀，产出带时间线的语音流水。

链路：BPSC 语音 → tools/voice_timeline.py（时间轴对齐 wav）→ whisper -osrt
      → 本脚本：秒 → tick(=秒*tickRate) → 回合 → 最近击杀

用法::

    python tools/voice_align.py <sample.bin> <tl_dir> [out.json]

输出：按时间排序的语音条目（跨玩家合并），每条带 round / tick / 邻近击杀。
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

SRT_RE = re.compile(r"(\d+):(\d+):([\d.]+)\s*-->\s*(\d+):(\d+):([\d.]+)")


def read_bpsc_meta(path: pathlib.Path) -> dict:
    raw = path.read_bytes()
    if raw[:4] != b"BPSC":
        raise SystemExit("不是 BPSC 容器")
    i = int.from_bytes(raw[8:12], "little")
    return json.loads(raw[12:12 + i].decode("utf-8", "ignore"))


def read_srt(p: pathlib.Path) -> list[dict]:
    out = []
    for blk in p.read_text(encoding="utf-8", errors="ignore").strip().split("\n\n"):
        lines = [x for x in blk.strip().split("\n") if x.strip()]
        if len(lines) < 3:
            continue
        m = SRT_RE.search(lines[1])
        if not m:
            continue
        t0 = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
        t1 = int(m.group(4)) * 3600 + int(m.group(5)) * 60 + float(m.group(6))
        text = " ".join(lines[2:]).strip()
        if text:
            out.append({"t0": t0, "t1": t1, "text": text})
    return out


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    src = pathlib.Path(sys.argv[1])
    tl = pathlib.Path(sys.argv[2])
    out = pathlib.Path(sys.argv[3]) if len(sys.argv) > 3 else tl / "voice_timeline.json"
    meta = read_bpsc_meta(src)
    tr = meta["tickRate"]
    rounds = meta["rounds"]
    kills = meta["kills"]
    names = [p["name"] for p in meta["players"]]

    def round_of(tick: int):
        for r in rounds:
            if r["startTick"] <= tick <= r["endTick"]:
                return r["round"]
        return None

    kills_sorted = sorted(kills, key=lambda k: k["tick"])
    def near_kill(tick: int, win: int = int(tr * 4)):
        best = None
        for k in kills_sorted:
            d = k["tick"] - tick
            if abs(d) <= win:
                if best is None or abs(d) < abs(best[0]):
                    best = (d, k)
            elif d > win:
                break
        if not best:
            return None
        d, k = best
        return {"dt": round(d / tr, 1),
                "killer": names[k["attacker"]] if isinstance(k["attacker"], int) and k["attacker"] < len(names) else None,
                "victim": names[k["victim"]] if isinstance(k["victim"], int) and k["victim"] < len(names) else None}

    items = []
    for srt in sorted(tl.glob("*.srt")):
        player = srt.name.replace(".timeline.srt", "").replace(".srt", "")
        for e in read_srt(srt):
            tick = int(e["t0"] * tr)
            rnd = round_of(tick)
            nk = near_kill(tick)
            items.append({"player": player, "t": round(e["t0"], 2), "t_end": round(e["t1"], 2),
                          "tick": tick, "round": rnd, "text": e["text"], "near_kill": nk})
    items.sort(key=lambda x: (x["t"], x["player"]))
    out.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")

    tot = len(items)
    by_r = {}
    for it in items:
        by_r.setdefault(it["round"], 0)
        by_r[it["round"]] += 1
    print(f"语音条目 {tot} 条 → {out}")
    print(f"覆盖回合 {min(r for r in by_r if r)}–{max(r for r in by_r if r)}（{(len(by_r)-1) if None in by_r else len(by_r)} 个回合有语音）")
    print(f"落在击杀 ±4s 内的 {sum(1 for i in items if i['near_kill'])} 条")
    print("\n前 12 条：")
    for it in items[:12]:
        nk = it["near_kill"]
        tag = f"  [击杀 {nk['killer']}>{nk['victim']} {nk['dt']:+.1f}s]" if nk else ""
        print(f"  R{it['round']} {it['t']:>7.1f}s {it['player']:<12} {it['text'][:70]}{tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
