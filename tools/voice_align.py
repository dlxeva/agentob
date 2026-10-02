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

SRT_RE = re.compile(r"(\d+):(\d+):([\d.,]+)\s*-->\s*(\d+):(\d+):([\d.,]+)")
# whisper 的经典幻觉（静音/噪声段会稳定吐出这些"字幕文件署名"）
HALLUC = re.compile(
    r"Редактор субтитров|Корректор|Продолжение следует|Субтитры|Amara\.org|"
    r"Политика конфиденциальности|Подписывайтесь|www\.|http|"
    r"Слышь, фашен|Я люблю тебя|Продолжение следует", re.I)


def _sec(h, m, s) -> float:
    """SRT 用逗号做小数分隔（00:00:03,680），也兼容小数点。"""
    return int(h) * 3600 + int(m) * 60 + float(s.replace(",", "."))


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
        t0 = _sec(m.group(1), m.group(2), m.group(3))
        t1 = _sec(m.group(4), m.group(5), m.group(6))
        text = " ".join(lines[2:]).strip()
        if (text and not re.fullmatch(r"\[[^\[\]]{0,24}\]", text)     # [BLANK_AUDIO] / [Mas] / [Music] …
                and not HALLUC.search(text)):                              # 幻觉句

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
        """落在回合内就返回该回合；落在回合间隙（换局/刀局）就归到上一个回合。"""
        for r in rounds:
            if r["startTick"] <= tick <= r["endTick"]:
                return r["round"]
        prev = None
        for r in rounds:
            if r["startTick"] > tick:
                break
            prev = r["round"]
        return prev if prev is not None else rounds[0]["round"]   # 开场/刀局归 R1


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
        sid2name = {p.get("steamid"): p["name"] for p in meta["players"]}
        return {"dt": round(d / tr, 1),
                "killer": sid2name.get(k.get("attacker")),
                "victim": sid2name.get(k.get("victim"))}

    # 读段元数据（每段的精确 tick）：既用来校正 whisper 的时间戳，也用来屏蔽幻觉
    seg_file = tl / "segments.json"
    segs = json.loads(seg_file.read_text(encoding="utf-8")) if seg_file.exists() else []
    by_player_segs: dict[str, list[dict]] = {}
    for s in segs:
        by_player_segs.setdefault(s["player"], []).append(s)
    for v in by_player_segs.values():
        v.sort(key=lambda s: s["startTick"])

    def find_seg(player: str, tick0: int, tick1: int):
        """条目若与某个真实语音段重叠就返回该段；否则视为幻觉/空转（丢弃）。"""
        sl = by_player_segs.get(player)
        if not sl:
            return None
        win = int(tr * 1)
        for s in sl:
            if tick0 <= s["endTick"] + win and tick1 >= s["startTick"] - win:
                return s
        return None

    items, dropped, seen = [], 0, {}
    for srt in sorted(tl.glob("*.srt")):
        player = srt.name.replace(".timeline.srt", "").replace(".srt", "")
        for e in read_srt(srt):
            seg = find_seg(player, int(e["t0"] * tr), int(e["t1"] * tr))
            if seg is None:
                dropped += 1          # 落在"该玩家没说话"的时段 → whisper 幻觉/空转
                continue
            tick = int(seg["startTick"])              # 用真实段的起点校正时间
            if e["text"].lstrip().startswith("[M]"):      # whisper 的音乐/噪声标记
                dropped += 1
                continue
            norm = re.sub(r"\W+", " ", e["text"].lower()).strip()
            key = (player, norm)
            prev_t = seen.get(key)
            if prev_t is not None and tick - prev_t < tr * 10:   # 只在 20s 内重复 → 静音幻觉
                dropped += 1
                continue
            seen[key] = tick
            rnd = round_of(tick)
            nk = near_kill(tick)
            items.append({"player": player, "t": round(tick / tr, 2), "t_end": round(e["t1"], 2),
                          "tick": tick, "round": rnd, "text": e["text"], "near_kill": nk})
    items.sort(key=lambda x: (x["t"], x["player"]))
    out.write_text(json.dumps(items, ensure_ascii=False, indent=1), encoding="utf-8")

    tot = len(items)
    by_r = {}
    for it in items:
        by_r.setdefault(it["round"], 0)
        by_r[it["round"]] += 1
    print(f"语音条目 {tot} 条（丢弃幻觉/空转 {dropped} 条）→ {out}")
    rnds = [r for r in by_r if r]
    if rnds:
        print(f"覆盖回合 {min(rnds)}–{max(rnds)}（{len(rnds)} 个回合有语音）")
    else:
        print("（没有可对齐的条目）")
    print(f"落在击杀 ±4s 内的 {sum(1 for i in items if i['near_kill'])} 条")
    print("\n前 12 条：")
    for it in items[:12]:
        nk = it["near_kill"]
        tag = f"  [击杀 {nk['killer']}>{nk['victim']} {nk['dt']:+.1f}s]" if nk else ""
        print(f"  R{it['round']} {it['t']:>7.1f}s {it['player']:<12} {it['text'][:70]}{tag}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
