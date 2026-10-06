"""Opt-in candidate exclusion for a known death before minimum readable dwell.

The static decide method is based on frozen delayed_director.py. Rewards and
configuration remain shared with that planner; its source is never modified.
This is a readability hypothesis to measure, not verified viewing quality.
"""

from __future__ import annotations

from collections.abc import Sequence
from math import gcd

import numpy as np

from agentob.engines.delayed_director import DelayedPlanner, PlanningFrame
from agentob.engines.lookahead_input import EventObservation, FutureWindow


BASE_PLANNER_VERSION = "bounded_delayed_director_v1"
BASE_PLANNER_SOURCE_SHA256 = "e4b66bca81fe5ff95094245ee7eb64274822c3898ad69eb09120b9de7ec74d9b"


class KnownDeathDwellPlanner(DelayedPlanner):
    """Exclude only new shots known to end in death before actual dwell floor.

    A current live camera may always KEEP, including an imminently dying player.
    Initial/dead recovery uses the base planner's original permission set if
    no safe legal shot exists, and explicitly audits an unavoidable short shot.
    A future death never changes the current frame's alive roster.
    """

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
        boundary = next((e.tick + (1 if e.kind == "round_end" else 0)
                         for e in window.events if e.kind in {"round_end", "round_start"}), window.cutoff_tick + 1)
        frames = [f for f in frames if f.tick < boundary or f.tick == frame.tick]
        planning_cutoff = max(frame.tick, min(window.cutoff_tick, boundary-1))
        new_round = self.round_id != frame.round_id
        markers = [e.tick + (1 if e.kind == "round_end" else 0)
                   for e in observed_events if e.kind in {"round_start", "round_end"}]
        past_start = frame.round_start_tick
        if past_start is None:
            past_start = max(markers) if markers else (frame.tick if new_round else 0)
        facts = tuple(sorted((*(e for e in observed_events if e.tick >= past_start),
                              *(e for e in window.events if e.tick < boundary)), key=lambda e:e.tick))
        if self.round_id != frame.round_id:
            self.current = None
            self.entered_tick = None
        prior = self.current
        floor = int(round(c.min_dwell_seconds*c.tick_rate))
        names = tuple(dict.fromkeys(p for f in frames for p in f.live_players))
        if prior is not None and prior not in names:
            names += (prior,)
        # Only authorized future deaths in this round may exclude new shots.
        # `other` is the raw user/victim; actor is the killer, never the victim.
        known_deaths = {}
        for event in facts:
            if event.kind == "player_death" and event.other is not None and event.tick > frame.tick:
                known_deaths.setdefault(event.other, event)

        def unsafe_at(tick):
            return np.array([p in known_deaths and 0 < known_deaths[p].tick-tick < floor
                             for p in names], dtype=bool)

        def recovery_allowed(original_allowed, alive, unsafe):
            # Preserve menu/protection permissions whenever those exist.
            original = original_allowed if np.any(original_allowed) else alive
            safe = original & ~unsafe
            return safe if np.any(safe) else original

        max_support = max([frame.tick, *(f.tick for f in frames), *(e.tick for e in facts)])
        audit = {"horizon_seconds": c.horizon_seconds, "scope": c.scope,
                 "authorized_cutoff_tick": window.cutoff_tick, "planning_cutoff_tick": planning_cutoff,
                 "max_support_tick": max_support, "max_event_support_tick": window.max_support_tick,
                 "planning_frames": len(frames), "future_event_count": len(window.events),
                 "objective": "bounded_identity_story_proxy_v1", "human_quality_verified": False}
        readability = {
            "version": "known_death_dwell_v1", "base_planner_version": BASE_PLANNER_VERSION,
            "base_planner_source_sha256": BASE_PLANNER_SOURCE_SHA256,
            "floor_ticks": floor, "unavoidable_short_shot": False,
            "current_known_short_shot_candidates": [
                {"player_id": p, "death_tick": known_deaths[p].tick,
                 "remaining_ticks": known_deaths[p].tick-frame.tick,
                 "event_id": known_deaths[p].event_id}
                for p in frame.live_players
                if p in known_deaths and 0 < known_deaths[p].tick-frame.tick < floor],
            "keep_is_exempt": True,
        }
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
                unsafe = unsafe_at(f.tick)
                safe_allowed = allowed & ~unsafe
                raw_switch = rewards[i] + value_next[:, after_switch] - c.switch_cost
                switch = raw_switch.copy()
                switch[~safe_allowed] = -np.inf
                switch_by_current = np.broadcast_to(switch, (len(names), len(names))).copy()
                # This fallback is only for invalid/dead camera rows. KEEP
                # remains unchanged for every currently alive camera row.
                recovery = recovery_allowed(allowed, alive, unsafe)
                switch_by_current[~alive,:] = np.where(recovery, raw_switch, -np.inf)
                np.fill_diagonal(switch_by_current, -np.inf)
                best_switch = switch_by_current.max(axis=1)
                keep = rewards[i,:,None] + value_next[:,after_keep]
                keep[~alive,:] = -np.inf
                can_switch = np.array(age_ticks) >= floor
                values = np.maximum(keep, np.where(can_switch[None,:] | ~alive[:,None], best_switch[:,None], -np.inf))
                if i == 0:
                    first_values = rewards[i]+value_next[:,after_switch]
                    first_allowed = safe_allowed
                    if prior not in f.live_players:
                        first_allowed = recovery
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
        if changed and target in known_deaths and 0 < known_deaths[target].tick-frame.tick < floor:
            readability["unavoidable_short_shot"] = True
            readability["fallback_death_tick"] = known_deaths[target].tick
            readability["fallback_remaining_ticks"] = known_deaths[target].tick-frame.tick
            readability["fallback_reason"] = "no_safe_target_in_original_recovery_permissions"
        self.current = target
        self.round_id = frame.round_id
        self.last_tick = frame.tick
        return {"tick": frame.tick, "t_sec": frame.tick/c.tick_rate, "round":frame.round_id,
                "engine": "bounded_delayed_readability_v1", "action": "SWITCH" if changed else "KEEP",
                "target_player_id": target, "input_pov": prior, "desired_target": desired,
                "reason_codes": ["bounded_window_plan", "known_death_dwell_candidate_mask"], "winning_unit": "delayed_plan",
                "blocked_by": blocker, "candidates": [], "all_candidates": [],
                "meta": {"lookahead":audit, "known_death_dwell":readability,
                         "actual_camera_age_ticks":0 if changed else frame.tick-(self.entered_tick if self.entered_tick is not None else frame.tick)}}
