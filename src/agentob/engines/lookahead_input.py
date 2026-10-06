"""Explicit, bounded future observations for delayed-directing experiments.

This interface is separate from the causal GameState. It exposes only supported
raw event fields, never a round summary or a derived prediction/label. Tick
arguments are nonnegative integers; an unavailable publish tick is an error.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from math import isfinite
from numbers import Integral, Real
from typing import Any


SUPPORTED_EVENT_KINDS = frozenset({
    "player_death", "player_hurt", "weapon_fire", "grenade_throw",
    "flashbang_detonate", "bomb_beginplant", "bomb_planted",
    "bomb_begindefuse", "bomb_defused", "bomb_exploded",
    "round_end", "round_start",
})


def _tick(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, Integral) or value < 0:
        raise ValueError(f"{name} must be a nonnegative integer tick")
    return int(value)


def _text(value: Any, field: str) -> str | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a string or None")
    return value


def _identity(row: Mapping[str, Any], prefix: str) -> str | None:
    name = _text(row.get(f"{prefix}_name"), f"{prefix}_name")
    if name is not None:
        return name
    steamid = row.get(f"{prefix}_steamid")
    if steamid is None or steamid == "":
        return None
    if isinstance(steamid, bool) or not isinstance(steamid, (str, Integral)):
        raise ValueError(f"{prefix}_steamid must be a string, integer or None")
    return str(steamid)


def _damage(value: Any) -> int | float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, Real):
        raise ValueError("dmg_health must be a finite nonnegative number or None")
    if not isfinite(value) or value < 0:
        raise ValueError("dmg_health must be a finite nonnegative number or None")
    return int(value) if isinstance(value, Integral) else float(value)


def _event_id(value: Any) -> str | int | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    if isinstance(value, Integral) and not isinstance(value, bool):
        return int(value)
    raise ValueError("event_id must be a string, integer or None")


@dataclass(frozen=True, slots=True)
class EventObservation:
    """A copied scalar observation: death/hurt actor attacks other (the user)."""

    tick: int
    kind: str
    actor: str | None = None
    other: str | None = None
    assister: str | None = None
    weapon: str | None = None
    damage: int | float | None = None
    event_id: str | int | None = None

    def __post_init__(self) -> None:
        _tick(self.tick, "event tick")
        if self.kind not in SUPPORTED_EVENT_KINDS:
            raise ValueError("unsupported event kind")
        for field in ("actor", "other", "assister", "weapon"):
            _text(getattr(self, field), field)
        _damage(self.damage)
        _event_id(self.event_id)


def normalize_event(row: Mapping[str, Any]) -> EventObservation | None:
    """Copy whitelisted raw fields; unsupported event types are omitted.

    demoparser2 uses user_name for the victim of death/hurt, and for the
    performer of fire/grenade/bomb actions. The normalized player_id column
    also names that user; it must never be mistaken for a killer. Identity
    fallback uses the corresponding raw steamid when a name is unavailable.
    """

    if not isinstance(row, Mapping):
        raise ValueError("event row must be a mapping")
    kind = row.get("event_name") or row.get("type")
    if not isinstance(kind, str):
        raise ValueError("event_name/type must identify an event kind")
    if kind not in SUPPORTED_EVENT_KINDS:
        return None
    if row.get("event_name") and row.get("type") and row["event_name"] != row["type"]:
        raise ValueError("conflicting event_name and type")
    tick = _tick(row.get("tick"), "event tick")
    actor = other = assister = weapon = damage = None
    if kind in {"player_death", "player_hurt"}:
        actor = _identity(row, "attacker")
        other = _identity(row, "user")
        weapon = _text(row.get("weapon"), "weapon")
        damage = _damage(row.get("dmg_health"))
        if kind == "player_death":
            assister = _identity(row, "assister")
    elif kind in {"weapon_fire", "grenade_throw", "flashbang_detonate"}:
        actor = _identity(row, "user")
        weapon = _text(row.get("weapon"), "weapon")
    elif kind.startswith("bomb_"):
        actor = _identity(row, "user")
    # Round boundaries have no actor/weapon/outcome summary exposed.
    return EventObservation(tick, kind, actor, other, assister, weapon, damage,
                            _event_id(row.get("event_id")))


@dataclass(frozen=True, slots=True)
class FutureWindow:
    publish_tick: int
    requested_horizon_ticks: int
    cutoff_tick: int
    events: tuple[EventObservation, ...]
    max_support_tick: int | None

    def __post_init__(self) -> None:
        _tick(self.publish_tick, "publish_tick")
        _tick(self.requested_horizon_ticks, "requested_horizon_ticks")
        _tick(self.cutoff_tick, "cutoff_tick")
        if not self.publish_tick <= self.cutoff_tick <= self.publish_tick + self.requested_horizon_ticks:
            raise ValueError("cutoff_tick exceeds the authorized future window")
        if not isinstance(self.events, tuple) or any(not isinstance(e, EventObservation) for e in self.events):
            raise ValueError("events must be an immutable tuple of EventObservation")
        if any(not self.publish_tick < e.tick <= self.cutoff_tick for e in self.events):
            raise ValueError("event lies outside the authorized future window")
        if any(a.tick > b.tick for a, b in zip(self.events, self.events[1:])):
            raise ValueError("events must be ordered by tick")
        expected_max = self.events[-1].tick if self.events else None
        if self.max_support_tick is not None:
            _tick(self.max_support_tick, "max_support_tick")
        if self.max_support_tick != expected_max:
            raise ValueError("max_support_tick must match the actual last event, or None")


class EventWindowSource:
    """Snapshot raw rows once; issue audited immutable windows on demand.

    Rows after data_end_tick are excluded. Equal-tick events keep source order.
    max_support_tick reports actual event support, not the requested horizon or
    invented availability. Unknown event kinds and unknown fields are omitted.
    """

    def __init__(self, rows: Iterable[Mapping[str, Any]], data_end_tick: int):
        self._data_end_tick = _tick(data_end_tick, "data_end_tick")
        observations = []
        for row in rows:
            event = normalize_event(row)
            if event is not None and event.tick <= self._data_end_tick:
                observations.append(event)
        self._events = tuple(sorted(observations, key=lambda event: event.tick))
        self._ticks = tuple(event.tick for event in self._events)

    @property
    def data_end_tick(self) -> int:
        return self._data_end_tick

    def window(
        self,
        publish_tick: int,
        horizon_ticks: int,
        available_until_tick: int | None = None,
    ) -> FutureWindow:
        publish = _tick(publish_tick, "publish_tick")
        horizon = _tick(horizon_ticks, "horizon_ticks")
        available = self._data_end_tick if available_until_tick is None else _tick(
            available_until_tick, "available_until_tick")
        if publish > self._data_end_tick:
            raise ValueError("publish_tick is beyond data_end_tick")
        if available < publish:
            raise ValueError("available_until_tick is before publish_tick")
        cutoff = min(publish + horizon, self._data_end_tick, available)
        events = self._events[bisect_right(self._ticks, publish):bisect_right(self._ticks, cutoff)]
        return FutureWindow(publish, horizon, cutoff, events,
                            events[-1].tick if events else None)

    def observed(self, publish_tick: int, lookback_ticks: int) -> tuple[EventObservation, ...]:
        """Return only already-observed events in [max(0, P-lookback), P]."""

        publish = _tick(publish_tick, "publish_tick")
        lookback = _tick(lookback_ticks, "lookback_ticks")
        if publish > self._data_end_tick:
            raise ValueError("publish_tick is beyond data_end_tick")
        start = max(0, publish - lookback)
        return self._events[bisect_left(self._ticks, start):bisect_right(self._ticks, publish)]
