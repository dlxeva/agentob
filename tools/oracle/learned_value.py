#!/usr/bin/env python3
"""Learned Value Baseline v0 —— C 交付。

## 一句话

让一个**只许看当下**的模型，去逼近 **Oracle（事后诸葛亮）** 的高度。

## 四条硬纪律（都是踩过的坑换来的）

1. **只用 ≤T 信息。** 特征全部来自 `tick <= T` 的快照与事件。
2. **标签来自 Oracle（可看未来），但永远不进特征。** 答案只用于判卷，不许塞进考场。
3. **必须超过"距离基线"，不只是超过随机。** 项目此前的 GBDT（`pair_gbdt_v3a.pkl`）
   失败不是模型不行，是它在重算规则已经算过的距离排序。B 交付已量出：
   **距离基线已抓 37–38%，Rule 才 41–45%** —— 净增只有 5–7pp。
4. **场内 10 人一起排名**，不是"我给的候选里选一个"（那正是题面污染那件事）。

## 三个对照臂

| 臂 | 说明 |
|---|---|
| `random` | 随机存活玩家（下界） |
| `distance` | 傻瓜办法：离最近敌人最近的玩家（**及格线**） |
| `model` | 本模型（LR / GBDT）|
| `oracle` | 事后诸葛亮（上限）|
| `rule` | 现有 Rule 的 POV（从决策日志读）|

## 用法

    learned_value.py --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
        --split /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json \
        --horizon 3 --model gbdt --out /tmp/learned-v0.json
"""
from __future__ import annotations

import argparse
import bisect
import json
import math
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import polars as pl

TICK_RATE = 64
# Oracle 价值权重（与 tools/oracle/viewing_value.py 保持一致）
KILL_W, DEATH_W, DMG_W, DMG_CAP = 1.0, 1.0, 0.25, 0.5

FEATURES = [
    "d_nearest_enemy", "d_nearest_mate", "n_enemy_alive", "n_mate_alive",
    "hp", "armor", "n_enemy_within_500", "n_enemy_within_1000",
    "yaw_off_nearest_enemy", "speed",
    "t_since_fire", "t_since_dmg_dealt", "t_since_dmg_taken", "t_since_kill",
    "round_time_s", "is_alive_ratio",
]


# ------------------------------------------------------------------ 一场比赛

