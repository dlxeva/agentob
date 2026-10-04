#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""分析台 · 自动挑出「值得复盘的回合」。

输入一场**已解析**的 CS2 比赛目录（含 ticks.parquet / events.parquet / parse_meta.json），
输出该场比赛里值得教练/分析师复盘的回合清单（JSON + 中文 Markdown 摘要）。

用法：
    python tools/analysis-desk/pick_key_rounds.py <已解析比赛目录> -o <输出目录>

================================================================================
权重是怎么定的（依据）
================================================================================
复盘的价值 = 「这回合里发生了平时很难复现、但一旦出错就致命的东西」。
按这个标准给四类信号排序（都写在下面的 W_* 常量里，改一处即可整体调参）：

- W_CLUTCH = 2.5（残局 / 1vX 取胜）
  最值得复盘的一类：局面被压成 1vX 还能赢，几乎必然是决策 + 枪法双达标，
  教练要的是「他做对了什么」。给最高单项权重。

- W_COMEBACK = 1.5 / 每人（人数落后 ≥2 仍赢）
  人数劣势翻盘本质上靠一次成功的多杀或战术调整，但「落后」本身可能只是
  出生点/道具差造成的运气，所以单人不给满分；按落后人数线性加成
  （落后 2 人 +1.5，落后 3 人 +3，以此类推），落后越多越值得看。

- W_ECO = 3.0 × 装备劣势比例（弱装备取胜）
  eco / 半买取胜说明战术执行或对手失误，信息量极大；用
  （1 - 赢方装备 / 输方装备）做比例，装备差一倍 = 系数 0.5×3.0 = 1.5。
  装备接近时该项自然趋近 0，不会污染普通回合。

- W_MULTIKILL = 1.0 / 每杀超过 2（多杀）
  3 杀起步，每多 1 杀 +1.0；额外每有一个人也拿到 3 杀以上再 +0.5。
  单纯的多杀不如残局稀缺，但可叠加，能拉开顶尖个人发挥的分。

- W_CLOSE = 1.0（接近：拉锯回合）
  双方击杀接近、回合打得胶着 → 双方在执行层面都咬得很紧，适合看「为什么
  最后这一下被谁拿下」。给一个温和的底分，单独不足以进榜。

阈值常量（T_*）也放在顶部：多杀阈值 3、人数落后阈值 2、弱装备比例阈值 0.70、
拉锯的双方击杀差阈值 1 且总击杀 ≥ 8。

================================================================================
数据 schema 与「已踩过的坑」（实测，非猜测）
================================================================================
实测本语料 derived-v2 的两张表：
- ticks.parquet：逐 tick 玩家状态。关键列 tick(int32)、steamid(**large_string**)、
  team_name(large_string, 取值 'CT'/'TERRORIST')、is_alive(bool)、active_weapon_name、
  armor_value、has_defuser、health、X/Y/Z、round(int32)。每 tick 一行/人。
- events.parquet：事件表。关键列 event_name、tick(int32)、round(**int64**)、
  attacker_steamid / user_steamid(**large_string**)、weapon、headshot、winner('CT'/'T')、
  reason。混装多种事件（player_death / round_start / round_end / bomb_* / weapon_fire …）。
- parse_meta.json：含 map_name、event_parse 事件计数、tick_min/tick_max、tick_stride，用于
  预检事件是否存在。

坑 1（id 类型不一致导致静默错）：本项目历史上 ticks.steamid 是 int64、events.user_steamid
  是 str，直接 == 比较永远 False，导致 60 次检查全错成 unknown。**本脚本一律先把两张表的
  id 列强转成字符串再比较**（下面 _norm_id），并且在结尾做「归属率」自检：如果击杀事件里
  的攻击者 id 无法在 ticks 里找到对应队伍的比例过高，就直接报错，而不是静默给出空/错结果。
  实测本语料两列恰好都是 large_string，但强转是防止未来导出格式变化的保险。

坑 2（player_death 的 round 列全为 null）：**不能用 events.round 给击杀归属回合**，
  必须用 round_start / round_end 的 tick 区间去桶（bucket）。本脚本这么做。

坑 3（半场换边）：同一 steamid 在 round 13 前后 team_name 会 CT↔TERRORIST 翻转，
  **绝不能建全局 steamid→队伍映射**，必须按回合从该回合的 ticks 里取队伍。

