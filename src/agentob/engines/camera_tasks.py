"""Opt-in camera tasks on the frozen verified-flash planner.

Tasks name mechanical process support, never human intent or visibility. The
control records tasks without changing a reward or committed camera choice.
Actual exposure history is causal; future event evidence stays in research logs.
"""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from numbers import Integral

import numpy as np

from agentob.engines.delayed_director import _gunfire
from agentob.engines.delayed_verified_handoff import VerifiedFlashHandoffPlanner


VERSION = "camera_task_v1"
RECIPES = frozenset({"control", "wait", "defense", "multiline", "combined"})


@dataclass(frozen=True, slots=True)
class ContextPlayer:
    player_id: str
    team: str
    alive: bool
    x: float
    y: float
    z: float

    def __post_init__(self):
        if not self.player_id or self.team not in {"T", "CT"} or not isinstance(self.alive, bool):
            raise ValueError("invalid context player")
        if any(isinstance(x, bool) or not isfinite(x) for x in (self.x, self.y, self.z)):
            raise ValueError("invalid position; coordinates do not establish visibility")


@dataclass(frozen=True, slots=True)
class TaskContext:
    tick: int
    round_id: int
    players: tuple[ContextPlayer, ...]

    def __post_init__(self):
        if any(isinstance(x, bool) or not isinstance(x, Integral) or x < 0
               for x in (self.tick, self.round_id)):
            raise ValueError("invalid context clock")
        if not isinstance(self.players, tuple) or any(not isinstance(p, ContextPlayer) for p in self.players):
            raise ValueError("context roster must be immutable")
        if len({p.player_id for p in self.players}) != len(self.players):
            raise ValueError("duplicate context identity")


def context_from_state(state):
    """Caller provides StateBuilder.at(P) with the same causal death overlay."""
    return TaskContext(state.tick, state.round, tuple(
        ContextPlayer(p.id, p.team, p.alive, p.x, p.y, p.z) for p in state.players))


def _evidence(event):
    return {"tick": event.tick, "kind": event.kind, "actor": event.actor,
            "other": event.other, "event_id": event.event_id}


def process_signals(facts, now, rate, floor):
    """Bounded raw-process proxy. No final winner or posthoc label input."""
    signals = []
    for event in facts:
        if event.kind == "player_death" and event.tick > now and event.actor and event.other:
            party = tuple(sorted({event.actor, event.other}))
            if len(party) != 2:
                continue
            earlier = [e for e in facts if event.tick-3*rate <= e.tick <= event.tick
                       and ((e.kind == "player_hurt" and {e.actor, e.other}.intersection(party))
                            or (_gunfire(e) and e.actor in party))]
            action_start = min((e.tick for e in earlier), default=event.tick)
            signals.append({"kind": "duel", "participants": party,
                "start_tick": max(0, action_start-int(1.5*rate)),
                "action_start_tick": action_start, "end_tick": event.tick,
                "max_support_tick": event.tick,
                "evidence": [_evidence(e) for e in (*earlier, event)]})
    hurt_groups = {}
    for event in facts:
        if event.kind == "player_hurt" and event.actor and event.other and event.actor != event.other:
            hurt_groups.setdefault(tuple(sorted((event.actor, event.other))), []).append(event)
    for party, events in hurt_groups.items():
        if any(s["participants"] == party for s in signals):
            continue
        if len(events) >= 2 and events[-1].tick > now and events[-1].tick-events[0].tick >= floor:
            signals.append({"kind": "duel", "participants": party,
                "start_tick": max(0, events[0].tick-int(1.5*rate)),
                "action_start_tick": events[0].tick, "end_tick": events[-1].tick,
                "max_support_tick": events[-1].tick, "evidence": [_evidence(e) for e in events]})
    for event in facts:
        if event.kind in {"bomb_planted", "bomb_defused", "bomb_exploded"} and event.actor and event.tick > now:
            signals.append({"kind": "bomb", "participants": (event.actor,),
                "start_tick": max(0, event.tick-floor), "action_start_tick": event.tick,
                "end_tick": event.tick, "max_support_tick": event.tick,
                "evidence": [_evidence(event)]})
    # Related overlapping duels form one process. This prevents a player's
    # multi-kill from receiving the continuity/background term repeatedly and
    # stops treating linked trades as independent simultaneous stories.
    merged = []
    for signal in signals:
        if signal["kind"] != "duel":
            merged.append(signal)
            continue
        combined = dict(signal)
        while True:
            related = [s for s in merged if s["kind"] == "duel"
                       and set(s["participants"]).intersection(combined["participants"])
                       and max(s["start_tick"], combined["start_tick"]) <= min(s["end_tick"], combined["end_tick"])]
            if not related:
                break
            for previous in related:
                merged.remove(previous)
                combined["participants"] = tuple(sorted(set(combined["participants"]) | set(previous["participants"])))
                combined["start_tick"] = min(combined["start_tick"], previous["start_tick"])
                combined["action_start_tick"] = min(combined["action_start_tick"], previous["action_start_tick"])
                combined["end_tick"] = max(combined["end_tick"], previous["end_tick"])
                combined["max_support_tick"] = max(combined["max_support_tick"], previous["max_support_tick"])
                combined["evidence"] = [*combined["evidence"], *previous["evidence"]]
        unique = {}
        for evidence in combined["evidence"]:
            unique[(evidence["tick"], evidence["kind"], evidence["actor"], evidence["other"], evidence["event_id"])] = evidence
        combined["evidence"] = sorted(unique.values(), key=lambda e: e["tick"])
        merged.append(combined)
    return merged