class MatchView:
    def __init__(self, derived: Path, decisions: Path | None = None):
        t = pl.read_parquet(derived / "ticks.parquet")
        need = {"X", "Y", "is_alive", "team_name", "name", "tick"}
        if not need <= set(t.columns):
            raise ValueError(f"ticks.parquet 缺少列 {need - set(t.columns)}")
        self.rows: dict[int, dict[str, dict]] = defaultdict(dict)
        for r in t.iter_rows(named=True):
            self.rows[int(r["tick"])][str(r["name"])] = {
                "x": float(r["X"] or 0.0), "y": float(r["Y"] or 0.0),
                "alive": bool(r["is_alive"]), "team": r.get("team_name"),
                "hp": float(r.get("health") or 0.0),
                "armor": float(r.get("armor_value") or 0.0),
                "yaw": float(r.get("yaw") or 0.0),
                "tick": int(r["tick"]),
            }
        self.ticks = sorted(self.rows)
        self._pos = {tick: {n: (s["x"], s["y"]) for n, s in d.items()}
                     for tick, d in self.rows.items()}

        ev = pl.read_parquet(derived / "events.parquet")
        nc = "event_name" if "event_name" in ev.columns else "type"
        self.deaths = sorted((int(r["tick"]), str(r.get("attacker_name") or ""),
                              str(r.get("user_name") or ""))
                             for r in ev.filter(pl.col(nc) == "player_death").iter_rows(named=True))
        self.dmg = sorted((int(r["tick"]), str(r.get("attacker_name") or ""), str(r.get("user_name") or ""))
                          for r in ev.filter(pl.col(nc) == "player_hurt").iter_rows(named=True))
        fires = []
        for r in ev.filter(pl.col(nc) == "weapon_fire").iter_rows(named=True):
            w = str(r.get("weapon") or "")
            if any(w.startswith(p) for p in ("weapon_smoke", "weapon_flash", "weapon_he",
                                             "weapon_molotov", "weapon_incgrenade", "weapon_decoy",
                                             "weapon_knife", "weapon_c4", "weapon_tagrenade")):
                continue
            if r.get("user_name"):
                fires.append((int(r["tick"]), str(r["user_name"])))
        self.fires = sorted(fires)
        self._fire_ticks = [x[0] for x in self.fires]
        self._dmg_ticks = [x[0] for x in self.dmg]
        self._death_ticks = [x[0] for x in self.deaths]
        self.round_start = self._round_starts(ev, nc)

        self.decisions: dict[int, str | None] = {}
        # 「菜单」= 该 tick 引擎实际拿到的候选名单，分三层：
        #   ① menu_pid    —— 默认绑定：只有候选的 `player_id` 可达（引擎**现在**的行为）
        #   ② menu_all    —— Top-K 接触集里所有可选 POV（`pov_options`）
        #   ③ menu_engine —— **所有类型**候选的可选 POV（引擎真正够得着的全集；
        #                    因为 `select_primary_event` 的池是 `generated`，不只 contact）
        # 用 ③ 才是"菜单漏没漏人"的正确口径：只用 ② 会把引擎自己够得着的人算成"漏了"。
        self.menu_pid: dict[int, set[str]] = {}
        self.menu_all: dict[int, set[str]] = {}
        self.menu_engine: dict[int, set[str]] = {}
        if decisions is not None and decisions.exists():
            def _pov_set(cands: Any) -> set[str]:
                """一个候选列表里所有可达 POV。

                以 `pov_options` 为准；缺该字段（老日志 / 不产生 POV 的类型）时
                退回 `participants ∪ {player_id}` —— 实测对 contact 候选两者
                完全相同（2609/2609 tick），退回只是为了让老日志还能读。
                """
                out: set[str] = set()
                for c in cands or []:
                    if not isinstance(c, dict):
                        continue
                    opts = [o.get("player_id") for o in (c.get("pov_options") or [])
                            if isinstance(o, dict) and o.get("player_id")]
                    if opts:
                        out |= set(opts)
                    else:
                        out |= set(c.get("participants") or [])
                        if c.get("player_id"):
                            out.add(c["player_id"])
                return out

            for line in decisions.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                r = json.loads(line)
                if "error" in r:
                    continue
                T = int(r["tick"])
                self.decisions[T] = r.get("target_player_id")
                cands = r.get("candidates") or []
                pid = {c["player_id"] for c in cands
                       if isinstance(c, dict) and c.get("player_id")}
                if r.get("target_player_id"):
                    pid.add(r["target_player_id"])
                if cands or r.get("all_candidates"):
                    # 三层必须**真包含**（pid ⊆ all ⊆ engine）：否则各臂行集不同 →
                    # oracle_mean/random_mean 被换掉 → 百分比不可比（D-021 方向检查）。
                    # 规则实际选中的人**三层都要算可达** —— 引擎确实够得着他，
                    # 哪怕他不在接触集里（走 engagement_lock / 早回合倾向 / 兜底）。
                    tgt = {r["target_player_id"]} if r.get("target_player_id") else set()
                    self.menu_pid[T] = pid
                    self.menu_all[T] = _pov_set(cands) | tgt
                    self.menu_engine[T] = _pov_set(r.get("all_candidates")) | self.menu_all[T] | tgt
        self.decision_ticks = sorted(self.decisions)

    @staticmethod
    def _round_starts(ev: pl.DataFrame, nc: str) -> list[int]:
        out = []
        for r in ev.filter(pl.col(nc) == "round_start").iter_rows(named=True):
            out.append(int(r["tick"]))
        return sorted(out)

    def snap(self, tick: int) -> dict[str, dict]:
        i = bisect.bisect_right(self.ticks, tick) - 1
        return self.rows[self.ticks[i]] if i >= 0 else {}

    # ------------------------------------------------ 未来价值（= 标签）

    def oracle_value(self, T: int, p: str, H: int) -> float:
        hi = T + H * TICK_RATE
        i, j = bisect.bisect_right(self._death_ticks, T), bisect.bisect_right(self._death_ticks, hi)
        kills = deaths = 0
        for _, k, v in self.deaths[i:j]:
            if k == p:
                kills += 1
            if v == p:
                deaths += 1
        a, b = bisect.bisect_right(self._dmg_ticks, T), bisect.bisect_right(self._dmg_ticks, hi)
        dmg = sum(1 for _, at, vi in self.dmg[a:b] if p in (at, vi))
        return KILL_W * kills + DEATH_W * deaths + min(DMG_W * dmg, DMG_CAP)

    # ------------------------------------------------ ≤T 特征

    def _last_before(self, ticks_list: list[int], T: int) -> int | None:
        i = bisect.bisect_right(ticks_list, T) - 1
        return ticks_list[i] if i >= 0 else None

    def features(self, T: int, p: str) -> dict | None:
        s = self.snap(T)
        me = s.get(p)
        if not me or not me["alive"]:
            return None
        enemies = [(n, o) for n, o in s.items() if o["alive"] and o["team"] != me["team"]]
        mates = [(n, o) for n, o in s.items() if o["alive"] and n != p and o["team"] == me["team"]]
        if not enemies:
            return None
        d_en = [math.dist((me["x"], me["y"]), (o["x"], o["y"])) for _, o in enemies]
        d_mt = [math.dist((me["x"], me["y"]), (o["x"], o["y"])) for _, o in mates] or [9999.0]
        ni = int(np.argmin(d_en))
        ne = enemies[ni][1]
        ang = math.degrees(math.atan2(ne["y"] - me["y"], ne["x"] - me["x"]))
        yaw_off = abs((ang - me["yaw"] + 180) % 360 - 180)

        # 速度：用最近两个 tick 的位置差（仍是 ≤T，只用过去）
        speed = 0.0
        i = bisect.bisect_right(self.ticks, T) - 1
        if i > 0:
            pt = self.ticks[i - 1]
            pm = self.rows[pt].get(p)
            if pm:
                dt = (T - pt) / TICK_RATE
                if dt > 0:
                    speed = math.dist((me["x"], me["y"]), (pm["x"], pm["y"])) / dt

        def since(ticks_list, who, kind):
            # 找 T 之前最后一次"涉及 who"的事件
            if kind == "fire":
                i = bisect.bisect_right(self._fire_ticks, T) - 1
                j = i
                while j >= 0:
                    if self.fires[j][1] == who:
                        return (T - self.fires[j][0]) / TICK_RATE
                    j -= 1
                return 999.0
            k = bisect.bisect_right(self._dmg_ticks, T) - 1
            for j in range(k, -1, -1):
                _, at, vi = self.dmg[j]
                if (kind == "dealt" and at == who) or (kind == "taken" and vi == who):
                    return (T - self.dmg[j][0]) / TICK_RATE
                if T - self.dmg[j][0] > 30 * TICK_RATE:
                    break
            return 999.0

        def since_kill(who):
            k = bisect.bisect_right(self._death_ticks, T) - 1
            for j in range(k, -1, -1):
                _, at, _ = self.deaths[j]
                if at == who:
                    return (T - self.deaths[j][0]) / TICK_RATE
                if T - self.deaths[j][0] > 30 * TICK_RATE:
                    break
            return 999.0

        rs = self._last_before(self.round_start, T) or T
        n_alive = sum(1 for o in s.values() if o["alive"])
        return {
            "d_nearest_enemy": min(d_en), "d_nearest_mate": min(d_mt),
            "n_enemy_alive": len(enemies), "n_mate_alive": len(mates),
            "hp": me["hp"], "armor": me["armor"],
            "n_enemy_within_500": sum(1 for d in d_en if d < 500),
            "n_enemy_within_1000": sum(1 for d in d_en if d < 1000),
            "yaw_off_nearest_enemy": yaw_off, "speed": speed,
            "t_since_fire": since(None, p, "fire"),
            "t_since_dmg_dealt": since(None, p, "dealt"),
            "t_since_dmg_taken": since(None, p, "taken"),
            "t_since_kill": since_kill(p),
            "round_time_s": (T - rs) / TICK_RATE,
            "is_alive_ratio": n_alive / 10.0,
        }