坑 4（采样步长）：ticks 是按 stride（实测 32）采样的，round_freeze_end 的 tick 常常不在
  ticks 里，所以人数以回合内第一个采样 tick 为准；开局装备使用 loadout.json 的冻结结束
  快照，不用该回合后续的武器采样（那会把拾枪误当开局装备）。

坑 5（winner 与 team_name 取值不同名）：round_end.winner 是 'CT'/'T'，
  ticks.team_name 是 'CT'/'TERRORIST'，比较前统一成 'CT'/'TERRORIST'。

回合划分完全来自数据本身（events 的 round_start / round_end），不按固定 tick 数硬切。
时序纪律：本工具是**事后复盘**，允许看整回合（含回合结果）来判断「是否翻盘」，
这一点与导播引擎（严禁看未来）不同。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "player"))
from analysis_stats import EQUIPMENT_BASIS, match_sources

REASON_CN = {"t_killed": "T 方被清空", "ct_killed": "CT 方被清空",
             "bomb_exploded": "炸弹爆炸", "bomb_defused": "拆弹成功", "time_ran_out": "时间耗尽"}

# ============================================================ 权重常量（见文件头说明）
W_MULTIKILL = 1.0    # 多杀：每超出多杀阈值 1 杀
W_MULTIKILL_EXTRA = 0.5   # 多杀：除最高杀数外，每多一个「≥多杀阈值」的玩家
W_CLUTCH = 2.5       # 残局（1vX 取胜）
W_COMEBACK = 1.5     # 翻盘：每超出「人数落后阈值」1 人
W_ECO = 3.0          # 弱装备取胜：乘以装备劣势比例
W_CLOSE = 1.0        # 接近（拉锯）

# ============================================================ 阈值常量
T_MULTIKILL = 3       # 一回合内单人击杀 >= 3 记「多杀」
T_DEFICIT = 2         # 落后 >= 2 人取胜记「翻盘」
T_ECO_RATIO = 0.70    # 赢方装备 / 输方装备 <= 0.70 记「弱装备取胜」
T_CLOSE_KILL_DIFF = 1  # 双方击杀差 <= 1
T_CLOSE_TOTAL = 8     # 且总击杀数 >= 8

# ============================================================ 武器价格表（用于估算装备价值）
# 本语料没有直接 equipment_value，使用冻结结束 loadout.json；不得使用回合中拾枪。
# 用「主武器价格 + 护甲 + 拆弹器」做装备价值代理：eco/半买与全买的差距主要体现在主武器上，
# 这个代理足以把 eco（手枪）与 full buy（步枪）区分开。价格取 CS2 标准价。
WEAPON_PRICE: dict[str, int] = {
    # 步枪
    "AK-47": 2700, "M4A4": 3100, "M4A1-S": 2900, "Galil AR": 1800, "FAMAS": 2050,
    "SG 553": 3000, "AUG": 3300, "SSG 08": 1700, "G3SG1": 5000, "SCAR-20": 5000, "AWP": 4750,
    # 微型冲锋枪
    "MP9": 1250, "MAC-10": 1050, "MP7": 1500, "MP5-SD": 1500, "UMP-45": 1200,
    "P90": 2350, "PP-Bizon": 1400,
    # 霰弹枪 / 机枪
    "Nova": 1050, "XM1014": 2000, "MAG-7": 1300, "Sawed-Off": 1100, "Negev": 1700, "M249": 5200,
    # 手枪
    "Glock-18": 200, "USP-S": 200, "P2000": 200, "P250": 300, "Five-SeveN": 500,
    "Tec-9": 500, "CZ75-Auto": 500, "Desert Eagle": 700, "Dual Berettas": 300,
    "R8 Revolver": 600, "Zeus x27": 200,
    # 无价值 / 工具
    "C4 Explosive": 0,
}
ARMOR_PRICE = 650       # 有甲即按裸甲计（无法区分头盔，取保守值）
DEFUSER_PRICE = 400     # 拆弹器


def _norm_id(col: pl.Expr) -> pl.Expr:
    """把 id 列统一成字符串（去掉首尾空白）。防止 int64 vs str 的静默比较失败（坑 1）。"""
    return col.cast(pl.Utf8, strict=False).str.strip_chars()


def _norm_team(side: str | None) -> str | None:
    """统一队伍名：round_end 用 'CT'/'T'，ticks.team_name 用 'CT'/'TERRORIST'（坑 5）。"""
    if side is None:
        return None
    s = str(side).strip().upper()
    if s in ("T", "TERRORIST"):
        return "TERRORIST"
    if s == "CT":
        return "CT"
    return s


