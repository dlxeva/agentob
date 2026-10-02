"""把 cstools 的 BPSC 容器转成 AgentOB 播放器能直接读的 data.json。

数据来源逆向自 cstools 前端的 decodePlayback()（见 docs/voice-in-demos-v0.md）。
产出的字段名与 player/extract.py 的输出对齐，播放器无需改动即可加载；
额外多一个 "voice" 字段（语音时间线），供音轨层使用。

用法::

    python tools/bpsc_to_player.py <sample.bin> <aligned.json> <out.json>
"""
from __future__ import annotations

import array
import json
import pathlib
import sys


def read_bpsc(path: pathlib.Path):
    raw = path.read_bytes()
    if raw[:4] != b"BPSC":
        raise SystemExit("不是 BPSC 容器")
    i = int.from_bytes(raw[8:12], "little")
    j = json.loads(raw[12:12 + i].decode("utf-8", "ignore"))
    P = len(j["players"]); sc = j["slotCount"]; y = sc * P
    s = j["shotCount"]; m = sum(q["sampleCount"] for q in j["projectiles"])
    g = j["invSlotCount"] * P; u = j["invItemsLen"]
    npk = sum(q["packetCount"] for q in j["voice"])
    S = (12 + i + 3) & -4
    b = S + 3 * y * 4
    A = b + 4 * y
    x2 = A + 4 * s
    C = x2 + 4 * m
    v = C + 3 * m * 4
    E = v + y; T = E + y; k = T + y; O = k + y
    R = O + s; N = R + s
    U = N + y; PP = U + y; QQ = PP + y; D = QQ + y; L = D + y
    I = L + g
    jj = (I + u + 1) & -2
    M = jj + 2 * y
    FF = M + 2 * y
    data = {
        "pos": array.array("f"), "yaw": array.array("f"),
        "hp": raw[v:E], "status": raw[E:T], "weapon": raw[k:O],
        "place": raw[U:PP], "money": array.array("H"),
    }
    data["pos"].frombytes(raw[S:S + 3 * y * 4])
    data["yaw"].frombytes(raw[b:b + 4 * y])
    data["money"].frombytes(raw[jj:jj + 2 * y])
    data["proj_tick"] = array.array("i"); data["proj_tick"].frombytes(raw[x2:x2 + 4 * m])
    data["proj_pos"] = array.array("f"); data["proj_pos"].frombytes(raw[C:C + 3 * m * 4])
    return j, data, P, sc, y