# ------------------------------------------------------------------ 配对检验

def _picks(df: pd.DataFrame, score_col: str) -> pd.DataFrame:
    """每个 (match,tick) 里打分最高者 → 一行，带 match 供聚类。"""
    sig = df[df["has_signal"]].copy()
    if sig.empty:
        return sig
    idx = sig.groupby(["match", "tick"])[score_col].idxmax()
    return sig.loc[idx, ["match", "tick", "player", "y"]].rename(columns={"y": "picked_y"})


def paired_vs(df: pd.DataFrame, score_a: str, score_b: str, name_a: str, name_b: str) -> dict:
    """a 相对 b 的配对差 + 按场次聚类的稳健 SE（只在两边都选出的时点上）。"""
    pa = _picks(df, score_a).set_index(["match", "tick"])
    pb = _picks(df, score_b).set_index(["match", "tick"])
    common = pa.index.intersection(pb.index)
    if len(common) < 2:
        return {"pair": f"{name_a} vs {name_b}", "n": 0}
    a = pa.loc[common, "picked_y"].to_numpy(dtype=float)
    b = pb.loc[common, "picked_y"].to_numpy(dtype=float)
    groups = [i[0] for i in common]
    d = a - b
    diff = float(d.mean())
    g = len(set(groups))
    by: dict[str, list[float]] = defaultdict(list)
    for gl, v in zip(groups, d):
        by[gl].append(v)
    s = sum((sum(v) - diff * len(v)) ** 2 for v in by.values())
    var = (g / (g - 1)) * s / (len(d) ** 2) if g > 1 else float("nan")
    se = math.sqrt(max(var, 0.0)) if var == var else float("nan")
    # McNemar：只在"选中者是否就是 Oracle 第一"这个二值上
    ta = pa.loc[common, "picked_y"].to_numpy(dtype=float)
    tb = pb.loc[common, "picked_y"].to_numpy(dtype=float)
    gain = int(((tb <= 1e-9) & (ta > 1e-9)).sum())
    loss = int(((ta <= 1e-9) & (tb > 1e-9)).sum())
    chi2 = ((abs(gain - loss) - 1) ** 2 / (gain + loss)) if (gain + loss) else 0.0
    pval = math.erfc(math.sqrt(max(chi2, 0.0) / 2.0)) if (gain + loss) else 1.0
    return {"pair": f"{name_a} vs {name_b}", "n": int(len(d)),
            "diff": round(diff, 4), "cluster_se": round(se, 4) if se == se else None,
            "t": round(diff / se, 2) if se == se and se > 0 else None,
            "value_gain": gain, "value_loss": loss,
            "chi2": round(chi2, 3), "p": round(pval, 4)}


