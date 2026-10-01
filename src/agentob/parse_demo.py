"""Parse CS2 GOTV .dem → ticks/events parquet via demoparser2.

Graceful failure when demoparser2 is missing or no .dem is provided.
No CS2 client required.

For large demos, use --tick-stride to subsample tick frames (events stay full).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any


class DemoParseError(RuntimeError):
    """Raised when demo parsing cannot proceed."""


# Deaths, hurt, and fire so contact candidates can see a fight that has
# already started. Bomb and round events stay in the causal world model.
DEFAULT_EVENT_NAMES = [
    "player_death",
    "player_hurt",
    "weapon_fire",
    "bomb_planted",
    "bomb_defused",
    "bomb_exploded",
    "bomb_begindefuse",
    "round_freeze_end",
    "round_start",
    "round_end",
    "round_officially_ended",
]


def _import_demoparser2() -> Any:
    try:
        from demoparser2 import DemoParser  # type: ignore
    except ImportError as exc:
        raise DemoParseError(
            "demoparser2 is not installed. Install with:\n"
            '  pip install "agentob[demo]"\n'
            "or: pip install demoparser2"
        ) from exc
    return DemoParser


def _to_polars(df: Any) -> Any:
    import polars as pl

    if df is None:
        return pl.DataFrame()
    if isinstance(df, list):
        return pl.DataFrame()
    if isinstance(df, pl.DataFrame):
        return df
    # pandas / other
    return pl.from_pandas(df)


def _normalize_ticks(ticks_df: Any, round_df: Any | None = None) -> Any:
    """Add player_id (prefer name) and optional round column."""
    import polars as pl

    if ticks_df.is_empty():
        return ticks_df

    cols = ticks_df.columns
    expressions = []
    if "player_id" not in cols:
        if "name" in cols:
            expressions.append(pl.col("name").cast(pl.Utf8).alias("player_id"))
        elif "steamid" in cols:
            expressions.append(pl.col("steamid").cast(pl.Utf8).alias("player_id"))
    if "steamid" in cols:
        # keep steamid as string for stable joins
        expressions.append(pl.col("steamid").cast(pl.Utf8).alias("steamid"))
    if expressions:
        ticks_df = ticks_df.with_columns(expressions)

    if round_df is not None and not round_df.is_empty() and "tick" in ticks_df.columns:
        # Build intervals from round_start (round, tick) → assign round via join_asof
        rdf = round_df.select(
            [c for c in ("tick", "round") if c in round_df.columns]
        ).unique(subset=["tick"], keep="last").sort("tick")
        if "round" in rdf.columns and "round" not in ticks_df.columns:
            ticks_df = ticks_df.sort("tick").join_asof(
                rdf.rename({"tick": "round_tick"}),
                left_on="tick",
                right_on="round_tick",
                strategy="backward",
            )
            if "round_tick" in ticks_df.columns:
                ticks_df = ticks_df.drop("round_tick")
    return ticks_df


def _normalize_events(events_df: Any) -> Any:
    """Unify player_id / type columns from demoparser2 event schemas."""
    import polars as pl

    if events_df.is_empty():
        return events_df

    cols = set(events_df.columns)
    exprs = []
    # player_id: prefer user_name (readable), else attacker, else steamid
    if "player_id" not in cols:
        if "user_name" in cols:
            exprs.append(pl.col("user_name").cast(pl.Utf8).alias("player_id"))
        elif "user_steamid" in cols:
            exprs.append(pl.col("user_steamid").cast(pl.Utf8).alias("player_id"))
    if "type" not in cols and "event_name" in cols:
        exprs.append(pl.col("event_name").alias("type"))
    if exprs:
        events_df = events_df.with_columns(exprs)
    return events_df


def parse_demo(
    dem_path: str | Path,
    out_dir: str | Path,
    *,
    tick_props: list[str] | None = None,
    event_names: list[str] | None = None,
    tick_stride: int = 1,
    tick_list: list[int] | None = None,
    anchor_horizons: list[int] | None = None,
    anchor_tick_rate: int | None = None,
    anchor_events: tuple[str, ...] = ("player_death", "player_hurt"),
    anchor_lookback_ticks: int = 0,
) -> dict[str, Path]:
    """Parse a .dem file into ticks.parquet and events.parquet under out_dir.

    Args:
        tick_stride: keep every Nth tick (1 = all). Ignored if tick_list is set.
        tick_list: explicit tick numbers to export (memory-safe for large demos).
        anchor_horizons: also export exact frames at ``event_tick - H * anchor_tick_rate``
            for each ``anchor_events`` row into a separate ``anchor_ticks.parquet``.
            ``ticks.parquet`` (the fixed-cadence frames) is not changed by this.
        anchor_lookback_ticks: when > 0, also export ``anchor - lookback`` frames so
            causal motion (velocity over the lookback window) exists at each anchor.
            Lookback frames are earlier than the anchor, never later.
    """
    dem_path = Path(dem_path)
    out_dir = Path(out_dir)
    if not dem_path.exists():
        raise DemoParseError(
            f"Demo file not found: {dem_path}\n"
            "The Liquid–NRG Mirage demo is a GitHub Release asset, not a git blob.\n"
            "Download liquid-vs-nrg-m2-mirage.dem into data/demos/ "
            "(tag demo-liquid-nrg-m2-mirage-v0; see data/demos/MANIFEST.md).\n"
            "HLTV demo id 111966 is the fallback. "
            "No local CS2 install is required for offline parsing."
        )
    if dem_path.suffix.lower() != ".dem":
        raise DemoParseError(f"Expected a .dem file, got: {dem_path}")
    if tick_stride < 1:
        raise DemoParseError(f"tick_stride must be >= 1, got {tick_stride}")
    if anchor_horizons:
        if anchor_tick_rate is None or anchor_tick_rate < 1:
            raise DemoParseError("anchor_horizons need an explicit anchor_tick_rate (do not guess 64 vs 128)")
        if any(h < 1 for h in anchor_horizons):
            raise DemoParseError("anchor horizons must be positive seconds")
    if anchor_lookback_ticks < 0:
        raise DemoParseError("anchor_lookback_ticks must be >= 0")

    DemoParser = _import_demoparser2()
    out_dir.mkdir(parents=True, exist_ok=True)

    default_props = tick_props or [
        "X",
        "Y",
        "Z",
        "health",
        "armor_value",
        "pitch",
        "yaw",
        "team_name",
        "active_weapon_name",
        "is_alive",
        "has_defuser",
        "is_defusing",
        "flash_duration",
        "balance",
    ]
    # player_hurt / weapon_fire feed Candidate Event activity. They are
    # high volume; regenerate from the Release dem when a derived tree
    # predates this default (see docs/first-blood-preroll-v0.md).
    default_events = event_names or list(DEFAULT_EVENT_NAMES)

    t0 = time.perf_counter()
    parser = DemoParser(str(dem_path))
    try:
        import polars as pl

        header: dict[str, Any] = {}
        try:
            header = dict(parser.parse_header() or {})
        except Exception:
            header = {}

        # Discover tick range via deaths / round_end when sampling
        sample_ticks = tick_list
        if sample_ticks is None and tick_stride > 1:
            max_tick = 0
            for probe in ("player_death", "round_end", "round_officially_ended"):
                try:
                    pdf = _to_polars(parser.parse_event(probe))
                    if not pdf.is_empty() and "tick" in pdf.columns:
                        max_tick = max(max_tick, int(pdf["tick"].max()))
                except Exception:
                    continue
            if max_tick <= 0:
                max_tick = 200_000  # safe upper bound fallback
            # pad a bit past last event for post-round ticks
            max_tick = max_tick + tick_stride * 8
            sample_ticks = list(range(0, max_tick + 1, tick_stride))

        if sample_ticks is not None:
            ticks_raw = parser.parse_ticks(default_props, ticks=sample_ticks)
        else:
            ticks_raw = parser.parse_ticks(default_props)
        ticks_df = _to_polars(ticks_raw)

        event_frames = []
        round_start_df = pl.DataFrame()
        # event_names is only the request list. event_parse records whether
        # each parse_event call succeeded. An empty frame is still ok=true.
        # Do not treat the request list as proof of a complete export.
        event_parse: dict[str, dict[str, Any]] = {}
        for ename in default_events:
            try:
                edf = _to_polars(parser.parse_event(ename))
            except Exception as exc:
                event_parse[ename] = {"ok": False, "rows": 0, "error": type(exc).__name__}
                continue
            event_parse[ename] = {"ok": True, "rows": 0 if edf.is_empty() else int(edf.height)}
            if edf.is_empty():
                continue
            edf = edf.with_columns(pl.lit(ename).alias("event_name"))
            if ename == "round_start":
                round_start_df = edf
            event_frames.append(edf)

        events_df = (
            pl.concat(event_frames, how="diagonal_relaxed") if event_frames else pl.DataFrame()
        )
        events_df = _normalize_events(events_df)
        ticks_df = _normalize_ticks(ticks_df, round_start_df if not round_start_df.is_empty() else None)

        # Stable column order: ensure tick present
        if not ticks_df.is_empty() and "tick" in ticks_df.columns:
            ticks_df = ticks_df.sort(["tick", "player_id"] if "player_id" in ticks_df.columns else ["tick"])
        if not events_df.is_empty() and "tick" in events_df.columns:
            events_df = events_df.sort("tick")

        anchor_meta: dict[str, Any] | None = None
        anchor_df = None
        if anchor_horizons:
            source_ticks: set[int] = set()
            for ename in anchor_events:
                for frame in event_frames:
                    if "event_name" in frame.columns and "tick" in frame.columns:
                        rows = frame.filter(pl.col("event_name") == ename)["tick"].to_list()
                        source_ticks.update(int(t) for t in rows if t is not None)
            anchor_set = {t - h * anchor_tick_rate for t in source_ticks for h in anchor_horizons}
            if anchor_lookback_ticks:
                anchor_set |= {t - anchor_lookback_ticks for t in anchor_set}
            wanted = sorted(t for t in anchor_set if t >= 0)
            anchor_df = _to_polars(parser.parse_ticks(default_props, ticks=wanted)) if wanted else pl.DataFrame()
            anchor_df = _normalize_ticks(anchor_df, round_start_df if not round_start_df.is_empty() else None)
            if not anchor_df.is_empty() and "tick" in anchor_df.columns:
                anchor_df = anchor_df.sort(["tick", "player_id"] if "player_id" in anchor_df.columns else ["tick"])
            anchor_meta = {
                "horizons_s": sorted(set(anchor_horizons)), "tick_rate": anchor_tick_rate,
                "events": list(anchor_events), "requested_ticks": len(wanted),
                "lookback_ticks": anchor_lookback_ticks,
                "rows": int(anchor_df.height),
                "exported_ticks": int(anchor_df["tick"].n_unique()) if not anchor_df.is_empty() and "tick" in anchor_df.columns else 0,
                "note": "exact frames for event-anchored evaluation only; ticks.parquet is unchanged",
            }

        ticks_path = out_dir / "ticks.parquet"
        events_path = out_dir / "events.parquet"
        ticks_df.write_parquet(ticks_path)
        events_df.write_parquet(events_path)
        anchor_path = out_dir / "anchor_ticks.parquet"
        if anchor_df is not None:
            anchor_df.write_parquet(anchor_path)

        elapsed = time.perf_counter() - t0
        meta = {
            "demo": str(dem_path),
            "map_name": header.get("map_name"),
            "header": {k: str(v) for k, v in header.items() if k != "demo_file_stamp"},
            "tick_stride": tick_stride if tick_list is None else None,
            "tick_list_len": len(tick_list) if tick_list is not None else None,
            "tick_props": default_props,
            "event_names": default_events,
            "event_parse": event_parse,
            "ticks_rows": int(ticks_df.height),
            "events_rows": int(events_df.height),
            "tick_min": int(ticks_df["tick"].min()) if not ticks_df.is_empty() and "tick" in ticks_df.columns else None,
            "tick_max": int(ticks_df["tick"].max()) if not ticks_df.is_empty() and "tick" in ticks_df.columns else None,
            "elapsed_sec": round(elapsed, 3),
        }
        if anchor_meta is not None:
            meta["anchor_ticks"] = anchor_meta
        meta_path = out_dir / "parse_meta.json"
        meta_path.write_text(json.dumps(meta, indent=2), encoding="utf-8")

        paths = {"ticks": ticks_path, "events": events_path, "meta": meta_path}
        if anchor_df is not None:
            paths["anchor_ticks"] = anchor_path
        return paths
    finally:
        close = getattr(parser, "close", None)
        if callable(close):
            close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Parse CS2 GOTV .dem → parquet (demoparser2, no CS2 client)."
    )
    parser.add_argument("demo", type=Path, help="Path to .dem file")
    parser.add_argument(
        "-o",
        "--out-dir",
        type=Path,
        default=Path("data/derived"),
        help="Output directory for ticks.parquet / events.parquet",
    )
    parser.add_argument(
        "--tick-stride",
        type=int,
        default=1,
        help="Export every Nth tick (default 1=all). Use 8–16 for large demos.",
    )
    parser.add_argument(
        "--events",
        type=str,
        default=None,
        help="Comma-separated event names (default: deaths/bombs/rounds)",
    )
    parser.add_argument(
        "--anchor-horizons",
        type=str,
        default=None,
        help="Comma-separated seconds; also write anchor_ticks.parquet at death/hurt tick - H*rate",
    )
    parser.add_argument("--anchor-tick-rate", type=int, default=None, help="Required with --anchor-horizons")
    parser.add_argument("--anchor-lookback-ticks", type=int, default=0,
                        help="Also export anchor - N frames (causal motion window; default 0)")
    args = parser.parse_args(argv)
    anchor_horizons = (
        [int(h) for h in args.anchor_horizons.split(",") if h.strip()] if args.anchor_horizons else None
    )
    event_names = [e.strip() for e in args.events.split(",") if e.strip()] if args.events else None
    try:
        paths = parse_demo(
            args.demo,
            args.out_dir,
            tick_stride=args.tick_stride,
            event_names=event_names,
            anchor_horizons=anchor_horizons,
            anchor_tick_rate=args.anchor_tick_rate,
            anchor_lookback_ticks=args.anchor_lookback_ticks,
        )
    except DemoParseError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(f"Wrote {paths['ticks']}")
    print(f"Wrote {paths['events']}")
    if "meta" in paths:
        print(f"Wrote {paths['meta']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
