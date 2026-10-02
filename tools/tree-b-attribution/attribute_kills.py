#!/usr/bin/env python3
"""归因阶梯 · 逐击杀版 —— 把单元从「每回合首杀」换成「每次击杀」。

## 为什么

`attribute_fb_all.py` 只取**每回合第一次击杀**（`first.setdefault(r, ...)`），
所以 30 场只有约 210 个单元。而同样这批日志里有 **4,333 次击杀**。

我们已经验证过：**换评估单元会翻转判决**（p0_hardened / p0_cs 从「尚未证实」
变成「明确更差」）。所以那份归因的**各层占比**同样可能是单元造成的，
在拿它当下一步改动的依据之前必须重跑。

## 设计

- **复用** `attribute_fb_all.py` 的 `load_deaths` / `snap_le` / `cand_participants` /
  `classify`，一行不复制 —— 归因阶梯的定义（谁先命中谁归因）绝不能有第二个版本。
- `--unit` 可选 `first_blood`（旧口径）/ `all_kills`（新口径）——**并排跑同一批日志**，
  这样"分布差异"只可能来自单元。
- 每个类别给**按场次聚类的稳健标准误**，并报 DEFF，避免把"单元变多"当独立信息。

## 用法

    python tools/tree-b-attribution/attribute_kills.py \
      --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
      --manifest /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json \
      --unit all_kills --horizon 3
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from attribute_fb_all import (  # noqa: E402  复用定义，不重写阶梯
    TICK_RATE,
    classify,
    load_deaths,
    snap_le,
)

CATS = ("hit", "A_miss", "story_miss", "view_miss", "guard_block", "timing_miss", "unclassified")
FIRST_BLOOD = "first_blood"
ALL_KILLS = "all_kills"


def classify_units(m: Path, rows: list[dict], h: int, unit: str) -> list[tuple[str, float, int]]:
    """返回 [(类别, 提前量滞后判断用的 tick, 击杀 tick)]。"""
    ticks = [r["tick"] for r in rows]
    deaths = load_deaths(m)
    if unit == FIRST_BLOOD:
        first: dict[int, tuple[int, str, str]] = {}
        for r, tk, att, vic in deaths:
            first.setdefault(r, (tk, att, vic))
        selected = [(tk, att, vic) for _, (tk, att, vic) in sorted(first.items())]
    else:
        selected = [(tk, att, vic) for _, tk, att, vic in deaths]

    out: list[tuple[str, float, int]] = []
    for tk, att, vic in selected:
        pair = {att, vic}
        snap = snap_le(ticks, rows, tk - h * TICK_RATE)
        if snap is None:
            continue
        cat = classify(pair, snap)
        if cat != "hit":
            later = any(
                (lambda s: bool(s) and (s.get("target_player_id") in pair))(
                    snap_le(ticks, rows, tk - k * TICK_RATE)
                )
                for k in range(h - 1, 0, -1)
            )
            if later and cat in ("story_miss", "view_miss"):
                cat = "timing_miss"
        out.append((cat, tk, tk))
    return out


def cluster_robust_prop(p: float, flags: list[float], groups: list[str]) -> tuple[float, float]:
    """按 group 聚类的比例标准误 + DEFF。"""
    n = len(flags)
    if n == 0:
        return float("nan"), float("nan")
    uniq = sorted(set(groups))
    g = len(uniq)
    if g < 2:
        return math.sqrt(max(p * (1 - p), 1e-12) / n), 1.0
    by: dict[str, list[float]] = defaultdict(list)
    for gl, f in zip(groups, flags):
        by[gl].append(f)
    s = sum((sum(v) - p * len(v)) ** 2 for v in by.values())
    var = (g / (g - 1)) * s / (n ** 2)
    srs = p * (1 - p) / n
    return math.sqrt(max(var, 0.0)), (var / srs if srs > 0 else float("nan"))


def run(root: Path, subdir: str, arm: str, h: int, unit: str, matches: list[Path],
        want_examples: bool) -> dict:
    dist = Counter()
    by_match: dict[str, list[str]] = defaultdict(list)
    examples: dict[str, list[str]] = defaultdict(list)
    for m in matches:
        f = m / subdir / f"decisions_{arm}.jsonl"
        if not f.exists():
            continue
        rows = [json.loads(line) for line in f.open(encoding="utf-8")]
        if not rows:
            continue
        for cat, _, tk in classify_units(m, rows, h, unit):
            dist[cat] += 1
            by_match[m.name].append(cat)
            if want_examples and len(examples[cat]) < 6:
                examples[cat].append(f"{m.name[-6:]}@{tk}")
    total = sum(dist.values())
    res: dict = {"unit": unit, "arm": arm, "horizon": h, "total": total,
                 "matches": len(by_match), "categories": {}}
    for cat in CATS:
        if not dist[cat]:
            continue
        flags, groups = [], []
        for mn, cats in by_match.items():
            for c in cats:
                flags.append(1.0 if c == cat else 0.0)
                groups.append(mn)
        p = dist[cat] / total
        se, deff = cluster_robust_prop(p, flags, groups)
        res["categories"][cat] = {"n": dist[cat], "share": round(p, 4),
                                  "se": round(se, 4),
                                  "deff": round(deff, 2) if deff == deff else None,
                                  "examples": examples.get(cat, [])}
    return res


def print_table(title: str, res: dict) -> None:
    print(f"\n=== {title} · unit={res['unit']} · arm={res['arm']} · −{res['horizon']}s "
          f"· {res['total']} 单元 / {res['matches']} 场 ===")
    print(f"  {'类别':<14}{'数量':>7}{'占比':>9}{'聚类SE':>9}{'DEFF':>7}   例")
    for cat in CATS:
        c = res["categories"].get(cat)
        if not c:
            continue
        deff = f"{c['deff']:.2f}" if c["deff"] is not None else "—"
        print(f"  {cat:<14}{c['n']:>7}{c['share']*100:>8.1f}%{c['se']*100:>8.2f}pp"
              f"{deff:>7}   {', '.join(c['examples'][:3])}")


def main() -> int:
    ap = argparse.ArgumentParser(description="归因阶梯（单元可选：每回合首杀 / 每次击杀）")
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--manifest", type=Path, default=None)
    ap.add_argument("--arm", default="baseline")
    ap.add_argument("--horizon", type=int, default=3)
    ap.add_argument("--subdir", default="ab-run")
    ap.add_argument("--unit", choices=[FIRST_BLOOD, ALL_KILLS, "both"], default="both")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    matches = sorted(p for p in args.root.iterdir() if (p / args.subdir).is_dir())
    splits: list[tuple[str, list[Path]]] = []
    if args.manifest is not None:
        sel = json.loads(args.manifest.read_text())
        split_of = {f"hltv{r['hltv_demo_id']}": r["split"] for r in sel}
        for s in ("validation", "train"):
            sub = [m for m in matches if split_of.get(m.name) == s]
            if sub:
                splits.append((s, sub))
    else:
        splits.append(("全部", matches))

    units = [FIRST_BLOOD, ALL_KILLS] if args.unit == "both" else [args.unit]
    all_res: list[dict] = []
    for sname, sub in splits:
        for u in units:
            res = run(args.root, args.subdir, args.arm, args.horizon, u, sub, True)
            res["split"] = sname
            print_table(sname, res)
            all_res.append(res)

    # 并排对比：同一 split 下两种单元的占比差
    if len(units) == 2:
        print("\n" + "=" * 76)
        print("单元对比：占比差（all_kills − first_blood），正数=新单元下这类更多")
        print("=" * 76)
        for sname, _ in splits:
            fb = next((r for r in all_res if r["split"] == sname and r["unit"] == FIRST_BLOOD), None)
            ak = next((r for r in all_res if r["split"] == sname and r["unit"] == ALL_KILLS), None)
            if not fb or not ak:
                continue
            print(f"\n[{sname}]  first_blood {fb['total']} 单元 → all_kills {ak['total']} 单元")
            print(f"  {'类别':<14}{'first_blood':>13}{'all_kills':>12}{'差':>10}")
            for cat in CATS:
                a = fb["categories"].get(cat, {}).get("share", 0.0)
                b = ak["categories"].get(cat, {}).get("share", 0.0)
                if a == 0 and b == 0:
                    continue
                mark = "  ←" if abs(b - a) > 0.05 else ""
                print(f"  {cat:<14}{a*100:>12.1f}%{b*100:>11.1f}%{(b-a)*100:>+9.1f}pp{mark}")

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(all_res, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
