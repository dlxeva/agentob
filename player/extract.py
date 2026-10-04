"""播放器（工作1）全场数据抽取：整场 demo 的纯事件回放数据，不含导播引擎决策。

与 viz/extract_viz_data.py（导播研究台：R1–R6 + r1_compare 决策 + 硬指标）的区别：
  - 全场 23 回合；
  - 无 POV 决策（镜头由用户在页面上手动跟随，或自由视角）；
  - 无评测指标。

Reads (read-only): derived/*.parquet + loadout.json
Writes: player/data.json
"""
from __future__ import annotations

import bisect
import json
from pathlib import Path

import polars as pl

from analysis_stats import DAMAGE_BASIS, combat_rounds, enemy_health_damage, match_sources

ROOT = Path(__file__).resolve().parents[1]
DERIVED = ROOT / "data" / "derived" / "liquid-vs-nrg-m2-mirage"
OUT = Path(__file__).resolve().parent / "data.json"
STRIDE = 16
TICK_RATE = 64.0


def grenade_kind(gt: str) -> str:
    if "Smoke" in gt:
        return "smoke"
    if "Flash" in gt:
        return "flash"
    if "HE" in gt:
        return "he"
    if "Molotov" in gt or "Incendiary" in gt:
        return "fire"
    return "other"