def load_match(match_dir: Path) -> tuple[pl.DataFrame, pl.DataFrame, dict]:
    """读取并预检三份文件，字段缺失直接报错（不静默返回空）。"""
    ticks_p = match_dir / "ticks.parquet"
    events_p = match_dir / "events.parquet"
    meta_p = match_dir / "parse_meta.json"
    for p in (ticks_p, events_p, meta_p):
        if not p.exists():
            raise FileNotFoundError(f"缺少必需文件：{p}")

    ticks = pl.read_parquet(ticks_p)
    events = pl.read_parquet(events_p)
    meta = json.loads(meta_p.read_text(encoding="utf-8"))

    need_ticks = {"tick", "steamid", "team_name", "is_alive", "round"}
    need_events = {"event_name", "tick", "round_start", "round_end"}
    miss_t = need_ticks - set(ticks.columns)
    if miss_t:
        raise KeyError(f"ticks.parquet 缺少列：{sorted(miss_t)}")
    miss_e = {"event_name", "tick"} - set(events.columns)
    if miss_e:
        raise KeyError(f"events.parquet 缺少列：{sorted(miss_e)}")
    # events 里要有回合边界事件
    names = set(events["event_name"].unique().to_list())
    if "round_end" not in names or "round_start" not in names:
        raise ValueError(f"events.parquet 缺少回合边界事件（round_start/round_end），现有：{sorted(names)}")
    return ticks, events, meta


def build_rounds(events: pl.DataFrame, ticks: pl.DataFrame) -> list[dict]:
    """回合划分完全来自 events：round_end 提供结束 tick 与胜方，round_start 提供开始 tick。

    - 过滤掉 round==0 的暖场行；正式回合胜方缺失时保留未知。
    - 同一回合若有多个 round_start（暖场 + 正式），取 tick 最大且 < end 的那个（坑 4）。
    """
    re = events.filter(
        (pl.col("event_name") == "round_end")
        & (pl.col("round") >= 1)
    ).select(["tick", "round", "winner", "reason"])

    rs = events.filter(pl.col("event_name") == "round_start").select(["tick", "round"])

    rounds: list[dict] = []
    for row in re.sort("round").to_dicts():
        r = int(row["round"])
        end_tick = int(row["tick"])
        cand = sorted(t for t in rs.filter(pl.col("round") == r)["tick"].to_list() if t < end_tick)
        if cand:
            start_tick = int(cand[-1])
        else:
            # 兜底：从 ticks.round 里取该回合最小 tick
            sub = ticks.filter(pl.col("round") == r)["tick"]
            if sub.len() == 0:
                continue
            start_tick = int(sub.min())
        if start_tick >= end_tick:
            raise ValueError(f"回合 {r} 边界非法：start_tick={start_tick} >= end_tick={end_tick}")
        rounds.append({
            "round": r,
            "start_tick": start_tick,
            "end_tick": end_tick,
            "winner_side": _norm_team(row["winner"]),
            "reason": row.get("reason"),
        })
    if not rounds:
        raise ValueError("未能从 events 里解析出任何回合——数据可能损坏或解析不完整。")
    return rounds


def opening_equipment(r: dict, loadout: dict | None, names: list[str]) -> dict:
    snapshot = (loadout or {}).get(str(r["round"]))
    equip = {"CT": 0, "TERRORIST": 0}
    if not isinstance(snapshot, dict) or not snapshot or any(name not in snapshot for name in names):
        return {"CT": None, "TERRORIST": None}
    for name in names:
        row = snapshot[name]
        side = _norm_team(row.get("team"))
        if side not in equip or not isinstance(row.get("weapons"), list) or row.get("armor") is None or row.get("defuser") is None:
            return {"CT": None, "TERRORIST": None}
        wp = max((WEAPON_PRICE.get(weapon, 0) for weapon in row["weapons"]), default=0)
        equip[side] += wp + (ARMOR_PRICE if row["armor"] > 0 else 0) + (DEFUSER_PRICE if row["defuser"] else 0)
    return equip


