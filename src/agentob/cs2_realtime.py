"""Opt-in single-step CS2 integration kernel, never an offline shot schedule.

The first clock adapter is explicitly manual/probe-only. Native CS2 clock and
command transport must be verified separately before continuous takeover.
"""
from __future__ import annotations

import copy
import math
from dataclasses import dataclass
from pathlib import Path
import time

import polars as pl

from agentob.engines.rule_baseline import RuleBaselineEngine
from agentob.state_builder import StateBuilder


class CausalDemoFeed:
    """Full tables stay in the feeder; even StateBuilder only sees the prefix."""

    def __init__(self, ticks: pl.DataFrame, events: pl.DataFrame, *, map_name="de_mirage",
                 maps=("de_mirage",)):
        if map_name not in maps:
            raise ValueError("This integration preparation only supports verified Mirage inputs")
        if ticks.is_empty() or "tick" not in ticks.columns:
            raise ValueError("Nonempty parsed ticks are required")
        self._ticks, self._events, self.map_name = ticks, events, map_name

    @classmethod
    def from_parquet(cls, directory: Path, *, maps=("de_mirage",)):
        """Mirage only by default. Offline benchmarks may pass other stream maps."""
        import json
        directory = Path(directory)
        meta = json.loads((directory / "parse_meta.json").read_text())
        map_name = meta.get("map_name") or meta.get("header", {}).get("map_name")
        if map_name not in maps:
            raise ValueError("Parsed map metadata must declare " + " or ".join(maps))
        evidence = meta.get("tick_rate_evidence", {})
        samples = evidence.get("samples", [])
        if meta.get("tick_rate") != 64 or len(samples) < 3:
            raise ValueError("Verified 64 tick/s parse clock evidence is required")
        values = sorted((row["tick"], row["game_time"]) for row in samples)
        for (a, ta), (b, tb) in zip(values, values[1:]):
            if b <= a or not math.isfinite(ta) or not math.isfinite(tb) or tb <= ta:
                raise ValueError("Invalid parse clock evidence")
            if abs((b - a) / (tb - ta) - 64) > .1:
                raise ValueError("Parse clock evidence does not support 64 tick/s")
        return cls(pl.read_parquet(directory / "ticks.parquet"),
                   pl.read_parquet(directory / "events.parquet"), map_name=map_name, maps=maps)

    def at(self, tick: int):
        if type(tick) is not int or tick < 0:
            raise ValueError("Clock tick must be a nonnegative integer")
        ticks = self._ticks.filter(pl.col("tick") <= tick)
        events = self._events
        if not events.is_empty():
            if "tick" not in events.columns:
                raise ValueError("Event ticks are required")
            events = events.filter(pl.col("tick") <= tick)
        if ticks.is_empty():
            raise ValueError("No released world samples at this tick")
        state = StateBuilder(ticks, events, map_name=self.map_name).at(tick)
        state.meta["release_cutoff_tick"] = tick
        return state


@dataclass(frozen=True)
class ProbeClock:
    tick: int
    session: str
    paused: bool = False
    jump: bool = False
    source: str = "manual_probe"

    def __post_init__(self):
        if type(self.tick) is not int or self.tick < 0:
            raise ValueError("Invalid demo tick")
        if not isinstance(self.session, str) or not self.session or len(self.session) > 64:
            raise ValueError("Explicit short session ID required")
        if type(self.paused) is not bool or type(self.jump) is not bool:
            raise ValueError("Invalid pause/jump flags")
        if self.source not in {"manual_probe", "fixture", "console_pair", "cs2_hud"}:
            raise ValueError("Unsupported clock source")


