"""Opt-in bounded receding-horizon director, for proxy diagnostics only.

Each call commits one current camera choice. Input facts are explicit and
bounded; the causal Rule/GBDT engines are neither patched nor given labels.
This planner's objective is an experimental identity/story proxy, not a human
quality score. Compare horizons within the same scope and configuration.
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from math import gcd, isfinite
from numbers import Integral

import numpy as np

from agentob.engines.lookahead_input import EventObservation, FutureWindow


@dataclass(frozen=True, slots=True)
class PlanningFrame:
    tick: int
    round_id: int
    live_players: tuple[str, ...]
    baseline_target: str | None
    menu: tuple[str, ...]
    protected: bool = False
    round_start_tick: int | None = None

    def __post_init__(self):
        for name in ("tick", "round_id"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, Integral) or value < 0:
                raise ValueError(f"{name} must be a nonnegative integer")
        for name in ("live_players", "menu"):
            items = getattr(self, name)
            if not isinstance(items, tuple) or any(not isinstance(x, str) or not x for x in items):
                raise ValueError(f"{name} must contain immutable player identities")
            if len(items) != len(set(items)):
                raise ValueError(f"duplicate {name}")
        if self.baseline_target is not None and not isinstance(self.baseline_target, str):
            raise ValueError("invalid baseline target")
        if not isinstance(self.protected, bool):
            raise ValueError("protected must be bool")
        if self.round_start_tick is not None and (isinstance(self.round_start_tick, bool)
                or not isinstance(self.round_start_tick, Integral) or not 0 <= self.round_start_tick <= self.tick):
            raise ValueError("invalid round start tick")


@dataclass(frozen=True, slots=True)
class PlannerConfig:
    tick_rate: int = 64
    horizon_seconds: int = 0
    scope: str = "menu_protected"
    min_dwell_seconds: float = 2.0
    switch_cost: float = .35
    baseline_bonus: float = .60
    action_reward_per_second: float = 2.0
    death_peak_reward: float = 2.5
    action_search_seconds: float = 3.0
    action_lead_seconds: float = 1.5
    utility_reward_per_second: float = .4
    bomb_reward_per_second: float = .6

    def __post_init__(self):
        if isinstance(self.tick_rate, bool) or not isinstance(self.tick_rate, Integral) or self.tick_rate <= 0:
            raise ValueError("tick_rate must be a positive integer")
        if self.horizon_seconds not in (0, 5, 10, 30) or isinstance(self.horizon_seconds, bool):
            raise ValueError("horizon must be 0, 5, 10 or 30 seconds")
        if self.scope not in ("menu_protected", "live"):
            raise ValueError("unknown candidate scope")
        for name in ("min_dwell_seconds", "switch_cost", "baseline_bonus",
                     "action_reward_per_second", "death_peak_reward", "action_search_seconds",
                     "action_lead_seconds", "utility_reward_per_second", "bomb_reward_per_second"):
            x = getattr(self, name)
            if isinstance(x, bool) or not isfinite(x) or x < 0:
                raise ValueError(f"invalid {name}")


_UTILITY = frozenset({"flashbang", "smokegrenade", "hegrenade", "molotov", "incgrenade", "decoy"})


def _gunfire(event: EventObservation) -> bool:
    weapon = (event.weapon or "").removeprefix("weapon_")
    return event.kind == "weapon_fire" and bool(weapon) and weapon not in _UTILITY and weapon != "c4" and not weapon.startswith("knife")


class DelayedPlanner:
    """Independent camera history; future plans are recomputed, past isn't.

    Menus are causal Rule proposals at each supplied frame, evaluated with the
    reference's camera history. That fixed-menu diagnostic is explicitly
    different from newly generating events under the planner's own history.
    An important Rule proposal restricts a *new* switch in menu_protected scope;
    it cannot bypass actual camera dwell. Dead/invalid cameras may switch early.
    """

    def __init__(self, config: PlannerConfig):
        self.config = config
        self.current: str | None = None
        self.entered_tick: int | None = None
        self.round_id: int | None = None
        self.last_tick: int | None = None

    def _rewards(self, frames, facts, names, cutoff):
        c = self.config
        positions = {p: i for i, p in enumerate(names)}
        n = len(frames)
        starts = np.array([f.tick for f in frames], dtype=np.int64)
        ends = np.array([f.tick for f in frames[1:]] + [cutoff], dtype=np.int64)
        # Current-only H=0 gets no fabricated future interval. The causal bonus
        # still lets that arm follow Rule proposals after the dwell floor.
        rewards = np.zeros((n, len(names)), dtype=float)
        for i, f in enumerate(frames):
            if f.baseline_target in positions:
                rewards[i, positions[f.baseline_target]] += c.baseline_bonus

        def add_interval(players, lo, hi, per_second):
            overlap = np.maximum(0, np.minimum(ends, hi) - np.maximum(starts, lo)) / c.tick_rate
            for player in dict.fromkeys(players):
                if player in positions:
                    rewards[:, positions[player]] += overlap * per_second

        for e in facts:
            if e.kind == "player_death" and e.tick > frames[0].tick:
                party = tuple(p for p in (e.actor, e.other) if p is not None)
                earlier = [x.tick for x in facts if e.tick - int(c.action_search_seconds*c.tick_rate) <= x.tick <= e.tick
                           and ((x.kind == "player_hurt" and (x.actor in party or x.other in party))
                                or (_gunfire(x) and x.actor in party))]
                action_start = min(earlier, default=e.tick)
                add_interval(party, action_start - int(c.action_lead_seconds*c.tick_rate), e.tick,
                             c.action_reward_per_second)
                # Award at the last decision strictly *before* death, never
                # a death-tick reaction. Both duel participants have equal value.
                peak_i = int(np.searchsorted(starts, e.tick, side="left")) - 1
                if peak_i >= 0:
                    for player in dict.fromkeys(party):
                        if player in positions:
                            rewards[peak_i, positions[player]] += c.death_peak_reward
                # A helper's preparation is supported only when this death and
                # its assist relation are inside this authorized window.
                if e.assister and e.assister in positions:
                    utilities = [x for x in facts if x.actor == e.assister
                                 and e.tick - int(5*c.tick_rate) <= x.tick < e.tick
                                 and x.kind in {"weapon_fire", "grenade_throw"}
                                 and (x.weapon or "").removeprefix("weapon_") in _UTILITY]
                    for x in utilities:
                        add_interval((e.assister,), x.tick-c.tick_rate, x.tick,
                                     c.utility_reward_per_second)
            elif e.kind == "player_hurt":
                add_interval((e.actor, e.other), e.tick-c.tick_rate//2, e.tick+c.tick_rate//2,
                             min(.5, float(e.damage or 0)/100))
            elif e.kind in {"weapon_fire", "grenade_throw"} and (e.weapon or "").removeprefix("weapon_") in _UTILITY:
                add_interval((e.actor,), e.tick-c.tick_rate, e.tick,
                             c.utility_reward_per_second)
            elif e.kind.startswith("bomb_"):
                add_interval((e.actor,), e.tick-c.tick_rate, e.tick+c.tick_rate,
                             c.bomb_reward_per_second)
        # Already-observed contact supports a present preference in H=0 too;
        # it cannot turn a known death into an advance arrival.
        for e in facts:
            if frames[0].tick-c.tick_rate <= e.tick <= frames[0].tick and (e.kind == "player_hurt" or _gunfire(e)):
                for p in dict.fromkeys((e.actor, e.other)):
                    if p in positions:
                        rewards[0, positions[p]] += .1
        return rewards

    def decide(self, frame: PlanningFrame, future_frames: Sequence[PlanningFrame],
               window: FutureWindow, observed_events: Sequence[EventObservation] = ()) -> dict:
        c = self.config
        if window.publish_tick != frame.tick or window.requested_horizon_ticks != c.horizon_seconds*c.tick_rate:
            raise ValueError("window does not match this planner's publish clock and horizon")
        if self.last_tick is not None and frame.tick <= self.last_tick:
            raise ValueError("committed history cannot be replayed or rewritten; create a fresh planner")
        if any(not isinstance(e, EventObservation) or e.tick > frame.tick for e in observed_events):
            raise ValueError("observed events contain future facts")
        frames = [frame]
        for f in future_frames:
            if f.tick == frame.tick:
                if f != frame:
                    raise ValueError("conflicting current planning frame")
                continue
            if f.tick <= frames[-1].tick or f.tick > window.cutoff_tick or f.round_id != frame.round_id:
                raise ValueError("future frame is unordered, outside the window, or crosses rounds")
            frames.append(f)
        # Future raw facts in the next round cannot motivate the current shot.
        boundary = next((e.tick + (1 if e.kind == "round_end" else 0)
                         for e in window.events if e.kind in {"round_end", "round_start"}), window.cutoff_tick + 1)
        frames = [f for f in frames if f.tick < boundary or f.tick == frame.tick]
        planning_cutoff = max(frame.tick, min(window.cutoff_tick, boundary-1))
        new_round = self.round_id != frame.round_id
        markers = [e.tick + (1 if e.kind == "round_end" else 0)
                   for e in observed_events if e.kind in {"round_start", "round_end"}]
        past_start = frame.round_start_tick
        if past_start is None:
            # With no trustworthy round start, first/new-round input is
            # deliberately conservative rather than importing unknown history.
            past_start = max(markers) if markers else (frame.tick if new_round else 0)
        facts = tuple(sorted((*(e for e in observed_events if e.tick >= past_start),
                              *(e for e in window.events if e.tick < boundary)), key=lambda e:e.tick))
        if self.round_id != frame.round_id:
            self.current = None
            self.entered_tick = None
        prior = self.current
        floor = int(round(c.min_dwell_seconds*c.tick_rate))
        # The roster comes only from bounded frames; caller order is stable and
        # is used after KEEP/Rule ties, never alphabetical player names.
        names = tuple(dict.fromkeys(p for f in frames for p in f.live_players))
        if prior is not None and prior not in names:
            names += (prior,)
        max_support = max([frame.tick, *(f.tick for f in frames), *(e.tick for e in facts)])
        audit = {"horizon_seconds": c.horizon_seconds, "scope": c.scope,
                 "authorized_cutoff_tick": window.cutoff_tick, "planning_cutoff_tick": planning_cutoff,
                 "max_support_tick": max_support, "max_event_support_tick": window.max_support_tick,
                 "planning_frames": len(frames), "future_event_count": len(window.events),
                 "objective": "bounded_identity_story_proxy_v1", "human_quality_verified": False}
        if not frame.live_players:
            target = None
            desired = None
            blocker = "no_live_players"
        else:
            quantum = gcd(floor, c.tick_rate//2) or 1
            for a, b in zip(frames, frames[1:]):
                quantum = gcd(quantum, b.tick-a.tick)
            quantum = max(1, quantum)
            age_ticks = list(range(0, floor, quantum)) + [floor]
            age_count = len(age_ticks)
            pos = {p:i for i,p in enumerate(names)}
            rewards = self._rewards(frames, facts, names, planning_cutoff)
            value_next = np.zeros((len(names), age_count))
            first_values = None
            first_keep = None
            for i in range(len(frames)-1, -1, -1):
                f = frames[i]
                dt = frames[i+1].tick-f.tick if i+1 < len(frames) else 0
                after_keep = np.array([min(floor, a+dt)//quantum for a in age_ticks], dtype=int)
                after_keep = np.minimum(after_keep, age_count-1)
                after_switch = min(floor, dt)//quantum
                alive = np.array([p in f.live_players for p in names])
                allowed = alive.copy()
                if c.scope == "menu_protected":
                    allowed &= np.array([p in f.menu or p == f.baseline_target for p in names])
                    if f.protected and f.baseline_target in f.live_players:
                        allowed &= np.array([p == f.baseline_target for p in names])
                # For invalid/dead camera recovery only, avoid an empty menu
                # stranding the picture. Normal cameras may KEEP outside menu.
                raw_switch = rewards[i] + value_next[:, after_switch] - c.switch_cost
                switch = raw_switch.copy()
                switch[~allowed] = -np.inf
                switch_by_current = np.broadcast_to(switch, (len(names), len(names))).copy()
                if not np.any(allowed):
                    # Only dead/invalid camera rows may recover outside an
                    # empty menu. Live camera rows retain their KEEP option.
                    switch_by_current[~alive,:] = np.where(alive, raw_switch, -np.inf)
                np.fill_diagonal(switch_by_current, -np.inf)
                best_switch = switch_by_current.max(axis=1)
                keep = rewards[i,:,None] + value_next[:,after_keep]
                keep[~alive,:] = -np.inf
                can_switch = np.array(age_ticks) >= floor
                values = np.maximum(keep, np.where(can_switch[None,:] | ~alive[:,None], best_switch[:,None], -np.inf))
                if i == 0:
                    first_values = rewards[i]+value_next[:,after_switch]
                    first_allowed = allowed
                    if not np.any(allowed) and prior not in f.live_players:
                        first_allowed = alive
                    first_values[~first_allowed] = -np.inf
                    first_keep = keep
                value_next = values
            def best(values):
                m = float(np.max(values))
                ties = [p for p in names if np.isclose(values[pos[p]], m, atol=1e-10, rtol=0)]
                return next((p for p in (prior, frame.baseline_target) if p in ties), ties[0])
            age = max(0, frame.tick-(self.entered_tick if self.entered_tick is not None else frame.tick))
            age_idx = min(age//quantum, age_count-1)
            desired = prior if not np.any(np.isfinite(first_values)) and prior in frame.live_players else best(first_values)
            blocker = None
            if prior is None or prior not in frame.live_players:
                target = desired
                blocker = "dead_or_invalid_camera" if prior is not None else None
            elif age < floor:
                target = prior
                blocker = "actual_camera_min_dwell" if desired != prior else None
            else:
                choices = first_values-c.switch_cost
                choices[pos[prior]] = first_keep[pos[prior],age_idx]
                target = best(choices)
                blocker = "keep_on_equal_or_lower_value" if target == prior and desired != prior else None
        changed = target != prior
        if changed:
            self.entered_tick = frame.tick
        self.current = target
        self.round_id = frame.round_id
        self.last_tick = frame.tick
        return {"tick": frame.tick, "t_sec": frame.tick/c.tick_rate, "round":frame.round_id,
                "engine": "bounded_delayed_director_v1", "action": "SWITCH" if changed else "KEEP",
                "target_player_id": target, "input_pov": prior, "desired_target": desired,
                "reason_codes": ["bounded_window_plan"], "winning_unit": "delayed_plan",
                "blocked_by": blocker, "candidates": [], "all_candidates": [],
                "meta": {"lookahead":audit, "actual_camera_age_ticks":0 if changed else frame.tick-(self.entered_tick if self.entered_tick is not None else frame.tick)}}