# ------------------------------------------------------------------ 菜单诊断

def menu_diagnosis(df: pd.DataFrame, contact_distance: float) -> dict:
    """菜单为什么漏人 —— 把「规则本就不该看」与「该看却没进菜单」分开。

    判据只用日志与位置，不重跑引擎：
      oracle 第一名离最近敌人的距离 <= CONTACT_DISTANCE（接触半径）
      → 按现有规则**本应**产生接触候选；若仍不在菜单里，就是菜单的漏洞。
      反之是"物理上就不该看"，不算漏洞。
    """
    sig = df[df["has_signal"] & df["menu_known"]]
    tops = sig[sig["is_oracle_top"]].drop_duplicates(["match", "tick"])
    n = len(tops)
    if not n:
        return {"n_signal_menu_known": 0}

    # 四段阶梯（逐层包含）：绑定 ⊂ 接触集 ⊂ 引擎可达 ⊂ 全部
    #   ① 在绑定里   —— 引擎够得着，且默认就绑给了他
    #   ② 绑定档漏   —— 在接触集里但没绑给他 → **改绑定就能拿回来（便宜）**
    #   ③ 接触集档漏 —— 在引擎可达里，但被接触集排序挡在外面（中）
    #   ④ 真召回缺口 —— 连引擎可达都没有（贵）；再按距离分：
    #                    "规则本就不该看" vs "该看却没进"
    B = "in_menu"
    A = "in_menu_any" if "in_menu_any" in tops.columns else B
    W = "in_engine_menu" if "in_engine_menu" in tops.columns else A
    mb = tops[B].to_numpy(dtype=bool)
    ma = tops[A].to_numpy(dtype=bool)
    mw = tops[W].to_numpy(dtype=bool)
    dd = tops["d_nearest_enemy"].to_numpy(dtype=float)
    in_bind = int(mb.sum())
    bind_miss = int((ma & ~mb).sum())          # ② 便宜档
    contact_miss = int((mw & ~ma).sum())       # ③ 中档
    # ④ 定义为"三层都不在"—— 用并集取反，**无论三层是否单调都能保证阶梯互斥、合计 = n**；
    #    单调性单独用 monotone_masks 报出来看，不让它悄悄影响计数。
    recall = ~(mb | ma | mw)
    far = int((recall & (dd > contact_distance)).sum())
    near = int((recall & (dd <= contact_distance)).sum())
    return {
        "n_signal_menu_known": n,
        # 自查用：三个掩码各自的基数 + 缺口基数。mb ⊆ ma ⊆ mw 必须成立，否则阶梯会重复计数。
        "sum_bind": in_bind, "sum_contact": int(ma.sum()), "sum_engine": int(mw.sum()),
        "sum_recall": int(recall.sum()), "dd_nan": int(np.isnan(dd).sum()),
        # ⚠️ 必须比**真子集关系**，不能只比基数 —— 两个集合互不包含时基数仍可能递增。
        # 早前版本就是这么漏掉「绑定层有规则选中的人不在接触集里」的。
        "nested": bool(not (mb & ~ma).any() and not (ma & ~mw).any()),
        "bind_not_in_contact": int((mb & ~ma).sum()),
        "contact_not_in_engine": int((ma & ~mw).sum()),
        "level_cols": {"绑定": B, "接触集": A, "引擎可达": W},
        "in_bind": in_bind, "in_bind_rate": round(in_bind / n, 4),
        "in_contact": int(ma.sum()), "in_contact_rate": round(float(ma.sum()) / n, 4),
        "in_engine": int(mw.sum()), "in_engine_rate": round(float(mw.sum()) / n, 4),
        "miss_binding": bind_miss, "miss_binding_rate": round(bind_miss / n, 4),
        "miss_contact_set": contact_miss, "miss_contact_set_rate": round(contact_miss / n, 4),
        "miss_recall_far": far,        # 离敌人 > 接触半径 → 规则本就不该看
        "miss_recall_near": near,      # 离敌人 <= 接触半径 → **该看却没进**
        "miss_recall_near_rate": round(near / n, 4),
        "contact_distance": contact_distance,
    }


# ------------------------------------------------------------------ 数据集

