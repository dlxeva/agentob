"""Independent process-expression objective probes; no frozen source changes.

Relations use only the validated facts supplied by the bounded parent. Their
support is an assist + nearby flash, not a visibility or intent annotation.
"""
from __future__ import annotations

import numpy as np

from agentob.engines.delayed_terminal_safe import TerminalSafeKnownDeathPlanner


class ProcessObjectivePlanner(TerminalSafeKnownDeathPlanner):
    RECIPES = frozenset({"control", "handoff", "evidence_prior"})

    def __init__(self, config, *, recipe="control"):
        if recipe not in self.RECIPES:
            raise ValueError("unknown process recipe")
        super().__init__(config)
        self.recipe = recipe
        self.process_audit = {}

    def _rewards(self, frames, facts, names, cutoff):
        rewards = super()._rewards(frames, facts, names, cutoff)
        audit = {"recipe": self.recipe, "chains": [], "reference_preferences_removed": [],
                 "human_quality_verified": False}
        self.process_audit = audit
        c = self.config
        if self.recipe == "control" or c.horizon_seconds == 0:
            return rewards
        positions = {p: i for i, p in enumerate(names)}
        starts = np.array([f.tick for f in frames], dtype=np.int64)
        ends = np.array([f.tick for f in frames[1:]] + [cutoff], dtype=np.int64)
        if self.recipe == "handoff":
            for death in facts:
                if (death.kind != "player_death" or death.tick <= frames[0].tick
                        or death.assister not in positions or death.actor not in positions
                        or death.actor == death.assister):
                    continue
                flashes = [e for e in facts if e.actor == death.assister
                           and e.kind in {"weapon_fire", "grenade_throw"}
                           and (e.weapon or "").removeprefix("weapon_") == "flashbang"
                           and death.tick - 5*c.tick_rate <= e.tick < death.tick]
                if not flashes:
                    continue
                flash = max(flashes, key=lambda e: e.tick)
                # Include the interval containing the raw throw tick on the
                # helper; the next published decision can hand off to actor.
                containing = np.flatnonzero((starts <= flash.tick) & (ends > flash.tick))
                handoff_tick = int(ends[containing[0]]) if len(containing) else flash.tick
                for player, lo, hi in ((death.assister, flash.tick-2*c.tick_rate, handoff_tick),
                                       (death.actor, handoff_tick, death.tick)):
                    overlap = np.maximum(0, np.minimum(ends, hi)-np.maximum(starts, lo))/c.tick_rate
                    rewards[:, positions[player]] += overlap*2.0
                audit["chains"].append({"helper": death.assister, "executor": death.actor,
                    "victim": death.other, "flash_tick": flash.tick, "death_tick": death.tick,
                    "handoff_tick": handoff_tick, "max_support_tick": death.tick,
                    "association": "authorized_raw_assist_plus_recent_flash_not_verified_intent"})
        else:
            activities = [e for e in facts if e.kind in {"grenade_throw", "player_hurt", "player_death"}
                          or e.kind.startswith("bomb_") or (e.kind == "weapon_fire"
                          and bool(e.weapon) and not e.weapon.removeprefix("weapon_").startswith("knife")
                          and e.weapon.removeprefix("weapon_") != "c4")]
            for i, frame in enumerate(frames):
                baseline = frame.baseline_target
                if baseline not in positions:
                    continue
                nearby = [e for e in activities if abs(e.tick-frame.tick) <= 2*c.tick_rate]
                supports = lambda e: tuple(p for p in (e.actor, e.other) if p in frame.live_players)
                if (nearby and any(supports(e) for e in nearby)
                        and not any(baseline in supports(e) for e in nearby)):
                    rewards[i, positions[baseline]] -= c.baseline_bonus
                    audit["reference_preferences_removed"].append({"tick": frame.tick,
                        "baseline": baseline, "max_support_tick": max(e.tick for e in nearby),
                        "competing_players": list(dict.fromkeys(p for e in nearby for p in supports(e)))})
        return rewards

    def decide(self, frame, future_frames, window, observed_events=()):
        self.process_audit = {"recipe": self.recipe, "chains": [], "reference_preferences_removed": [],
                              "human_quality_verified": False}
        row = super().decide(frame, future_frames, window, observed_events)
        row["meta"]["process_objective"] = self.process_audit
        row["reason_codes"].append("process_objective_" + self.recipe)
        return row
