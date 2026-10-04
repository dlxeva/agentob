#!/usr/bin/env python
"""生成「回合摘要」——分析台的首页数据。

与 `pick_key_rounds.py` **共用同一套打分逻辑**（直接 import 它的
`load_match` / `build_rounds` / `analyze_round` / `score_round` / `headline`），
避免两份实现漂移。

区别只有一处：
  - `pick_key_rounds.py` 只输出**有理由标签的**回合（关键回合清单）
  - 本脚本输出**全部回合**（每回合一行），并标出哪些是关键回合
    → 供播放器做「打开一场比赛，先看到这场发生了什么」

用法：
  python build_summary.py <已解析比赛目录> -o <输出目录>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from pick_key_rounds import (  # noqa: E402
    analyze_round,
    build_rounds,
    headline,
    load_match,
    score_round,
    EQUIPMENT_BASIS,
    match_sources,
    REASON_CN,
)



def build(match_dir: Path) -> dict:
    ticks, events, meta = load_match(match_dir)
    rounds = build_rounds(events, ticks)
    lo_path = match_dir / "loadout.json"
    loadout = json.loads(lo_path.read_text(encoding="utf-8")) if lo_path.is_file() else {}

    # 逐回合击杀 → 用于"本回合击杀数/最高击杀者"
    kills = events.filter(pl_expr_death()).select(["tick", "attacker_name"])

    out: list[dict] = []
    for r in rounds:
        m = analyze_round(r, ticks, events, loadout)
        score, reasons = score_round(m)
        rn, s_tick, e_tick = m["round"], m["start_tick"], m["end_tick"]

        ksub = kills.filter((kills["tick"] >= s_tick) & (kills["tick"] <= e_tick))
        top = None
        if ksub.height:
            grp = ksub.filter(ksub["attacker_name"].is_not_null()).group_by("attacker_name").len().sort(["len", "attacker_name"], descending=[True, False])
            if grp.height:
                row = grp.to_dicts()[0]
                top = {"name": row["attacker_name"], "kills": int(row["len"])}

        side = {"CT": "CT", "TERRORIST": "T"}.get(m["winner_side"])
        reason = r.get("reason")
        hl = headline(m, reasons) if reasons else ""
        if not hl:
            hl = f"{side + ' 方拿下' if side else '胜方未知'}，{REASON_CN.get(reason, '回合结束')}"

        out.append({
            "round": rn,
            "start_tick": s_tick,
            "end_tick": e_tick,
            "winner_side": side,
            "reason": reason,
            "reason_cn": REASON_CN.get(reason, reason),
            "reasons": reasons,
            "score": round(float(score), 3),
            "key": bool(reasons),
            "headline": hl,
            "kills": int(ksub.height),
            "top_player": top,
            "equipment_by_side": {"CT": m["equipment_by_side"]["CT"], "T": m["equipment_by_side"]["TERRORIST"]},
            "equipment_known": all(v is not None for v in m["equipment_by_side"].values()),
            "equipment_basis": EQUIPMENT_BASIS,
        })

    # 确定性排序：回合号升序（摘要按时间读，与关键回合清单的按分排序不同）
    out.sort(key=lambda d: d["round"])
    return {
        "match": match_dir.name,
        "map_name": meta.get("map_name"),
        "rounds_parsed": len(rounds),
        "sources": match_sources(match_dir, meta),
        "equipment_basis": EQUIPMENT_BASIS,
        "key_count": sum(1 for d in out if d["key"]),
        "rounds": out,
    }


def pl_expr_death():
    import polars as pl

    return pl.col("event_name") == "player_death"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成回合摘要（分析台首页数据）")
    ap.add_argument("match_dir", type=Path)
    ap.add_argument("-o", "--out", type=Path, required=True)
    args = ap.parse_args(argv)

    if not args.match_dir.is_dir():
        raise NotADirectoryError(f"比赛目录不存在：{args.match_dir}")
    args.out.mkdir(parents=True, exist_ok=True)

    res = build(args.match_dir)
    p = args.out / "summary.json"
    p.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"[{res['match']}] 地图={res['map_name']}  回合={res['rounds_parsed']}  "
          f"关键回合={res['key_count']}")
    for r in res["rounds"]:
        mark = "★" if r["key"] else " "
        top = f"  {r['top_player']['name']} {r['top_player']['kills']}杀" if r["top_player"] else ""
        print(f"  {mark} R{r['round']:>2} {r['winner_side'] or '?':<2} "
              f"{r['score']:>5.2f}  {r['reason_cn'] or '':<10}{top}  {r['headline']}")
    print(f"写出 {p}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
