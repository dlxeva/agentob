"""解析投掷物轨迹 + 生效事件，落盘 derived（本地探索用，不进引擎）。

  轨迹：demoparser2 parse_grenades() -> 每 tick 每颗投掷物的 x/y/z + owner + 类型
        （含 *Projectile 飞行实体与 CSmokeGrenade/CMolotovGrenade 等持续实体）
  生效：smokegrenade_detonate / flashbang_detonate / hegrenade_detonate /
        inferno_startburn / inferno_expire / decoy_detonate / decoy_started
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import polars as pl
from demoparser2 import DemoParser

DEMO = Path("data/demos/liquid-vs-nrg-m2-mirage.dem")
OUT = Path("data/derived/liquid-vs-nrg-m2-mirage")

EVENT_NAMES = (
    "smokegrenade_detonate",
    "flashbang_detonate",
    "hegrenade_detonate",
    "inferno_startburn",
    "inferno_expire",
    "decoy_detonate",
    "decoy_started",
)


def main() -> int:
    parser = DemoParser(str(DEMO))

    print("parsing grenade trajectories ...", flush=True)
    if (OUT / "grenades.parquet").is_file():
        print("  grenades.parquet already exists, skipping trajectory parse", flush=True)
        grenades = None
    else:
        grenades = parser.parse_grenades()
        print("  grenades:", grenades.shape, list(grenades.columns), flush=True)
        if "tick" in grenades.columns:
            print("  tick range:", int(grenades["tick"].min()), int(grenades["tick"].max()), flush=True)
        pl.from_pandas(grenades).write_parquet(OUT / "grenades.parquet")
        print(f"wrote {OUT/'grenades.parquet'} ({grenades.shape})", flush=True)

    print("parsing grenade detonation events ...", flush=True)
    events = parser.parse_events(list(EVENT_NAMES))
    # demoparser2 parse_events returns a list of (event_name, DataFrame) tuples
    parts = []
    if isinstance(events, list):
        for item in events:
            if item is None:
                continue
            if isinstance(item, tuple) and len(item) == 2:
                name, frame = item
            else:
                name, frame = f"ev{len(parts)}", item
            if frame is None or len(frame) == 0:
                continue
            frame = frame.copy()
            if "event_name" not in frame.columns:
                frame["event_name"] = name
            parts.append(frame)
        events = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    print("  events:", events.shape, list(events.columns), flush=True)
    pl.from_pandas(events).write_parquet(OUT / "grenade_events.parquet")
    print(f"wrote {OUT/'grenade_events.parquet'} ({events.shape})", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
