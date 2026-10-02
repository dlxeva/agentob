"""最小改动模拟：engagement_lock 的 stale handoff（Tree B，不动 Tree A）。

改动语义（候选 B）：当某 tick 的胜出 unit 是 ``engagement_lock``，且候选集里存在
``approaching_contact``（score >= θ），就把镜头交给该接触候选的 POV——
即"锁住的目标已 stale，允许把叙事交接给正在接近的接触"。
其余 tick 保持 baseline。

对比：FB −3s 命中率 + 全场切换频率（每次 target 变化计一次）+ 平均停留。

用法：``python tools/tree-b-attribution/lock_handoff.py --thetas 0.0,0.2,0.3,0.4,0.5``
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


def pov_sel(c: dict | None) -> str | None:
    if not c:
        return None
    o = c.get("pov_options") or []
    return max(o, key=lambda x: x.get("expression", 0.0)).get("player_id") if o else c.get("player_id")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--thetas", default="0.0,0.2,0.3,0.4,0.5")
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

    def new_target(d: dict, theta: float):
        """返回 (target, 是否 handoff)。"""
        meta = d.get("meta") or {}
        ed = meta.get("editorial") or {}
        if ed.get("winning_unit") != "engagement_lock":
            return d.get("target_player_id"), False
        acs = [c for c in (ed.get("candidate_event_set") or [])
               if c.get("type") == "approaching_contact" and float(c.get("score", 0)) >= theta]
        if not acs:
            return d.get("target_player_id"), False
        return pov_sel(max(acs, key=lambda c: float(c.get("score", 0)))), True

    def evaluate(theta: float | None):
        seq = []
        for d in dec:
            if theta is None:
                seq.append((d["tick"], d.get("target_player_id"), False))
            else:
                t, ho = new_target(d, theta)
                seq.append((d["tick"], t, ho))
        switches = sum(1 for i in range(1, len(seq)) if seq[i][1] != seq[i - 1][1])
        handoffs = sum(1 for s in seq if s[2])
        hit = 0
        for x in fbs:
            pair = {x["attacker"], x["victim"]}
            s = snap_le(x["fb_tick"] - 3 * TICK_RATE)
            if s is None:
                continue
            if theta is None:
                t = s.get("target_player_id")
            else:
                t, _ = new_target(s, theta)
            hit += t in pair
        return hit, switches, handoffs

    n = len(fbs)
    h0, s0, _ = evaluate(None)
    print(f"baseline: FB −3s {h0}/{n} = {h0/n:.1%} | 全场切换 {s0}\n")
    print(f"{'θ':>5} | {'FB−3s':>12} | {'增量':>7} | {'切换':>6} | {'切换增量':>8} | {'handoff tick':>12}")
    print("-" * 72)
    for th in [float(t) for t in args.thetas.split(",")]:
        h, sw, ho = evaluate(th)
        print(f"{th:>5.2f} | {h:>4}/{n} {h/n:>5.1%} | {(h-h0)/n:>+6.1%} | {sw:>6} | {sw-s0:>+8} | {ho:>12}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
