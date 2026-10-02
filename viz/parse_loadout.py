"""解析冻结结束时刻的装备/金钱快照（全场所有回合），输出 JSON 供装备栏用。"""
from __future__ import annotations

import json
from pathlib import Path

import polars as pl
from demoparser2 import DemoParser

DEMO = Path("data/demos/liquid-vs-nrg-m2-mirage.dem")
DERIVED = Path("data/derived/liquid-vs-nrg-m2-mirage")
OUT = DERIVED / "loadout.json"


def main() -> int:
    # 全场所有回合的 round_freeze_end tick（按 tick 升序 = 回合顺序 1..N）
    events = pl.read_parquet(DERIVED / "events.parquet")
    freeze_ticks = events.filter(pl.col("type") == "round_freeze_end")["tick"].sort().to_list()

    p = DemoParser(str(DEMO))
    df = p.parse_ticks(
        wanted_props=["balance", "armor_value", "has_defuser", "inventory",
                      "active_weapon_name", "team_name"],
        ticks=freeze_ticks,
    )
    out: dict[str, dict] = {}
    for rnd, ft in enumerate(freeze_ticks, start=1):
        sub = df[df["tick"] == ft]
        out[str(rnd)] = {}
        for _, row in sub.iterrows():
            inv = row["inventory"]
            weapons = [str(w) for w in (list(inv) if inv is not None else [])]
            out[str(rnd)][row["name"]] = {
                "balance": int(row["balance"]),
                "armor": int(row["armor_value"]),
                "defuser": bool(row["has_defuser"]),
                "weapons": weapons,
                "active": str(row["active_weapon_name"]),
                "team": "T" if row["team_name"] == "TERRORIST" else "CT",
            }
    OUT.write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"wrote {OUT}  rounds={len(out)}  players/round={len(out['1'])}")
    for r in ("1", "13", "23"):
        if r in out:
            print(f"  R{r}:", {k: f"{v['balance']}${','.join(v['weapons'][:3])}" for k, v in out[r].items()})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