def main() -> int:
    if len(sys.argv) < 4:
        print(__doc__)
        return 2
    src, aligned = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    out = pathlib.Path(sys.argv[3])
    meta, d, P, sc, y = read_bpsc(src)
    tr = meta["tickRate"]; stride = meta["sampleStride"]
    # tick 归一化基准：整场从 0 开始（与 Liquid 那场口径一致；热身段位置全是 0 也会被丢掉）
    T0 = meta["rounds"][0]["startTick"]

    def nz(t):
        return int(t) - T0
    players = meta["players"]
    # 只保留真人玩家（bot 无语音、也不参与分析）
    real_idx = [i for i, p in enumerate(players) if not p.get("bot")]
    real_idx = real_idx[:10]
    names = [players[i]["name"] for i in real_idx]
    assert len(names) == 10, f"真人玩家 {len(names)} 个，预期 10"

    # 队伍：用每帧的 place（TSpawn / CTSpawn）判定，换边自动正确
    ts = meta["places"].index("TSpawn")
    cs = meta["places"].index("CTSpawn")

    def team_code(slot: int, p_idx: int) -> int:
        v = d["place"][slot * P + p_idx]
        if v == ts:
            return 1          # T
        if v == cs:
            return 0          # CT
        return 1 if (d["status"][slot * P + p_idx] & 2) == 0 else 0

    # 回合边界（tick 区间）
    rounds = meta["rounds"]
    bounds = {str(r["round"]): [nz(r["startTick"]), nz(r["endTick"])] for r in rounds}

    def round_of(tick: int):
        for r in rounds:
            if r["startTick"] <= tick <= r["endTick"]:
                return r["round"]
        prev = None
        for r in rounds:
            if r["startTick"] > tick:
                break
            prev = r["round"]
        return prev if prev is not None else rounds[0]["round"]

    # frames：[round, [tick, x,y,hp,alive,yaw,weapon,teamCode, ...×10]]
    frames = []
    first_tick = T0
    for slot in range(sc):
        tick = slot * stride
        if tick < first_tick:
            continue
        ent = [tick]
        for p_i in real_idx:
            base_i = slot * P + p_i
            x = d["pos"][base_i * 3]
            yy = d["pos"][base_i * 3 + 1]
            hp = int(d["hp"][base_i])
            ent += [round(x, 1), round(yy, 1), hp, 1 if hp > 0 else 0,
                    round(float(d["yaw"][base_i]), 1), int(d["weapon"][base_i]), team_code(slot, p_i)]
        frames.append([round_of(tick), [nz(tick)] + ent[1:]])

    # kills：steamid → 玩家索引
    sid2idx = {p.get("steamid"): k for k, p in enumerate(players)}
    idx_remap = {players[i].get("steamid"): k for k, i in enumerate(real_idx)}
    kills = []
    for kk in meta["kills"]:
        a_sid, v_sid = kk.get("attacker"), kk.get("victim")
        if a_sid not in idx_remap or v_sid not in idx_remap:
            continue
        a, v = idx_remap[a_sid], idx_remap[v_sid]
        w = kk.get("weaponIdx", 0)
        kills.append({"tick": nz(kk["tick"]), "r": round_of(kk["tick"]),
                      "a": a, "v": v,
                      "w": meta["weapons"][w] if isinstance(w, int) and w < len(meta["weapons"]) else str(w),
                      "hs": bool(kk.get("headshot"))})

    # 语音时间线（可选）
    voice = []
    if aligned.exists():
        voice = [v for v in json.loads(aligned.read_text(encoding="utf-8")) if v["player"] in names]
        # 给每条语音标上"当时所属阵营"（跟随换边；播放器按此做 CT/T 切换）
        def team_at(tick: int, name: str):
            slot = min(tick // stride, sc - 1)
            k = names.index(name)
            return "CT" if team_code(slot, real_idx[k]) == 0 else "T"
        for v in voice:
            v["team"] = team_at(int(v["tick"]), v["player"])
            v["tick"] = nz(v["tick"])
            v["t"] = round(v["tick"] / tr, 2)

    # --- 投掷物：把 nades/projectiles 摊成播放器要的 throws/effects/trajs ---
    throws, effects, trajs = [], [], []
    for nd in meta["nades"]:
        effects.append({"t": round(nd["startTick"] / tr, 2), "kind": nd["kind"],
                        "x": round(nd["x"], 1), "y": round(nd["y"], 1)})
        throws.append({"tick": nd["startTick"], "kind": nd["kind"], "owner": None})
    cursor = 0
    for pr in meta["projectiles"]:
        n = pr["sampleCount"]
        pts = [[int(d["proj_tick"][cursor + q]),
                round(float(d["proj_pos"][(cursor + q) * 3]), 1),
                round(float(d["proj_pos"][(cursor + q) * 3 + 1]), 1)] for q in range(n)]
        cursor += n
        t_idx = pr.get("throwerIdx")
        owner = names[idx_remap[players[t_idx].get("steamid")]] if (
            t_idx is not None and players[t_idx].get("steamid") in idx_remap) else None
        trajs.append({"t0": pr["startTick"], "t1": pr["endTick"], "kind": pr["kind"],
                      "owner": owner, "pts": pts})

    # --- 最小 stats（教练视图用）：从 hits 累伤害算 ADR ---
    dmg = [0] * 10
    for h in meta["hits"]:
        a = h.get("attackerIdx")
        if a is not None and players[a].get("steamid") in idx_remap:
            dmg[idx_remap[players[a]["steamid"]]] += int(h.get("dmg", 0))
    n_rounds = max(1, len(rounds))
    stats = {
        "players": [{"name": n, "k": sum(1 for k in kills if k["a"] == k2),
                     "d": sum(1 for k in kills if k["v"] == k2), "a": 0,
                     "hs": sum(1 for k in kills if k["a"] == k2 and k["hs"]),
                     "dmg": dmg[k2], "adr": round(dmg[k2] / n_rounds, 1),
                     "ok": 0, "od": 0, "k2": 0, "k3": 0, "k4": 0, "util": 0}
                    for k2, n in enumerate(names)],
        "rounds": [{"r": r["round"], "winner": r["winnerSide"].upper()[:2], "reason": "",
                    "kills": sum(1 for k in kills if k["r"] == r["round"]),
                    "fb": None, "econ": {}} for r in rounds],
        "roundCount": n_rounds,
    }

    payload = {
        "meta": {
            "match": "team_b1t vs team_Magnojezzz (FACEIT)",
            "demoSha": src.name,
            "map": ("de_" + meta["mapName"]) if not str(meta["mapName"]).startswith("de_") else meta["mapName"],
            "rounds": [r["round"] for r in rounds],       # 播放器要的是数组
            "stride": stride, "tickRate": tr, "mode": "player",
            "hasVoice": bool(voice),
            "teamT": meta.get("teams", {}).get("t"),
            "teamCT": meta.get("teams", {}).get("ct"),
            "scoreT": sum(1 for r in rounds if r["winnerSide"] == "t"),
            "scoreCT": sum(1 for r in rounds if r["winnerSide"] == "ct"),
        },
        "director": None,
        "grenades": {
            "colors": {"smoke": "#8FA3B8", "flash": "#FFD166", "he": "#E86D4A", "fire": "#F07A3C"},
            "throws": throws, "effects": effects, "trajs": trajs, "economy": {},
            # 模板会读 c4_events / c —— 缺任何一个都会让 boot 中断（回合按钮就没了）
            "c4_events": [{"t": round(c["tick"] / tr, 2), "kind": c.get("state", "")} for c in meta.get("c4", [])],
            "c": [{"tick": b["plantTick"], "x": round(b["x"], 1), "y": round(b["y"], 1),
                   "site": b.get("site"), "defuseTick": b.get("defuseTick")} for b in meta.get("bomb", [])],
        },
        "stats": stats,
        "players": [{"name": n, "team": "CT" if team_code(40, real_idx[k]) == 0 else "T"}
                    for k, n in enumerate(names)],
        "teamNames": {"0": "CT", "1": "T"},
        "weapons": meta["weapons"],
        "frames": frames,
        "kills": kills,
        "roundBounds": bounds,
        "voice": voice,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"写出 {out}（{out.stat().st_size/1e6:.1f} MB）")
    print(f"  帧 {len(frames)}｜击杀 {len(kills)}｜回合 {len(bounds)}｜语音 {len(voice)} 条")
    print(f"  玩家: {', '.join(p['name'] + '(' + p['team'] + ')' for p in payload['players'][:5])} ...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