def analyze_round(r: dict, ticks: pl.DataFrame, events: pl.DataFrame, loadout: dict | None = None) -> dict:
    """对单个回合算全局信号，返回原始度量（不含分数）。"""
    rn, s_tick, e_tick = r["round"], r["start_tick"], r["end_tick"]

    # --- 该回合的逐 tick 状态（用 tick 区间裁剪，排除暖场）
    sub = ticks.filter((pl.col("tick") >= s_tick) & (pl.col("tick") <= e_tick))
    if sub.height == 0:
        raise ValueError(f"回合 {rn} 在 ticks 里没有数据（区间 {s_tick}-{e_tick}）")

    # --- 坑 3：按回合取队伍映射，绝不能建全局映射（半场会换边）
    team_rows = (
        sub.with_columns(_norm_id(pl.col("steamid")).alias("sid"))
        .group_by(["sid", "team_name"])
        .agg(pl.len().alias("n"))
        .sort("n", descending=True)
        .group_by("sid")
        .first()
        .select(["sid", "team_name"])
    )
    sid2team: dict[str, str] = {d["sid"]: _norm_team(d["team_name"]) for d in team_rows.to_dicts()}

    # --- 回合开局存活数（正常 5v5，加时/暖场也能兜住）
    first_tick = int(sub["tick"].min())
    start_alive = sub.filter(pl.col("tick") == first_tick)
    alive0 = {"CT": 0, "TERRORIST": 0}
    for d in start_alive.to_dicts():
        if d["is_alive"]:
            alive0[_norm_team(d["team_name"])] += 1

    # 冻结结束快照：之后捡到的 AK / AWP 不属于开局装备。
    equip = opening_equipment(r, loadout, sorted(sub["name"].unique().to_list()))

    # --- 击杀事件：player_death 的 round 列全为 null，必须按 tick 桶进来（坑 2）
    deaths = (
        events.filter(
            (pl.col("event_name") == "player_death")
            & (pl.col("tick") >= s_tick)
            & (pl.col("tick") <= e_tick)
        )
        .select(["tick", "attacker_steamid", "user_steamid", "weapon", "headshot"])
        .sort("tick")
        .to_dicts()
    )

    # --- 归属自检（坑 1）：攻击者/受害者 id 要能在本回合队伍映射里找到
    resolved, unresolved = 0, 0
    for d in deaths:
        vid = _norm_id_val(d.get("user_steamid"))
        if vid in sid2team:
            resolved += 1
        else:
            unresolved += 1
    if deaths and resolved / len(deaths) < 0.9:
        raise RuntimeError(
            f"回合 {rn}：击杀受害者在 ticks 中匹配不到队伍的占比过高"
            f"（{unresolved}/{len(deaths)}）——id 类型或格式可能不一致，"
            f"请检查 ticks.steamid 与 events.user_steamid（坑 1）。"
        )

    # --- 重建人数时间线（从开局存活数出发，按死亡顺序递减）
    alive_ct, alive_t = alive0["CT"], alive0["TERRORIST"]
    winner = r["winner_side"]
    loser = ("TERRORIST" if winner == "CT" else "CT") if winner in ("CT", "TERRORIST") else None
    kill_by_attacker: dict[str, int] = {}
    ct_kills = t_kills = 0   # 各方造成的击杀数（= 对方死亡数）
    max_deficit = 0          # 赢方在整回合成过的人数劣势最大值（落后人数）
    clutch_seen = False      # 是否出现「赢方只剩 1 人而对手 >=2 人」

    for d in deaths:
        vid = _norm_id_val(d.get("user_steamid"))
        vs = sid2team.get(vid)
        if vs is None:
            continue
        if vs == "CT":
            alive_ct -= 1
            t_kills += 1
        else:
            alive_t -= 1
            ct_kills += 1

        aid = _norm_id_val(d.get("attacker_steamid"))
        if aid:
            kill_by_attacker[aid] = kill_by_attacker.get(aid, 0) + 1

        # 未知胜方不能推断翻盘或取胜残局。
        if winner not in ("CT", "TERRORIST"):
            continue
        # 此刻赢方是否落后
        a_ct = alive_ct if winner == "CT" else alive_t
        a_lo = alive_t if winner == "CT" else alive_ct
        deficit = a_lo - a_ct
        if deficit > max_deficit:
            max_deficit = deficit
        if a_ct == 1 and a_lo >= 2:
            clutch_seen = True

    # 结算时落后人数也要算（胜方未知则不给取胜标签）。
    if winner in ("CT", "TERRORIST"):
        a_ct = alive_ct if winner == "CT" else alive_t
        a_lo = alive_t if winner == "CT" else alive_ct
        max_deficit = max(max_deficit, a_lo - a_ct)
        if a_ct == 1 and a_lo >= 2:
            clutch_seen = True

    # --- 多杀
    attacker_max = max(kill_by_attacker.values()) if kill_by_attacker else 0
    multi_players = [s for s, k in kill_by_attacker.items() if k >= T_MULTIKILL]

    # --- 弱装备：赢方装备是否明显低于输方
    eq_w, eq_l = equip.get(winner), equip.get(loser)
    eco_ratio = (eq_w / eq_l) if eq_w is not None and eq_l is not None and eq_l > 0 else None
    eco_win = eco_ratio is not None and eco_ratio <= T_ECO_RATIO

    return {
        "round": rn,
        "start_tick": s_tick,
        "end_tick": e_tick,
        "winner_side": winner,
        "loser_side": loser,
        "reason": r.get("reason"),
        "ct_kills": ct_kills,
        "t_kills": t_kills,
        "total_kills": ct_kills + t_kills,
        "attacker_max": attacker_max,
        "multi_players": multi_players,
        "max_deficit": max_deficit,
        "clutch_seen": clutch_seen,
        "equip_winner": eq_w,
        "equip_loser": eq_l,
        "equipment_by_side": equip,
        "equipment_basis": EQUIPMENT_BASIS,
        "eco_ratio": round(eco_ratio, 3) if eco_ratio is not None else None,
        "eco_win": eco_win,
    }


