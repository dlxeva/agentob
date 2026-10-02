#!/usr/bin/env python3
"""提前量归因 —— 为什么镜头不在击杀前到场。

## 回答什么

`cover_pre`（击杀前 3 秒内镜头覆盖参与者）未达成的 26.3% 里，卡在哪一层？

按顺序否证四层：

1. **守卫层** —— 那 3 秒里有没有决策「想切过去但被 `MIN_DWELL`/`SWITCH_COST` 拦下」？
   （假设：`MIN_DWELL = 192 tick = 3.0 秒` 恰好等于提前量窗口，两者物理冲突）
2. **选择层** —— 那 3 秒里候选集里有没有**那两个人同时在**一条候选上？
3. **配对层** —— 只认出了其中一个？（去重规则 (a) 会造成这个）
4. **世界层** —— 两个都没出现过？

## 用法

    lead_time_attribution.py --root <derived-v2> --subdir ab-cfg-orig
    lead_time_attribution.py --root <derived-v2> --subdir ab-dedup-none --compare ab-dedup-strict

`--compare` 会并排跑两个 subdir，用于看"松开某一层之后，份额怎么重分配"。
"""
from __future__ import annotations

import argparse
import bisect
import json
import sys
from collections import Counter
from pathlib import Path

import polars as pl

TICK_RATE = 64
WINDOW = 3 * TICK_RATE  # 提前量窗口 = 3 秒 = 守卫 MIN_DWELL

LAYERS = ("提前到场", "未到场·两人都在候选", "未到场·只有一人", "未到场·都没有")
# "想切被守卫拦" 是「未到场」的一个**交叉子集**（同一批击杀既未到场、又被拦），
# 不能加进分母 —— 否则百分比被稀释（第一版 bug：1425 = 1407 + 18）。
OVERLAP = ("未到场·想切被守卫拦",)


def cand_parts(c: dict) -> set[str]:
    ps = set(c.get("participants") or [])
    if c.get("player_id"):
        ps.add(c["player_id"])
    return ps


def scan_match(m: Path, subdir: str, arm: str = "baseline") -> Counter:
    f = m / subdir / f"decisions_{arm}.jsonl"
    if not f.exists():
        return Counter()
    rows = [json.loads(line) for line in f.open(encoding="utf-8")]
    if not rows:
        return Counter()
    ticks = [r["tick"] for r in rows]
    ev = pl.read_parquet(m / "events.parquet")
    out = Counter()
    for row in ev.filter(pl.col("event_name") == "player_death").sort("tick").iter_rows(named=True):
        tk = int(row["tick"])
        pair = {row["attacker_name"], row["user_name"]}
        i = bisect.bisect_right(ticks, tk - WINDOW) - 1
        j = bisect.bisect_right(ticks, tk)
        if i < 0 or j <= i:
            continue
        win = rows[i:j]
        if not win:
            continue
        if any(r.get("target_player_id") in pair for r in win):
            out["提前到场"] += 1
            continue
        # 想切但被拦：只在"未到场"里统计（拦截是解释未到场的一个子集）
        if any(r.get("desired_target") in pair and (r.get("blocked_by") or []) for r in win):
            out["未到场·想切被守卫拦"] += 1
        both = any(any(pair <= cand_parts(c) for c in (r.get("candidates") or [])) for r in win)
        one = any(any(pair & cand_parts(c) for c in (r.get("candidates") or [])) for r in win)
        out["未到场·两人都在候选" if both else
            ("未到场·只有一人" if one else "未到场·都没有")] += 1
    return out


def run(root: Path, subdir: str) -> Counter:
    total = Counter()
    for m in sorted(p for p in root.iterdir() if (p / subdir).is_dir()):
        total += scan_match(m, subdir)
    return total


def show(tag: str, c: Counter) -> None:
    tot = sum(c[k] for k in LAYERS)  # 分母不含交叉子集
    if not tot:
        print(f"\n=== {tag}: 无数据 ===")
        return
    print(f"\n=== {tag}（{tot} 击杀）===")
    for k in LAYERS:
        if c[k]:
            print(f"  {k:<22}{c[k]:>6}  {c[k]/tot*100:>5.1f}%")
    nf = tot - c["提前到场"]
    if nf:
        print(f"  ── 未到场 {nf} 的拆分 ──")
        for k in LAYERS[1:]:
            if c[k]:
                print(f"     {k:<22}{c[k]/nf*100:>5.1f}%")
        for k in OVERLAP:
            if c[k]:
                print(f"     （其中 {k[3:]}: {c[k]} = {c[k]/nf*100:.1f}%）")


def main() -> int:
    ap = argparse.ArgumentParser(description="提前量归因")
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--subdir", default="ab-cfg-orig")
    ap.add_argument("--compare", default=None, help="并排跑的第二个 subdir")
    args = ap.parse_args()

    base = run(args.root, args.subdir)
    show(args.subdir, base)
    if args.compare:
        cmp_ = run(args.root, args.compare)
        show(args.compare, cmp_)
        print("\n=== 份额变化（对比 − 基准）===")
        tb = sum(base[k] for k in LAYERS); tc = sum(cmp_[k] for k in LAYERS)
        if tb and tc:
            for k in LAYERS:
                a, b = base[k] / tb, cmp_[k] / tc
                if a or b:
                    print(f"  {k:<22}{a*100:>6.1f}% → {b*100:>6.1f}%  {(b-a)*100:>+6.1f}pp")
    return 0


if __name__ == "__main__":
    sys.exit(main())
