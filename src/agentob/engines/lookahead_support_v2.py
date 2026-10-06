"""Versioned raw flash-assist support with the frozen future-window contract."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from agentob.engines.lookahead_input import (
    EventObservation as BaseEventObservation,
    EventWindowSource as BaseEventWindowSource,
    FutureWindow,
    _tick,
    normalize_event as normalize_base_event,
)


OBSERVATION_VERSION = "raw_flash_assist_observation_v2"
BASE_INPUT_SOURCE_SHA256 = "4a098402d7758d8b6fadd0022c6cf128baec0870a8e3207e8a4cf3ce2c4a1de0"


@dataclass(frozen=True, slots=True)
class EventObservation(BaseEventObservation):
    """An immutable raw flag; missing and False remain distinct observations."""

    assistedflash: bool | None = None

    def __post_init__(self) -> None:
        BaseEventObservation.__post_init__(self)
        if self.assistedflash is not None and not isinstance(self.assistedflash, bool):
            raise ValueError("assistedflash must be a raw bool or None")
        if self.kind != "player_death" and self.assistedflash is not None:
            raise ValueError("assistedflash is supported only for raw player_death")


def normalize_event(row: Mapping[str, Any]) -> EventObservation | None:
    """Extend the frozen whitelist by only raw player_death.assistedflash."""

    base = normalize_base_event(row)
    if base is None:
        return None
    flag = row.get("assistedflash") if base.kind == "player_death" else None
    return EventObservation(base.tick, base.kind, base.actor, base.other, base.assister,
                            base.weapon, base.damage, base.event_id, flag)


class EventWindowSource(BaseEventWindowSource):
    """Snapshot v2 observations; window and observed boundaries are inherited."""

    def __init__(self, rows: Iterable[Mapping[str, Any]], data_end_tick: int):
        self._data_end_tick = _tick(data_end_tick, "data_end_tick")
        observations = []
        for row in rows:
            event = normalize_event(row)
            if event is not None and event.tick <= self._data_end_tick:
                observations.append(event)
        self._events = tuple(sorted(observations, key=lambda event: event.tick))
        self._ticks = tuple(event.tick for event in self._events)
