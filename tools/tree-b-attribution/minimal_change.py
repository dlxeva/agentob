"""最小改动离线模拟：让 approaching_contact 在分数足够高时越过 local_anchor。

冻结 Tree A / 不改任何被测代码。只从已有 decisions 的 ``candidate_event_set``
重放 unit 选择 + POV 选择，对比不同阈值 θ 的
「FB −3s 命中率」与「切镜频率 / 平均停留」代价。

改动语义（候选 A）：若存在 ``type=approaching_contact`` 且 ``score >= θ`` 的候选，
就让它胜出（取最高分那条），POV 用该候选 ``pov_options`` 里 expression 最高者。
否则退回现状（按 P0_UNIT_RANK 的 line ladder + final_action）。

用法：``python tools/tree-b-attribution/minimal_change.py``
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

TICK_RATE = 64
ROOT = Path(__file__).resolve().parents[2]
DERIVED = ROOT / "data" / "derived" / "liquid-vs-nrg-m2-mirage"
DECISIONS = DERIVED / "viz-rule" / "decisions.jsonl"
FB3 = DERIVED / "tree-b-attribution" / "fb3.jsonl"

# 与 src/agentob/candidates.py 的 P0_UNIT_RANK 一致（lower wins）
RANK = {"global_clutch": 0, "defuse": 1, "execute_handoff": 2, "local_anchor": 3,
        "plant": 4, "approaching_contact": 5, "early_round": 6, "initiative": 7}


def pov_selector(c: dict | None) -> str | None:
    if not c:
        return None
    opts = c.get("pov_options") or []
    if not opts:
        return c.get("player_id")
    return max(opts, key=lambda o: o.get("expression", 0.0)).get("player_id")


def pick_current(cands: list[dict]) -> dict | None:
    best, br = None, None
    for c in cands:
        r = RANK.get(c.get("type"), 99)
        if br is None or r < br:
            best, br = c, r
    return best


def pick_new(cands: list[dict], theta: float) -> tuple[dict | None, bool]:
    """返回 (选中的候选, 是否由新规则触发)。"""
    acs = [c for c in cands if c.get("type") == "approaching_contact"
           and float(c.get("score", 0.0)) >= theta]
    if acs:
        return max(acs, key=lambda c: float(c.get("score", 0.0))), True
    return pick_current(cands), False


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--thetas", default="0.30,0.40,0.50,0.60,0.70")
    args = ap.parse_args()

    dec = [json.loads(l) for l in DECISIONS.open(encoding="utf-8")]
    fbs = [json.loads(l) for l in FB3.open(encoding="utf-8")]
    fb_by_round: dict[int, dict] = {x["round"]: x for x in fbs}

    def snap_le(tick: int) -> dict | None:
        lo, hi, best = 0, len(dec) - 1, None
        while lo <= hi:
            mid = (lo + hi) // 2
            if dec[mid]["tick"] <= tick:
                best = dec[mid]
                lo = mid + 1
            else:
                hi = mid - 1
        return best

    # baseline 的 FB −3s 命中 + 全场切换
    def evaluate(theta: float | None):
        targets = []
        for d in dec:
            ed = (d.get("meta") or {}).get("editorial") or {}
            cands = ed.get("candidate_event_set") or []
            if theta is None:
                tgt = d.get("target_player_id")
                trig = False
            else:
                c, trig = pick_new(cands, theta)
                tgt = pov_selector(c) if trig else d.get("target_player_id")
            targets.append((d["tick"], tgt, trig))

        switches = sum(1 for i in range(1, len(targets)) if targets[i][1] != targets[i - 1][1])
        trig_n = sum(1 for t in targets if t[2])
        hit = 0
        for x in fbs:
            pair = {x["attacker"], x["victim"]}
            s = snap_le(x["fb_tick"] - 3 * TICK_RATE)
            if s is None:
                continue
            ed = (s.get("meta") or {}).get("editorial") or {}
            cands = ed.get("candidate_event_set") or []
            if theta is None:
                tgt = s.get("target_player_id")
            else:
                c, trig = pick_new(cands, theta)
                tgt = pov_selector(c) if trig else s.get("target_player_id")
            hit += tgt in pair
        return hit, switches, trig_n

    n = len(fbs)
    h0, s0, _ = evaluate(None)
    print(f"baseline: FB −3s {h0}/{n} = {h0/n:.1%} | 全场切换 {s0}")
    print()
    print(f"{'θ':>5} | {'FB−3s 命中':>10} | {'增量':>7} | {'切换':>6} | {'切换增量':>8} | {'触发 tick':>8}")
    print("-" * 68)
    for th in [float(t) for t in args.thetas.split(",")]:
        h, sw, tn = evaluate(th)
        print(f"{th:>5.2f} | {h:>4}/{n}  {h/n:>4.0%} | {(h-h0)/n:>+6.1%} | {sw:>6} | {sw-s0:>+8} | {tn:>8}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
