"""解析 C4 携带/掉落事件（planted/defused/exploded 已在 events.parquet）。

bomb_pickup / bomb_dropped 不含坐标；位置由"事件 tick 时该玩家站位"补。
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd
import polars as pl
from demoparser2 import DemoParser

DEMO = Path("data/demos/liquid-vs-nrg-m2-mirage.dem")
OUT = Path("data/derived/liquid-vs-nrg-m2-mirage")


def main() -> int:
    parser = DemoParser(str(DEMO))
    events = parser.parse_events(["bomb_pickup", "bomb_dropped"])
    parts = []
    for name, frame in events:
        if frame is None or len(frame) == 0:
            continue
        frame = frame.copy()
        frame["event_name"] = name
        parts.append(frame)
    df = pd.concat(parts, ignore_index=True) if parts else pd.DataFrame()
    print("bomb pickup/dropped:", df.shape, list(df.columns), flush=True)
    pl.from_pandas(df).write_parquet(OUT / "bomb_carrier_events.parquet")
    print(f"wrote {OUT/'bomb_carrier_events.parquet'} ({df.shape})", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