def _norm_id_val(v) -> str | None:
    """把单个 id 值归一成字符串（None 保持 None）。"""
    if v is None:
        return None
    return str(v).strip()


def score_round(m: dict) -> tuple[float, list[str]]:
    """按顶部权重常量给一个回合打分，并产出理由标签（可叠加）。"""
    reasons: list[str] = []
    score = 0.0

    # 多杀
    if m["attacker_max"] >= T_MULTIKILL:
        reasons.append("多杀")
        score += W_MULTIKILL * (m["attacker_max"] - (T_MULTIKILL - 1))
        score += W_MULTIKILL_EXTRA * max(0, len(m["multi_players"]) - 1)

    # 残局
    if m["clutch_seen"]:
        reasons.append("残局")
        score += W_CLUTCH

    # 翻盘（中途落后 >= 2 人仍赢）
    if m["max_deficit"] >= T_DEFICIT:
        reasons.append("翻盘")
        score += W_COMEBACK * (m["max_deficit"] - (T_DEFICIT - 1))

    # 弱装备取胜
    if m["eco_win"]:
        reasons.append("弱装备取胜")
        score += W_ECO * (1.0 - m["eco_ratio"])

    # 接近（拉锯）
    if m["total_kills"] >= T_CLOSE_TOTAL and abs(m["ct_kills"] - m["t_kills"]) <= T_CLOSE_KILL_DIFF:
        reasons.append("接近")
        score += W_CLOSE

    return round(score, 2), reasons


def headline(m: dict, reasons: list[str]) -> str:
    """确定性生成一句话中文摘要（按固定顺序拼接子句）。"""
    side_cn = {"CT": "CT", "TERRORIST": "T"}.get(m["winner_side"])
    parts: list[str] = []
    if "翻盘" in reasons:
        parts.append(f"人数最多落后 {m['max_deficit']} 人")
    if "残局" in reasons:
        parts.append("打成 1vX 残局")
    if "弱装备取胜" in reasons:
        pct = round(m["eco_ratio"] * 100)
        parts.append(f"装备价值仅为对手的 {pct}%（{m['equip_winner']} vs {m['equip_loser']}）")
    if "多杀" in reasons:
        parts.append(f"最高 {m['attacker_max']} 杀")
    if "接近" in reasons:
        parts.append(f"互有来回（{m['ct_kills']}:{m['t_kills']}）")
    detail = "、".join(parts) if parts else "常规回合"
    tail = f"，以 {REASON_CN.get(m['reason'], '回合结束')} 收尾" if m.get("reason") else ""
    winner_text = f"{side_cn} 方拿下" if side_cn else "胜方未知"
    return f"{winner_text}：{detail}{tail}（第 {m['round']} 回合）"


