"""跨场汇总四组对照（ab_runner 产物 → 一张成绩单）。

相对 ab_metrics.py（单场）的关键差别：
1. 跨多场求和——回合 id 用 ``(match, round)`` 组合，避免不同场的 R1 撞车。
2. **pov_role 拆分**：命中 killer 与命中 victim 分开记（casebook deliverable C §8
   的结论：只记"命中 killer 或 victim"的布尔值会系统性误判——官方 OB 唯一一次
   −3s 命中命中的就是死者）。
3. 输出「漏→中」「中→漏」的**具体回合**（match+round），不是一个总数。

用法::

    python tools/tree-b-attribution/ab_summarize.py \
      --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
      --arms baseline,p0_hardened,closing_speed,p0_cs --horizon 3
"""

from __future__ import annotations

import argparse
import bisect
import json
from collections import defaultdict
from pathlib import Path

import polars as pl

TICK_RATE = 64


def load_deaths(derived: Path):
    ev = pl.read_parquet(derived / "events.parquet")
    ends = sorted(ev.filter(pl.col("event_name") == "round_end")["tick"].to_list())
    deaths = []
    for row in ev.filter(pl.col("event_name") == "player_death").sort("tick").iter_rows(named=True):
        r = bisect.bisect_left(ends, row["tick"]) + 1
        deaths.append((r, int(row["tick"]), row["attacker_name"], row["user_name"]))
    return deaths, ends


def pov_at(ticks, rows, tick, inclusive=True):
    """镜头在 tick 时刻的目标。

    ``inclusive=True``（默认，主口径）取"最后一个 ≤ tick 的决策"；
    ``inclusive=False``（严格口径）取"严格 < tick 的决策"。
    两者只在 tick 恰好等于某个决策时点时才可能不同——那正是顺序不确定的样本
    （见 docs/proposals/ob-interview-absorption-v0.md：事件、决策与镜头生效若落在
    同一 tick，先后顺序无法从日志区分）。
    """
    i = (bisect.bisect_right(ticks, tick) if inclusive else bisect.bisect_left(ticks, tick)) - 1
    return rows[i]["target_player_id"] if i >= 0 else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", type=Path, required=True, help="含 */ab-run/ 的根目录")
    ap.add_argument("--arms", default="baseline,p0_hardened,closing_speed,p0_cs")
    ap.add_argument("--horizon", type=int, default=3)
    ap.add_argument("--per-match", action="store_true", help="同时打印每场明细")
    ap.add_argument("--subdir", default="ab-run",
                    help="决策日志所在子目录（K 扫描用 ab-k3 / ab-k5 / ab-k8）")
    ap.add_argument("--manifest", type=Path, default=None,
                    help="hf-selection-v2.json；给了就按 split 分列（train / validation）")
    args = ap.parse_args()

    arms = args.arms.split(",")
    matches = sorted(p for p in args.root.iterdir() if (p / args.subdir).is_dir())
    if args.manifest is not None:
        sel = json.loads(args.manifest.read_text())
        split_of = {f"hltv{r['hltv_demo_id']}": r["split"] for r in sel}
        keep = {s: [m for m in matches if split_of.get(m.name) == s]
                for s in ("validation", "train")}
        print("按 split：validation %d 场 / train %d 场"
              % (len(keep["validation"]), len(keep["train"])))
        for s in ("validation", "train"):
            if keep[s]:
                _report(s, keep[s], arms, args.horizon, args.per_match, args.subdir)
        return 0
    return _report("全部", matches, arms, args.horizon, args.per_match, args.subdir)


