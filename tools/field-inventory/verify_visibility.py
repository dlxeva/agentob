#!/usr/bin/env python
"""验证 `m_bSpotted` / `m_bSpottedByMask` 的实际语义。

为什么关键：项目 `FRAMING.md` / `docs/holdout-verdict-v0.md` §8 把头号待办写成
"用与 demo 同版本的 nav/BSP 替换 `los_proxy`（几何代理）"——因为分不出
"空等"与"跟错人"。但实测发现 demo 里就有引擎自己算的可见性：

    CCSPlayerPawn.m_bSpotted       bool
    CCSPlayerPawn.m_bSpottedByMask 列表（实测形如 ['76561198304437116']）

本工具**不预设语义**，用可证伪的检查去测：
  A. 谁会被写进 mask —— 只有敌人？还是含队友？
  B. mask 里的 id 是哪一类（steamid64 / 实体索引）
  C. 出视野后是否立刻消失（持久性 / 衰减）
  D. 击杀前，死者是否被凶手"看到"（mask 是否含凶手）
  E. spotted 与"附近有敌人"是否一致（若一致，说明它就是可见性；若不一致，说明它是雷达级信号）

用法：
  python verify_visibility.py <demo.dem> [-o out.json] [--step 16] [--round 3]
"""
from __future__ import annotations

import argparse
import bisect
import json
import sys
from collections import Counter
from pathlib import Path