def run_match(match_dir: Path) -> dict:
    ticks, events, meta = load_match(match_dir)
    rounds = build_rounds(events, ticks)
    lo_path = match_dir / "loadout.json"
    loadout = json.loads(lo_path.read_text(encoding="utf-8")) if lo_path.is_file() else {}
    out_rounds: list[dict] = []
    for r in rounds:
        m = analyze_round(r, ticks, events, loadout)
        score, reasons = score_round(m)
        if not reasons:
            continue  # 没有任何值得复盘信号 → 不进清单
        out_rounds.append({
            "round": m["round"],
            "start_tick": m["start_tick"],
            "end_tick": m["end_tick"],
            "winner_side": {"CT": "CT", "TERRORIST": "T"}.get(m["winner_side"]),
            "reasons": reasons,
            "score": score,
            "headline": headline(m, reasons),
        })
    # 确定性排序：分数降序，同分按回合号升序
    out_rounds.sort(key=lambda d: (-d["score"], d["round"]))
    return {
        "match": match_dir.name,
        "map_name": meta.get("map_name"),
        "rounds_parsed": len(rounds),
        "sources": match_sources(match_dir, meta),
        "equipment_basis": EQUIPMENT_BASIS,
        "rounds": out_rounds,
    }


def write_markdown(res: dict, out_path: Path) -> None:
    """人类可读的中文摘要。"""
    lines: list[str] = []
    lines.append(f"# 复盘清单 · {res['match']}")
    if res.get("map_name"):
        lines.append("")
        lines.append(f"- 地图：`{res['map_name']}`")
    lines.append(f"- 总回合数：{res['rounds_parsed']}")
    lines.append(f"- 值得复盘的回合：{len(res['rounds'])} 个（按分数降序）")

    # 各类理由计数
    counts: dict[str, int] = {}
    for r in res["rounds"]:
        for tag in r["reasons"]:
            counts[tag] = counts.get(tag, 0) + 1
    if counts:
        lines.append("")
        lines.append("## 理由分布")
        for tag in ["多杀", "残局", "弱装备取胜", "翻盘", "接近"]:
            if tag in counts:
                lines.append(f"- {tag}：{counts[tag]} 个回合")

    lines.append("")
    lines.append("## 回合清单")
    lines.append("")
    lines.append("| 排名 | 回合 | 胜方 | 分数 | 理由 | 摘要 | tick 区间 |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")
    for i, r in enumerate(res["rounds"], 1):
        tags = "、".join(r["reasons"])
        lines.append(
            f"| {i} | {r['round']} | {r['winner_side']} | {r['score']} | {tags} | "
            f"{r['headline']} | {r['start_tick']}–{r['end_tick']} |"
        )
    if not res["rounds"]:
        lines.append("")
        lines.append("（本场没有识别出符合条件的关键回合。）")
    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="挑出值得复盘的 CS2 回合（分析台）")
    ap.add_argument("match_dir", type=Path, help="已解析的比赛目录（含 ticks.parquet/events.parquet/parse_meta.json）")
    ap.add_argument("-o", "--out", type=Path, required=True, help="输出目录")
    args = ap.parse_args(argv)

    if not args.match_dir.is_dir():
        raise NotADirectoryError(f"比赛目录不存在：{args.match_dir}")
    args.out.mkdir(parents=True, exist_ok=True)

    res = run_match(args.match_dir)

    json_path = args.out / "key_rounds.json"
    md_path = args.out / "key_rounds.md"
    # 严格按约定的 JSON 结构输出：顶层只有 match 与 rounds
    payload = {"match": res["match"], "rounds": res["rounds"]}
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    write_markdown(res, md_path)

    # --- stdout 摘要
    print(f"[{res['match']}] 地图={res.get('map_name')}  解析回合={res['rounds_parsed']}  关键回合={len(res['rounds'])}")
    counts: dict[str, int] = {}
    for r in res["rounds"]:
        for tag in r["reasons"]:
            counts[tag] = counts.get(tag, 0) + 1
    if counts:
        order = [t for t in ["多杀", "残局", "弱装备取胜", "翻盘", "接近"] if t in counts]
        print("  理由计数：" + "  ".join(f"{t}={counts[t]}" for t in order))
    print(f"  写出：{json_path}")
    print(f"  写出：{md_path}")
    print("  Top 回合：")
    for r in res["rounds"][:10]:
        print(f"    R{r['round']:>2}  {r['winner_side']:<2}  score={r['score']:<5}  "
              f"[{'、'.join(r['reasons'])}]  {r['headline']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
