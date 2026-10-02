#!/usr/bin/env python3
"""Oracle Viewing Value v0 —— B 交付：回答"当前 Rule 离理论上限还有多少空间"。

## 它是什么

**完全离线的上帝视角评估器。** 它合法读取未来，因为它**绝不进入生产决策**，
只用于 label / 上限 / 评估（PR #18 §5、FRAMING 的 Non-Goals 明确许可）。

**与项目已有的 `oracle_fb.py` 的区别**：

| | `oracle_fb.py`（旧） | 本工具 |
|---|---|---|
| 粒度 | 每 **事件**（首杀）| 每 **时点 T × 每个存活玩家** |
| 输出 | 旧口径的分层上限（哪一层挡的）| **未来镜头价值** → 排序 |
| 回答 | "哪一层是瓶颈" | **"离上限还有多少空间"** |

## 定义

```
OracleValue(T, p, H)  =  1.0 × (p 在 (T, T+H] 内的击杀数)
                      +  1.0 × (p 在 (T, T+H] 内的死亡数)
                      +  0.25 × (p 涉及的伤害事件数, 总贡献上限 0.5)
```

**注意这是"看这个玩家值不值"，不是"镜头该不该切"** —— v0 只做 §4 说的
ranking 一半，完整 KEEP/SWITCH policy 不在本阶段（PR #18 §9）。

## 输出（核心问题）

对每个决策时点：

| 量 | 含义 |
|---|---|
| `oracle_mean` | 上帝视角的最高价值（上限） |
| `rule_mean` | 现有 Rule 选中的那个玩家的价值 |
| `distance_mean` | 距离基线（离最近敌人最近的玩家）的价值 |
| `random_mean` | 随机存活玩家（= 存活玩家的平均值） |
| `regret` | `oracle_mean − rule_mean` |
| **`headroom_captured`** | `(rule − random) / (oracle − random)` ← **已抓住的可达空间比例** |

`headroom_captured` 是回答核心问题的那个数：**接近 1 = 已到上限，堆模型无意义；
接近 0 = 大量空间没拿到。**

## 用法

    viewing_value.py --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
        --subdir ab-cfg-orig --arm baseline --horizons 1,2,3,5 --out /tmp/oracle.json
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

import polars as pl

TICK_RATE = 64
KILL_W = 1.0
DEATH_W = 1.0
DMG_W = 0.25
DMG_CAP = 0.5


# ------------------------------------------------------------------ 数据装载

class Match:
    """一场比赛的可查询视图：位置/存活、事件、决策。"""

    def __init__(self, derived: Path, decisions: Path):
        t = pl.read_parquet(derived / "ticks.parquet")
        self._by_tick: dict[int, dict[str, dict]] = defaultdict(dict)
        for r in t.iter_rows(named=True):
            self._by_tick[int(r["tick"])][str(r["name"])] = {
                "x": float(r["X"] or 0.0), "y": float(r["Y"] or 0.0),
                "alive": bool(r["is_alive"]), "team": r.get("team_name"),
            }
        self.tick_list = sorted(self._by_tick)

        ev = pl.read_parquet(derived / "events.parquet")
        name_col = "event_name" if "event_name" in ev.columns else "type"
        self.deaths: list[tuple[int, str, str]] = []      # (tick, killer, victim)
        self.damages: list[tuple[int, set[str]]] = []     # (tick, participants)
        for r in ev.filter(pl.col(name_col) == "player_death").iter_rows(named=True):
            self.deaths.append((int(r["tick"]), str(r.get("attacker_name") or ""), str(r.get("user_name") or "")))
        for r in ev.filter(pl.col(name_col) == "player_hurt").iter_rows(named=True):
            pair = {str(x) for x in (r.get("attacker_name"), r.get("user_name")) if x}
            if pair:
                self.damages.append((int(r["tick"]), pair))
        self.deaths.sort()
        self.damages.sort()
        self._death_ticks = [x[0] for x in self.deaths]
        self._dmg_ticks = [x[0] for x in self.damages]

        self.decisions = []
        for line in decisions.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            r = json.loads(line)
            if "error" in r:
                continue
            self.decisions.append({"tick": int(r["tick"]),
                                   "pov": r.get("target_player_id"),
                                   "action": r.get("action")})
        self.decisions.sort(key=lambda d: d["tick"])

    def snapshot(self, tick: int) -> dict[str, dict]:
        i = bisect.bisect_right(self.tick_list, tick) - 1
        return self._by_tick[self.tick_list[i]] if i >= 0 else {}

    def alive(self, tick: int) -> list[str]:
        return [n for n, s in self.snapshot(tick).items() if s["alive"]]

    # ------------------------------------------------ 未来的上帝视角读数

    def oracle_value(self, T: int, p: str, H: int) -> float:
        """对未来 (T, T+H] 的加权读数。"""
        hi = T + H * TICK_RATE
        i = bisect.bisect_right(self._death_ticks, T)
        j = bisect.bisect_right(self._death_ticks, hi)
        kills = deaths = 0
        for _, k, v in self.deaths[i:j]:
            if k == p:
                kills += 1
            if v == p:
                deaths += 1
        a = bisect.bisect_right(self._dmg_ticks, T)
        b = bisect.bisect_right(self._dmg_ticks, hi)
        dmg = sum(1 for _, pair in self.damages[a:b] if p in pair)
        return (KILL_W * kills + DEATH_W * deaths
                + min(DMG_W * dmg, DMG_CAP))

    def nearest_to_enemy(self, T: int) -> str | None:
        """距离基线：离最近敌人最近的存活玩家。"""
        snap = self.snapshot(T)
        alive = {n: s for n, s in snap.items() if s["alive"]}
        if not alive:
            return None
        best, best_d = None, math.inf
        for n, s in alive.items():
            for m, o in alive.items():
                if s["team"] == o["team"]:
                    continue
                d = (s["x"] - o["x"]) ** 2 + (s["y"] - o["y"]) ** 2
                if d < best_d:
                    best_d, best = d, n
        return best


# ------------------------------------------------------------------ 主流程

def run_match(m: Match, horizon: float) -> list[dict]:
    rows = []
    for d in m.decisions:
        T = d["tick"]
        alive = m.alive(T)
        if len(alive) < 2:
            continue
        vals = {p: m.oracle_value(T, p, horizon) for p in alive}
        ranked = sorted(vals.items(), key=lambda kv: (-kv[1], kv[0]))
        top = ranked[0][1]
        # tie-aware 的 top-k 归属：值 >= 第 k 大的值即算在内。
        # （旧写法用 ranked[:k] 的位置切片，把并列的玩家按名字裁掉，
        #   导致 "rule=T1 93%" 与 "rule∈T3 47%" 同时出现 —— 不可能，是 bug。）
        desc = [v for _, v in ranked]
        kth = lambda k: desc[min(k, len(desc)) - 1]  # noqa: E731
        rule = d["pov"] if d["pov"] in vals else None
        dist = m.nearest_to_enemy(T)
        rule_v = vals.get(rule, 0.0) if rule else 0.0
        dist_v = vals.get(dist, 0.0) if dist else 0.0
        rows.append({
            "tick": T, "horizon": horizon, "n_alive": len(alive),
            "oracle_mean": top,
            "rule_mean": rule_v,
            "distance_mean": dist_v,
            "random_mean": statistics.fmean(vals.values()),
            "regret": top - rule_v,
            "oracle_top": top,
            "has_signal": top > 1e-9,
            "rule_is_top1": bool(rule is not None and rule_v >= kth(1) - 1e-9),
            "rule_in_top2": bool(rule is not None and rule_v >= kth(2) - 1e-9),
            "rule_in_top3": bool(rule is not None and rule_v >= kth(3) - 1e-9),
            "rule_is_alive": rule is not None,
            "dist_is_top1": bool(dist is not None and dist_v >= kth(1) - 1e-9),
            "rule_pov": rule, "oracle_top1": ranked[0][0], "distance_pick": dist,
        })
    return rows


def summarize(rows: list[dict], horizon: float) -> dict:
    if not rows:
        return {"horizon": horizon, "n": 0}
    n = len(rows)
    sig = [r for r in rows if r["has_signal"]]
    ns = len(sig)
    om = statistics.fmean(r["oracle_mean"] for r in rows)
    rm = statistics.fmean(r["rule_mean"] for r in rows)
    dm = statistics.fmean(r["distance_mean"] for r in rows)
    rnd = statistics.fmean(r["random_mean"] for r in rows)
    denom = om - rnd
    return {
        "horizon": horizon, "n": n,
        "oracle_mean": round(om, 4),
        "rule_mean": round(rm, 4),
        "distance_mean": round(dm, 4),
        "random_mean": round(rnd, 4),
        "regret": round(om - rm, 4),
        "headroom_captured": round((rm - rnd) / denom, 4) if denom > 1e-9 else None,
        "headroom_distance": round((dm - rnd) / denom, 4) if denom > 1e-9 else None,
        "rule_top1_rate": round(sum(r["rule_is_top1"] for r in rows) / n, 4),
        "rule_top2_rate": round(sum(r["rule_in_top2"] for r in rows) / n, 4),
        "rule_top3_rate": round(sum(r["rule_in_top3"] for r in rows) / n, 4),
        "dist_top1_rate": round(sum(r["dist_is_top1"] for r in rows) / n, 4),
        "rule_not_alive_rate": round(sum(not r["rule_is_alive"] for r in rows) / n, 4),
        "zero_oracle_rate": round(sum(not r["has_signal"] for r in rows) / n, 4),
        # 只在"有信号"的时点上算 —— 大多数时点 Oracle 上限为 0，
        # 那些时点任何玩家并列第一，排名问题没有定义。混在一起会把数字稀释。
        "signal_n": ns,
        "signal_rule_top1_rate": round(sum(r["rule_is_top1"] for r in sig) / ns, 4) if ns else None,
        "signal_rule_top3_rate": round(sum(r["rule_in_top3"] for r in sig) / ns, 4) if ns else None,
        "signal_headroom_captured": (
            round((statistics.fmean(r["rule_mean"] for r in sig)
                   - statistics.fmean(r["random_mean"] for r in sig))
                  / (statistics.fmean(r["oracle_mean"] for r in sig)
                     - statistics.fmean(r["random_mean"] for r in sig)), 4)
            if ns and (statistics.fmean(r["oracle_mean"] for r in sig)
                       - statistics.fmean(r["random_mean"] for r in sig)) > 1e-9 else None),
    }


def cluster_se(vals: list[float], groups: list[str]) -> float:
    """按场次聚类的均值标准误。"""
    n = len(vals)
    if n < 2:
        return float("nan")
    p = statistics.fmean(vals)
    gs = sorted(set(groups))
    if len(gs) < 2:
        return math.sqrt(max(statistics.pvariance(vals), 0) / n)
    by: dict[str, list[float]] = defaultdict(list)
    for g, v in zip(groups, vals):
        by[g].append(v)
    s = sum((sum(v) - p * len(v)) ** 2 for v in by.values())
    g = len(gs)
    return math.sqrt(max((g / (g - 1)) * s / (n ** 2), 0.0))


def main() -> int:
    ap = argparse.ArgumentParser(description="Oracle Viewing Value v0（B 交付）")
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--subdir", default="ab-cfg-orig")
    ap.add_argument("--arm", default="baseline")
    ap.add_argument("--horizons", default="1,2,3,5")
    ap.add_argument("--limit-matches", type=int, default=None)
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    horizons = [float(x) for x in args.horizons.split(",") if x.strip()]

    matches = sorted(p for p in args.root.iterdir()
                     if (p / args.subdir / f"decisions_{args.arm}.jsonl").exists())
    if args.limit_matches:
        matches = matches[:args.limit_matches]
    if not matches:
        print("没有找到任何含决策日志的场次", file=sys.stderr)
        return 1
    print(f"场次 {len(matches)} · 子目录 {args.subdir} · 臂 {args.arm}")

    all_sum: list[dict] = []
    by_h: dict[float, list[dict]] = defaultdict(list)
    for mpath in matches:
        m = Match(mpath, mpath / args.subdir / f"decisions_{args.arm}.jsonl")
        for h in horizons:
            rows = run_match(m, h)
            for r in rows:
                r["match"] = mpath.name
            by_h[h].extend(rows)

    for h in horizons:
        rows = by_h[h]
        s = summarize(rows, h)
        # 给 headroom 加一个聚类稳健的参照（regret 的 SE）
        rs = cluster_se([r["regret"] for r in rows], [r["match"] for r in rows])
        s["regret_cluster_se"] = round(rs, 4)
        s["regret_over_se"] = round(s["regret"] / rs, 2) if rs and rs > 0 else None
        all_sum.append(s)

    print("\n" + "=" * 96)
    print("Oracle Viewing Value v0 —— 当前 Rule 离理论上限还有多少空间")
    print("=" * 96)
    print(f"{'H(s)':>5}{'时点数':>9}{'Oracle':>9}{'Rule':>9}{'距离基线':>10}{'随机':>9}"
          f"{'Regret':>9}{'Rule已抓':>10}{'距离已抓':>10}")
    print(f"{'':>5}{'有信号':>9}{'':>9}{'':>9}{'':>10}{'':>9}{'':>9}{'有信号已抓':>12}{'有信号T1':>11}{'有信号T3':>11}")
    for s in all_sum:
        hc = f"{s['headroom_captured']*100:.1f}%" if s.get("headroom_captured") is not None else "—"
        hd = f"{s['headroom_distance']*100:.1f}%" if s.get("headroom_distance") is not None else "—"
        shc = (f"{s['signal_headroom_captured']*100:.1f}%"
               if s.get("signal_headroom_captured") is not None else "—")
        st1 = (f"{s['signal_rule_top1_rate']*100:.1f}%"
               if s.get("signal_rule_top1_rate") is not None else "—")
        st3 = (f"{s['signal_rule_top3_rate']*100:.1f}%"
               if s.get("signal_rule_top3_rate") is not None else "—")
        print(f"{s['horizon']:>5}{s['n']:>9}{s['oracle_mean']:>9.3f}{s['rule_mean']:>9.3f}"
              f"{s['distance_mean']:>10.3f}{s['random_mean']:>9.3f}{s['regret']:>9.3f}"
              f"{hc:>10}{hd:>10}")
        print(f"{'':>5}{s['signal_n']:>9}{'':>9}{'':>9}{'':>10}{'':>9}{'':>9}"
              f"{shc:>12}{st1:>11}{st3:>11}")
    print()
    print("读法：")
    print("  【Rule已抓】= (Rule − 随机) / (Oracle − 随机) —— 已抓住的可达空间比例。")
    print("              接近 1 → 已到上限，堆模型无意义；接近 0 → 大量空间没拿到。")
    print("  【Rule=T1】 = Rule 选的人恰好是上帝视角第一名的比例（tie-aware）。")
    print()
    for s in all_sum:
        print(f"  H={s['horizon']:>3}s: regret={s['regret']:.3f} ± {s['regret_cluster_se']:.3f}"
              f"（聚类 SE，{s['regret_over_se']}×）  "
              f"Rule 选中时不在场 {s['rule_not_alive_rate']*100:.1f}%  "
              f"Oracle 也为 0 的时点 {s['zero_oracle_rate']*100:.1f}%")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps({"matches": len(matches), "summary": all_sum},
                                       ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
