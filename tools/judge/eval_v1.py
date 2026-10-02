#!/usr/bin/env python3
"""Evaluation Contract v1 —— 逐事件 × 逐臂 的长表导出。

输出供 `paired_stats.py`（§5）消费。**所有窗口与状态定义来自 `event_window.py`，
本文件不重复定义**（契约 §4）。

## 输出列

| 列 | 含义 |
|---|---|
| `event_id` / `match` / `event_tick` / `arm` | 主键（`event_id` = `match:tick:victim`，因为同一 tick 可能多人同时死）|
| `event_start_tick` / `start_source` | 契约 §1 的锚点 |
| `in_coverage` | 事件是否落在该臂决策日志覆盖范围内（**false 的行应被排除**）|
| `state` | `predict` / `pass_by` / `react` / `miss`（契约 §2）|
| `state_predict` / `state_pass_by` / `state_react` / `state_miss` | 上述四态的布尔列（供配对统计）|
| `lead_time` | `event_start_tick − first_enter_tick`；**≤0 = 反应，不是提前** |
| `first_enter_tick` / `stayed_through_event` / `leave_before_event` | 诊断字段 |
| `hit_t3` / `hit_t2` / `hit_t1` / `hit_t05` / `hit_t0` | 契约 §3 固定提前时点命中（相对 event_start）|
| `cover_t0` / `cover_pre` / `any_in_win` | **旧口径，保留用于跨轮对比**（契约 §8）|

## 用法

    eval_v1.py --root <derived-v2> \
      --arms "orig=ab-cfg-orig:baseline,none=ab-cfg-none:baseline" \
      --out /tmp/eval-v1.csv
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from event_window import (  # noqa: E402  契约的唯一实现
    DEFAULT_EVENT_LOOKBACK,
    DEFAULT_LEAD_SEARCH,
    DEFAULT_WINDOW,
    KillEvent,
    classify_state,
    fixed_timepoint_hits,
    load_events,
    pov_at,
    pov_timeline,
)

STATE_COLS = ("predict", "pass_by", "react", "miss")
TIMEPOINTS = ((3.0, "t3"), (2.0, "t2"), (1.0, "t1"), (0.5, "t05"), (0.0, "t0"))


def legacy_window(ev: KillEvent, pov, ticks, window: int) -> tuple[bool, bool, bool]:
    """旧口径三指标（契约 §8：保留用于跨轮对比，不删除）。"""
    if not ticks:
        return False, False, False
    lo = ticks[0]
    seq = [(ev.tick + d, d) for d in range(-window, window + 1)]
    hits = {d: (pov_at(pov, ticks, t) in ev.party) for t, d in seq if t >= lo}
    return bool(hits.get(0, False)), bool(any(f for d, f in hits.items() if d < 0)), bool(any(hits.values()))


def scan(root: Path, spec: list[tuple[str, str, str | None]], lookback: int,
         lead_search: int, window: int) -> pd.DataFrame:
    rows: list[dict] = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        arms: dict[str, Path] = {}
        for arm, mode, val in spec:
            if mode == "sub":
                sub, real = str(val).split(":", 1)
                cand = d / sub / f"decisions_{real}.jsonl"
            elif mode == "dir":
                cand = d / str(val) / f"decisions_{arm}.jsonl"
            else:
                cand = d / f"decisions_{arm}.jsonl"
            if cand.exists():
                arms[arm] = cand
        if not arms or not (d / "events.parquet").exists():
            continue
        events = load_events(d, lookback=lookback)
        for arm, path in arms.items():
            pov, ticks = pov_timeline(path)
            if not ticks:
                continue
            for ev in events:
                st = classify_state(ev, pov, ticks, lead_search=lead_search)
                if not st["in_coverage"]:
                    continue  # 契约 §4：越界必须 fail closed
                tp = fixed_timepoint_hits(ev, pov, ticks, tuple(o for o, _ in TIMEPOINTS))
                c0, cpre, cwin = legacy_window(ev, pov, ticks, window)
                row = {
                    # event_id 是唯一键：同一 tick 可能有多人同时死（多杀簇），
                    # 只靠 (match, event_tick) 会撞键 → .loc 返回多余行。
                    "event_id": f"{d.name}:{ev.tick}:{ev.victim}",
                    "match": d.name, "event_tick": ev.tick, "arm": arm,
                    "killer": ev.killer, "victim": ev.victim,
                    "event_start_tick": st["event_start_tick"],
                    "peak_tick": st["peak_tick"],
                    "start_source": st["start_source"],
                    "state": st["state"],
                    "first_enter_tick": st["first_enter_tick"],
                    "lead_time": st["lead_time"],
                    "lead_time_capped": st["lead_time_capped"],
                    "stayed_through_event": st["stayed_through_event"],
                    "leave_before_event": st["leave_before_event"],
                    "event_started_before_enter": st["event_started_before_enter"],
                    "cover_t0": c0, "cover_pre": cpre, "any_in_win": cwin,
                }
                for s in STATE_COLS:
                    row[f"state_{s}"] = (st["state"] == s)
                for off, tag in TIMEPOINTS:
                    row[f"hit_{tag}"] = tp[off]
                rows.append(row)
    return pd.DataFrame(rows)


def main() -> int:
    ap = argparse.ArgumentParser(description="Evaluation Contract v1 长表导出")
    ap.add_argument("--root", type=Path, required=True)
    ap.add_argument("--arms", required=True,
                    help="orig=ab-cfg-orig:baseline,none=ab-cfg-none:baseline")
    ap.add_argument("--event-lookback", type=int, default=DEFAULT_EVENT_LOOKBACK)
    ap.add_argument("--lead-search", type=int, default=DEFAULT_LEAD_SEARCH)
    ap.add_argument("--window", type=int, default=DEFAULT_WINDOW)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()

    spec: list[tuple[str, str, str | None]] = []
    for part in args.arms.split(","):
        part = part.strip()
        if not part:
            continue
        label, val = (x.strip() for x in part.split("=", 1))
        if ":" in val:
            sub, real = (x.strip() for x in val.split(":", 1))
            spec.append((label, "sub", f"{sub}:{real}"))
        else:
            spec.append((label, "dir", val))

    df = scan(args.root, spec, args.event_lookback, args.lead_search, args.window)
    if df.empty:
        print("没有产出任何行（检查 --arms 与目录结构）", file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.out, index=False, encoding="utf-8")

    print(f"✓ {args.out}  ({len(df)} 行 / {df['match'].nunique()} 场 / "
          f"{df['arm'].nunique()} 臂 / {len(df) // max(df['arm'].nunique(), 1)} 事件·臂)")
    # 四态分布（契约 §2 的不变式 4 顺带一验）
    for arm, sub in df.groupby("arm"):
        counts = sub["state"].value_counts().to_dict()
        total = sum(counts.values())
        assert total == len(sub), "四态计数与行数不一致 —— 不变式 4 被破坏"
        dist = "  ".join(f"{s}={counts.get(s, 0)}({counts.get(s, 0)/total*100:.1f}%)"
                         for s in STATE_COLS)
        print(f"   {arm:<10} n={total:<5} {dist}")
    print(f"   event_start 来源: {df.drop_duplicates(['match','event_tick'])['start_source'].value_counts().to_dict()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