class CameraTaskPlanner(VerifiedFlashHandoffPlanner):
    # The parent resolves self.RECIPES while validating its own handoff recipe.
    # Keep that parent contract and name the independent task choices separately.
    TASK_RECIPES = RECIPES

    def __init__(self, config, *, recipe="control"):
        if recipe not in RECIPES:
            raise ValueError("unknown camera task recipe")
        super().__init__(config, recipe="handoff")
        self.task_recipe = recipe
        self.task = None
        self.exposures = []
        self._context = None
        self._history_for_call = []
        self._signals = []
        self._adjustments = []

    def _rewards(self, frames, facts, names, cutoff):
        rewards = super()._rewards(frames, facts, names, cutoff)
        c = self.config
        now = frames[0].tick
        floor = int(round(c.min_dwell_seconds*c.tick_rate))
        self._signals = process_signals(facts, now, c.tick_rate, floor)
        if self.task_recipe == "control" or c.horizon_seconds == 0:
            return rewards
        pos = {p: i for i, p in enumerate(names)}
        starts = np.array([f.tick for f in frames], dtype=np.int64)
        ends = np.array([f.tick for f in frames[1:]] + [cutoff], dtype=np.int64)
        current = self.current
        own = [s for s in self._signals if current in s["participants"] and s["end_tick"] > now]
        competing = [s for s in self._signals if current not in s["participants"]
                     and s["end_tick"]-max(now, s["start_tick"]) >= floor
                     and any(p in frames[0].live_players for p in s["participants"])]
        if self.task_recipe in {"wait", "combined"} and current in pos and not own and competing:
            # Withdraw only the inherited reference term for this camera, and
            # only while a coherent competing process remains within the window.
            changed = []
            for i, f in enumerate(frames):
                if f.baseline_target != current:
                    continue
                if any(s["start_tick"] <= f.tick < s["end_tick"] for s in competing):
                    rewards[i, pos[current]] -= c.baseline_bonus
                    changed.append(f.tick)
            if changed:
                self._adjustments.append({"kind": "wait_reference_released",
                    "players": [current], "planning_ticks": changed,
                    "max_support_tick": max(s["max_support_tick"] for s in competing),
                    "reason": "coherent_competing_process; current_process_support_unknown"})
        if self.task_recipe in {"defense", "combined"} and self._context is not None:
            teams = {p.player_id: p.team for p in self._context.players if p.alive}
            adjusted_ct = set()
            for s in self._signals:
                if s["kind"] != "duel" or s["action_start_tick"]-now < floor:
                    continue
                if {teams.get(p) for p in s["participants"]} != {"T", "CT"}:
                    continue
                defenders = [p for p in s["participants"] if teams[p] == "CT"]
                # Several CTs in a linked process have no unique background
                # subject. Keep that assignment unknown rather than name-sort.
                if len(defenders) != 1:
                    continue
                ct = defenders[0]
                if ct in adjusted_ct:
                    continue
                shown = sum(max(0, min(hi, now)-max(lo, now-10*c.tick_rate))
                            for lo, hi, player in self._history_for_call if player == ct)
                if shown >= floor:
                    continue
                hi = min(now+floor, s["action_start_tick"])
                overlap = np.maximum(0, np.minimum(ends, hi)-np.maximum(starts, now))/c.tick_rate
                rewards[:, pos[ct]] += overlap*.8
                adjusted_ct.add(ct)
                self._adjustments.append({"kind": "defense_background_missing",
                    "players": [ct], "already_shown_ticks": shown,
                    "background_end_tick": hi, "max_support_tick": s["max_support_tick"],
                    "reason": "raw_cross_side_duel; CT_context_not_yet_shown; visibility_unknown"})
        if self.task_recipe in {"multiline", "combined"} and current in pos:
            for s in own:
                if s["kind"] != "duel" or not s["start_tick"] <= now < s["end_tick"]:
                    continue
                alternatives = [other for other in self._signals if other["kind"] == "duel"
                                and not set(s["participants"]).intersection(other["participants"])
                                and max(now, other["start_tick"]) < min(s["end_tick"], other["end_tick"])]
                if not alternatives:
                    continue
                overlap = np.maximum(0, np.minimum(ends, s["end_tick"])-np.maximum(starts, now))/c.tick_rate
                rewards[:, pos[current]] += overlap*.35
                self._adjustments.append({"kind": "unfinished_multiline_continuity",
                    "players": [current], "retained_participants": list(s["participants"]),
                    "competing_participants": [list(a["participants"]) for a in alternatives],
                    "max_support_tick": max(s["max_support_tick"], *(a["max_support_tick"] for a in alternatives)),
                    "reason": "current_process_unfinished; disjoint_competing_processes"})
        return rewards

    def decide(self, frame, future_frames, window, observed_events=(), *, context=None):
        if context is not None:
            if not isinstance(context, TaskContext) or context.tick != frame.tick or context.round_id != frame.round_id:
                raise ValueError("context must match current publish clock and round")
            if {p.player_id for p in context.players if p.alive} != set(frame.live_players):
                raise ValueError("context/current frame live roster mismatch")
        prior, old_task = self.current, self.task
        new_round = self.round_id != frame.round_id
        history = [] if new_round else list(self.exposures)
        if not new_round and self.last_tick is not None and prior is not None:
            history.append((self.last_tick, frame.tick, prior))
        history = [(lo, hi, p) for lo, hi, p in history if hi > frame.tick-10*self.config.tick_rate]
        self._context, self._history_for_call = context, history
        self._signals, self._adjustments = [], []
        row = super().decide(frame, future_frames, window, observed_events)
        self.exposures = history
        target = row["target_player_id"]
        signals = [s for s in self._signals if target in s["participants"] and s["end_tick"] > frame.tick]
        signal = min(signals, key=lambda s: (max(frame.tick, s["start_tick"]), s["end_tick"]), default=None)
        if signal is None:
            kind, participants, end, evidence = "reference_wait", [target] if target else [], None, []
            reason = "reference_or_guard_selection; expected_action_unknown"
        else:
            kind, participants, end, evidence = signal["kind"], list(signal["participants"]), signal["end_tick"], signal["evidence"]
            reason = "bounded_raw_process_support; intent_and_visibility_unknown"
        key = f"r{frame.round_id}:{kind}:" + ",".join(participants)
        same_task = bool(not new_round and old_task and old_task["task_id"] == key
                         and (old_task["expected_end_tick"] is None or old_task["expected_end_tick"] > frame.tick))
        entered = old_task["entered_tick"] if same_task else frame.tick
        maximum = max([frame.tick, *(e["tick"] for e in evidence)])
        self.task = {"task_id": key, "kind": kind, "participants": participants,
            "entered_tick": entered, "expected_end_tick": end, "reason": reason,
            "evidence": evidence, "max_support_tick": maximum,
            "status": "supported" if signal else "unknown"}
        if new_round or prior is None:
            transition, why = "enter", "round_or_initial_camera"
        elif prior not in frame.live_players:
            transition, why = "recover", "current_camera_not_live"
        elif old_task and old_task["expected_end_tick"] is not None and old_task["expected_end_tick"] <= frame.tick:
            transition, why = "complete", "prior_raw_process_completed; camera_may_continue"
        elif target == prior:
            transition, why = "continue", row.get("blocked_by") or ("same_task_supported" if signal else "waiting_quality_unknown")
        elif old_task and signal and set(old_task["participants"]).intersection(participants):
            transition, why = "handoff", "related_process_camera_changed"
        else:
            transition, why = "exit", "bounded_plan_selected_competing_process_or_reference"
        alternatives = [{k: s[k] for k in ("kind", "participants", "start_tick", "end_tick", "max_support_tick")}
                        for s in self._signals if target not in s["participants"]]
        audit_max = max([frame.tick, maximum, *(a["max_support_tick"] for a in self._adjustments),
                         *(a["max_support_tick"] for a in alternatives)])
        if audit_max > window.cutoff_tick:
            raise ValueError("task audit exceeded authorized information window")
        row["meta"]["camera_task"] = {"version": VERSION, "recipe": self.task_recipe,
            "task": self.task, "transition": {"kind": transition, "reason": why,
                "from_player": prior, "to_player": target},
            "adjustments": self._adjustments, "alternatives": alternatives,
            "context_available": context is not None, "max_support_tick": audit_max,
            "human_quality_verified": False, "exposure_history_causal": True}
        row["engine"] = VERSION + "_" + self.task_recipe
        row["reason_codes"].append("camera_task_" + self.task_recipe)
        return row