def _report(title, matches, arms, h, per_match, subdir="ab-run"):

    # 累积：arm -> {switches, fb_killer, fb_victim, fb_total_rounds, kill_killer, kill_victim, kill_total, early_leave}
    agg = {a: defaultdict(int) for a in arms}
    fb_sets = {a: set() for a in arms}          # (match, round) 集合（horizon 命中）
    per_match_rows = []

    for m in matches:
        deaths, _ = load_deaths(m)
        first_by_round: dict[int, tuple] = {}
        for d in deaths:
            first_by_round.setdefault(d[0], d)
        fbs = [first_by_round[r] for r in sorted(first_by_round)]

        # 主指标分母：有首杀的回合
        n_rounds = len(fbs)
        n_kills = len(deaths)

        row = {"match": m.name, "rounds": n_rounds, "kills": n_kills}
        for a in arms:
            f = m / subdir / f"decisions_{a}.jsonl"
            if not f.exists():
                continue
            rows = [json.loads(l) for l in f.open(encoding="utf-8")]
            ticks = [r["tick"] for r in rows]
            sw = sum(1 for i in range(1, len(rows))
                     if rows[i]["target_player_id"] != rows[i - 1]["target_player_id"])

            k = v = 0
            uncertain = 0
            for r, tick, att, vic in fbs:
                tgt = tick - h * TICK_RATE
                pov = pov_at(ticks, rows, tgt)
                if pov_at(ticks, rows, tgt, inclusive=False) != pov:
                    uncertain += 1
                if pov == att:
                    k += 1; fb_sets[a].add((m.name, r))
                elif pov == vic:
                    v += 1; fb_sets[a].add((m.name, r))

            kk = vv = 0
            for r, tick, att, vic in deaths:
                pov = pov_at(ticks, rows, tick - h * TICK_RATE)
                if pov == att: kk += 1
                elif pov == vic: vv += 1

            el = 0
            for r, tick, att, vic in fbs:
                if pov_at(ticks, rows, tick - 3 * TICK_RATE) in {att, vic} and pov_at(ticks, rows, tick) not in {att, vic}:
                    el += 1

            g = agg[a]
            g["switches"] += sw; g["rounds"] += n_rounds; g["kills"] += n_kills
            g["fb_killer"] += k; g["fb_victim"] += v; g["timing_uncertain"] += uncertain
            g["kill_killer"] += kk; g["kill_victim"] += vv; g["early_leave"] += el
            row[a] = f"{k+v}/{n_rounds} (k{k}/v{v})"
        per_match_rows.append(row)

    if per_match:
        print("\n=== [%s] 每场明细（FB −%ds 命中 killer/victim）===" % (title, h))
        keys = [a for a in arms if a in per_match_rows[0]] if per_match_rows else []
        print(f"{'match':<12} {'回合':>5} | " + " | ".join(f"{a:<20}" for a in keys))
        for r in per_match_rows:
            print(f"{r['match']:<12} {r['rounds']:>5} | " + " | ".join(f"{r.get(a,'-'):<20}" for a in keys))

    print(f"\n=== 跨 {len(matches)} 场汇总 · FB −{h}s ===")
    print(f"{'arm':<15} | {'命中(合计)':>12} | {'：killer':>9} | {'：victim':>9} | {'切换':>7} | {'提前离开':>8} | {'时序不确定':>10}")
    print("-" * 92)
    for a in arms:
        g = agg[a]
        if not g["rounds"]:
            continue
        tot = g["fb_killer"] + g["fb_victim"]
        print(f"{a:<15} | {tot:>4}/{g['rounds']} {tot/g['rounds']:>5.1%} | "
              f"{g['fb_killer']:>9} | {g['fb_victim']:>9} | {g['switches']:>7} | {g['early_leave']:>8} | "
              f"{g['timing_uncertain']:>10}")

    print(f"\n=== 全部击杀 −{h}s 预滚 ===")
    print(f"{'arm':<15} | {'命中(合计)':>12} | {'：killer':>9} | {'：victim':>9}")
    print("-" * 60)
    for a in arms:
        g = agg[a]
        if not g["kills"]:
            continue
        tot = g["kill_killer"] + g["kill_victim"]
        print(f"{a:<15} | {tot:>5}/{g['kills']} {tot/g['kills']:>5.1%} | "
              f"{g['kill_killer']:>9} | {g['kill_victim']:>9}")

    base = arms[0]
    print(f"\n=== 相对 {base} 的 FB −{h}s 回合差集（match:round）===")
    for a in arms[1:]:
        gained = sorted(fb_sets[a] - fb_sets[base])
        lost = sorted(fb_sets[base] - fb_sets[a])
        print(f"{a:<15} +{len(gained):>3} {[f'{m[-6:]}:R{r}' for m, r in gained][:12]}")
        print(f"{'':<15} -{len(lost):>3} {[f'{m[-6:]}:R{r}' for m, r in lost][:12]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
