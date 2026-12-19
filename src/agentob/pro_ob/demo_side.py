"""Demo facts the labeler needs: live-round windows, player names, alive state."""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl


@dataclass
class RoundWindow:
    round: int  # 1-based, in order of round_freeze_end
    freeze_end_tick: int
    end_tick: int  # round_end tick (or next freeze_end if missing)


@dataclass
class DemoFacts:
    rounds: list[RoundWindow]
    names: list[str]  # player names as written in the demo
    alive: pl.DataFrame | None  # columns tick, name, alive (sampled)
    deaths: pl.DataFrame | None  # columns tick, victim


def _type_col(ev: pl.DataFrame) -> str:
    for c in ("type", "event_name", "event"):
        if c in ev.columns:
            return c
    raise KeyError("events.parquet has no event type column")


def rounds_from_events(ev: pl.DataFrame) -> list[RoundWindow]:
    tc = _type_col(ev)
    fe = sorted(set(int(t) for t in ev.filter(pl.col(tc) == "round_freeze_end")["tick"].to_list()))
    ends = sorted(set(int(t) for t in ev.filter(pl.col(tc) == "round_end")["tick"].to_list()))
    out = []
    for i, f in enumerate(fe):
        nxt = fe[i + 1] if i + 1 < len(fe) else None
        cand = [e for e in ends if e > f and (nxt is None or e <= nxt)]
        end = cand[0] if cand else (nxt if nxt is not None else f + 64 * 120)
        out.append(RoundWindow(i + 1, f, end))
    return out


def load_parsed(parsed_dir: Path) -> DemoFacts:
    ev = pl.read_parquet(parsed_dir / "events.parquet")
    rounds = rounds_from_events(ev)
    alive = None
    names: list[str] = []
    tp = parsed_dir / "ticks.parquet"
    if tp.exists():
        t = pl.read_parquet(tp)
        nc = "name" if "name" in t.columns else "player_id"
        if "is_alive" in t.columns:
            ac = pl.col("is_alive").cast(pl.Boolean)
        elif "health" in t.columns:
            ac = pl.col("health") > 0
        else:
            ac = None
        if ac is not None:
            alive = t.select(pl.col("tick").cast(pl.Int64), pl.col(nc).cast(pl.Utf8).alias("name"),
                             ac.alias("alive"))
        names = sorted(set(t[nc].cast(pl.Utf8).drop_nulls().to_list()))
    deaths = None
    tc = _type_col(ev)
    d = ev.filter(pl.col(tc) == "player_death")
    vc = next((c for c in ("user_name", "player_id", "victim") if c in d.columns), None)
    if vc and d.height:
        deaths = d.select(pl.col("tick").cast(pl.Int64), pl.col(vc).cast(pl.Utf8).alias("victim"))
    return DemoFacts(rounds, names, alive, deaths)


def map_roster_to_demo(roster: list[str], demo_names: list[str]) -> dict[str, str | None]:
    """On-screen name → demo player name (case/decoration-insensitive fuzzy)."""
    def n(s: str) -> str:
        return re.sub(r"[^a-z0-9]", "", s.lower())

    out: dict[str, str | None] = {}
    for r in roster:
        best, bs = None, 0.0
        for d in demo_names:
            s = difflib.SequenceMatcher(None, n(r), n(d)).ratio()
            if n(r) and n(r) in n(d):
                s = max(s, 0.9)
            if s > bs:
                best, bs = d, s
        out[r] = best if bs >= 0.7 else None
    return out


def alive_lookup(alive: pl.DataFrame, ticks: np.ndarray, names: list[str | None]) -> list[bool | None]:
    """Alive state of names[i] at ticks[i] (as-of the last sampled tick)."""
    q = pl.DataFrame({"i": np.arange(len(ticks)), "tick": ticks.astype(np.int64),
                      "name": [x for x in names]}, schema={"i": pl.Int64, "tick": pl.Int64, "name": pl.Utf8})
    j = q.sort("tick").join_asof(alive.sort("tick"), on="tick", by="name", strategy="backward",
                                         check_sortedness=False).sort("i")
    return j["alive"].to_list()
