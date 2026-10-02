"""GameStateBuilder — causal tick cursor over parquet / in-memory frames.

Hard rule: at(T) may only expose ticks/events with tick <= T.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import polars as pl

from agentob.models import Bomb, EventRecord, GameState, Player, Score, Story


class CausalLeakError(AssertionError):
    """Raised when future (tick > T) data would be visible."""


class StateBuilder:
    """Build GameState snapshots from tick/event tables with causal filtering."""

    def __init__(
        self,
        ticks: pl.DataFrame | None = None,
        events: pl.DataFrame | None = None,
        *,
        map_name: str = "de_dust2",
        tick_rate: float = 64.0,
        lookback_ticks: int | None = None,
    ) -> None:
        self.ticks = ticks if ticks is not None else pl.DataFrame()
        self.events = events if events is not None else pl.DataFrame()
        self.map_name = map_name
        self.tick_rate = tick_rate
        # Opt-in (contact ranker only): alive positions at exactly frame - N
        # ticks in meta['lookback_positions']. None keeps meta unchanged.
        self.lookback_ticks = lookback_ticks
        self._assert_sorted()
        self._freeze_ends = self._collect_event_ticks("round_freeze_end")
        self._round_starts = self._collect_event_ticks("round_start")
        self._round_ends = self._collect_round_ends()
        self._round_end_ticks = self._collect_event_ticks("round_end")
        self._round_end_ticks = sorted(
            set(self._round_end_ticks) | set(self._collect_event_ticks("round_officially_ended"))
        )

    @classmethod
    def from_parquet(
        cls,
        ticks_path: str | Path,
        events_path: str | Path | None = None,
        **kwargs: Any,
    ) -> StateBuilder:
        ticks = pl.read_parquet(ticks_path)
        events = pl.read_parquet(events_path) if events_path else pl.DataFrame()
        # Prefer map_name from sibling parse_meta.json when not overridden
        if "map_name" not in kwargs:
            meta_path = Path(ticks_path).parent / "parse_meta.json"
            if meta_path.exists():
                import json

                try:
                    meta = json.loads(meta_path.read_text(encoding="utf-8"))
                    if meta.get("map_name"):
                        kwargs["map_name"] = meta["map_name"]
                except Exception:
                    pass
        return cls(ticks=ticks, events=events, **kwargs)

    @classmethod
    def from_frames(
        cls,
        ticks: list[dict[str, Any]] | pl.DataFrame,
        events: list[dict[str, Any]] | pl.DataFrame | None = None,
        **kwargs: Any,
    ) -> StateBuilder:
        # Scan every row for the schema. Real demo event tables mix many event
        # types; the first 100 rows can be all-null for a column (e.g. round_end
        # ``reason``), and polars' default inference then rejects later strings.
        tdf = ticks if isinstance(ticks, pl.DataFrame) else pl.DataFrame(ticks, infer_schema_length=None)
        edf = (
            events
            if isinstance(events, pl.DataFrame)
            else pl.DataFrame(events or [], infer_schema_length=None)
        )
        return cls(ticks=tdf, events=edf, **kwargs)

    def _assert_sorted(self) -> None:
        for name, df in (("ticks", self.ticks), ("events", self.events)):
            if df.is_empty() or "tick" not in df.columns:
                continue
            ticks = df["tick"].to_list()
            if ticks != sorted(ticks):
                # soft: we filter by <=T anyway; keep unsorted OK
                pass

    def _event_type_expr(self) -> pl.Expr | None:
        if self.events.is_empty():
            return None
        if "type" in self.events.columns:
            return pl.col("type")
        if "event_name" in self.events.columns:
            return pl.col("event_name")
        return None

    def _collect_event_ticks(self, event_type: str) -> list[int]:
        expr = self._event_type_expr()
        if expr is None or "tick" not in self.events.columns:
            return []
        df = self.events.filter(expr == event_type)
        if df.is_empty():
            return []
        return sorted(int(t) for t in df["tick"].to_list())

    def _collect_round_ends(self) -> list[dict[str, Any]]:
        expr = self._event_type_expr()
        if expr is None or "tick" not in self.events.columns:
            return []
        df = self.events.filter(expr == "round_end")
        if df.is_empty():
            return []
        return df.sort("tick").to_dicts()

    def at(self, tick: int, *, assert_causal: bool = True) -> GameState:
        """Return GameState at tick T using only rows with frame.tick <= T."""
        tick_rows, prev_rows = self._current_and_prev(tick)
        # Bomb needs full bomb-related history ≤ T; recent_events uses a short window.
        bomb_events = self._events_of_types_at_or_before(
            tick,
            {
                "bomb_planted",
                "bomb_defused",
                "bomb_exploded",
                "bomb_begindefuse",
            },
        )
        window = int(5 * self.tick_rate)
        recent_rows = self._events_at_or_before(tick, min_tick=tick - window)

        if assert_causal:
            self.assert_no_future(tick, tick_rows, bomb_events + recent_rows)

        players, is_defusing_known = self._players_from_ticks(tick_rows)
        recent = [
            EventRecord(
                tick=int(r["tick"]),
                type=str(r.get("type", r.get("event_name", "unknown"))),
                player_id=_event_player_id(r),
                extra=_event_extra(r),
            )
            for r in recent_rows
        ]

        epoch = self._bomb_epoch(tick)
        bomb_events = [e for e in bomb_events if int(e["tick"]) >= epoch]
        bomb = self._bomb_from_events(
            bomb_events,
            players,
            is_defusing_known=is_defusing_known,
        )
        t_sec = tick / self.tick_rate if self.tick_rate else 0.0

        round_num = self._round_at(tick, tick_rows)
        phase = "live"
        if not tick_rows.is_empty() and "phase" in tick_rows.columns:
            phase = str(tick_rows["phase"][-1])

        score = self._score_at(tick)
        tags: list[str] = []
        meta: dict[str, Any] = {}
        # Infer early-round phase from last freeze_end ≤ T (first ~20s)
        if self._freeze_ends:
            last_fe = max((t for t in self._freeze_ends if t <= tick), default=None)
            if last_fe is not None:
                since = tick - last_fe
                meta["since_freeze_end"] = since
                if since <= int(20 * self.tick_rate) and bomb.state == "carried":
                    tags.append("early_round")
                    meta["round_phase"] = "early"
        meta["tick_rate"] = self.tick_rate
        meta["prev_positions"] = _positions_from_rows(prev_rows)
        if self.lookback_ticks:
            meta.update(self._lookback_meta(tick_rows))

        return GameState(
            tick=tick,
            t_sec=t_sec,
            map=self.map_name,
            round=round_num,
            phase=phase,  # type: ignore[arg-type]
            players=players,
            recent_events=recent,
            bomb=bomb,
            score=score,
            current_pov=None,
            story=None,
            tags=tags,
            meta=meta,
        )

    def _lookback_meta(self, tick_rows: pl.DataFrame) -> dict[str, Any]:
        """Alive x/y/z at exactly (frame tick - lookback_ticks); causal (< T).

        The frame tick is the single tick shared by every current row; with
        mixed per-player ticks (or no exact lookback frame) the map is empty,
        so velocity features fall back to missing rather than a wrong window.
        """
        lookback = int(self.lookback_ticks or 0)
        out: dict[str, Any] = {"lookback_ticks": lookback, "lookback_positions": {}, "lookback_frame_tick": None}
        if tick_rows.is_empty() or "tick" not in tick_rows.columns:
            return out
        frame_ticks = set(int(t) for t in tick_rows["tick"].to_list())
        if len(frame_ticks) != 1:
            return out
        target = next(iter(frame_ticks)) - lookback
        out["lookback_frame_tick"] = target
        rows = self.ticks.filter(pl.col("tick") == target)
        positions: dict[str, list[float]] = {}
        for row in rows.to_dicts():
            if row.get("is_alive") is False or row.get("alive") is False:
                continue
            coords = [row.get(axis) if row.get(axis) is not None else row.get(axis.upper()) for axis in ("x", "y", "z")]
            if any(c is None for c in coords):
                continue
            pid = str(row.get("player_id") or row.get("name") or row.get("steamid") or "")
            if pid:
                positions[pid] = [float(c) for c in coords]
        out["lookback_positions"] = positions
        return out

    def _round_at(self, tick: int, tick_rows: pl.DataFrame) -> int:
        if not tick_rows.is_empty() and "round" in tick_rows.columns:
            val = tick_rows["round"][-1]
            if val is not None:
                return int(val)
        # Fallback: count round_end events with tick < T, +1
        n_ended = sum(1 for e in self._round_ends if int(e["tick"]) < tick)
        return max(1, n_ended + 1)

    def _score_at(self, tick: int) -> Score:
        ct = t = 0
        for e in self._round_ends:
            if int(e["tick"]) > tick:
                break
            winner = str(e.get("winner") or "").upper()
            if winner == "CT":
                ct += 1
            elif winner == "T":
                t += 1
        return Score(ct=ct, t=t)

    def _ticks_at_or_before(self, tick: int) -> pl.DataFrame:
        current, _prev = self._current_and_prev(tick)
        return current

    def _current_and_prev(self, tick: int) -> tuple[pl.DataFrame, pl.DataFrame]:
        """Latest row per player at or before T, and the sample strictly before it.

        The previous sample feeds closing speed. Both frames are ≤ T.
        """
        empty = pl.DataFrame()
        if self.ticks.is_empty() or "tick" not in self.ticks.columns:
            return empty, empty
        filtered = self.ticks.filter(pl.col("tick") <= tick)
        if filtered.is_empty():
            return filtered, filtered.clear()
        id_col = "player_id" if "player_id" in filtered.columns else (
            "steamid" if "steamid" in filtered.columns else (
                "name" if "name" in filtered.columns else None
            )
        )
        if id_col is None:
            latest_tick = filtered["tick"].max()
            current = filtered.filter(pl.col("tick") == latest_tick)
            earlier = filtered.filter(pl.col("tick") < latest_tick)
            if earlier.is_empty():
                return current, earlier
            prev_tick = earlier["tick"].max()
            return current, earlier.filter(pl.col("tick") == prev_tick)
        ranked = filtered.sort("tick").with_columns(
            pl.col("tick").rank(method="ordinal", descending=True).over(id_col).alias("_rn")
        )
        current = ranked.filter(pl.col("_rn") == 1).drop("_rn")
        prev = ranked.filter(pl.col("_rn") == 2).drop("_rn")
        return current, prev

    def _events_at_or_before(
        self, tick: int, *, min_tick: int | None = None
    ) -> list[dict[str, Any]]:
        if self.events.is_empty() or "tick" not in self.events.columns:
            return []
        filt = pl.col("tick") <= tick
        if min_tick is not None:
            filt = filt & (pl.col("tick") >= min_tick)
        filtered = self.events.filter(filt)
        return filtered.to_dicts()

    def _events_of_types_at_or_before(
        self, tick: int, types: set[str]
    ) -> list[dict[str, Any]]:
        expr = self._event_type_expr()
        if expr is None or "tick" not in self.events.columns:
            return []
        filtered = self.events.filter((pl.col("tick") <= tick) & expr.is_in(list(types)))
        return filtered.to_dicts()

    def assert_no_future(
        self,
        tick: int,
        tick_rows: pl.DataFrame,
        event_rows: list[dict[str, Any]],
    ) -> None:
        """Causal assertion helper — used by tests and callers."""
        if not tick_rows.is_empty() and "tick" in tick_rows.columns:
            mx = int(tick_rows["tick"].max())
            if mx > tick:
                raise CausalLeakError(f"tick frame {mx} > requested T={tick}")
        for e in event_rows:
            et = int(e["tick"])
            if et > tick:
                raise CausalLeakError(f"event tick {et} > requested T={tick}")

    @staticmethod
    def filter_events_causal(
        events: list[dict[str, Any]], tick: int
    ) -> list[dict[str, Any]]:
        """Public helper: drop any event with tick > T."""
        return [e for e in events if int(e["tick"]) <= tick]

    def _bomb_epoch(self, tick: int) -> int:
        """First tick whose bomb events belong to the round containing ``tick``.

        A plant in a previous round must not stay planted after the next
        ``round_start``. Between ``round_end`` and the next start, the ended
        round's bomb timeline is kept so a defuse/explode is still visible.
        """
        starts = [t for t in self._round_starts if t <= tick]
        ends = [t for t in self._round_end_ticks if t <= tick]
        epoch = max(starts) if starts else 0
        if ends and max(ends) >= epoch:
            last_end = max(ends)
            prior = [t for t in starts if t <= last_end]
            epoch = max(prior) if prior else 0
        return epoch

    def _players_from_ticks(self, tick_rows: pl.DataFrame) -> tuple[list[Player], bool]:
        if tick_rows.is_empty():
            return [], False
        players: list[Player] = []
        is_defusing_known = False
        for row in tick_rows.to_dicts():
            pid = str(
                row.get("player_id")
                or row.get("name")
                or row.get("steamid")
                or "P?"
            )
            team_raw = str(row.get("team") or row.get("team_name") or "CT").upper()
            team = "T" if team_raw in ("T", "TERRORIST", "TERRORISTS") else "CT"
            hp = float(row.get("hp") or row.get("health") or 0)
            alive = bool(row.get("alive", row.get("is_alive", hp > 0)))
            raw_defusing = row.get("is_defusing", None)
            if "is_defusing" in row and raw_defusing is not None:
                is_defusing_known = True
            is_defusing = _as_bool(raw_defusing) if raw_defusing is not None else False
            tags: list[str] = ["defusing"] if is_defusing else []
            players.append(
                Player(
                    id=pid,
                    steamid=str(row["steamid"]) if row.get("steamid") is not None else None,
                    name=row.get("name"),
                    team=team,  # type: ignore[arg-type]
                    alive=alive,
                    hp=hp,
                    armor=float(row.get("armor") or row.get("armor_value") or 0),
                    x=float(row.get("x") or row.get("X") or 0),
                    y=float(row.get("y") or row.get("Y") or 0),
                    z=float(row.get("z") or row.get("Z") or 0),
                    pitch=float(row.get("pitch") or 0),
                    yaw=float(row.get("yaw") or 0),
                    weapon=row.get("weapon") or row.get("active_weapon_name"),
                    has_defuser=bool(row.get("has_defuser") or False),
                    is_defusing=is_defusing,
                    flash_duration=float(row.get("flash_duration") or 0),
                    money=int(row.get("balance") or row.get("money") or 0),
                    tags=tags,
                )
            )
        # Stable order so first-alive heuristics are deterministic across ticks
        players.sort(key=lambda p: (p.team, p.id))
        return players, is_defusing_known

    def _bomb_from_events(
        self,
        event_rows: list[dict[str, Any]],
        players: list[Player],
        *,
        is_defusing_known: bool = False,
    ) -> Bomb:
        bomb = Bomb()
        for e in event_rows:
            etype = str(e.get("type") or e.get("event_name") or "")
            if etype == "bomb_planted":
                bomb.state = "planted"
                bomb.plant_tick = int(e["tick"])
                site = e.get("site")
                bomb.site = str(site) if site is not None else None
                bomb.carrier_id = _event_player_id(e)
                bomb.defuser_id = None  # new plant clears prior defuser
            elif etype == "bomb_defused":
                bomb.state = "defused"
                bomb.defuser_id = _event_player_id(e)
            elif etype == "bomb_exploded":
                bomb.state = "exploded"
                bomb.defuser_id = None
            elif etype == "bomb_begindefuse":
                bomb.state = "defusing"
                bomb.defuser_id = _event_player_id(e)
        if not is_defusing_known or bomb.state in ("defused", "exploded"):
            return bomb
        active = [p for p in players if p.is_defusing and p.alive]
        if active and bomb.state in ("planted", "defusing"):
            bomb.state = "defusing"
            bomb.defuser_id = active[0].id
        elif bomb.state == "defusing" and not active:
            # is_defusing fell back to false without bomb_defused: cancel.
            bomb.state = "planted"
            bomb.defuser_id = None
        return bomb


def _as_bool(val: Any) -> bool:
    if isinstance(val, str):
        return val.strip().lower() in {"1", "true", "yes"}
    return bool(val)


_EVENT_EXTRA_KEYS = (
    "attacker_name",
    "attacker_steamid",
    "user_name",
    "user_steamid",
    "weapon",
    "headshot",
    "hitgroup",
    "dmg_health",
    "dmg_armor",
    "distance",
    "thrusmoke",
    "penetrated",
    "noscope",
    "attackerblind",
)


def _positions_from_rows(frame: pl.DataFrame) -> dict[str, dict[str, float | int]]:
    if frame is None or frame.is_empty():
        return {}
    out: dict[str, dict[str, float | int]] = {}
    for row in frame.to_dicts():
        pid = str(row.get("player_id") or row.get("name") or row.get("steamid") or "")
        if not pid:
            continue
        out[pid] = {
            "x": float(row.get("x") or row.get("X") or 0),
            "y": float(row.get("y") or row.get("Y") or 0),
            "z": float(row.get("z") or row.get("Z") or 0),
            "tick": int(row["tick"]),
        }
    return out


def _event_extra(row: dict[str, Any]) -> dict[str, Any]:
    extra: dict[str, Any] = {}
    for key in _EVENT_EXTRA_KEYS:
        if key not in row or row[key] is None:
            continue
        val = row[key]
        if isinstance(val, float) and val != val:  # NaN
            continue
        extra[key] = val
    attacker = extra.get("attacker_name") or extra.get("attacker_steamid")
    if attacker is not None and "attacker_id" not in extra:
        extra["attacker_id"] = str(attacker)
    return extra


def _event_player_id(e: dict[str, Any]) -> str | None:
    for key in ("player_id", "user_name", "user_steamid", "attacker_name"):
        val = e.get(key)
        if val is not None and str(val) not in ("", "nan", "None"):
            return str(val)
    return None


def load_game_state_json(path: str | Path) -> GameState:
    """Load a Stage 0 fixture GameState from JSON."""
    import json

    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return GameState.model_validate(data)