def build(root: Path, subdir: str, arm: str, horizon: int, stride: int,
          limit: int | None) -> pd.DataFrame:
    rows = []
    matches = sorted(p for p in root.iterdir()
                     if (p / subdir / f"decisions_{arm}.jsonl").exists())
    if limit:
        matches = matches[:limit]
    for mpath in matches:
        m = MatchView(mpath, mpath / subdir / f"decisions_{arm}.jsonl")
        for T in m.decision_ticks[::stride]:
            s = m.snap(T)
            vals = {}
            feats = {}
            for p, o in s.items():
                if not o["alive"]:
                    continue
                f = m.features(T, p)
                if f is None:
                    continue
                vals[p] = m.oracle_value(T, p, horizon)
                feats[p] = f
            if len(vals) < 2:
                continue
            top = max(vals.values())
            top_player = min((p for p, v in vals.items() if v >= top - 1e-9), default=None)
            for p, f in feats.items():
                menu = m.menu_pid.get(T)
                menu_any = m.menu_all.get(T)
                menu_eng = m.menu_engine.get(T)
                row = {"match": mpath.name, "tick": T, "player": p,
                       "y": vals[p], "oracle_top": top,
                       "is_oracle_top": p == top_player,
                       "oracle_top_player": top_player,
                       "has_signal": top > 1e-9,
                       "menu_known": menu is not None,
                       "in_menu": bool(menu is not None and p in menu),
                       "in_menu_any": bool(menu_any is not None and p in menu_any),
                       "in_engine_menu": bool(menu_eng is not None and p in menu_eng),
                       "rule_pov": m.decisions.get(T)}
                row.update(f)
                rows.append(row)
    return pd.DataFrame(rows)


def add_distance_pick(df: pd.DataFrame) -> pd.DataFrame:
    """距离基线 = 每个 (match,tick) 里 `d_nearest_enemy` 最小的玩家。"""
    idx = df.groupby(["match", "tick"])["d_nearest_enemy"].idxmin()
    picks = set(zip(df.loc[idx, "match"], df.loc[idx, "tick"], df.loc[idx, "player"]))
    df = df.copy()
    df["is_distance_pick"] = [(m, t, p) in picks for m, t, p in
                              zip(df["match"], df["tick"], df["player"])]
    df["is_rule_pick"] = df["rule_pov"] == df["player"]
    return df