class RealtimeDirector:
    """Policy history is committed only after an observed target confirmation."""

    def __init__(self, feed, *, engine_factory=RuleBaselineEngine, confirmation_timeout=8.0):
        self.feed, self.engine_factory = feed, engine_factory
        self.confirmation_timeout = confirmation_timeout
        self.engine = engine_factory()
        self.session = None
        self.last_tick = None
        self.last_observed = None
        self.pending = None

    def _reset(self, session):
        self.engine = self.engine_factory()
        self.session, self.last_tick, self.last_observed, self.pending = session, None, None, None

    def step(self, clock: ProbeClock, observed_steamid: str, *, observation_age: float,
             now: float | None = None):
        now = time.monotonic() if now is None else now
        reset = (clock.session != self.session or clock.jump or
                 self.last_tick is not None and clock.tick < self.last_tick)
        if reset:
            self._reset(clock.session)
        base = {"tick": clock.tick, "session": clock.session,
                "clock_source": clock.source, "mode": "windows_demo_probe" if clock.source in {"console_pair", "cs2_hud"} else "manual_single_step_probe",
                "automatic_takeover_verified": False, "session_reset": reset}
        if clock.paused:
            self.pending = None
            return {**base, "status": "paused"}
        if not isinstance(observation_age, (int, float)) or not 0 <= observation_age <= 3:
            self.pending = None
            self.engine = self.engine_factory()
            self.last_observed = None
            return {**base, "status": "stale_observation_hold"}
        state = self.feed.at(clock.tick)
        matching = [p for p in state.players if p.steamid == str(observed_steamid)]
        if len(matching) != 1:
            self.pending = None
            self.engine = self.engine_factory()
            self.last_observed = None
            return {**base, "status": "unmapped_observer_hold"}
        actual = matching[0].id
        state.current_pov = actual
        if self.pending:
            pending = self.pending
            target_alive = any(p.id == pending["target"] and p.alive for p in state.players)
            if not target_alive and actual != pending["target"]:
                # Target died before the camera got there: waiting for the
                # timeout would freeze the camera; drop it and re-decide next step.
                self.pending = None
                self.engine = self.engine_factory()
                self.last_observed, self.last_tick = actual, clock.tick
                return {**base, "status": "target_lost_reset", "requested_target": pending["target"]}
            if now - pending["sent_at"] > self.confirmation_timeout:
                self.pending = None
                self.engine = self.engine_factory()
                self.last_observed = actual
                return {**base, "status": "confirmation_timeout", "requested_target": pending["target"]}
            if actual == pending["target"]:
                self.engine = pending["engine"]
                # Confirm at this clock sample; never backdate actual entry to
                # the earlier model suggestion. Manual sampling is conservative.
                history = getattr(self.engine, "_hist", None)
                if history is not None and pending["switched"]:
                    history.last_tick = clock.tick
                    history.pov_started_tick = clock.tick
                    history.last_switch_tick = clock.tick
                    history.recent_povs = [(t, p) for t, p in history.recent_povs
                                           if t < pending["issued_tick"]]
                    history.recent_povs.append((clock.tick, actual))
                self.pending = None
                self.last_observed, self.last_tick = actual, clock.tick
                return {**base, "status": "confirmed_at_clock_sample", "actual_target": actual}
            if actual != self.last_observed:
                self.pending = None
                self.engine = self.engine_factory()
                self.last_observed, self.last_tick = actual, clock.tick
                return {**base, "status": "manual_takeover_reset", "actual_target": actual}
            return {**base, "status": "awaiting_confirmation", "requested_target": pending["target"]}
        if self.last_observed is not None and actual != self.last_observed:
            self.engine = self.engine_factory()
        if self.last_tick == clock.tick:
            return {**base, "status": "same_tick_hold"}
        candidate = copy.deepcopy(self.engine)
        decision = candidate.decide(state)
        targets = [p for p in state.players if p.id == decision.target_player_id and p.alive]
        if len(targets) != 1 or not targets[0].steamid:
            return {**base, "status": "invalid_target_hold"}
        self.last_tick, self.last_observed = clock.tick, actual
        if decision.target_player_id == actual:
            self.engine = candidate  # This camera is already observed.
            status = "keep_observed_camera"
        else:
            self.pending = {"engine": candidate, "target": decision.target_player_id,
                            "sent_at": now, "issued_tick": clock.tick, "switched": True}
            status = "proposal_requires_manual_execution"
        return {**base, "status": status, "decision": decision.model_dump(),
                "target_steamid": targets[0].steamid, "target_name": targets[0].name,
                "executed": decision.target_player_id == actual,
                "release_cutoff_tick": state.meta.get("release_cutoff_tick")}