TICK_RATE = 128  # 实际以 header 为准，运行时覆盖


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("demo", type=Path)
    ap.add_argument("-o", "--out", type=Path, default=None)
    ap.add_argument("--step", type=int, default=16)
    ap.add_argument("--round", type=int, default=0, help="只验第 N 回合（0=整场）")
    args = ap.parse_args()

    from demoparser2 import DemoParser

    p = DemoParser(str(args.demo))

    # --- tick rate / 回合边界
    tr = TICK_RATE
    try:
        h = p.parse_header()
        row = h.iloc[0] if hasattr(h, "iloc") else h
        for k in ("tick_rate", "ticks_per_second"):
            if k in row and row[k]:
                tr = int(row[k])
    except Exception:
        pass

    rounds = []
    try:
        ev = p.parse_event("round_start")
        tcol = [c for c in ev.columns if "tick" in c.lower()]
        if tcol:
            rounds = sorted(int(x) for x in ev[tcol[0]].to_list())
    except Exception:
        pass
    print(f"tick_rate={tr}  回合起点 {len(rounds)} 个")

    if args.round and len(rounds) >= args.round:
        lo = rounds[args.round - 1]
        hi = rounds[args.round] if len(rounds) > args.round else lo + 60 * tr
    else:
        lo, hi = 0, 0
        try:
            h = p.parse_header()
            row = h.iloc[0] if hasattr(h, "iloc") else h
            hi = int(row.get("last_tick") or row.get("playback_ticks") or 120000)
        except Exception:
            hi = 120000
    print(f"分析窗口 tick {lo}–{hi}  (step={args.step})")

    ticks = list(range(lo, hi, args.step))
    FIELDS = ["CCSPlayerPawn.m_bSpotted", "CCSPlayerPawn.m_bSpottedByMask",
              "X", "Y", "Z", "team_name", "is_alive", "health",
              "CCSPlayerPawn.m_angEyeAngles", "CCSPlayerPawn.m_lifeState"]
    df = p.parse_ticks(FIELDS, ticks=ticks)
    print(f"解析 {len(df)} 行，列: {[c for c in df.columns]}")

    rows = df.to_dict("records")
    # 索引: (tick) -> [(name, team, x, y, spotted, mask)]
    by_tick: dict[int, list] = {}
    for r in rows:
        by_tick.setdefault(int(r["tick"]), []).append(r)

    def mask_ids(v):
        if v is None:
            return []
        if isinstance(v, (list, tuple)):
            out = []
            for x in v:
                try:
                    xi = int(x)
                except (TypeError, ValueError):
                    continue
                if xi > 0:
                    out.append(xi)
            return out
        try:
            xi = int(v)
            return [xi] if xi > 0 else []
        except (TypeError, ValueError):
            return []

    # ---- A/B: mask 里是谁
    all_ids = Counter()
    pair_team = Counter()   # (观测者队, 目标队) -> 次数
    n_nonempty = n_total = 0
    for t, group in by_tick.items():
        for r in group:
            n_total += 1
            ids = mask_ids(r.get("CCSPlayerPawn.m_bSpottedByMask"))
            if ids:
                n_nonempty += 1
            for i in ids:
                all_ids[i] += 1
    names = {r.get("name"): r.get("steamid") for r in rows}
    print(f"\n=== A. mask 非空比例: {n_nonempty}/{n_total} ===")
    print(f"  出现的不同 id: {len(all_ids)}")
    top = all_ids.most_common(6)
    print(f"  最频繁: {top}")
    sample_ids = [i for i, _ in all_ids.most_common(3)]
    print(f"  这些 id 是否等于某些玩家的 steamid: "
          f"{[sid for sid in names.values() if sid in sample_ids]}")
    print(f"  玩家 steamid 样本: {list(names.values())[:3]}")

    # ---- F: mask 里是敌人还是队友（决定语义方向：谁看到我 / 我看到谁）
    def _sid(v):
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    team_of = {}
    for t, group in by_tick.items():
        for r in group:
            sid = _sid(r.get("steamid"))
            if sid is not None:
                team_of[(t, sid)] = r.get("team_name")
    same = diff = self_hit = unresolved = 0
    for t, group in by_tick.items():
        for r in group:
            me = _sid(r.get("steamid"))
            myteam = r.get("team_name")
            for x in mask_ids(r.get("CCSPlayerPawn.m_bSpottedByMask")):
                if x == me:
                    self_hit += 1
                    continue
                ot = team_of.get((t, x))
                if ot is None:
                    unresolved += 1
                elif ot == myteam:
                    same += 1
                else:
                    diff += 1
    print(f"\n=== F. mask 里的 id 是敌人还是队友（判定语义方向）===")
    print(f"  同队(自己队): {same}   异队(敌方): {diff}   指向自己: {self_hit}   无法判定: {unresolved}")
    if same + diff:
        print(f"  → 敌方占比 {diff/(same+diff)*100:.1f}%"
              f"  {'（只有敌方 ⇒ 语义=「谁看到了我」的可见性信号）' if same == 0 else '（含同队 ⇒ 语义=「我看到谁」的视野集合）'}")

    # ---- G: 在 mask 里出现的那些目标，与本玩家的距离分布
    try:
        import math
        dists = []
        for t, group in by_tick.items():
            pos = {_sid(r.get("steamid")): (r.get("X"), r.get("Y"), r.get("Z")) for r in group}
            for r in group:
                me = _sid(r.get("steamid"))
                a = pos.get(me)
                if not a or a[0] is None:
                    continue
                for x in mask_ids(r.get("CCSPlayerPawn.m_bSpottedByMask")):
                    b = pos.get(x)
                    if not b or b[0] is None:
                        continue
                    d = math.dist([float(v) for v in a], [float(v) for v in b])
                    dists.append(d)
        if dists:
            dists.sort()
            print(f"\n=== G. mask 关系对的世界距离（单位） ===")
            print(f"  样本 {len(dists)}  中位 {dists[len(dists)//2]:.0f}  "
                  f"p10 {dists[len(dists)//10]:.0f}  p90 {dists[int(len(dists)*0.9)]:.0f}  最大 {dists[-1]:.0f}")
    except Exception as e:
        print("  G 跳过:", str(e)[:80])

    # ---- C: 持久性 —— spotted 的上升/下降沿
    per_player: dict[str, list] = {}
    for t in sorted(by_tick):
        for r in by_tick[t]:
            per_player.setdefault(r.get("name"), []).append((t, bool(r.get("CCSPlayerPawn.m_bSpotted"))))
    edges_up = edges_dn = 0
    runs = []
    for nm, seq in per_player.items():
        cur, start = None, None
        for t, v in seq:
            if cur is None:
                cur, start = v, t
            elif v != cur:
                runs.append((cur, t - start))
                if v: edges_up += 1
                else: edges_dn += 1
                cur, start = v, t
    print(f"\n=== C. m_bSpotted 状态切换: 上升 {edges_up} / 下降 {edges_dn} ===")
    if runs:
        trues = [d for v, d in runs if v]
        falses = [d for v, d in runs if not v]
        def med(x):
            x = sorted(x); return x[len(x) // 2] if x else 0
        print(f"  True 持续(ticks) 中位 {med(trues)}  最长 {max(trues) if trues else 0}")
        print(f"  False 持续(ticks) 中位 {med(falses)}")

    # ---- D: 击杀前死者是否被凶手看到
    kills = []
    try:
        k = p.parse_event("player_death")
        cols = {c.lower(): c for c in k.columns}
        tc = cols.get("tick")
        ac = cols.get("attacker_steamid") or cols.get("attacker_steamid".encode().decode())
        vc = cols.get("user_steamid") or cols.get("victim_steamid")
        for r in k.to_dict("records"):
            if tc is None:
                continue
            kills.append((int(r[tc]), r.get(ac) if ac else None, r.get(vc) if vc else None))
    except Exception as e:
        print("  player_death 解析失败:", str(e)[:100])
    window = [lo, hi]
    kills = [kk for kk in kills if window[0] <= kk[0] <= window[1]]
    print(f"\n=== D. 窗口内击杀 {len(kills)} 次 ===")

    def _sid(v):
        """steamid 在 ticks 表与事件表里的 dtype 可能不同（int64 vs str），统一成 int 比较。"""
        try:
            return int(v)
        except (TypeError, ValueError):
            return None

    hit = miss = unknown = 0
    checked = 0
    if kills:
        print(f"  样本 kill: tick={kills[0][0]} attacker={kills[0][1]!r} victim={kills[0][2]!r}")
    for kt, att, vic in kills[:60]:
        tt = (kt // args.step) * args.step
        g = by_tick.get(tt) or by_tick.get(tt - args.step) or by_tick.get(tt + args.step) or []
        vsid = _sid(vic)
        vrow = next((r for r in g if _sid(r.get("steamid")) == vsid), None) if vsid is not None else None
        if not vrow:
            unknown += 1
            continue
        checked += 1
        ids = [_sid(x) for x in mask_ids(vrow.get("CCSPlayerPawn.m_bSpottedByMask"))]
        if _sid(att) in ids:
            hit += 1
        else:
            miss += 1
    print(f"  击杀时点，死者 mask 含凶手: {hit} / 不含: {miss} / 无采样: {unknown}")
    print(f"  （其中可判定的 {checked} 次）")

    out = {"demo": args.demo.name, "tick_rate": tr, "window": [lo, hi], "step": args.step,
           "mask_nonempty": n_nonempty, "mask_total": n_total,
           "distinct_ids": len(all_ids), "top_ids": top,
           "edges_up": edges_up, "edges_dn": edges_dn,
           "kill_mask_hit": hit, "kill_mask_miss": miss, "kill_unknown": unknown}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
