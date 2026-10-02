"""从 cstools 的 BPSC 容器提取语音并解码为 wav。

布局逆向自 cstools 前端的 decodePlayback()（见 docs/voice-in-demos-v0.md）：
  · 12 字节头 -> PBSC magic / 保留 / JSON 长度
  · JSON（含 players / rounds / kills / voice[{playerIdx,startTick,endTick,packetCount,byteLen}]）
  · 一大段定长数组区（采样、投掷物、背包…）
  · 偏移 F：Uint16 长度表 —— 每个网络包的字节数（累加即 packetOffsets）
  · 偏移 B：音频字节区（按 voice 段的顺序、段内按包顺序）
解码用系统 libopus（macOS: brew install opus）。

用法: python tools/bpsc_voice.py <sample.bin> <out_dir>
"""
from __future__ import annotations

import array
import ctypes
import json
import pathlib
import sys
import wave
from collections import defaultdict

SR = 48000
MAX_FRAMES = 5760 * 8          # 缓冲上限：够放 960ms 的多帧包


def parse(path: pathlib.Path):
    raw = path.read_bytes()
    if raw[:4] != b"BPSC":
        raise SystemExit("不是 BPSC 容器（前 4 字节应为 BPSC）")
    i = int.from_bytes(raw[8:12], "little")
    meta = json.loads(raw[12:12 + i].decode("utf-8", "ignore"))
    P = len(meta["players"])
    y = meta["slotCount"] * P
    s = meta["shotCount"]
    m = sum(q["sampleCount"] for q in meta["projectiles"])
    g = meta["invSlotCount"] * P
    u = meta["invItemsLen"]
    npk = sum(q["packetCount"] for q in meta["voice"])
    w = sum(q["byteLen"] for q in meta["voice"])

    off = (12 + i + 3) & -4
    off += 3 * y * 4 + 4 * y                     # 采样位置 + yaw
    off += 4 * s + 4 * m + 3 * m * 4             # shots.tick + proj.tick + proj.pos
    off += y * 5                                  # health/status/flash/weapon/armor? 逐段累加
    # 逐段（严格照抄 decodePlayback 的顺序）
    pos = (12 + i + 3) & -4
    pos += 3 * y * 4          # samples.positions
    pos += 4 * y              # samples.yaw
    pos += 4 * s              # shots.tick
    pos += 4 * m              # projectile ticks
    pos += 3 * m * 4          # projectile pos
    for _ in range(4):        # health, status, flash, weapon
        pos += y
    pos += 2 * s              # shots 的两个 y 段（原码 R=O+s, N=R+s）
    for _ in range(5):        # armor, place, ammo, reserve, defuser
        pos += y
    pos += g                  # inventory counts
    pos = (pos + u + 1) & -2
    pos += 2 * y              # money
    pos += 2 * y              # equip
    ff = pos                  # ← 长度表
    bb = ff + 2 * npk         # ← 音频字节区

    tbl = array.array("H")
    tbl.frombytes(raw[ff:ff + 2 * npk])
    audio = raw[bb:bb + w]
    if sum(tbl) != w:
        raise SystemExit(f"长度表累加 {sum(tbl)} != 音频总字节 {w}")
    return meta, tbl, audio


def decode(meta, tbl, audio, out_dir: pathlib.Path):
    lib = ctypes.CDLL("/opt/homebrew/lib/libopus.dylib")
    lib.opus_decoder_create.restype = ctypes.c_void_p
    lib.opus_decoder_create.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_int)]
    lib.opus_decode.restype = ctypes.c_int
    lib.opus_decode.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int,
                               ctypes.POINTER(ctypes.c_int16), ctypes.c_int, ctypes.c_int]
    lib.opus_decoder_destroy.argtypes = [ctypes.c_void_p]

    out_dir.mkdir(parents=True, exist_ok=True)
    buf = (ctypes.c_int16 * MAX_FRAMES)()
    pkt_pos = byte_pos = 0
    per_player: dict[str, list[bytes]] = defaultdict(list)
    nseg = pok = ptot = 0
    for seg in meta["voice"]:
        n = seg["packetCount"]
        lens = list(tbl[pkt_pos:pkt_pos + n])
        pkt_pos += n
        blob = audio[byte_pos:byte_pos + sum(lens)]
        byte_pos += sum(lens)
        if not blob or not lens:
            continue
        ch = 2 if (blob[0] >> 2 & 1) else 1
        err = ctypes.c_int()
        dec = lib.opus_decoder_create(SR, ch, ctypes.byref(err))
        if not dec:
            continue
        pieces, o, ok = [], 0, 0
        for L in lens:
            nb = lib.opus_decode(dec, bytes(blob[o:o + L]), int(L), buf, MAX_FRAMES, 0)
            o += L
            if nb <= 0:
                break
            pieces.append(bytes(bytearray(buf)[: nb * 2]))
            ok += 1
        lib.opus_decoder_destroy(dec)
        nm = meta["players"][seg["playerIdx"]]["name"]
        per_player[nm].append(b"".join(pieces))
        nseg += 1
        pok += ok
        ptot += n

    print(f"段 {nseg} | 包解出 {pok}/{ptot} ({pok/max(ptot,1):.1%})")
    for nm, chunks in per_player.items():
        pcm = b"".join(chunks)
        if not pcm:
            continue
        with wave.open(str(out_dir / f"voice_{nm}.wav"), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(SR)
            f.writeframes(pcm)
        print(f"  {nm:<14}{len(chunks):>4} 段 {len(pcm)/2/SR:>7.1f}s  -> voice_{nm}.wav")


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        raise SystemExit(2)
    meta, tbl, audio = parse(pathlib.Path(sys.argv[1]))
    print(f"players={len(meta['players'])} 段={len(meta['voice'])} 包={len(tbl)} 音频={len(audio):,}B")
    decode(meta, tbl, audio, pathlib.Path(sys.argv[2]))
