"""RuleBaseline — Stage 0 hard rules for core Decision Units.

Event order follows the editorial ladder: Global Clutch, in-progress defuse,
Engagement Lock, execute handoff, Local Anchor, approaching contact, then P1 early-round / mid-round initiative.
Soft guards (min dwell, ping-pong) may yield to a clear P0. Hard guards
(dead POV, invalid target, time travel) always apply.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from agentob.candidates import (
    DEFAULT_CANDIDATE_K,
    GeneratedCandidate,
    early_round_focus,
    engagement_lock_pov,
    generate_candidates,
    log_p0_soft_guard,
    merge_candidate_events,
    rank_contact_set,
    select_primary_event,
)
from agentob.engines.base import SWITCH_GUARD_VERSION
from agentob.models import Decision, GameState, Player


_ENGAGEMENT_BEATS = frozenset({"execute_handoff", "local_anchor", "plant", "approaching_contact"})


@dataclass
class RuleBaselineConfig:
    min_dwell_ticks: int = 192  # ~3s @ 64 tick
    switch_margin: float = 0.15  # candidate must beat current by this
    ping_pong_window_ticks: int = 128  # ~2s
    site_anchor_near_dist: float = 1500.0
    # Opt-in: units whose clear_p0 may NOT override soft guards (MIN_DWELL /
    # PING_PONG / SWITCH_COST). Empty frozenset = today's behaviour (any
    # clear_p0 may override). Rationale: soft P0 (story/plan units such as
    # local_anchor / execute_handoff) should stop overriding, while hard
    # events (global_clutch / defuse / plant) keep their bypass.
    p0_hardened_units: frozenset[str] = frozenset()


@dataclass
class _History:
    last_switch_tick: int | None = None
    pov_started_tick: int | None = None
    last_tick: int | None = None
    recent_povs: list[tuple[int, str]] = field(default_factory=list)  # (tick, pov)


@dataclass
class _Choice:
    player_id: str | None
    score: float
    reasons: list[str]
    unit: str | None
    clear_p0: bool
    p0: bool
    # v5 policy B (opt-in): a contact whose calibrated p >= margin tau may
    # override soft guards like a clear P0. Never touches hard guards.
    contact_override: bool = False


@dataclass
class _Guard:
    action: str
    target: str
    reasons: list[str]
    overridden: list[str]
    blocked_p0: list[str]


class RuleBaselineEngine:
    name = "rule_baseline"

    def __init__(self, config: RuleBaselineConfig | None = None) -> None:
        self.config = config or RuleBaselineConfig()
        self._hist = _History()

    def reset(self) -> None:
        self._hist = _History()

    def decide(self, state: GameState) -> Decision:
        generated = generate_candidates(state)
        # Rule ranks the contact set and still emits one primary. Jev
        # multi-event Choice is a later Tree B step; this meta is the set.
        contact_set = rank_contact_set(generated)
        choice = self._choose(state, generated)
        current = state.current_pov
        desired = choice.player_id or self._fallback_target(state)
        current_score = self._current_story_score(state)
        guard = self._apply_switch_guards(
            state,
            desired,
            choice.score,
            current_score,
            clear_p0=choice.clear_p0,
            p0_event=choice.unit if choice.p0 else None,
            contact_override=choice.contact_override,
        )
        hard_codes = {"TIME_TRAVEL", "DEAD_POV", "INVALID_POV", "INVALID_TARGET"}
        hard_stop = bool(hard_codes & set(guard.reasons)) and guard.target != desired
        reasons = list(guard.reasons) if hard_stop else [*choice.reasons, *guard.reasons]
        seen: set[str] = set()
        uniq_reasons: list[str] = []
        for reason in reasons:
            if reason not in seen:
                seen.add(reason)
                uniq_reasons.append(reason)

        if guard.action == "SWITCH" and guard.target != current:
            self._hist.last_switch_tick = state.tick
            self._hist.pov_started_tick = state.tick
            self._hist.recent_povs.append((state.tick, guard.target))
            self._hist.recent_povs = self._hist.recent_povs[-8:]
        elif self._hist.pov_started_tick is None:
            self._hist.pov_started_tick = state.story.started_tick if state.story else state.tick
        if self._hist.last_tick is None or state.tick > self._hist.last_tick:
            self._hist.last_tick = state.tick

        suggested_action = "KEEP" if current is not None and desired == current else "SWITCH"
        story_id = state.story.story_id if state.story else None
        confidence = min(1.0, max(0.0, choice.score if choice.player_id else 0.4))

        return Decision(
            tick=state.tick,
            t_sec=state.t_sec,
            action=guard.action,  # type: ignore[arg-type]
            target_player_id=guard.target,
            candidate_events=merge_candidate_events([], generated),
            reason_codes=uniq_reasons,
            confidence=confidence,
            story_id=story_id,
            meta={
                "generated_candidates": [item.as_dict() for item in generated],
                "suggested_action": {"action": suggested_action, "target": desired},
                "final_action": {
                    "action": guard.action,
                    "target": guard.target,
                    "desired_target": desired,
                    "blocked_by": list(guard.reasons),
                },
                "switch_guard": {
                    "version": SWITCH_GUARD_VERSION,
                    "min_dwell_ticks": int(state.meta.get("min_dwell_ticks", self.config.min_dwell_ticks)),
                    "ping_pong_window_ticks": int(
                        state.meta.get("ping_pong_window_ticks", self.config.ping_pong_window_ticks)
                    ),
                },
                "editorial": {
                    "winning_unit": choice.unit,
                    "clear_p0": choice.clear_p0,
                    "soft_overridden": list(guard.overridden),
                    "soft_blocked_p0": list(guard.blocked_p0),
                    # Top-K contact set. Selection above is still one primary
                    # event. ``jev_multi_event_choice`` stays false until Tree B
                    # ranks competing events instead of one event's POVs.
                    "candidate_event_set": [item.as_dict() for item in contact_set],
                    "candidate_set_k": int(state.meta.get("candidate_set_k", DEFAULT_CANDIDATE_K)),
                    "jev_multi_event_choice": False,
                    **(
                        {"contact_policy": dict(state.meta["contact_policy"]),
                         "contact_override": choice.contact_override}
                        if isinstance(state.meta.get("contact_policy"), dict)
                        else {}
                    ),
                },
            },
        )

    def _choose(self, state: GameState, generated: list[GeneratedCandidate]) -> _Choice:
        primary = select_primary_event(generated)
        engagement = engagement_lock_pov(state)
        if primary is not None and primary.decision_unit == "global_clutch":
            return _from_event(primary)
        if primary is not None and primary.decision_unit == "defuse":
            return _from_event(primary)
        if engagement and (
            primary is None
            or primary.decision_unit in _ENGAGEMENT_BEATS
            or primary.decision_unit in {"initiative", "early_round"}
        ):
            return _Choice(
                player_id=engagement,
                score=0.88,
                reasons=["ENGAGEMENT_LOCK", "TRADE_WINDOW"],
                unit="engagement_lock",
                clear_p0=True,
                p0=True,
            )
        if primary is not None and primary.decision_unit in _ENGAGEMENT_BEATS:
            return _from_event(primary)

        # Shared early_round candidate (entry prior, else tip) beats initiative.
        if primary is not None and primary.decision_unit == "early_round" and primary.player_id:
            return _from_event(primary)
        entry = early_round_focus(state)
        if entry is not None:
            return _Choice(
                player_id=entry.id,
                score=0.7,
                reasons=["EARLY_ROUND_T_BIAS"],
                unit="early_round",
                clear_p0=False,
                p0=False,
            )
        # Mid-round P1: tip of T push / bomb story when no closer P0 fired.
        if primary is not None and primary.decision_unit == "initiative" and primary.player_id:
            return _from_event(primary)
        if state.meta.get("force_switch_cost") or "switch_cost_test" in state.tags:
            tempt = state.meta.get("tempting_target")
            if tempt and state.player_by_id(str(tempt)):
                current_score = float(state.meta.get("current_score", 0.8))
                bump = float(state.meta.get("candidate_bump", 0.05))
                return _Choice(
                    player_id=str(tempt),
                    score=current_score + bump,
                    reasons=[],
                    unit=None,
                    clear_p0=False,
                    p0=False,
                )
        return _Choice(
            player_id=None,
            score=0.4,
            reasons=["DEFAULT_KEEP"],
            unit=None,
            clear_p0=False,
            p0=False,
        )

    def _early_round_t_bias(self, state: GameState) -> Player | None:
        """Deprecated path: shared ``early_round_focus`` (entry prior, else tip)."""
        return early_round_focus(state)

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
        *,
        clear_p0: bool,
        p0_event: str | None,
        contact_override: bool = False,
    ) -> _Guard:
        current = state.current_pov
        if current is not None and not state.pov_is_live(current):
            holder = state.player_by_id(current)
            code = "DEAD_POV" if holder is not None and not holder.alive else "INVALID_POV"
            target = preferred if state.pov_is_live(preferred) else self._first_alive(state)
            if target is None:
                return _Guard("KEEP", current, [code], [], [])
            return _Guard("SWITCH", target, [code], [], [])

        if (
            current is not None
            and self._hist.last_tick is not None
            and state.tick < self._hist.last_tick
            and state.pov_is_live(current)
        ):
            return _Guard("KEEP", current, ["TIME_TRAVEL"], [], [])

        if not state.pov_is_live(preferred):
            if current is not None and state.pov_is_live(current):
                return _Guard("KEEP", current, ["INVALID_TARGET"], [], [])
            fallback = self._first_alive(state)
            if fallback is None:
                return _Guard("KEEP", preferred, ["INVALID_TARGET"], [], [])
            return _Guard("SWITCH", fallback, ["INVALID_TARGET"], [], [])

        if current is None:
            return _Guard("SWITCH", preferred, [], [], [])
        if preferred == current:
            return _Guard("KEEP", current, [], [], [])

        would = self._soft_codes(state, preferred, preferred_score, current_score)
        # Opt-in hardening: a soft P0 unit in p0_hardened_units does NOT
        # override soft guards (falls through to SOFT_BLOCKED_P0). Empty set =
        # unchanged behaviour.
        hardened = p0_event is not None and p0_event in self.config.p0_hardened_units
        if clear_p0 and would and not hardened:
            log_p0_soft_guard(
                state,
                target=preferred,
                event=p0_event,
                overridden=would,
                blocked=[],
            )
            return _Guard("SWITCH", preferred, [], would, [])
        if contact_override and would:
            # Policy B: soft guards only (hard guards returned above).
            log_p0_soft_guard(
                state,
                target=preferred,
                event=p0_event,
                overridden=would,
                blocked=[],
            )
            return _Guard("SWITCH", preferred, ["CONTACT_P0_OVERRIDE"], would, [])
        if would and p0_event:
            log_p0_soft_guard(
                state,
                target=preferred,
                event=p0_event,
                overridden=[],
                blocked=would,
            )
            return _Guard("KEEP", current, [*would, "SOFT_BLOCKED_P0"], [], would)
        if would:
            return _Guard("KEEP", current, would, [], [])
        return _Guard("SWITCH", preferred, [], [], [])

    def _soft_codes(
        self,
        state: GameState,
        preferred: str,
        preferred_score: float,
        current_score: float,
    ) -> list[str]:
        codes: list[str] = []
        if self._is_ping_pong(state, preferred):
            codes.extend(["SWITCH_COST", "PING_PONG"])
        dwell = self._dwell_ticks(state)
        margin = preferred_score - current_score
        if "candidate_bump" in state.meta:
            margin = float(state.meta["candidate_bump"])
        min_dwell = int(state.meta.get("min_dwell_ticks", self.config.min_dwell_ticks))
        switch_margin = float(state.meta.get("switch_margin", self.config.switch_margin))
        force = bool(state.meta.get("force_switch_cost") or "switch_cost_test" in state.tags)
        dwell_block = False
        if force or dwell < min_dwell:
            if margin < switch_margin:
                dwell_block = True
        if margin < switch_margin and dwell < min_dwell:
            dwell_block = True
        if dwell_block:
            codes.extend(["SWITCH_COST", "MIN_DWELL"])
        return _dedupe_codes(codes)

    def _dwell_ticks(self, state: GameState) -> int:
        start = self._hist.pov_started_tick
        if start is None and state.story is not None:
            start = state.story.started_tick
        if start is None:
            start = int(state.meta.get("pov_started_tick", state.tick))
        if "pov_started_tick" in state.meta:
            start = int(state.meta["pov_started_tick"])
        return max(0, state.tick - start)

    def _is_ping_pong(self, state: GameState, preferred: str) -> bool:
        if state.meta.get("ping_pong_risk"):
            return True
        window = int(state.meta.get("ping_pong_window_ticks", self.config.ping_pong_window_ticks))
        recent = [pov for (tick, pov) in self._hist.recent_povs if state.tick - tick <= window]
        if len(recent) >= 2 and preferred in recent and state.current_pov in recent:
            if recent[-1] != preferred and preferred in recent[:-1]:
                return True
        return False

    def _first_alive(self, state: GameState) -> str | None:
        alive = state.alive_players()
        return alive[0].id if alive else None

    def _fallback_target(self, state: GameState) -> str:
        if state.current_pov:
            player = state.player_by_id(state.current_pov)
            if player and player.alive:
                return player.id
        alive = state.alive_players()
        if alive:
            return alive[0].id
        if state.players:
            return state.players[0].id
        return "UNKNOWN"


def _from_event(event: GeneratedCandidate) -> _Choice:
    reasons = list(event.extra.get("reason_codes") or [])
    if not reasons:
        reasons = [event.decision_unit.upper()]
    override = False
    tau = event.extra.get("contact_margin_tau")
    p_cal = event.extra.get("contact_rank_p_cal")
    if event.decision_unit == "approaching_contact" and tau is not None and p_cal is not None:
        override = float(p_cal) >= float(tau)
    return _Choice(
        player_id=event.player_id,
        score=event.score,
        reasons=[str(item) for item in reasons],
        unit=event.decision_unit,
        clear_p0=event.clear_p0,
        p0=str(event.priority or "").startswith("P0"),
        contact_override=override,
    )


def _dedupe_codes(codes: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for code in codes:
        if code in seen:
            continue
        seen.add(code)
        out.append(code)
    return out
