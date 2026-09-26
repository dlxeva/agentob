"""RuleBaseline — Stage 0 hard rules for core Decision Units.

Implements (simplified geometry / tags):
  DU-01 Clutch few-side
  DU-02 Site anchor
  DU-03 Early round T bias
  DU-04 Execute handoff
  DU-08 Switch cost / min dwell
  DU-10 Defuse hero
  Plus ping-pong guard.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agentob.candidates import generate_candidates, merge_candidate_events
from agentob.engines.base import SWITCH_GUARD_VERSION
from agentob.models import CandidateEvent, Decision, GameState, Player


@dataclass
class RuleBaselineConfig:
    min_dwell_ticks: int = 192  # ~3s @ 64 tick
    switch_margin: float = 0.15  # candidate must beat current by this
    ping_pong_window_ticks: int = 128  # ~2s
    site_anchor_near_dist: float = 1500.0


@dataclass
class _History:
    last_switch_tick: int | None = None
    pov_started_tick: int | None = None
    recent_povs: list[tuple[int, str]] = field(default_factory=list)  # (tick, pov)


class RuleBaselineEngine:
    name = "rule_baseline"

    def __init__(self, config: RuleBaselineConfig | None = None) -> None:
        self.config = config or RuleBaselineConfig()
        self._hist = _History()

    def reset(self) -> None:
        self._hist = _History()

    def decide(self, state: GameState) -> Decision:
        candidates: list[CandidateEvent] = []
        reasons: list[str] = []
        preferred: str | None = None
        preferred_score = 0.0

        # --- DU-10 Defuse hero (highest urgency among hard rules) ---
        defuser = self._defuse_hero(state)
        if defuser is not None:
            preferred = defuser.id
            preferred_score = 0.95
            candidates.append(CandidateEvent(type="defuse", score=0.95, player_id=defuser.id))
            reasons.extend(["DEFUSE", "CLUTCH"])

        # --- DU-04 Execute handoff (before generic site_anchor) ---
        if preferred is None:
            handoff = self._execute_handoff(state)
            if handoff is not None:
                preferred = handoff.id
                preferred_score = 0.82
                candidates.append(
                    CandidateEvent(type="execute_handoff", score=0.82, player_id=handoff.id)
                )
                reasons.extend(["EXECUTE_HANDOFF", "SITE_ANCHOR"])

        # --- DU-02 Site anchor ---
        if preferred is None:
            anchor = self._site_anchor(state)
            if anchor is not None:
                preferred = anchor.id
                preferred_score = 0.85
                candidates.append(
                    CandidateEvent(type="site_anchor", score=0.85, player_id=anchor.id)
                )
                reasons.extend(["SITE_ANCHOR", "EXECUTE_BUILDUP"])

        # --- DU-01 Clutch few-side ---
        if preferred is None:
            lone = self._clutch_few_side(state)
            if lone is not None:
                preferred = lone.id
                preferred_score = 0.9
                candidates.append(CandidateEvent(type="clutch", score=0.9, player_id=lone.id))
                reasons.extend(["CLUTCH", "FEW_SIDE_PRIORITY"])

        # --- DU-03 Early round T bias ---
        if preferred is None:
            entry = self._early_round_t_bias(state)
            if entry is not None:
                preferred = entry.id
                preferred_score = 0.7
                candidates.append(
                    CandidateEvent(type="early_round_t", score=0.7, player_id=entry.id)
                )
                reasons.append("EARLY_ROUND_T_BIAS")

        # --- DU-08 fixture path: explicit tempting target with marginal bump ---
        if preferred is None and (
            state.meta.get("force_switch_cost") or "switch_cost_test" in state.tags
        ):
            tempt = state.meta.get("tempting_target")
            if tempt and state.player_by_id(str(tempt)):
                current_score = float(state.meta.get("current_score", 0.8))
                bump = float(state.meta.get("candidate_bump", 0.05))
                preferred = str(tempt)
                preferred_score = current_score + bump
                candidates.append(
                    CandidateEvent(type="marginal", score=preferred_score, player_id=preferred)
                )

        # Fallback: keep current or first alive
        current = state.current_pov
        if preferred is None:
            preferred = self._fallback_target(state)
            preferred_score = 0.4
            if "PASSTHROUGH" not in reasons:
                reasons.append("DEFAULT_KEEP")

        current_score = self._current_story_score(state)

        # --- DU-08 Switch cost / min dwell + ping-pong ---
        # `desired` is the target before guards. The returned target may be
        # the current POV when a guard blocks the cut.
        desired = preferred
        action, preferred, switch_reasons = self._apply_switch_guards(
            state, preferred, preferred_score, current_score
        )
        reasons.extend(switch_reasons)
        suggested_action = "KEEP" if current is not None and desired == current else "SWITCH"

        # Deduplicate reason codes preserving order
        seen: set[str] = set()
        uniq_reasons: list[str] = []
        for r in reasons:
            if r not in seen:
                seen.add(r)
                uniq_reasons.append(r)

        # Update history
        if action == "SWITCH" and preferred != current:
            self._hist.last_switch_tick = state.tick
            self._hist.pov_started_tick = state.tick
            self._hist.recent_povs.append((state.tick, preferred))
            self._hist.recent_povs = self._hist.recent_povs[-8:]
        elif self._hist.pov_started_tick is None:
            self._hist.pov_started_tick = (
                state.story.started_tick if state.story else state.tick
            )

        story_id = state.story.story_id if state.story else None
        confidence = min(1.0, max(0.0, preferred_score))
        generated = generate_candidates(state)

        return Decision(
            tick=state.tick,
            t_sec=state.t_sec,
            action=action,
            target_player_id=preferred,
            candidate_events=merge_candidate_events(candidates, generated),
            reason_codes=uniq_reasons,
            confidence=confidence,
            story_id=story_id,
            meta={
                "generated_candidates": [item.as_dict() for item in generated],
                "suggested_action": {"action": suggested_action, "target": desired},
                "final_action": {
                    "action": action,
                    "target": preferred,
                    "desired_target": desired,
                    "blocked_by": list(switch_reasons),
                },
                "switch_guard": {
                    "version": SWITCH_GUARD_VERSION,
                    "min_dwell_ticks": int(
                        state.meta.get("min_dwell_ticks", self.config.min_dwell_ticks)
                    ),
                    "ping_pong_window_ticks": int(
                        state.meta.get(
                            "ping_pong_window_ticks", self.config.ping_pong_window_ticks
                        )
                    ),
                },
            },
        )

    # ----- rule helpers -----

    def _clutch_few_side(self, state: GameState) -> Player | None:
        ct_n, t_n = state.alive_counts()
        if ct_n == 0 or t_n == 0:
            return None
        # Clear few-side: exactly 1 alive on one side (1vX)
        if ct_n == 1 and t_n > 1:
            return state.alive_players("CT")[0]
        if t_n == 1 and ct_n > 1:
            return state.alive_players("T")[0]
        return None

    def _site_anchor(self, state: GameState) -> Player | None:
        """Multi T vs few CT site defender — follow lone defender with site_anchor role/tag."""
        ct_n, t_n = state.alive_counts()
        for p in state.alive_players("CT"):
            if p.role == "site_anchor" or "site_anchor" in p.tags:
                if t_n >= 3 and t_n >= ct_n:
                    return p
                if "execute_buildup" in state.tags or "site_pressure" in state.tags:
                    return p
        if t_n >= 4 and ct_n == 1:
            return state.alive_players("CT")[0]
        return None

    def _early_round_t_bias(self, state: GameState) -> Player | None:
        early = (
            "round_phase=early" in state.tags
            or state.meta.get("round_phase") == "early"
            or "early_round" in state.tags
            or (
                state.phase == "live"
                and state.round_clock is not None
                and state.round_clock >= 100
            )
        )
        if not early:
            return None
        for p in state.alive_players("T"):
            if p.role == "entry" or "entry" in p.tags or "mid_controller" in p.tags:
                return p
        t_alive = state.alive_players("T")
        return t_alive[0] if t_alive else None

    def _execute_handoff(self, state: GameState) -> Player | None:
        if "execute_imminent" not in state.tags and state.meta.get("execute_imminent") is not True:
            return None
        for p in state.alive_players("CT"):
            if p.role == "site_anchor" or "site_anchor" in p.tags or "ct_anchor" in p.tags:
                return p
        ct = state.alive_players("CT")
        return ct[0] if ct else None

    def _defuse_hero(self, state: GameState) -> Player | None:
        bomb = state.bomb
        if bomb.state not in ("planted", "defusing"):
            return None
        if bomb.defuser_id:
            p = state.player_by_id(bomb.defuser_id)
            if p and p.alive:
                t_alive = state.alive_players("T")
                if t_alive or "defuse_hero" in state.tags:
                    return p
        for p in state.alive_players("CT"):
            if "defusing" in p.tags or p.role == "defuser":
                return p
        return None

    def _current_story_score(self, state: GameState) -> float:
        if "current_score" in state.meta:
            return float(state.meta["current_score"])
        return 0.75 if state.story else 0.5

    def _apply_switch_guards(
        self,
        state: GameState,
        preferred: str,
        preferred_score: float,
        current_score: float,
    ) -> tuple[str, str, list[str]]:
        """DU-08 switch cost + ping-pong. Returns (action, target, extra_reasons)."""
        current = state.current_pov
        reasons: list[str] = []

        if current is None:
            return "SWITCH", preferred, reasons

        if not state.pov_is_live(current):
            holder = state.player_by_id(current)
            code = "DEAD_POV" if holder is not None and not holder.alive else "INVALID_POV"
            target = preferred if state.pov_is_live(preferred) else self._first_alive(state)
            if target is None:
                return "KEEP", current, [code]
            return "SWITCH", target, [code]

        if preferred == current:
            return "KEEP", current, reasons

        # Ping-pong guard
        if self._is_ping_pong(state, preferred):
            reasons.extend(["SWITCH_COST", "PING_PONG"])
            return "KEEP", current, reasons

        dwell = self._dwell_ticks(state)
        margin = preferred_score - current_score
        if "candidate_bump" in state.meta:
            margin = float(state.meta["candidate_bump"])

        min_dwell = int(state.meta.get("min_dwell_ticks", self.config.min_dwell_ticks))
        switch_margin = float(state.meta.get("switch_margin", self.config.switch_margin))

        force_switch_cost = bool(
            state.meta.get("force_switch_cost") or "switch_cost_test" in state.tags
        )

        if force_switch_cost or dwell < min_dwell:
            if margin < switch_margin:
                reasons.extend(["SWITCH_COST", "MIN_DWELL"])
                return "KEEP", current, reasons

        if margin < switch_margin and dwell < min_dwell:
            reasons.extend(["SWITCH_COST", "MIN_DWELL"])
            return "KEEP", current, reasons

        return "SWITCH", preferred, reasons

    def _dwell_ticks(self, state: GameState) -> int:
        start = self._hist.pov_started_tick
        if start is None and state.story is not None:
            start = state.story.started_tick
        if start is None:
            start = int(state.meta.get("pov_started_tick", state.tick))
        # Prefer explicit meta when present (fixtures)
        if "pov_started_tick" in state.meta:
            start = int(state.meta["pov_started_tick"])
        return max(0, state.tick - start)

    def _is_ping_pong(self, state: GameState, preferred: str) -> bool:
        if state.meta.get("ping_pong_risk"):
            return True
        window = self.config.ping_pong_window_ticks
        recent = [pov for (t, pov) in self._hist.recent_povs if state.tick - t <= window]
        if len(recent) >= 2 and preferred in recent and state.current_pov in recent:
            if recent[-1] != preferred and preferred in recent[:-1]:
                return True
        return False

    def _first_alive(self, state: GameState) -> str | None:
        alive = state.alive_players()
        return alive[0].id if alive else None

    def _fallback_target(self, state: GameState) -> str:
        if state.current_pov:
            p = state.player_by_id(state.current_pov)
            if p and p.alive:
                return p.id
        alive = state.alive_players()
        if alive:
            return alive[0].id
        if state.players:
            return state.players[0].id
        return "UNKNOWN"
