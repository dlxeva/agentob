"""Opt-in handoff objective requiring an explicit raw verified flash assist.

Only the extra process association is gated. Original utility, assist and duel
rewards remain intact, along with known-death dwell and terminal protections.
A raw flash-assist flag supports an association; it does not establish intent
or a successful visual expression for the audience.
"""

from __future__ import annotations

import numpy as np

from agentob.engines.delayed_terminal_safe import TerminalSafeKnownDeathPlanner


VERIFIED_HANDOFF_VERSION = "verified_flash_handoff_v1"
HANDOFF_FORMULA_SOURCE_SHA256 = "1238661622345df8da755acf38fcf428576a4e6a181234991bb5b2c0160e5ce6"
ASSOCIATION = "raw_verified_flash_assist_not_verified_intent"


class VerifiedFlashHandoffPlanner(TerminalSafeKnownDeathPlanner):
    RECIPES = frozenset({"control", "handoff"})

    def __init__(self, config, *, recipe="handoff"):
        if recipe not in self.RECIPES:
            raise ValueError("unknown verified handoff recipe; evidence_prior is unsupported")
        super().__init__(config)
        self.recipe = recipe
        self.process_audit = {}

    def _empty_audit(self):
        return {"recipe": self.recipe, "version": VERIFIED_HANDOFF_VERSION,
                "chains": [], "reference_preferences_removed": [],
                "association": ASSOCIATION, "requires_raw_assistedflash_true": True,
                "handoff_formula_source_sha256": HANDOFF_FORMULA_SOURCE_SHA256,
                "max_support_tick": None, "human_quality_verified": False}

    def _rewards(self, frames, facts, names, cutoff):
        # Never remove False/unknown assists before calling the frozen base:
        # its original utility and duel rewards are part of the common control.
        rewards = super()._rewards(frames, facts, names, cutoff)
        audit = self._empty_audit()
        self.process_audit = audit
        c = self.config
        if self.recipe == "control" or c.horizon_seconds == 0:
            return rewards
        positions = {player: i for i, player in enumerate(names)}
        starts = np.array([f.tick for f in frames], dtype=np.int64)
        ends = np.array([f.tick for f in frames[1:]] + [cutoff], dtype=np.int64)
        # Formula and magnitude match the frozen handoff recipe. The sole new
        # condition is explicit True, including no association for legacy facts.
        for death in facts:
            if (death.kind != "player_death" or death.tick <= frames[0].tick
                    or getattr(death, "assistedflash", None) is not True
                    or death.assister not in positions or death.actor not in positions
                    or death.actor == death.assister):
                continue
            flashes = [event for event in facts if event.actor == death.assister
                       and event.kind in {"weapon_fire", "grenade_throw"}
                       and (event.weapon or "").removeprefix("weapon_") == "flashbang"
                       and death.tick - 5*c.tick_rate <= event.tick < death.tick]
            if not flashes:
                continue
            flash = max(flashes, key=lambda event: event.tick)
            containing = np.flatnonzero((starts <= flash.tick) & (ends > flash.tick))
            handoff_tick = int(ends[containing[0]]) if len(containing) else flash.tick
            for player, lo, hi in ((death.assister, flash.tick-2*c.tick_rate, handoff_tick),
                                   (death.actor, handoff_tick, death.tick)):
                overlap = np.maximum(0, np.minimum(ends, hi)-np.maximum(starts, lo))/c.tick_rate
                rewards[:, positions[player]] += overlap*2.0
            audit["chains"].append({"helper": death.assister, "executor": death.actor,
                "victim": death.other, "flash_tick": flash.tick, "death_tick": death.tick,
                "handoff_tick": handoff_tick, "max_support_tick": death.tick,
                "assistedflash": True, "association": ASSOCIATION})
        audit["max_support_tick"] = max((chain["max_support_tick"] for chain in audit["chains"]), default=None)
        return rewards

    def decide(self, frame, future_frames, window, observed_events=()):
        self.process_audit = self._empty_audit()
        row = super().decide(frame, future_frames, window, observed_events)
        row["meta"]["process_objective"] = self.process_audit
        row["engine"] = VERIFIED_HANDOFF_VERSION
        row["reason_codes"].append("process_objective_verified_flash_" + self.recipe)
        return row
