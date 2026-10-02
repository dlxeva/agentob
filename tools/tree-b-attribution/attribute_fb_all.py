"""跨场 FB −3s 失败归因：错误发生在哪一层。

与单场 ``attribute_fb.py`` 的差别：
1. 吃 ``ab_runner.py`` 的输出格式（扁平字段 + 精简 candidates），可跨 30 场跑。
2. 回合 id 用 ``(match, round)``。
3. 按 split 分组报告，并给出各层的具体回合（不只是一个总数）。

分类（按损耗链顺序，第一个命中即归因；与 attribute_fb.py 一致）：
1. ``A_miss``       真实 FB pair 没进该快照的 Top-K 接触候选集。
2. ``story_miss``   进了候选，但胜出 unit 不是真实接触故事（继续 local_anchor 等）。
3. ``view_miss``    胜出的是 contact 故事，但 POV 不是 killer/victim。
4. ``guard_block``  想切真实 pair 却被 guard 拦下。
5. ``timing_miss``  −3s 未中，但 −2s/−1s 已中（切得太晚）。
``hit``             POV 就是 killer/victim。

用法::

    python tools/tree-b-attribution/attribute_fb_all.py \
      --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
      --manifest /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json --horizon 3
"""

from __future__ import annotations

import argparse
import bisect
import json
from collections import Counter, defaultdict
from pathlib import Path

import polars as pl

TICK_RATE = 64
ARMS = ("baseline", "p0_hardened", "closing_speed", "p0_cs")


def load_deaths(derived: Path):
    ev = pl.read_parquet(derived / "events.parquet")
    ends = sorted(ev.filter(pl.col("event_name") == "round_end")["tick"].to_list())
    deaths = []
    for row in ev.filter(pl.col("event_name") == "player_death").sort("tick").iter_rows(named=True):
        r = bisect.bisect_left(ends, row["tick"]) + 1
        deaths.append((r, int(row["tick"]), row["attacker_name"], row["user_name"]))
    return deaths


def snap_le(ticks, rows, tick):
    i = bisect.bisect_right(ticks, tick) - 1
    return rows[i] if i >= 0 else None


def cand_participants(c):
    ps = set(c.get("participants") or [])
    if c.get("player_id"):
        ps.add(c["player_id"])
    return ps


def classify(pair, snap):
    cands = snap.get("candidates") or []
    wu = snap.get("winning_unit")
    blocked = list(snap.get("blocked_by") or [])
    pov = snap.get("target_player_id")
    desired = snap.get("desired_target")

    if pov in pair:
        return "hit"
    if not any(pair <= cand_participants(c) for c in cands):
        return "A_miss"
    if wu != "approaching_contact":
        if desired in pair and blocked:
            return "guard_block"
        return "story_miss"
    acs = [c for c in cands if c.get("type") == "approaching_contact"]
    if not any(pair & cand_participants(c) for c in acs):
        return "story_miss"
    if pov not in pair:
        if desired in pair and blocked:
            return "guard_block"
        return "view_miss"
    return "unclassified"


def report(title, matches, arm, h, subdir="ab-run", keep_examples=True):
    dist = Counter()
    examples = defaultdict(list)
    for m in matches:
        f = m / subdir / f"decisions_{arm}.jsonl"
        if not f.exists():
            continue
        rows = [json.loads(l) for l in f.open(encoding="utf-8")]
        if not rows:
            continue
        ticks = [r["tick"] for r in rows]
        first = {}
        for r, tk, att, vic in load_deaths(m):
            first.setdefault(r, (tk, att, vic))
        for r, (tk, att, vic) in sorted(first.items()):
            pair = {att, vic}
            snap = snap_le(ticks, rows, tk - h * TICK_RATE)
            if snap is None:
                continue
            cat = classify(pair, snap)
            if cat != "hit":
                later = any((lambda s: s and (s.get("target_player_id") in pair))(
                    snap_le(ticks, rows, tk - k * TICK_RATE)) for k in (2, 1))
                if later and cat in ("story_miss", "view_miss"):
                    cat = "timing_miss"
                if keep_examples and len(examples[cat]) < 8:
                    examples[cat].append(f"{m.name[-6:]}:R{r}")
            dist[cat] += 1
    total = sum(dist.values())
    print(f"\n=== [{title}] arm={arm} · FB −{h}s 归因（{total} 回合）===")
    for k in ("hit", "A_miss", "story_miss", "view_miss", "guard_block", "timing_miss", "unclassified"):
        if dist[k]:
            print(f"  {k:<13} {dist[k]:>4}  {dist[k]/total:>6.1%}   {', '.join(examples[k])}")
    return dist


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, default=None)
    ap.add_argument("--arm", default="baseline")
    ap.add_argument("--horizon", type=int, default=3)
    ap.add_argument("--subdir", default="ab-run",
                    help="决策日志所在子目录（K 扫描用 ab-k3 / ab-k5 / ab-k8）")
    args = ap.parse_args()

    matches = sorted(p for p in args.root.iterdir() if (p / args.subdir).is_dir())
    if args.manifest is not None:
        sel = json.loads(args.manifest.read_text())
        split_of = {f"hltv{r['hltv_demo_id']}": r["split"] for r in sel}
        for s in ("validation", "train"):
            sub = [m for m in matches if split_of.get(m.name) == s]
            if sub:
                report(s, sub, args.arm, args.horizon, args.subdir)
    else:
        report("全部", matches, args.arm, args.horizon, args.subdir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
