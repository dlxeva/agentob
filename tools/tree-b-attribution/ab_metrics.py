"""四组对照的指标计算（主指标 FB −3s + 覆盖 + 全击杀预滚 + 切换代价 + 提前离开）。

读 ``ab_runner.py`` 写出的 ``decisions_<arm>.jsonl``，输出：
- 主指标：FB −3s（每回合首杀前 3 秒，POV ∈ {killer, victim}）
- kill pre-roll：全部击杀的 −3s/−2s/−1s
- 切换代价：target 变化次数
- 提前离开：命中后 2 秒内又切走
- **具体回合**：每组的「漏→中」与「中→漏」差集（相对 baseline）

用法::

    python tools/tree-b-attribution/ab_metrics.py --derived data/derived/liquid-vs-nrg-m2-mirage \
      --run /tmp/ab-run-test
"""

from __future__ import annotations

import argparse
import bisect
import json
from pathlib import Path

import polars as pl

TICK_RATE = 64
HORIZONS = (3, 2, 1)


def load_deaths(derived: Path) -> tuple[list[tuple[int, int, str, str]], list[int]]:
    """(round, tick, attacker, victim) 按 tick 排序 + 回合结束 ticks。"""
    ev = pl.read_parquet(derived / "events.parquet")
    ends = sorted(ev.filter(pl.col("event_name") == "round_end")["tick"].to_list())
    deaths = []
    d = ev.filter(pl.col("event_name") == "player_death").sort("tick")
    for row in d.iter_rows(named=True):
        r = bisect.bisect_left(ends, row["tick"]) + 1
        deaths.append((r, int(row["tick"]), row["attacker_name"], row["user_name"]))
    return deaths, ends


def load_arm(run: Path, arm: str) -> list[dict]:
    return [json.loads(l) for l in (run / f"decisions_{arm}.jsonl").open(encoding="utf-8")]


def pov_at(rows: list[dict], tick: int) -> str | None:
    ticks = [r["tick"] for r in rows]
    i = bisect.bisect_right(ticks, tick) - 1
    return rows[i]["target_player_id"] if i >= 0 else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--derived", type=Path, required=True)
    ap.add_argument("--run", type=Path, required=True)
    ap.add_argument("--arms", default="baseline,p0_hardened,closing_speed,p0_cs")
    args = ap.parse_args()

    deaths, ends = load_deaths(args.derived)
    arms = args.arms.split(",")
    # 每回合第一杀 = FB
    first_by_round: dict[int, tuple[int, int, str, str]] = {}
    for d in deaths:
        first_by_round.setdefault(d[0], d)
    fbs = [first_by_round[r] for r in sorted(first_by_round)]
    print(f"回合 {len(fbs)} | 击杀 {len(deaths)} | arms {arms}\n")

    results: dict[str, dict] = {}
    for arm in arms:
        rows = load_arm(args.run, arm)
        switches = sum(1 for i in range(1, len(rows))
                       if rows[i]["target_player_id"] != rows[i - 1]["target_player_id"])

        fb_hits: dict[int, set[int]] = {h: set() for h in HORIZONS}
        for r, tick, a, v in fbs:
            pair = {a, v}
            for h in HORIZONS:
                if pov_at(rows, tick - h * TICK_RATE) in pair:
                    fb_hits[h].add(r)

        kill_hits = {h: 0 for h in HORIZONS}
        for r, tick, a, v in deaths:
            pair = {a, v}
            for h in HORIZONS:
                if pov_at(rows, tick - h * TICK_RATE) in pair:
                    kill_hits[h] += 1

        # 提前离开：FB 命中后 2 秒内切走
        early_leave = 0
        for r, tick, a, v in fbs:
            if pov_at(rows, tick - 3 * TICK_RATE) in {a, v}:
                p0 = pov_at(rows, tick)
                if p0 not in {a, v}:
                    early_leave += 1

        results[arm] = {"switches": switches, "fb_hits": fb_hits, "kill_hits": kill_hits,
                        "early_leave": early_leave, "rows": len(rows)}

    n = len(fbs)
    nd = len(deaths)
    print(f"{'arm':<15} | {'FB-3s':>9} | {'FB-2s':>9} | {'FB-1s':>9} | {'切换':>5} | {'提前离开':>8}")
    print("-" * 74)
    for arm in arms:
        r = results[arm]
        f3, f2, f1 = (len(r["fb_hits"][h]) for h in HORIZONS)
        print(f"{arm:<15} | {f3:>4}/{n} {f3/n:>4.0%} | {f2:>4}/{n} {f2/n:>4.0%} | "
              f"{f1:>4}/{n} {f1/n:>4.0%} | {r['switches']:>5} | {r['early_leave']:>8}")

    print(f"\nkill pre-roll（全部 {nd} 击杀）:")
    print(f"{'arm':<15} | {'-3s':>10} | {'-2s':>10} | {'-1s':>10}")
    for arm in arms:
        kh = results[arm]["kill_hits"]
        print(f"{arm:<15} | " + " | ".join(
            f"{kh[h]:>4}/{nd} {kh[h]/nd:>4.0%}" for h in HORIZONS))

    # 具体回合差集（相对 baseline）
    base = results[arms[0]]["fb_hits"][3]
    print(f"\n=== 相对 {arms[0]} 的 FB −3s 回合差集 ===")
    for arm in arms[1:]:
        cur = results[arm]["fb_hits"][3]
        gained = sorted(cur - base)   # 原来漏、现在命中
        lost = sorted(base - cur)     # 原来命中、现在漏
        print(f"{arm:<15} 回收 {gained or '无'} | 损失 {lost or '无'}")

    out = args.run / "metrics.json"
    out.write_text(json.dumps({a: {"switches": results[a]["switches"],
                                   "fb3": sorted(results[a]["fb_hits"][3]),
                                   "fb2": sorted(results[a]["fb_hits"][2]),
                                   "fb1": sorted(results[a]["fb_hits"][1]),
                                   "kill3": results[a]["kill_hits"][3],
                                   "kill2": results[a]["kill_hits"][2],
                                   "kill1": results[a]["kill_hits"][1],
                                   "early_leave": results[a]["early_leave"]}
                               for a in arms}, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"\nwrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
