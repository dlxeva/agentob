#!/usr/bin/env python
"""C 实验：`los_proxy`（引擎里在用的视线代理）vs `m_bSpottedByMask`（引擎自己算的发现信号）。

## 为什么做这个

头号待办一直是「用与 demo 同版本的 nav/BSP 替换 `los_proxy`」——因为分不出「空等」与「跟错人」。
但核对实现后发现一件更基础的事：

    contact_ranker.py:133
    los = int(mutual_facing(<30°) and math.dist(a, b) < 1500)

**`los_proxy` 里没有任何遮挡项。** 名字叫 line-of-sight proxy，实现只有「互相看着对方 + 距离够近」。
两个玩家隔着墙面对面站着、距离 200 单位，它照样返回 1。

所以本实验要回答的不是「los_proxy 准不准」（它显然不是视线），而是：
**引擎自带的 `m_bSpottedByMask` 比 `los_proxy` 多带了什么信息？** 值不值得拿它当特征？

## 方法（不预设结论）

逐 tick 枚举所有**敌方对**（双方存活），每个 pair 同时算：
  - `los_proxy`：**直接 import 引擎的常量与函数**（`FACING_DEG` / `LOS_PROXY_MAX_UNITS` /
    `_view_offsets`），保证与线上特征逐字同源，不做复制以免漂移
  - `spotted`：A ∈ mask(B)（B 的 mask = 「谁发现了我」⇒ 含 A 即 A 发现了 B）

然后看四格 + 一个关键分层：

  | | spotted | not spotted |
  |---|---|---|
  | **los_proxy=1** | 一致（都说看得见） | **★ 关键格**：我们说看得见，引擎说没被发现 |
  | **los_proxy=0** | 引擎发现了，我们看不见 | 一致 |

**★ 关键格再按「是否同区域」分层**（`m_szLastPlaceName`）：
若「不同区域」的未发现率明显更高 → 说明 mask **捕捉到了几何遮挡**，
而 `los_proxy` 完全看不见这一层 ⇒ mask 严格更有信息量。

## 边界（必须一起读）

- `m_bSpottedByMask` **不是当前可见性的真值**（已验证：击杀时点死者 mask 含凶手仅 43%）。
  它是**带衰减的「已被发现」事件**。所以本实验测的是「多带了什么信号」，**不是**「谁对谁错」。
- `m_szLastPlaceName` 是**粗糙的区域代理**，不是遮挡真值。它只能提示「可能被几何隔开」。
- 采样步长 `--step` 会影响 tick 密度，不影响方向性结论。

用法：
  python los_vs_spotted.py <demo.dem> [-o out.json] [--step 16] [--round N]
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

# 直接 import 引擎的真实定义 —— 本实验的语义必须与线上特征同源
from agentob.contact_ranker import (  # noqa: E402
    FACING_DEG,
    LOS_PROXY_MAX_UNITS,
    _finite,
    _view_offsets,
)


def _sid(v):
    """ticks 表 steamid 是 int64，事件表可能是 str —— 统一成 int 再比。"""
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _mask_ids(v) -> list[int]:
    if v is None:
        return []
    if isinstance(v, (list, tuple)):
        out = []
        for x in v:
            xi = _sid(x)
            if xi is not None and xi > 0:
                out.append(xi)
        return out
    xi = _sid(v)
    return [xi] if xi is not None and xi > 0 else []


def _yaw_pitch(row):
    """朝向取自裸名 yaw/pitch（parse_demo.py 用的就是这个，两列 Float32）。"""
    return _finite(row.get("yaw")), _finite(row.get("pitch"))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("demo", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=None)
    ap.add_argument("--step", type=int, default=16)
    ap.add_argument("--round", type=int, default=0, help="只验第 N 回合（0=整场）")
    args = ap.parse_args()

    from demoparser2 import DemoParser

    p = DemoParser(str(args.demo))
    tr = 128
    try:
        row = p.parse_header()
        row = row.iloc[0] if hasattr(row, "iloc") else row
        for k in ("tick_rate", "ticks_per_second"):
            if k in row and row[k]:
                tr = int(row[k])
    except Exception:
        pass

    rounds: list[int] = []
    try:
        ev = p.parse_event("round_start")
        tc = [c for c in ev.columns if "tick" in c.lower()]
        if tc:
            rounds = sorted(int(x) for x in ev[tc[0]].to_list())
    except Exception:
        pass

    if args.round and len(rounds) >= args.round:
        lo = rounds[args.round - 1]
        hi = rounds[args.round] if len(rounds) > args.round else lo + 60 * tr
    else:
        lo, hi = 0, 0
        try:
            row = p.parse_header()
            row = row.iloc[0] if hasattr(row, "iloc") else row
            hi = int(row.get("last_tick") or row.get("playback_ticks") or 120000)
        except Exception:
            hi = 120000

    print(f"tick_rate={tr}  回合 {len(rounds)} 个  窗口 {lo}–{hi}  step={args.step}")

    FIELDS = [
        "CCSPlayerPawn.m_bSpottedByMask",
        "CCSPlayerPawn.m_bSpotted",
        "CCSPlayerPawn.m_szLastPlaceName",
        # 朝向：项目自己的 parse_demo.py 用的是**裸名** yaw/pitch（Float32 两列），
        # 不是限定路径 CCSPlayerPawn.m_angEyeAngles —— 上一版就是这里写错导致 los 恒为 0。
        "yaw", "pitch",
        "X", "Y", "Z", "team_name", "steamid", "name", "health", "is_alive",
    ]
    ticks = list(range(lo, hi, args.step))
    df = p.parse_ticks(FIELDS, ticks=ticks)
    rows = df.to_dict("records")
    print(f"解析 {len(rows)} 行")

    # --- 自检：朝向字段真的解出来了吗？（防静默错误 —— 上一版 los 恒 0 就是没查这个）
    have_yaw = "yaw" in df.columns and "pitch" in df.columns
    if not have_yaw:
        print("  ✗ 致命：解析结果里没有 yaw/pitch 列 → 朝向无法计算，中止。")
        print(f"    实际列: {list(df.columns)}")
        return 2
    ys = [r.get("yaw") for r in rows if r.get("yaw") is not None]
    ps_ = [r.get("pitch") for r in rows if r.get("pitch") is not None]
    if not ys:
        print("  ✗ 致命：yaw 全为空 → 中止。")
        return 2
    print(f"  自检 yaw: {len(ys)}/{len(rows)} 非空, 取值 {min(ys):.1f}..{max(ys):.1f}, "
          f"不同值 {len(set(ys))}")
    print(f"  自检 pitch: {len(ps_)}/{len(rows)} 非空, 取值 {min(ps_):.1f}..{max(ps_):.1f}")
    if len(set(ys)) <= 1:
        print("  ✗ 致命：yaw 恒定 → 中止（朝向特征是常数就无法比较）。")
        return 2

    by_tick: dict[int, list] = defaultdict(list)
    for r in rows:
        by_tick[int(r["tick"])].append(r)

    # 四格计数 + 关键格分层 + 距离分布
    cell = Counter()
    key_same_area = Counter()      # los=1 但没人被发现（同区域 / 不同区域）
    key_diff_area = Counter()
    pos_same_area = Counter()      # los=1 且被发现的 —— 作为对照基线
    pos_diff_area = Counter()
    dist_by_cell = defaultdict(list)
    # 信息不对称（只在有 spotted 的 pair 上算）
    asym = Counter()
    max_dist_seen = 0.0

    for t in sorted(by_tick):
        g = by_tick[t]
        # 只留存活的
        alive = []
        for r in g:
            sid = _sid(r.get("steamid"))
            if sid is None or not r.get("is_alive"):
                continue
            x, y, z = _finite(r.get("X")), _finite(r.get("Y")), _finite(r.get("Z"))
            if x is None or y is None or z is None:
                continue
            alive.append((sid, r, (x, y, z)))

        # 预取 mask 集合
        mask_of = {}
        for sid, r, _p in alive:
            mask_of[sid] = set(_mask_ids(r.get("CCSPlayerPawn.m_bSpottedByMask")))

        for i in range(len(alive)):
            for j in range(i + 1, len(alive)):
                sidA, rA, pA = alive[i]
                sidB, rB, pB = alive[j]
                if rA.get("team_name") == rB.get("team_name"):
                    continue                      # 只看敌方对
                d = math.dist(pA, pB)
                max_dist_seen = max(max_dist_seen, d)

                yawA, pitchA = _yaw_pitch(rA)
                yawB, pitchB = _yaw_pitch(rB)
                offA, _ = _view_offsets(yawA, pitchA, pA, pB)
                offB, _ = _view_offsets(yawB, pitchB, pB, pA)

                # 与 contact_ranker.pair_features 同式
                mutual = None if offA is None or offB is None else int(offA < FACING_DEG and offB < FACING_DEG)
                los = None if mutual is None else int(bool(mutual) and d < LOS_PROXY_MAX_UNITS)
                if los is None:
                    continue

                sA = sidA in mask_of[sidB]        # B 的 mask 含 A ⇒ A 发现了 B
                sB = sidB in mask_of[sidA]
                any_s = sA or sB

                c = f"los={los}_spotted={int(any_s)}"
                cell[c] += 1
                dist_by_cell[c].append(d)

                if any_s:
                    if sA and sB:
                        asym["双向(互相发现)"] += 1
                    else:
                        asym["单向(只有一方发现)"] += 1
                else:
                    asym["都没发现"] += 1

                # ★关键格分层：los=1 时按「同区域/不同区域」记，两个格都要，
                # 因为「不同区域」在远距离对上本来就常见 —— 必须有基线才能比较
                if los == 1:
                    areaA = (rA.get("CCSPlayerPawn.m_szLastPlaceName") or "").strip()
                    areaB = (rB.get("CCSPlayerPawn.m_szLastPlaceName") or "").strip()
                    if areaA and areaB:
                        same = areaA == areaB
                        if any_s:
                            (pos_same_area if same else pos_diff_area)["n"] += 1
                        else:
                            (key_same_area if same else key_diff_area)["n"] += 1

    def pct(a, b):
        return f"{a/b*100:.1f}%" if b else "n/a"

    def stat(xs):
        if not xs:
            return "—"
        xs = sorted(xs)
        return (f"n={len(xs)} 中位 {xs[len(xs)//2]:.0f} "
                f"p10 {xs[len(xs)//10]:.0f} p90 {xs[int(len(xs)*0.9)]:.0f}")

    total = sum(cell.values())
    print(f"\n敌方对样本（逐 tick 枚举）: {total}")
    print(f"常量（import 自引擎）: FACING_DEG={FACING_DEG}  LOS_PROXY_MAX_UNITS={LOS_PROXY_MAX_UNITS}")

    print("\n=== 1. 四格 ===")
    for k in ["los=1_spotted=1", "los=1_spotted=0", "los=0_spotted=1", "los=0_spotted=0"]:
        v = cell.get(k, 0)
        star = " ★关键格" if k == "los=1_spotted=0" else ""
        print(f"  {k:<18} {v:>8}  {pct(v, total)}{star}")

    agree = cell.get("los=1_spotted=1", 0) + cell.get("los=0_spotted=0", 0)
    print(f"\n  总一致率: {pct(agree, total)}")
    los_pos = cell.get("los=1_spotted=1", 0) + cell.get("los=1_spotted=0", 0)
    print(f"  los_proxy=1 中，被引擎发现的占比: {pct(cell.get('los=1_spotted=1', 0), los_pos)}")
    sp_pos = cell.get("los=1_spotted=1", 0) + cell.get("los=0_spotted=1", 0)
    print(f"  被引擎发现 中，los_proxy=1 的占比: {pct(cell.get('los=1_spotted=1', 0), sp_pos)}")

    print("\n=== 2. ★关键格分层（los=1 时，按『是否同区域』看的未发现率）===")
    ns, nd = key_same_area["n"], key_diff_area["n"]
    ps, pd = pos_same_area["n"], pos_diff_area["n"]
    print(f"  {'':<26}{'被发现':>10}{'未发现':>10}{'未发现率':>12}")
    print(f"  {'los=1 且 同区域':<22}{ps:>10}{ns:>10}{pct(ns, ns+ps):>12}")
    print(f"  {'los=1 且 不同区域':<20}{pd:>10}{nd:>10}{pct(nd, nd+pd):>12}")
    r_same = (ns / (ns + ps)) if (ns + ps) else None
    r_diff = (nd / (nd + pd)) if (nd + pd) else None
    if r_same is not None and r_diff is not None:
        print(f"\n  未发现率：不同区域 {r_diff*100:.1f}%  vs  同区域 {r_same*100:.1f}%  →  差 {(r_diff-r_same)*100:+.1f}pp")
        if r_diff > r_same:
            print(f"  解读：几何上更可能被隔开的对子（不同区域）**更少**被引擎标记发现")
            print(f"        ⇒ mask 带了遮挡层的信息，而 los_proxy 里没有任何遮挡项（只有朝向+距离）")
        else:
            print(f"  解读：不同区域并未带来更高的未发现率 ⇒ 本分层不构成『mask 捕捉遮挡』的证据，")
            print(f"        不能据此声称 mask 优于 los_proxy。")
    else:
        print("  （分层样本不足，无法比较）")

    print("\n=== 3. 距离分布（看 los_proxy=1 的 1500 上限有没有卡掉东西）===")
    for k in ["los=1_spotted=1", "los=1_spotted=0", "los=0_spotted=1"]:
        print(f"  {k:<18} {stat(dist_by_cell.get(k, []))}")
    print(f"  （全场敌方对最大距离 {max_dist_seen:.0f}）")

    print("\n=== 4. 信息不对称（Q4「谁知道什么」的可用性）===")
    for k, v in asym.most_common():
        print(f"  {k:<20} {v:>8}  {pct(v, total)}")

    out = {
        "demo": args.demo.name, "tick_rate": tr, "window": [lo, hi], "step": args.step,
        "constants": {"FACING_DEG": FACING_DEG, "LOS_PROXY_MAX_UNITS": LOS_PROXY_MAX_UNITS},
        "pair_samples": total, "cells": dict(cell),
        "agreement_rate": (agree / total) if total else None,
        "key_cell_area": {"same": ns, "diff": nd},
        "asymmetry": dict(asym),
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