def evaluate(df: pd.DataFrame, score_col: str, label: str,
             menu_col: str | None = None, row_col: str | None = None) -> dict:
    """对一个打分列做排名评估（只在"有信号"的时点上）。

    `menu_col` = 这一臂**允许挑**的玩家掩码（`in_menu` / `in_menu_any`）。
    `row_col`  = **参与打分**的行集掩码，必须宽于等于所有待比臂的 `menu_col`。
                 两臂比大小时**必须传同一个 `row_col`** —— 否则行集不同，
                 `oracle_mean` / `random_mean` 跟着变，两个百分比的分母不一样、不可比。
                 （早前版本就是这里一列干两件事，导致 44.4% 与 71.3% 不可比。）

    单调性只在 oracle 臂成立：oracle 拿 `y` 当分数，放宽可选集合 → `max y` 只能升。
    模型臂的分数是 `f(特征)`，放宽后多出来的高分玩家未必真好，`picked_mean` 可以合法下降
    （`GBDT 34.4% → 30.9%` 就是这个，不是 bug，是"没在更宽的问题上训过"的证据）。
    """
    sig = df[df["has_signal"]].copy()
    rowc = row_col or menu_col
    if rowc:
        sig = sig[sig["menu_known"] & sig[rowc]]
    if sig.empty:
        return {"label": label, "n": 0}
    # 掩码：不许选的打 -inf —— 行仍参与统计（分母不变），只是选不到
    sc = sig[score_col]
    if menu_col and menu_col != rowc:
        sc = sc.where(sig[menu_col], float("-inf"))
    sig["_sc"] = sc
    # 「无可选」的时点：这一臂在该时点一个人都不能挑。它不该被按随机计分。
    elig = sig["_sc"] > float("-inf")
    grp = sig.groupby(["match", "tick"])
    n_dead = int((grp["_sc"].apply(lambda s: int((s > float("-inf")).sum())) == 0).sum())
    sig_e = sig[elig]
    if sig_e.empty:
        return {"label": label, "n": 0, "n_groups": 0, "n_dead_groups": n_dead}
    sig_e = sig_e.assign(rank=sig_e.groupby(["match", "tick"])["_sc"]
                         .rank(ascending=False, method="min"))
    top = sig_e[sig_e["rank"] == 1]
    # ⚠️ 一律**按时点聚合**，不按行聚合：
    # 并列第一会产出多行，按行求均值等于给并列多的时点更大权重 ——
    # 而并列结构随各臂的掩码而变，于是分母被换掉、百分比互不可比（D-021 方向检查）。
    tt = top.groupby(["match", "tick"])
    picked_by = tt["y"].mean()                     # 并列 → 随机打破的期望值
    hit_by = tt["y"].max() >= tt["oracle_top"].first() - 1e-9   # 并列里有一个是最高即算命中
    common = picked_by.index
    oracle_mean = float(grp["oracle_top"].first().loc[common].mean())
    rnd = float(grp["y"].mean().loc[common].mean())
    picked = float(picked_by.mean())
    hit = float(hit_by.mean())
    n_groups = int(len(common))
    n = int(len(top))
    # 距离基线与 rule 作为对照（同一批时点）
    dm = float(top["is_distance_pick"].mean())
    dval = df[df["is_distance_pick"] & df["has_signal"]].groupby(["match", "tick"])["y"].first().mean()
    rval = df[df["is_rule_pick"] & df["has_signal"]].groupby(["match", "tick"])["y"].first().mean()
    denom = oracle_mean - rnd
    return {
        "label": label, "n": n, "n_groups": n_groups, "n_dead_groups": n_dead,
        "oracle_mean": round(oracle_mean, 4),
        "picked_mean": round(picked, 4),
        "random_mean": round(rnd, 4),
        "distance_pick_mean": round(float(dval), 4) if dval == dval else None,
        "rule_pick_mean": round(float(rval), 4) if rval == rval else None,
        "top1_is_oracle": round(hit, 4),
        "headroom_captured": round((picked - rnd) / denom, 4) if denom > 1e-9 else None,
        "headroom_distance": round((float(dval) - rnd) / denom, 4) if denom > 1e-9 and dval == dval else None,
        "headroom_rule": round((float(rval) - rnd) / denom, 4) if denom > 1e-9 and rval == rval else None,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Learned Value Baseline v0（C 交付）")
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--subdir", default="ab-cfg-orig")
    ap.add_argument("--arm", default="baseline")
    ap.add_argument("--split", type=Path, default=None, help="hf-selection-v2.json（按场次切 train/validation）")
    ap.add_argument("--horizon", type=int, default=3)
    ap.add_argument("--stride", type=int, default=4)
    ap.add_argument("--model", choices=["lr", "gbdt", "both"], default="both")
    ap.add_argument("--limit-matches", type=int, default=None)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    print(f"构建数据集（H={args.horizon}s, stride={args.stride}）…", flush=True)
    df = build(args.root, args.subdir, args.arm, args.horizon, args.stride, args.limit_matches)
    if df.empty:
        print("数据集为空", file=sys.stderr)
        return 1
    df = add_distance_pick(df)
    print(f"  行数 {len(df)} · 场次 {df['match'].nunique()} · "
          f"时点 {df.groupby(['match','tick']).ngroups} · 有信号时点 "
          f"{df[df['has_signal']].groupby(['match','tick']).ngroups}", flush=True)

    # 按场次切分
    if args.split and args.split.exists():
        sel = json.loads(args.split.read_text())
        split_of = {f"hltv{r['hltv_demo_id']}": r["split"] for r in sel}
        df["split"] = df["match"].map(lambda m: split_of.get(m, "train"))
    else:
        names = sorted(df["match"].unique())
        val = set(names[:max(1, len(names) // 3)])
        df["split"] = df["match"].map(lambda m: "validation" if m in val else "train")
    tr = df[df["split"] == "train"]
    va = df[df["split"] == "validation"]
    print(f"  train {tr['match'].nunique()} 场 / validation {va['match'].nunique()} 场", flush=True)

    results = []
    # 下界与上限（不需要模型）
    results.append({**evaluate(va, "y", "oracle"), "note": "上限（直接看答案）"})
    neg = va.copy(); neg["rnd"] = np.random.default_rng(0).random(len(neg))
    results.append({**evaluate(neg, "rnd", "random"), "note": "下界"})
    results.append({**evaluate(va.assign(ds=-va["d_nearest_enemy"]), "ds", "distance"),
                    "note": "傻瓜办法 / 及格线"})
    results.append({**evaluate(va.assign(rp=va["is_rule_pick"].astype(float)), "rp", "rule"),
                    "note": "现有 Rule"})

    Xtr = tr[FEATURES].to_numpy(dtype=float)
    ytr = tr["y"].to_numpy(dtype=float)
    Xva = va[FEATURES].to_numpy(dtype=float)

    if args.model in ("lr", "both"):
        from sklearn.linear_model import Ridge
        mdl = Ridge(alpha=1.0).fit(Xtr, ytr)
        va2 = va.copy(); va2["score"] = mdl.predict(Xva)
        results.append({**evaluate(va2, "score", "LR"), "note": "线性回归"})

    if args.model in ("gbdt", "both"):
        from sklearn.ensemble import HistGradientBoostingRegressor
        g = HistGradientBoostingRegressor(max_iter=300, learning_rate=0.06,
                                          max_depth=4, random_state=0).fit(Xtr, ytr)
        va3 = va.copy(); va3["score"] = g.predict(Xva)
        results.append({**evaluate(va3, "score", "GBDT"), "note": "梯度提升树"})

    print("\n" + "=" * 104)
    print(f"C 交付 · Learned Value Baseline v0（validation 集，H={args.horizon}s，只在有信号时点上排名）")
    print("=" * 104)
    print(f"{'臂':<10}{'已抓可达空间':>14}{'选中者价值':>12}{'Oracle':>9}{'随机':>9}{'命中第一':>10}  说明")
    for r in results:
        hc = f"{r['headroom_captured']*100:.1f}%" if r.get("headroom_captured") is not None else "—"
        print(f"{r['label']:<10}{hc:>14}{r['picked_mean']:>12.3f}{r['oracle_mean']:>9.3f}"
              f"{r['random_mean']:>9.3f}{r['top1_is_oracle']*100:>9.1f}%  {r.get('note','')}")
    print()
    print("及格线 = distance。模型必须超过它，否则就是在重算距离（项目此前 GBDT 的失败原因）。")

    # ---- 配对检验（没有 SE 的"赢了多少"不算数）----
    va_model = va.copy()
    if args.model in ("lr", "both"):
        from sklearn.linear_model import Ridge
        va_model["score_lr"] = Ridge(alpha=1.0).fit(Xtr, ytr).predict(Xva)
    if args.model in ("gbdt", "both"):
        from sklearn.ensemble import HistGradientBoostingRegressor
        va_model["score_gbdt"] = HistGradientBoostingRegressor(
            max_iter=300, learning_rate=0.06, max_depth=4, random_state=0).fit(Xtr, ytr).predict(Xva)
    va_model["score_distance"] = -va_model["d_nearest_enemy"]
    va_model["score_rule"] = va_model["is_rule_pick"].astype(float)
    va_model["score_oracle"] = va_model["y"]

    pairs = []
    for m in ("score_lr", "score_gbdt"):
        if m not in va_model.columns:
            continue
        for other in ("score_distance", "score_rule"):
            pairs.append((m, other))
    print("\n=== 配对检验（同场同时点，按场次聚类稳健 SE）===")
    print(f"{'对比':<26}{'时点':>7}{'差值':>9}{'聚类SE':>9}{'t':>8}{'+':>6}{'−':>6}{'χ²':>8}{'p':>9}")
    ptests = []
    for a, b in pairs:
        r = paired_vs(va_model, a, b, a.replace("score_", ""), b.replace("score_", ""))
        ptests.append(r)
        if not r.get("n"):
            continue
        star = "  ← 过校正" if r["t"] and abs(r["t"]) > 3.0 else ""
        se_s = f"{r['cluster_se']:.3f}" if r.get("cluster_se") is not None else "—"
        print(f"{r['pair']:<26}{r['n']:>7}{r['diff']:>+9.3f}{se_s:>9}"
              f"{r['t']:>8.2f}{r['value_gain']:>6}{r['value_loss']:>6}"
              f"{r['chi2']:>8.2f}{r['p']:>9.4f}{star}")
    print("\n注：校正阈值由 family 决定（此处 2 模型 × 2 对照 = 4 次比较 → |t| > 2.50）。")
    # ---- 公平性对照：把模型也关进菜单 ----
    menu_rows = []
    vm = va[va["menu_known"]].copy() if "menu_known" in va.columns else va.copy()
    n_menu_known = int(va["menu_known"].sum()) if "menu_known" in va.columns else 0
    if not vm.empty:
        # 所有臂共用同一批行（row_col=ROW）—— 否则 oracle_mean/random_mean 被行集换掉，
        # 两个百分比的分母不同、不可比。各臂只在"允许挑谁"（menu_col）上不同。
        # 行集统一用**最宽的那一层**（引擎真可达），三层菜单才有同一个分母、才能比。
        ROW = "in_engine_menu" if "in_engine_menu" in va_model.columns else "in_menu_any"
        # 三层菜单必须**逐层包含**：默认绑定 ⊆ Top-K 接触集 ⊆ 所有类型候选。
        # 单调用一次 evaluate 会掩盖这个前提，所以逐层报 oracle 的上限（只能单调不降）。
        for arm_col, tag in (("score_lr", "LR"), ("score_gbdt", "GBDT")):
            if arm_col not in va_model.columns:
                continue
            menu_rows.append({**evaluate(va_model, arm_col, f"{tag}·默认绑定",
                                         menu_col="in_menu", row_col=ROW),
                              "note": f"{tag} 只在候选默认绑定的 POV 里挑"})
            menu_rows.append({**evaluate(va_model, arm_col, f"{tag}·接触集",
                                         menu_col="in_menu_any", row_col=ROW),
                              "note": f"{tag} · 可选 Top-K 接触集里任一 POV"})
            menu_rows.append({**evaluate(va_model, arm_col, f"{tag}·引擎可达",
                                         menu_col=ROW, row_col=ROW),
                              "note": f"{tag} · 可选**所有类型**候选的任一 POV"})
        for lvl, lab in (("in_menu", "默认绑定"), ("in_menu_any", "接触集"), (ROW, "引擎可达")):
            menu_rows.append({**evaluate(va_model, "y", f"oracle·{lab}",
                                         menu_col=lvl, row_col=ROW),
                              "note": f"{lab} 口径下的理论上限"})
        menu_rows.append({**evaluate(va_model, "score_rule", "rule",
                                     menu_col="in_menu", row_col=ROW), "note": "现有 Rule"})
        menu_rows.append({**evaluate(va_model.assign(ms3=-va_model["d_nearest_enemy"]),
                                     "ms3", "distance", row_col=ROW), "note": "傻瓜办法（不受菜单限制）"})


    if menu_rows:
        print("\n" + "=" * 104)
        print("公平性对照：所有臂在同一批行上打分，只在「允许挑谁」上不同")
        print("=" * 104)
        print(f"  菜单已知的行: {n_menu_known}（validation 共 {len(va)} 行）")
        o_s = sorted({r["oracle_mean"] for r in menu_rows})
        r_s = sorted({r["random_mean"] for r in menu_rows})
        print(f"  分母检查 · oracle_mean 取值 {o_s}")
        print(f"  分母检查 · random_mean 取值 {r_s}")
        if len(o_s) > 1 or len(r_s) > 1:
            print("  ⚠️ 分母有多个值 = 行集没对齐 → 下面的百分比互不可比（D-021 方向检查）")
        print(f"{'臂':<16}{'时点':>7}{'无可选':>8}{'已抓可达空间':>13}{'选中者价值':>11}{'Oracle':>9}{'随机':>9}{'命中第一':>10}  说明")
        for r in menu_rows:
            hcx = f"{r['headroom_captured']*100:.1f}%" if r.get("headroom_captured") is not None else "—"
            ng = r.get("n_groups") or 0
            print(f"{r['label']:<16}{ng:>7}{r.get('n_dead_groups', 0):>8}{hcx:>13}"
                  f"{r.get('picked_mean', float('nan')):>11.3f}"
                  f"{r.get('oracle_mean', float('nan')):>9.3f}"
                  f"{r.get('random_mean', float('nan')):>9.3f}"
                  f"{r.get('top1_is_oracle', 0.0)*100:>9.1f}%  {r.get('note','')}")
        # D-021 方向检查：三层菜单逐层包含 → oracle 的上限只能**单调不降**。
        _oc = {r["label"]: r.get("headroom_captured") for r in menu_rows
               if r["label"].startswith("oracle·")}
        _seq = [_oc.get(f"oracle·{k}") for k in ("默认绑定", "接触集", "引擎可达")]
        if all(v is not None for v in _seq):
            _mono = all(b >= a - 1e-9 for a, b in zip(_seq, _seq[1:]))
            print("  方向检查 · oracle 逐层上限 "
                  + " → ".join(f"{v*100:.1f}%" for v in _seq)
                  + ("  单调不降 ✓" if _mono else "  ⚠️ 不单调 = 测量有问题，别信这张表"))

    # ---- 菜单为什么漏人 ----
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
        from agentob.candidates import CONTACT_DISTANCE as _CD
    except Exception:
        _CD = 1200.0
    diag = menu_diagnosis(va, float(_CD))
    if diag.get("n_signal_menu_known"):
        _n = diag["n_signal_menu_known"]
        print("\n" + "=" * 104)
        print("菜单为什么漏人 · 四段阶梯（validation · 有信号且菜单已知的时点）")
        print("=" * 104)
        print(f"  时点总数: {_n}")
        ladder = [
            ("① 在默认绑定里（够得着且绑给他）", diag["in_bind"], "引擎现在的默认行为"),
            ("② 绑定档漏（在接触集里没绑给他）", diag["miss_binding"], "**改绑定就能拿回来** ← 便宜"),
            ("③ 接触集档漏（可达但没进接触集）", diag["miss_contact_set"], "被接触集排序挡在外面 ← 中"),
            ("④ 真缺口 · 离敌人 > 半径", diag["miss_recall_far"], "规则本就不该看，不算漏洞"),
            ("④ 真缺口 · 离敌人 <= 半径", diag["miss_recall_near"], "**该看却没进** ← 贵"),
        ]
        print(f"  {'档':<34}{'数量':>7}{'占比':>9}  说明")
        for lab, v, note in ladder:
            print(f"  {lab:<34}{v:>7}{v/_n*100:>8.1f}%  {note}")
        print(f"  {'合计':<34}{sum(v for _, v, _ in ladder):>7}   （应等于 {_n}）")
        _ok = (sum(v for _, v, _ in ladder) == _n)
        print(f"  自查 · 掩码基数 绑定 {diag['sum_bind']} ⊆ 接触集 {diag['sum_contact']} ⊆ "
              f"引擎可达 {diag['sum_engine']}  真包含 {diag['nested']}  "
              f"合计{'==n ✓' if _ok else '!=n ✗'}  d_nearest_enemy 缺失 {diag['dd_nan']}")
        if diag["bind_not_in_contact"] or diag["contact_not_in_engine"]:
            print(f"     ⚠️ 越层: 绑定→接触集 {diag['bind_not_in_contact']} 个, "
                  f"接触集→引擎 {diag['contact_not_in_engine']} 个（三层必须真包含）")
        if not _ok or not diag["nested"]:
            print("  ⚠️ 阶梯不自洽 —— 先修测量，别引这张表")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"horizon": args.horizon, "results": results,
                                        "menu_restricted": menu_rows,
                                        "paired": ptests,
                                        "menu_diagnosis": diag},
                                       ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
