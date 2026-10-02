#!/usr/bin/env python
"""留出集验收汇总 —— 两档（orig / rank28）在新留出比赛上的对照。

与 ab_summarize.py 的差别：那边是"同一 subdir 下不同 arm 名"，
这里是"不同 subdir、同 arm 名"（ab-holdout-orig / ab-holdout-rank28）。

指标口径与 ab_summarize.py 保持一致（FB −3s，pov_role 拆 killer/victim，
另报切换数与提前离开），便于与开发集数字直接对照。

用法：
  python holdout_summarize.py --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2
"""
from __future__ import annotations

import argparse
import bisect
import json
from collections import defaultdict
from pathlib import Path

import polars as pl

TICK_RATE = 64
# 留出集每一档的决策日志子目录（arm 名在 runner 里固定是 baseline）
ARMS = {"orig": "ab-holdout-orig", "rank28": "ab-holdout-rank28"}


def load_deaths(derived: Path):
    ev = pl.read_parquet(derived / "events.parquet")
    ends = sorted(ev.filter(pl.col("event_name") == "round_end")["tick"].to_list())
    deaths = []
    for row in ev.filter(pl.col("event_name") == "player_death").sort("tick").iter_rows(named=True):
        r = bisect.bisect_left(ends, row["tick"]) + 1
        deaths.append((r, int(row["tick"]), row["attacker_name"], row["user_name"]))
    return deaths


def pov_at(ticks, rows, tick):
    i = bisect.bisect_right(ticks, tick) - 1
    return rows[i]["target_player_id"] if i >= 0 else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path,
                    default=Path("/Volumes/ORICO/Projects/agentob-corpus/derived-v2"))
    ap.add_argument("--horizon", type=int, default=3)
    ap.add_argument("--per-match", action="store_true")
    args = ap.parse_args()

    arms = list(ARMS)
    matches = sorted(p for p in args.root.iterdir()
                     if (p / ARMS["orig"]).is_dir() and (p / ARMS["rank28"]).is_dir())
    if not matches:
        print("没有已跑完两档的场次")
        return 1
    print(f"留出集已跑完 {len(matches)} 场 × {len(arms)} 档\n")

    agg = {a: defaultdict(int) for a in arms}
    fb_sets = {a: set() for a in arms}
    rows_out = []

    for m in matches:
        deaths = load_deaths(m)
        first = {}
        for d in deaths:
            first.setdefault(d[0], d)
        fbs = [first[r] for r in sorted(first)]
        n_rounds, n_kills = len(fbs), len(deaths)
        row = {"match": m.name, "rounds": n_rounds, "kills": n_kills}

        for a in arms:
            f = m / ARMS[a] / "decisions_baseline.jsonl"
            if not f.exists():
                continue
            dec = [json.loads(l) for l in f.open(encoding="utf-8")]
            ticks = [r["tick"] for r in dec]
            sw = sum(1 for i in range(1, len(dec))
                     if dec[i]["target_player_id"] != dec[i - 1]["target_player_id"])
            k = v = 0
            for r, tick, att, vic in fbs:
                pov = pov_at(ticks, dec, tick - args.horizon * TICK_RATE)
                if pov == att:
                    k += 1; fb_sets[a].add((m.name, r))
                elif pov == vic:
                    v += 1; fb_sets[a].add((m.name, r))
            kk = vv = 0
            for r, tick, att, vic in deaths:
                pov = pov_at(ticks, dec, tick - args.horizon * TICK_RATE)
                if pov == att: kk += 1
                elif pov == vic: vv += 1
            el = 0
            for r, tick, att, vic in fbs:
                if (pov_at(ticks, dec, tick - 3 * TICK_RATE) in {att, vic}
                        and pov_at(ticks, dec, tick) not in {att, vic}):
                    el += 1
            g = agg[a]
            g["switches"] += sw; g["rounds"] += n_rounds; g["kills"] += n_kills
            g["fb_killer"] += k; g["fb_victim"] += v
            g["kill_killer"] += kk; g["kill_victim"] += vv; g["early_leave"] += el
            row[a] = f"{k+v}/{n_rounds} (k{k}/v{v})"
        rows_out.append(row)

    if args.per_match:
        print(f"{'match':<12} {'回合':>5} | " + " | ".join(f"{a:<22}" for a in arms))
        for r in rows_out:
            print(f"{r['match']:<12} {r['rounds']:>5} | " + " | ".join(f"{r.get(a,'-'):<22}" for a in arms))
        print()

    print(f"=== 留出集汇总 · FB −{args.horizon}s 命中（pov ∈ killer/victim）===")
    print(f"{'档':<10} | {'命中':>14} | {'：killer':>8} | {'：victim':>8} | {'切换':>7} | {'提前离开':>7}")
    print("-" * 74)
    for a in arms:
        g = agg[a]
        tot = g["fb_killer"] + g["fb_victim"]
        print(f"{a:<10} | {tot:>4}/{g['rounds']} {tot/g['rounds']:>6.1%} | "
              f"{g['fb_killer']:>8} | {g['fb_victim']:>8} | {g['switches']:>7} | {g['early_leave']:>7}")

    print(f"\n=== 全部击杀 −{args.horizon}s 预滚 ===")
    print(f"{'档':<10} | {'命中':>14} | {'：killer':>8} | {'：victim':>8}")
    print("-" * 54)
    for a in arms:
        g = agg[a]
        tot = g["kill_killer"] + g["kill_victim"]
        print(f"{a:<10} | {tot:>5}/{g['kills']} {tot/g['kills']:>6.1%} | "
              f"{g['kill_killer']:>8} | {g['kill_victim']:>8}")

    # 统计显著性（两比例差的标准误，回合级独立近似）
    n = agg[arms[0]]["rounds"]
    p0 = (agg[arms[0]]["fb_killer"] + agg[arms[0]]["fb_victim"]) / n
    p1 = (agg[arms[1]]["fb_killer"] + agg[arms[1]]["fb_victim"]) / n
    se = ((p0 * (1 - p0) + p1 * (1 - p1)) / n) ** 0.5
    print(f"\n=== 差异 ===")
    print(f"rank28 − orig = {(p1-p0)*100:+.1f}pp   (n={n} 回合, 1 SE ≈ {se*100:.1f}pp)")

    print(f"\n=== 回合级差集（match:round）===")
    base = arms[0]
    for a in arms[1:]:
        gained = sorted(fb_sets[a] - fb_sets[base])
        lost = sorted(fb_sets[base] - fb_sets[a])
        fmt = lambda s: [f"{m[-6:]}:R{r}" for m, r in s][:14]
        print(f"{a:<10} +{len(gained):>3} {fmt(gained)}")
        print(f"{'':<10} -{len(lost):>3} {fmt(lost)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
