"""Tree B 最小改动方案对比（只重放已有 decisions，不动 Tree A / 不重训）。

所有方案都只用"当前可得信号"（候选类型 / score / pov_options / suggested_action），
不使用真实 pair。指标：FB −3s 命中 + 全场切换次数 + 平均停留。

方案：
- S0 baseline      final_action
- S1 guard_bypass  用 suggested_action（guard 前）
- S2 lock_handoff  胜出 unit 是 engagement_lock 且有 AC 候选 → 交给最高分 AC 的 POV
- S3 ac_over_la    有 AC 候选且 score ≥ θ → 越过 local_anchor（与 S2 同阈值）
- S4 S1+S2, S5 S1+S2+S3
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

TICK_RATE = 64
ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "derived" / "liquid-vs-nrg-m2-mirage"
DECISIONS = D / "viz-rule" / "decisions.jsonl"
FB3 = D / "tree-b-attribution" / "fb3.jsonl"
RANK = {"global_clutch": 0, "defuse": 1, "engagement_lock": 2, "execute_handoff": 2.5,
        "local_anchor": 3, "plant": 4, "approaching_contact": 5, "early_round": 6, "initiative": 7}


def pov_sel(c):
    if not c:
        return None
    o = c.get("pov_options") or []
    return max(o, key=lambda x: x.get("expression", 0.0)).get("player_id") if o else c.get("player_id")


def best_ac(cands, theta):
    acs = [c for c in cands if c.get("type") == "approaching_contact"
           and float(c.get("score", 0.0)) >= theta]
    return max(acs, key=lambda c: float(c.get("score", 0.0))) if acs else None


def choose(d, theta, use_guard, use_lock, use_la):
    meta = d.get("meta") or {}
    ed = meta.get("editorial") or {}
    fa = meta.get("final_action") or {}
    sug = meta.get("suggested_action") or {}
    cands = ed.get("candidate_event_set") or []
    wu = ed.get("winning_unit")

    # S3: AC 越过 local_anchor
    if use_la and wu in ("local_anchor",):
        c = best_ac(cands, theta)
        if c:
            return pov_sel(c)
    # S2: lock handoff
    if use_lock and wu == "engagement_lock":
        c = best_ac(cands, theta)
        if c:
            return pov_sel(c)
    # S1: guard bypass
    if use_guard:
        t = sug.get("target")
        if t:
            return t
    return d.get("target_player_id")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--thetas", default="0.0,0.3,0.5")
    args = ap.parse_args()

    dec = [json.loads(l) for l in DECISIONS.open(encoding="utf-8")]
    fbs = [json.loads(l) for l in FB3.open(encoding="utf-8")]

    def snap_le(tick):
        lo, hi, best = 0, len(dec) - 1, None
        while lo <= hi:
            m = (lo + hi) // 2
            if dec[m]["tick"] <= tick:
                best, lo = dec[m], m + 1
            else:
                hi = m - 1
        return best

    def run(theta, g, l, la):
        seq = [choose(d, theta, g, l, la) for d in dec]
        sw = sum(1 for i in range(1, len(seq)) if seq[i] != seq[i - 1])
        hit = 0
        for x in fbs:
            pair = {x["attacker"], x["victim"]}
            s = snap_le(x["fb_tick"] - 3 * TICK_RATE)
            if s is not None and choose(s, theta, g, l, la) in pair:
                hit += 1
        return hit, sw

    n = len(fbs)
    h0, s0 = run(0.0, False, False, False)
    print(f"S0 baseline: {h0}/{n} = {h0/n:.1%} | 切换 {s0}\n")
    print(f"{'方案':<26} | {'FB−3s':>10} | {'增量':>7} | {'切换':>6} | {'切换增量':>8}")
    print("-" * 72)
    rows = [("S1 guard_bypass", 0.0, True, False, False)]
    for th in [float(t) for t in args.thetas.split(",")]:
        rows.append((f"S2 lock_handoff θ={th}", th, False, True, False))
    for th in [float(t) for t in args.thetas.split(",")]:
        rows.append((f"S3 ac_over_la θ={th}", th, False, False, True))
    for th in [float(t) for t in args.thetas.split(",")]:
        rows.append((f"S4 S1+S2 θ={th}", th, True, True, False))
    for th in [float(t) for t in args.thetas.split(",")]:
        rows.append((f"S5 S1+S2+S3 θ={th}", th, True, True, True))
    for name, th, g, l, la in rows:
        h, sw = run(th, g, l, la)
        print(f"{name:<26} | {h:>4}/{n} {h/n:>5.1%} | {(h-h0)/n:>+6.1%} | {sw:>6} | {sw-s0:>+8}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