def main() -> int:
    ticks = pl.read_parquet(DERIVED / "ticks.parquet")
    events = pl.read_parquet(DERIVED / "events.parquet")

    bounds = ticks.group_by("round").agg(pl.col("tick").min().alias("t0"), pl.col("tick").max().alias("t1")).sort("round")
    round_bounds = {int(r): (int(a), int(b)) for r, a, b in bounds.iter_rows()}
    rounds = sorted(round_bounds)
    combat = combat_rounds(events, ticks)
    combat_bounds = {r["r"]: (r["start_tick"], r["end_tick"]) for r in combat}

    def round_of(tick: int) -> int | None:
        for r, (a, b) in round_bounds.items():
            if a <= tick <= b:
                return r
        return None

    players = sorted(ticks["name"].unique().to_list())
    pidx = {name: i for i, name in enumerate(players)}
    team_code = {"CT": 0, "TERRORIST": 1}
    teams_by_round = {
        (int(row["round"]), row["name"]): team_code.get(row["team_name"], 0)
        for row in ticks.select(["round", "name", "team_name"]).unique().iter_rows(named=True)
    }
    teams = {
        row["name"]: ("T" if row["team_name"] == "TERRORIST" else "CT")
        for row in ticks.filter(pl.col("round") == rounds[0])
        .select(["name", "team_name"]).unique().iter_rows(named=True)
    }

    # ---- frames（stride 16，全场）----------------------------------------------------------
    weapons: list[str] = []
    sel = ticks.filter(pl.col("tick") % STRIDE == 0)
    frames_map: dict[int, dict] = {}
    for row in sel.iter_rows(named=True):
        fr = frames_map.setdefault(int(row["tick"]), {"r": int(row["round"]), "p": {}})
        weapon = str(row["active_weapon_name"] or "")
        if weapon not in weapons:
            weapons.append(weapon)
        fr["p"][row["name"]] = (
            round(float(row["X"])), round(float(row["Y"])), int(row["health"]),
            1 if row["is_alive"] else 0, round(float(row["yaw"] or 0.0)),
            weapons.index(weapon), teams_by_round.get((int(row["round"]), row["name"]), 0),
        )

    # ---- kills ---------------------------------------------------------------------------
    kills = []
    for row in events.filter(pl.col("type") == "player_death").sort("tick").iter_rows(named=True):
        atk, vic = row["attacker_name"], row["user_name"]
        rnd = round_of(int(row["tick"]))
        if rnd is None:
            continue
        kills.append({
            "tick": int(row["tick"]), "r": rnd,
            "a": atk if atk in pidx else None, "v": vic if vic in pidx else None,
            "w": str(row["weapon"] or ""), "hs": bool(row["headshot"]),
            "pen": bool(row["penetrated"]), "smoke": bool(row["thrusmoke"]),
            "blind": bool(row["attackerblind"]), "noscope": bool(row["noscope"]),
            "dist": round(float(row["distance"]), 1) if row["distance"] is not None else None,
            "dmg": int(row["dmg_health"]) if row["dmg_health"] is not None else None,
            "assist": row["assister_name"],
            "aTeam": ("CT" if teams_by_round[(rnd, atk)] == 0 else "T") if (rnd, atk) in teams_by_round else None,
            "vTeam": ("CT" if teams_by_round[(rnd, vic)] == 0 else "T") if (rnd, vic) in teams_by_round else None,
            "inCombat": rnd in combat_bounds and combat_bounds[rnd][0] <= int(row["tick"]) <= combat_bounds[rnd][1],
        })

    combat_kills = [k for k in kills if k["inCombat"]]

    # ---- grenades ------------------------------------------------------------------------
    def in_all(df: pl.DataFrame) -> pl.DataFrame:
        return df

    throws: list[dict] = []
    trajs: list[dict] = []
    effects: list[dict] = []
    gr = pl.read_parquet(DERIVED / "grenades.parquet")
    proj = gr.filter(pl.col("grenade_type").str.contains("Projectile"))
    for (_eid,), grp in proj.group_by("grenade_entity_id"):
        grp = grp.sort("tick")
        kind = grenade_kind(grp["grenade_type"][0])
        if kind == "other":
            continue
        # 实体 id 会被复用（同一 id 在不同回合为不同投掷物）→ 必须按时间连续性切段，
        # 否则整场会连成一条假轨迹（实测未切段时单条"飞行"2665s，R9 时刻有 93 条在"飞"）。
        segs: list[list[dict]] = []
        run: list[dict] = []
        prev = None
        for row in grp.iter_rows(named=True):
            t = int(row["tick"])
            if prev is not None and t - prev > 64:      # 间隔 > 1s = 另一次投掷
                if len(run) >= 2:
                    segs.append(run)
                run = []
            run.append(row)
            prev = t
        if len(run) >= 2:
            segs.append(run)
        for seg in segs:
            t0, t1 = int(seg[0]["tick"]), int(seg[-1]["tick"])
            names = [r["name"] for r in seg if r["name"]]
            owner = names[0] if names else None
            step = max(1, len(seg) // 24)
            pts = [[int(r["tick"]), round(float(r["x"])), round(float(r["y"]))]
                   for r in seg[::step]]
            if pts[-1][0] != t1:
                pts.append([t1, round(float(seg[-1]["x"])), round(float(seg[-1]["y"]))])
            throws.append({"tick": t0, "kind": kind, "owner": owner})
            trajs.append({"t0": t0, "t1": t1, "kind": kind, "owner": owner, "pts": pts})

    ge = pl.read_parquet(DERIVED / "grenade_events.parquet")
    for row in ge.sort("tick").iter_rows(named=True):
        ev = row["event_name"]
        kind = ("flash" if "flashbang" in ev else "he" if "hegrenade" in ev else
                "fire_start" if "startburn" in ev else "fire_end" if "expire" in ev else
                "smoke" if "smoke" in ev else "other")
        if kind == "other":
            continue
        effects.append({"tick": int(row["tick"]), "kind": kind,
                        "x": round(float(row["x"])), "y": round(float(row["y"]))})

    # ---- C4 ------------------------------------------------------------------------------
    def player_xy(name, tick):
        if name is None or name not in pidx:
            return None, None
        fr = frames_map.get(_nearest_frame(frames_map, tick), {})
        val = fr.get("p", {}).get(name)
        if val is None:
            return None, None
        return val[0], val[1]

    c4_events: list[dict] = []
    bc = pl.read_parquet(DERIVED / "bomb_carrier_events.parquet")
    for row in bc.sort("tick").iter_rows(named=True):
        kind = "pickup" if row["event_name"] == "bomb_pickup" else "dropped"
        player = row["user_name"]
        x, y = player_xy(player, int(row["tick"]))
        c4_events.append({"tick": int(row["tick"]), "type": kind, "player": player, "x": x, "y": y})
    for row in events.filter(pl.col("type").is_in(["bomb_planted", "bomb_defused", "bomb_exploded"])).sort("tick").iter_rows(named=True):
        kind = {"bomb_planted": "planted", "bomb_defused": "defused", "bomb_exploded": "exploded"}[row["type"]]
        player = row["user_name"]
        x, y = player_xy(player, int(row["tick"]))
        c4_events.append({"tick": int(row["tick"]), "type": kind, "player": player, "x": x, "y": y})
    c4_events.sort(key=lambda e: e["tick"])

    # ---- freeze + loadout -----------------------------------------------------------------
    freeze_end: dict[str, int] = {}
    for row in events.filter(pl.col("type") == "round_freeze_end").sort("tick").iter_rows(named=True):
        r = round_of(int(row["tick"]))
        if r is not None:
            freeze_end[str(r)] = int(row["tick"])
    loadout: dict = {}
    lo_path = DERIVED / "loadout.json"
    if lo_path.is_file():
        loadout = json.loads(lo_path.read_text(encoding="utf-8"))
    economy: dict = {}
    econ_path = Path(__file__).resolve().parent / "economy.json"
    if econ_path.is_file():
        economy = json.loads(econ_path.read_text(encoding="utf-8"))

    # ---- frames payload ------------------------------------------------------------------
    out_frames = []
    for tick in sorted(frames_map):
        fr = frames_map[tick]
        row = [tick]
        for name in players:
            x, y, hp, al, yaw, wi, tc = fr["p"].get(name, (0, 0, 0, 0, 0, 0, 0))
            row += [x, y, hp, al, yaw, wi, tc]
        out_frames.append([fr["r"], row])

    # ---- director（导播层：引擎把镜头给了谁、哪几拍漏了）--------------------------------
    director = None
    dec_path = DERIVED / "viz-rule" / "decisions.jsonl"
    if dec_path.is_file():
        dec = [json.loads(l) for l in dec_path.open(encoding="utf-8")]
        dec_ticks = [int(d["tick"]) for d in dec]
        pov_track: list[list] = []
        switches: list[list] = []
        last = "__init__"
        for d in dec:
            tgt = d.get("target_player_id")
            if tgt != last:
                ed = ((d.get("meta") or {}).get("editorial") or {})
                pov_track.append([int(d["tick"]), pidx.get(tgt, -1)])
                switches.append([int(d["tick"]), pidx.get(tgt, -1),
                                 d.get("action"), ed.get("winning_unit"),
                                 list(d.get("reason_codes") or [])])
                last = tgt
        pv_ticks = [p[0] for p in pov_track]

        def pov_at(t: int) -> int:
            i = bisect.bisect_right(pv_ticks, t) - 1
            return pov_track[i][1] if i >= 0 else -1

        first_by_round: dict[int, dict] = {}
        for k in combat_kills:
            first_by_round.setdefault(k["r"], k)
        fbs = []
        for r in sorted(first_by_round):
            k = first_by_round[r]
            t3 = k["tick"] - 3 * 64
            p3 = pov_at(t3)
            a_i, v_i = pidx.get(k["a"], -1), pidx.get(k["v"], -1)
            j = bisect.bisect_right(dec_ticks, t3) - 1
            mm = (dec[j].get("meta") or {}) if j >= 0 else {}
            ed = mm.get("editorial") or {}
            fa = mm.get("final_action") or {}
            fbs.append({
                "r": r, "tick": k["tick"], "a": k["a"], "v": k["v"],
                "pov3": players[p3] if p3 >= 0 else None,
                "hit": p3 in (a_i, v_i),
                "unit": ed.get("winning_unit"),
                "want": fa.get("desired_target"),
                "blocked": list(fa.get("blocked_by") or []),
                "cands": [c.get("player_id") for c in (ed.get("candidate_event_set") or [])],
            })
        director = {
            "source": "viz-rule/decisions.jsonl (rule engine, 全场)",
            "pov": pov_track, "switches": switches, "fbs": fbs,
            "hit": sum(1 for f in fbs if f["hit"]), "total": len(fbs),
            "tickRate": TICK_RATE,
        }

    # ---- 统计（教练/分析师视图）------------------------------------------------------------
    first_kill: dict[int, dict] = {}
    for k in combat_kills:
        first_kill.setdefault(k["r"], k)
    hurt_dmg, damage_quality = enemy_health_damage(ticks, events, combat)
    unknown_damage = damage_quality["unknown_rows_by_attacker"]
    round_res = {r["r"]: r for r in combat}
    n_rounds = len(combat)
    stats_players = []
    for n in players:
        ks = [k for k in combat_kills if k["a"] == n]
        ds = [k for k in combat_kills if k["v"] == n]
        per_r: dict[int, int] = {}
        for k in ks:
            per_r[k["r"]] = per_r.get(k["r"], 0) + 1
        multi = list(per_r.values())
        stats_players.append({
            "name": n, "team": teams.get(n),
            "k": len(ks), "d": len(ds),
            "a": sum(1 for k in combat_kills if k["assist"] == n),
            "hs": sum(1 for k in ks if k["hs"]),
            "ok": sum(1 for k in ks if (first_kill.get(k["r"]) or {}).get("tick") == k["tick"]),
            "od": sum(1 for k in ds if (first_kill.get(k["r"]) or {}).get("tick") == k["tick"]),
            "dmg": None if unknown_damage.get(n) else hurt_dmg.get(n, 0),
            "verified_dmg": hurt_dmg.get(n, 0),
            "damage_unknown_rows": unknown_damage.get(n, 0),
            "adr": round(hurt_dmg.get(n, 0) / n_rounds, 1) if n_rounds and not unknown_damage.get(n) else None,
            "k2": sum(1 for v in multi if v == 2),
            "k3": sum(1 for v in multi if v == 3),
            "k4": sum(1 for v in multi if v >= 4),
            "util": sum(1 for t in throws if t["owner"] == n),
        })
    stats_rounds = []
    for r in rounds:
        res = round_res.get(r, {})
        stats_rounds.append({
            "r": r, "winner": res.get("winner"), "reason": res.get("reason"),
            "start_tick": res.get("start_tick"), "end_tick": res.get("end_tick"),
            "kills": sum(1 for k in combat_kills if k["r"] == r),
            "fb": (first_kill.get(r) or {}).get("a"),
            "econ": economy.get(str(r)) or {},
        })

    parse_meta_path = DERIVED / "parse_meta.json"
    parse_meta = json.loads(parse_meta_path.read_text(encoding="utf-8")) if parse_meta_path.is_file() else {}
    sources = match_sources(DERIVED, parse_meta)

    payload = {
        "meta": {
            "match": "Liquid vs NRG · iBUYPOWER Masters FML 2026 · de_mirage (13–10)",
            "demoSha": sources["demo"]["sha256"],
            "sources": sources,
            "rounds": rounds, "stride": STRIDE, "tickRate": TICK_RATE,
            "mode": "player",  # 纯回放，无导播引擎
        },
        "players": [{"name": n, "team": teams.get(n)} for n in players],
        "teamNames": {"0": "CT", "1": "T"},
        "weapons": weapons,
        "frames": out_frames,
        "kills": kills,
        "grenades": {
            # 投掷物配色必须和"玩家标记 / 文字"用的纸白 (#F4E9D2) 区分开。
            # 之前 flash 用了纸白，而闪光轨迹全场最多（149 条），满屏白点看不出是什么。
            "colors": {"smoke": "#8FA3B8", "flash": "#FFD166", "he": "#E86D4A", "fire": "#F07A3C"},
            "throws": throws, "trajs": trajs, "effects": effects, "c4_events": c4_events,
            "freeze": {"end_tick": freeze_end, "loadout": loadout},
            "economy": economy,
        },
        "roundBounds": {str(r): list(v) for r, v in round_bounds.items()},
        "director": director,
        "stats": {"players": stats_players, "rounds": stats_rounds, "roundCount": n_rounds,
                  "damage_basis": DAMAGE_BASIS, "damage_quality": damage_quality,
                  "combat_window": "round_start <= tick <= round_end；结算后的击杀只保留在回放 kills 中",
                  "post_round_kills_excluded": len(kills) - len(combat_kills)},
        # 每回合的队伍映射：下半场会换边，静态的 teams 只对 R1 成立，分析时必须用这个
        "teamByRound": {str(r): {n: ("CT" if c == 0 else "T")
                                 for (rr, n), c in teams_by_round.items() if rr == r}
                        for r in rounds},
    }
    OUT.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    size = OUT.stat().st_size
    print(f"wrote {OUT} ({size/1024:.0f} KB)")
    print(f"rounds={rounds[0]}..{rounds[-1]}  frames={len(out_frames)}  kills={len(kills)}  "
          f"throws={len(throws)}  effects={len(effects)}  c4={len(c4_events)}")
    return 0


def _nearest_frame(frames_map: dict, tick: int) -> int:
    keys = sorted(frames_map)
    lo, hi = 0, len(keys) - 1
    best = keys[0]
    while lo <= hi:
        mid = (lo + hi) // 2
        if keys[mid] <= tick:
            best = keys[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    return best


if __name__ == "__main__":
    raise SystemExit(main())
