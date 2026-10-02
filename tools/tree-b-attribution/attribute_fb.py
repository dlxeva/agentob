"""Tree B 失败归因 v0：首杀（FB）−3s 的五类失败分类。

冻结上游（Tree A / contact ranker / 候选生成不动），只诊断 Tree B 的决策链在
FB −3s 这一刻把镜头丢在哪一层。

数据（本机已有，无需语料）：
- ``viz-rule/decisions.jsonl`` 整场 23 回合 Rule 决策，带
  ``meta.editorial.winning_unit`` / ``candidate_event_set`` / ``final_action.blocked_by``。
- ``events.parquet`` 击杀事件（146 条）与回合边界。

分类（按损耗链顺序，第一个命中的层级即归因）：
1. ``A_miss``       真实 FB pair 没进该快照的 Tree A 候选集。
2. ``story_miss``   进了候选，但胜出 unit 不是真实接触故事（选了 local_anchor 等）。
3. ``view_miss``    胜出 unit 是真实接触故事，但 POV 不是 killer/victim。
4. ``guard_block``  想切到正确目标（desired_target ∈ pair）却被 guard 拦下。
5. ``timing_miss``  −3s 未中，但 −2s/−1s 已中（切换太晚）。
未分类命中：``hit``（POV 就是 killer/victim）。
"""

from __future__ import annotations

import argparse
import bisect
import collections
import json
from pathlib import Path

import polars as pl

TICK_RATE = 64
ROOT = Path(__file__).resolve().parents[2]
DERIVED = ROOT / "data" / "derived" / "liquid-vs-nrg-m2-mirage"
DECISIONS = DERIVED / "viz-rule" / "decisions.jsonl"
EVENTS = DERIVED / "events.parquet"


def load_round_ends() -> list[int]:
    ev = pl.read_parquet(EVENTS)
    return sorted(ev.filter(pl.col("event_name") == "round_end")["tick"].to_list())


def load_first_bloods(ends: list[int]) -> dict[int, dict]:
    """每回合第一杀：round -> {tick, attacker, victim}。"""
    ev = pl.read_parquet(EVENTS)
    deaths = ev.filter(pl.col("event_name") == "player_death").sort("tick")
    first: dict[int, dict] = {}
    for row in deaths.iter_rows(named=True):
        r = bisect.bisect_left(ends, row["tick"]) + 1
        if r not in first:
            first[r] = {"round": r, "tick": row["tick"],
                        "attacker": row["attacker_name"], "victim": row["user_name"]}
    return first


def load_decisions() -> list[dict]:
    return [json.loads(line) for line in DECISIONS.open(encoding="utf-8")]


def snap_le(dec: list[dict], tick: int) -> dict | None:
    """tick 处或之前最近的一条决策（决策按 tick 升序）。"""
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


def pair_in_candidates(pair: set[str], cands: list[dict]) -> dict | None:
    for c in cands:
        if pair <= cand_participants(c):
            return c
    return None


def classify(pair: set[str], snap: dict) -> tuple[str, str | None, list[str]]:
    """返回 (分类, winning_unit, blocked_by)。"""
    meta = snap.get("meta") or {}
    ed = meta.get("editorial") or {}
    fa = meta.get("final_action") or {}
    cands = ed.get("candidate_event_set") or []
    wu = ed.get("winning_unit")
    blocked = list(fa.get("blocked_by") or [])
    pov = snap.get("target_player_id")
    desired = fa.get("desired_target")

    # 已经命中
    if pov in pair:
        return "hit", wu, blocked

    # 1. A_miss
    if pair_in_candidates(pair, cands) is None:
        return "A_miss", wu, blocked

    # 2. story_miss：胜出 unit 不是 approaching_contact，且不是"想切真实 pair 被拦"
    if wu != "approaching_contact":
        if desired in pair and blocked:
            return "guard_block", wu, blocked
        return "story_miss", wu, blocked

    # wu == approaching_contact：是否有真实 pair 的接触候选
    acs = [c for c in cands if c.get("type") == "approaching_contact"]
    real_ac = any(pair & cand_participants(c) for c in acs)
    if not real_ac:
        return "story_miss", wu, blocked      # 选了另一个接触故事

    # 3. view_miss：正确接触故事，但 POV 不是 killer/victim
    if pov not in pair:
        if desired in pair and blocked:
            return "guard_block", wu, blocked
        return "view_miss", wu, blocked

    return "unclassified", wu, blocked


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--horizon", type=int, default=3, help="预卷秒数（默认 3）")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    ends = load_round_ends()
    fbs = load_first_bloods(ends)
    dec = load_decisions()
    print(f"回合 {len(fbs)} | 决策 {len(dec)} 条")

    rows = []
    for r in sorted(fbs):
        fb = fbs[r]
        pair = {fb["attacker"], fb["victim"]}
        snap = snap_le(dec, fb["tick"] - args.horizon * TICK_RATE)
        if snap is None:
            continue
        kind, wu, blocked = classify(pair, snap)
        # timing: -3s 未中但 -2s/-1s 中？
        if kind not in ("hit",):
            later = False
            for h in range(args.horizon - 1, 0, -1):
                s2 = snap_le(dec, fb["tick"] - h * TICK_RATE)
                if s2 and s2.get("target_player_id") in pair:
                    later = True
                    break
            if later:
                kind = "timing_miss"
        rows.append({"round": r, "fb_tick": fb["tick"], "attacker": fb["attacker"],
                     "victim": fb["victim"], "snap_tick": snap["tick"],
                     "pov": snap.get("target_player_id"), "winning_unit": wu,
                     "blocked_by": blocked, "kind": kind})

    dist = collections.Counter(x["kind"] for x in rows)
    print(f"\n=== FB −{args.horizon}s 归因（{len(rows)} 样本）===")
    for k, n in dist.most_common():
        print(f"  {k:<14} {n:>3}  {n/len(rows):>6.1%}")
    hits = dist.get("hit", 0)
    print(f"\nFB −{args.horizon}s 命中 {hits}/{len(rows)} = {hits/len(rows):.1%}")

    # 未中的样本按 winning_unit 看
    miss = [x for x in rows if x["kind"] != "hit"]
    print(f"\n未中样本的 winning_unit 分布：{dict(collections.Counter(x['winning_unit'] for x in miss))}")
    print(f"未中样本的 blocked_by 分布：{dict(collections.Counter(b for x in miss for b in x['blocked_by']))}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("w", encoding="utf-8") as f:
            for x in rows:
                f.write(json.dumps(x, ensure_ascii=False) + "\n")
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
