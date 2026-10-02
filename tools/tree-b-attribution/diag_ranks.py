"""Tree B 归因诊断：真实 FB pair 候选的分数排名 + lock/guard bypass 上限。

回答两个问题：
1. 在 Oracle Story 覆盖的样本里，真实 pair 所在的接触候选，其分数在
   全部 approaching_contact 候选里排第几？（若常排 1，"选最高分"就该命中）
2. 把 engagement_lock 让位（按 ladder 选）能回收几个 FB −3s 命中？
   （Oracle Guard Bypass 已单独测过，本脚本补 lock 那一层。）
"""

from __future__ import annotations

import json
from pathlib import Path

TICK_RATE = 64
ROOT = Path(__file__).resolve().parents[2]
D = ROOT / "data" / "derived" / "liquid-vs-nrg-m2-mirage"
RANK = {"global_clutch": 0, "defuse": 1, "engagement_lock": 2, "execute_handoff": 2.5,
        "local_anchor": 3, "plant": 4, "approaching_contact": 5, "early_round": 6, "initiative": 7}


def main() -> int:
    dec = [json.loads(l) for l in (D / "viz-rule/decisions.jsonl").open(encoding="utf-8")]
    fbs = [json.loads(l) for l in (D / "tree-b-attribution/fb3.jsonl").open(encoding="utf-8")]

    def snap_le(tick):
        lo, hi, best = 0, len(dec) - 1, None
        while lo <= hi:
            m = (lo + hi) // 2
            if dec[m]["tick"] <= tick:
                best, lo = dec[m], m + 1
            else:
                hi = m - 1
        return best

    def parts(c):
        s = set(c.get("participants") or [])
        if c.get("player_id"):
            s.add(c["player_id"])
        return s

    def pov_sel(c):
        if not c:
            return None
        o = c.get("pov_options") or []
        return max(o, key=lambda x: x.get("expression", 0)).get("player_id") if o else c.get("player_id")

    print("=== 1. 真实 pair 候选的分数排名（Oracle Story 覆盖样本）===")
    ranks = []
    for x in fbs:
        pair = {x["attacker"], x["victim"]}
        s = snap_le(x["fb_tick"] - 3 * TICK_RATE)
        ed = (s.get("meta") or {}).get("editorial") or {}
        cands = ed.get("candidate_event_set") or []
        acs = sorted([c for c in cands if c.get("type") == "approaching_contact"],
                     key=lambda c: -float(c.get("score", 0)))
        real_idx = next((i for i, c in enumerate(acs) if pair & parts(c)), None)
        if real_idx is not None:
            ranks.append(real_idx + 1)
            print(f"  R{x['round']} {x['attacker']}->{x['victim']}: 真实候选排第 {real_idx+1}/{len(acs)}"
                  f" (score={acs[real_idx].get('score'):.2f}) [{x['kind']}]")
        else:
            print(f"  R{x['round']} {x['attacker']}->{x['victim']}: 无接触候选含 pair [{x['kind']}]")
    import collections
    print(f"\n  排名分布: {dict(collections.Counter(ranks))}  (共 {len(ranks)} 个有真实接触候选)")

    print("\n=== 2. Oracle Lock Bypass：engagement_lock 让位（按 ladder 选候选）===")
    base = lockbp = guardbp = 0
    for x in fbs:
        pair = {x["attacker"], x["victim"]}
        s = snap_le(x["fb_tick"] - 3 * TICK_RATE)
        meta = s.get("meta") or {}
        ed = meta.get("editorial") or {}
        fa = meta.get("final_action") or {}
        sug = meta.get("suggested_action") or {}
        cands = ed.get("candidate_event_set") or []
        if s.get("target_player_id") in pair:
            base += 1
        if sug.get("target") in pair:
            guardbp += 1
        # lock bypass：忽略 engagement_lock，按 ladder 选候选
        pool = [c for c in cands if c.get("type") != "engagement_lock"]
        best = min(pool, key=lambda c: RANK.get(c.get("type"), 99)) if pool else None
        if pov_sel(best) in pair:
            lockbp += 1
    n = len(fbs)
    print(f"  baseline                 {base}/{n} {base/n:.1%}")
    print(f"  Oracle Guard Bypass      {guardbp}/{n} {guardbp/n:.1%}")
    print(f"  Oracle Lock Bypass       {lockbp}/{n} {lockbp/n:.1%}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
