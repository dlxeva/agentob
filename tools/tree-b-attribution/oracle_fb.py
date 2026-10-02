"""Tree B Oracle 上限实验：FB −3s 各层理论上限（离线重放，不重训/不改代码）。

冻结 Tree A；只重放已有 decisions 的候选集与 action，测三个上限：

- ``oracle_story``       真实 FB pair 的任一成员出现在候选集内 → 强制该接触故事胜出。
                        覆盖 = "Tree A 至少给了这个 pair 一条可选的接触故事"。
- ``oracle_pov``         在 oracle_story 覆盖的样本里，用当前 POV selector
                        （candidate.pov_options 里 expression 最高者）选 POV 的命中率。
                        两者一起 = "如果 unit arbitration 修好，POV 层能保住多少"。
- ``oracle_guard_bypass`` 用 guard 之前的 ``meta.suggested_action`` 代替 ``final_action``。
                        差值 = guard（MIN_DWELL / PING_PONG / SWITCH_COST / SOFT_BLOCKED_P0）的压制量。

用法：``python tools/tree-b-attribution/oracle_fb.py --horizon 3``
"""

from __future__ import annotations

import argparse
import collections
import json
from pathlib import Path

TICK_RATE = 64
ROOT = Path(__file__).resolve().parents[2]
DERIVED = ROOT / "data" / "derived" / "liquid-vs-nrg-m2-mirage"
FB3 = DERIVED / "tree-b-attribution" / "fb3.jsonl"
DECISIONS = DERIVED / "viz-rule" / "decisions.jsonl"


def load_decisions() -> list[dict]:
    return [json.loads(line) for line in DECISIONS.open(encoding="utf-8")]


def snap_le(dec: list[dict], tick: int) -> dict | None:
    lo, hi, best = 0, len(dec) - 1, None
    while lo <= hi:
        mid = (lo + hi) // 2
        if dec[mid]["tick"] <= tick:
            best = dec[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    return best


def cand_participants(c: dict) -> set[str]:
    ps = set(c.get("participants") or [])
    if c.get("player_id"):
        ps.add(c["player_id"])
    return ps


def pov_selector(c: dict) -> str | None:
    """当前 POV selector 的近似：candidate.pov_options 里 expression 最高者。"""
    opts = c.get("pov_options") or []
    if not opts:
        return c.get("player_id")
    return max(opts, key=lambda o: o.get("expression", 0.0)).get("player_id")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--horizon", type=int, default=3)
    ap.add_argument("--fb", type=Path, default=FB3)
    args = ap.parse_args()

    dec = load_decisions()
    fbs = [json.loads(l) for l in args.fb.open(encoding="utf-8")]
    n = len(fbs)
    print(f"FB −{args.horizon}s 样本 {n}")

    base = story_cover = oracle_pov = guard_bypass = 0
    story_pov_breakdown = collections.Counter()
    rows = []
    for x in fbs:
        pair = {x["attacker"], x["victim"]}
        snap = snap_le(dec, x["fb_tick"] - args.horizon * TICK_RATE)
        if snap is None:
            continue
        meta = snap.get("meta") or {}
        ed = meta.get("editorial") or {}
        fa = meta.get("final_action") or {}
        sug = meta.get("suggested_action") or {}
        cands = ed.get("candidate_event_set") or []

        b_hit = snap.get("target_player_id") in pair
        g_hit = sug.get("target") in pair                      # Oracle Guard Bypass

        # Oracle Story：找 pair 成员出现在其中的接触候选；优先 approaching_contact
        reach = [c for c in cands if pair & cand_participants(c)]
        acs = [c for c in reach if c.get("type") == "approaching_contact"]
        target_c = (acs or reach)
        s_cov = bool(reach)
        s_hit = False
        if s_cov:
            # 强制该故事胜出后，用当前 POV selector 选 POV
            c = max(target_c, key=lambda c: c.get("score", 0.0))
            s_hit = pov_selector(c) in pair

        base += b_hit
        story_cover += s_cov
        oracle_pov += s_hit
        guard_bypass += g_hit
        story_pov_breakdown[(s_cov, s_hit)] += 1
        rows.append({"round": x["round"], "attacker": x["attacker"], "victim": x["victim"],
                     "kind": x["kind"], "base": b_hit, "story_cover": s_cov,
                     "oracle_pov": s_hit, "guard_bypass": g_hit,
                     "winning_unit": ed.get("winning_unit"), "blocked": fa.get("blocked_by") or []})

    print(f"\n=== 各层上限（FB −{args.horizon}s，{n} 样本）===")
    print(f"  baseline (final_action)      {base:>3}/{n}  {base/n:>6.1%}")
    print(f"  Oracle Story 覆盖            {story_cover:>3}/{n}  {story_cover/n:>6.1%}   ← Tree A 给了可选的接触故事")
    print(f"  Oracle Story + POV selector  {oracle_pov:>3}/{n}  {oracle_pov/n:>6.1%}   ← unit arbitration 修好+当前 POV 层")
    print(f"  Oracle Guard Bypass          {guard_bypass:>3}/{n}  {guard_bypass/n:>6.1%}   ← 绕过 guard 用 suggested_action")
    print(f"\n  可回收空间（Oracle Story+POV − baseline）= {(oracle_pov-base)/n:+.1%}")
    print(f"  guard 回收空间（Bypass − baseline）    = {(guard_bypass-base)/n:+.1%}")
    print(f"\n  (story_cover, oracle_pov) 分布: {dict(story_pov_breakdown)}")

    out = DERIVED / "tree-b-attribution" / f"oracle_fb{args.horizon}.jsonl"
    with out.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
