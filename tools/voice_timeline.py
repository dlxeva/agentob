"""把 BPSC 里的语音解码成 **时间轴对齐** 的单人 wav，供 whisper 转写。

要点：不是把各段首尾相接，而是按 startTick 插进一条覆盖整场比赛的静音轨，
这样 whisper 输出的时间戳就等于"比赛内时间"，可以直接换回 tick / 回合 / 击杀。

用法::

    python tools/voice_timeline.py <sample.bin> <out_dir> [--rate 16000] [--only b1t,donk666]

输出:: <out_dir>/<player>.timeline.wav  （16 kHz 单声道，tick 0 → 最后一句话）
"""
from __future__ import annotations

import array
import ctypes
import json
import pathlib
import sys
import wave

SR_OUT = 16000
MAX_FRAMES = 5760 * 8


def parse(path: pathlib.Path):
    raw = path.read_bytes()
    if raw[:4] != b"BPSC":
        raise SystemExit("不是 BPSC 容器")
    i = int.from_bytes(raw[8:12], "little")
    meta = json.loads(raw[12:12 + i].decode("utf-8", "ignore"))
    y = meta["slotCount"] * len(meta["players"])
    s = meta["shotCount"]
    m = sum(q["sampleCount"] for q in meta["projectiles"])
    g = meta["invSlotCount"] * len(meta["players"])
    u = meta["invItemsLen"]
    npk = sum(q["packetCount"] for q in meta["voice"])
    w = sum(q["byteLen"] for q in meta["voice"])
    pos = (12 + i + 3) & -4
    pos += 3 * y * 4 + 4 * y + 4 * s + 4 * m + 3 * m * 4
    pos += 4 * y                      # health/status/flash/weapon（4 段）
    pos += 2 * s                      # shots 的两个计数段
    pos += 5 * y                      # armor/place/ammo/reserve/defuser（5 段）
    pos += g
    pos = (pos + u + 1) & -2
    pos += 2 * y + 2 * y              # money + equip
    ff = pos
    bb = ff + 2 * npk
    tbl = array.array("H")
    tbl.frombytes(raw[ff:ff + 2 * npk])
    audio = raw[bb:bb + w]
    if sum(tbl) != w:
        raise SystemExit("长度表与音频区不一致")
    return meta, tbl, audio


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    src, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    rate = SR_OUT
    only = None
    args = sys.argv[3:]
    for a in args:
        if a.startswith("--rate="):
            rate = int(a.split("=", 1)[1])
        elif a.startswith("--only="):
            only = set(a.split("=", 1)[1].split(","))
    out.mkdir(parents=True, exist_ok=True)

    meta, tbl, audio = parse(src)
    tr = meta["tickRate"]
    lib = ctypes.CDLL("/opt/homebrew/lib/libopus.dylib")
    lib.opus_decoder_create.restype = ctypes.c_void_p
    lib.opus_decoder_create.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    lib.opus_decode.restype = ctypes.c_int
    lib.opus_decode.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int,
                               ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int]
    lib.opus_decoder_destroy.argtypes = [ctypes.c_void_p]
    buf = (ctypes.c_int16 * MAX_FRAMES)()

    end_tick = max(q["endTick"] for q in meta["voice"]) + tr * 2
    total = int(end_tick / tr * rate)
    print(f"比赛时长 {end_tick/tr:.0f}s → 每条轨道 {total/rate:.0f}s @ {rate}Hz")

    tracks: dict[str, bytearray] = {}
    seg_meta: list[dict] = []
    pkt_pos = byte_pos = 0
    for seg in meta["voice"]:
        n = seg["packetCount"]
        lens = list(tbl[pkt_pos:pkt_pos + n]); pkt_pos += n
        blob = audio[byte_pos:byte_pos + sum(lens)]; byte_pos += sum(lens)
        name = meta["players"][seg["playerIdx"]]["name"]
        if only and name not in only:
            continue
        if not blob or not lens:
            continue
        ch = 2 if (blob[0] >> 2 & 1) else 1
        err = ctypes.c_int()
        dec = lib.opus_decoder_create(48000, ch, ctypes.byref(err))
        pieces, o, ok = [], 0, 0
        for L in lens:
            nb = lib.opus_decode(dec, bytes(blob[o:o + L]), int(L), buf, MAX_FRAMES, 0)
            o += L
            if nb <= 0:
                break
            pieces.append(bytes(bytearray(buf)[:nb * 2])); ok += 1
        lib.opus_decoder_destroy(dec)
        pcm48 = b"".join(pieces)
        if not pcm48:
            continue
        # 48k → rate：整数倍时按组求平均，否则线性抽点
        ratio = 48000 / rate
        src_i = array.array("h"); src_i.frombytes(pcm48)
        k = int(ratio)
        if abs(ratio - k) < 1e-9:
            dst = array.array("h", [int(sum(src_i[i:i + k]) / k) for i in range(0, len(src_i) - k + 1, k)])
        else:
            dst = array.array("h", [src_i[min(int(n2 * ratio), len(src_i) - 1)] for n2 in range(int(len(src_i) / ratio))])
        pcm = dst.tobytes()
        if name not in tracks:
            tracks[name] = bytearray(total * 2)
        off = int(seg["startTick"] / tr * rate) * 2
        if off + len(pcm) <= len(tracks[name]):
            tracks[name][off:off + len(pcm)] = pcm
        seg_meta.append({"player": name, "startTick": seg["startTick"], "endTick": seg["endTick"],
                         "sec": round(seg["startTick"] / tr, 2), "dur": round(len(pcm) / 2 / rate, 2),
                         "pkts": ok})

    for name, tb in tracks.items():
        p = out / f"{name}.timeline.wav"
        with wave.open(str(p), "wb") as f:
            f.setnchannels(1); f.setsampwidth(2); f.setframerate(rate); f.writeframes(bytes(tb))
        print(f"  {name:<14}{p.stat().st_size/1e6:>7.1f} MB  {total/rate:>6.0f}s")
    (out / "segments.json").write_text(json.dumps(seg_meta, ensure_ascii=False, indent=1))
    print(f"共 {len(tracks)} 条轨道，段元数据 {len(seg_meta)} 条 → {out}/segments.json")
    return 0


if __name__ == "__main__":
    sys.exit(main())
