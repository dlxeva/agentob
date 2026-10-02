"""JevEditorial — Tree B observer decisions on top of Tree A evidence.

TypeSafe answers every question in one request independently. Score and Noul
do not see the Choice result, so each question names its target:

* **Choice** — which event-bound POV best expresses the primary event
* **Score(X)** — expected viewing value over horizon H of following POV X
  (not kill-density alone)
* **Noul(Current→X)** — whether leaving the current POV for X covers the
  interruption

Code then composes KEEP/SWITCH. A close Choice (dual story) commits the camera
to one primary and parks the other on a watchlist with explicit upgrade
conditions. Later ticks do not alternate just because the two probabilities
swap inside that band.

``Decision.confidence`` is the Choice answer's own confidence. Spectator
scores, choice probabilities, rule guards, and the final action live in
separate ``meta`` fields.

The request body is a projection of Tree A at T. Analyst notes and any
timed note, evidence, summary, or event after T are not sent. ``meta``
records Jev's suggested action separately from the guard-allowed final action.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping

from agentob.candidates import (
    GeneratedCandidate,
    engagement_lock_pov,
    generate_candidates,
    global_clutch_player,
    log_p0_soft_guard,
    merge_candidate_events,
    merge_into_tree_a,
    select_primary_event,
)
from agentob.engines.base import SWITCH_GUARD_VERSION
from agentob.models import CandidateEvent, Decision, GameState, Player


DEFAULT_MODEL = "jev-1.13.0"
TICK_RATE = 64
Q_CHOICE = "B1_pov_choice"

KILL_EVENT_TYPES = frozenset({"player_death", "kill", "player_killed"})
GUNFIRE_EVENT_TYPES = KILL_EVENT_TYPES | frozenset({"weapon_fire", "player_hurt"})

DEFAULT_CHOICE_INSTRUCTIONS = (
    "You are a professional CS2 broadcast observer. "
    "Choice is among POV candidates bound to the current primary event "
    "(options are labeled with P0 or P1). "
    "Which POV best expresses that event so a viewer can see what matters and why? "
    "Do not rank players by who is most likely to get the next frag. "
    "Judge only who should be on camera. Do not decide whether to cut."
)
DEFAULT_SCORE_LEVELS = [
    "Low expected viewing value over the next horizon: the bound event is unlikely, or this POV cannot show why it happens",
    "Moderate expected viewing value: tension or a possible fight, and the cause is partly readable",
    "High expected viewing value: the event matters to the round and this POV can show the fight, a multi-kill, or why it happened. Not kill-density alone",
]

# Post-hoc commentary. Never copied into the TypeSafe state payload.
_NON_MODEL_KEYS = frozenset({
    "analyst",
    "analyst_notes",
    "post_hoc",
    "question_design",
    "absolute_demo_tick",
    "absolute_demo_tick_reason",
    "invalidated_smoke",
})


class JevEditorialError(RuntimeError):
    """Base error for the Jev editorial engine."""


class InstallError(JevEditorialError):
    """typesafe-sdk is not installed."""


class JevEditorialConfigError(JevEditorialError):
    """Missing API key, Tree A evidence, or a usable candidate set."""


@dataclass
class JevEditorialConfig:
    model: str = DEFAULT_MODEL
    dual_story_gap: float = 0.15
    line_overtake_margin: float = 0.15
    noul_switch_threshold: float = 0.45
    # P0 Choice may clear a lower interruption bar than speculative P1 switches.
    p0_noul_threshold: float = 0.28
    # Absolute junk floor only; live approaching_contact Scores often sit 0.3–0.9.
    score_switch_floor: float = 0.25
    # Dest must not lose to Current by more than this (relative Score gate).
    score_rel_margin: float = 0.0
    noul_dwell_override: float = 0.85
    min_dwell_ticks: int = 192  # ~3s @ 64 tick
    ping_pong_window_ticks: int = 128
    trade_window_ticks: int = 128
    story_recheck_ticks: int = 64


@dataclass
class _History:
    last_switch_tick: int | None = None
    pov_started_tick: int | None = None
    last_tick: int | None = None
    recent_povs: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class StoryMemory:
    """One camera, one story, plus the watchlist that could take over."""

    current_story: str
    pov: str
    why: str
    waiting_for: str
    alt_story: dict[str, Any] | None
    upgrade_conditions: list[dict[str, Any]]
    fail_conditions: list[dict[str, Any]]
    next_recheck: int
    started_tick: int
    committed: bool = True

    @property
    def alt_pov(self) -> str | None:
        if not self.alt_story:
            return None
        pov = self.alt_story.get("pov")
        return str(pov) if pov else None

    def as_dict(self) -> dict[str, Any]:
        return {
            "current_story": self.current_story,
            "pov": self.pov,
            "why": self.why,
            "waiting_for": self.waiting_for,
            "alt_story": self.alt_story,
            "upgrade_conditions": self.upgrade_conditions,
            "fail_conditions": self.fail_conditions,
            "next_recheck": self.next_recheck,
            "started_tick": self.started_tick,
            "committed": self.committed,
        }


@dataclass
class _Judgment:
    choice: str
    choice_confidence: float
    probabilities: dict[str, float]
    scores: dict[str, float]
    score_confidence: dict[str, float]
    nouls: dict[str, float]
    model: str


@dataclass
class _Editorial:
    desired: str
    editorial_pov: str
    alt_pov: str | None
    dual_story: bool
    basis: str
    clutch: bool
    top1: str
    top2: str | None
    gap: float
    upgrade_fired: str | None
    hold_story: bool
    engagement: bool = False
    clear_p0: bool = False
    p0: bool = False
    winning_unit: str | None = None
    story_conflict: bool = False
    soft_overridden: list[str] = field(default_factory=list)
    soft_blocked_p0: list[str] = field(default_factory=list)


@dataclass
class _Ask:
    payload: dict[str, Any]
    questions: dict[str, dict[str, Any]]
    choice_id: str
    score_ids: dict[str, str]
    noul_ids: dict[str, str]
    candidates: list[str]


class JevEditorialEngine:
    """DecisionEngine: explicit Tree B questions, then local KEEP/SWITCH."""

    name = "jev"

    def __init__(
        self,
        *,
        client: Any | None = None,
        config: JevEditorialConfig | None = None,
        api_key: str | None = None,
        model: str | None = None,
    ) -> None:
        self.config = config or JevEditorialConfig()
        if model is not None:
            self.config = replace(self.config, model=model)
        self._client = client
        self._owns_client = False
        self._api_key = api_key
        self._hist = _History()
        self._story: StoryMemory | None = None

    def reset(self) -> None:
        self._hist = _History()
        self._story = None

    def close(self) -> None:
        """Close a client this engine constructed. Injected clients are left open."""
        if self._owns_client and self._client is not None:
            closer = getattr(self._client, "close", None)
            if closer is not None:
                closer()
            self._client = None
            self._owns_client = False

    def decide(self, state: GameState) -> Decision:
        tree_a = project_model_tree_a(_require_tree_a(state), as_of_tick=state.tick)
        generated = generate_candidates(state)
        tree_a = merge_into_tree_a(tree_a, generated)
        template = _template_from_state(state)
        ask = _build_ask(state, tree_a, template, generated)
        response = self._client_or_create().system_one(
            ask.payload,
            ask.questions,
            model=self.config.model,
        )
        judgment = _parse_judgment(response, ask, self.config.model)
        editorial = self._compose(state, tree_a, judgment, generated, ask.candidates)
        action, target, rule_codes, model_blocks = self._apply_guards(state, editorial, judgment)
        self._remember_camera(state, action, target)
        if self._hist.last_tick is None or state.tick > self._hist.last_tick:
            self._hist.last_tick = state.tick
        self._remember_story(state, tree_a, editorial, action, target)

        reasons = ["JEV_CHOICE"]
        if editorial.dual_story:
            reasons.append("DUAL_STORY")
        if editorial.hold_story and action == "KEEP" and target == editorial.editorial_pov:
            reasons.append("STORY_HOLD")
        reasons.extend(rule_codes)
        reasons.extend(model_blocks)

        confidence = min(1.0, max(0.0, float(judgment.choice_confidence)))
        story_id = self._story.current_story if self._story and self._story.committed else None
        if state.story and story_id is None:
            story_id = state.story.story_id
        return Decision(
            tick=state.tick,
            t_sec=state.t_sec,
            action=action,
            target_player_id=target,
            candidate_events=_candidate_events(tree_a, judgment, generated),
            reason_codes=_uniq(reasons),
            confidence=confidence,
            story_id=story_id,
            engine=self.name,
            meta=_decision_meta(
                state,
                tree_a,
                judgment,
                editorial,
                action,
                target,
                rule_codes,
                model_blocks,
                self._story,
                generated,
                _switch_guard_log(state, self.config),
            ),
        )

    def _client_or_create(self) -> Any:
        if self._client is not None:
            return self._client
        key = self._resolved_api_key()
        if not key:
            raise JevEditorialConfigError(
                "TYPESAFE_API_KEY is not set. Export it for a live Jev call, "
                "or pass client= to JevEditorialEngine for tests. "
                "No network request was made."
            )
        try:
            from typesafe_sdk import TypeSafeClient
        except ImportError as exc:
            raise InstallError(
                "typesafe-sdk is not installed. Install with:\n"
                '  pip install "agentob[jev]"\n'
                "or: pip install typesafe-sdk"
            ) from exc
        self._client = TypeSafeClient(api_key=key, model=self.config.model)
        self._owns_client = True
        return self._client

    def _resolved_api_key(self) -> str | None:
        if self._api_key is not None:
            key = self._api_key.strip()
            return key or None
        key = os.environ.get("TYPESAFE_API_KEY", "").strip()
        return key or None

    def _compose(
        self,
        state: GameState,
        tree_a: Mapping[str, Any],
        judgment: _Judgment,
        generated: list[GeneratedCandidate],
        allowed: list[str],
    ) -> _Editorial:
        allowed_set = set(allowed)
        ranked_source = {
            player_id: prob
            for player_id, prob in judgment.probabilities.items()
            if player_id in allowed_set
        }
        if not ranked_source:
            ranked_source = dict(judgment.probabilities)
        ranked = sorted(ranked_source.items(), key=lambda kv: (-kv[1], kv[0]))
        if not ranked:
            raise JevEditorialError("Choice probabilities are empty.")
        top1, p1 = ranked[0]
        top2 = ranked[1][0] if len(ranked) > 1 else None
        p2 = ranked[1][1] if top2 is not None else 0.0
        gap = float(p1) - float(p2)
        gap_limit = _meta_float(state, "dual_story_gap", self.config.dual_story_gap)
        dual = top2 is not None and gap <= gap_limit + 1e-9

        memory = self._story
        if memory is not None and state.pov_is_live(memory.pov):
            editorial_pov, alt, basis, upgrade, hold = self._from_memory(
                state, tree_a, judgment, memory, top1, gap_limit, dual
            )
        else:
            editorial_pov, alt, basis, upgrade, hold = self._fresh(
                state, tree_a, top1, top2, dual
            )

        primary = select_primary_event(generated)
        engagement = engagement_lock_pov(state, window_ticks=self.config.trade_window_ticks)
        clutch_player = global_clutch_player(state)
        clutch_pov = clutch_player.id if clutch_player else None
        desired = editorial_pov
        clear = False
        p0 = False
        unit: str | None = None
        engagement_flag = False
        if clutch_pov:
            desired = clutch_pov
            clear = True
            p0 = True
            unit = "global_clutch"
        elif primary is not None and primary.decision_unit == "defuse" and primary.player_id:
            desired = primary.player_id
            clear = primary.clear_p0
            p0 = True
            unit = "defuse"
        elif engagement and _engagement_beats(primary):
            desired = engagement
            clear = True
            p0 = True
            unit = "engagement_lock"
            engagement_flag = True
        elif primary is not None and primary.player_id and (
            str(primary.priority).startswith("P0") or primary.decision_unit in {"initiative", "early_round"}
        ):
            options = {opt.player_id for opt in primary.pov_options}
            desired = top1 if top1 in options else primary.player_id
            clear = primary.clear_p0
            p0 = primary.priority.startswith("P0")
            unit = primary.decision_unit

        story_conflict = bool(hold and desired != editorial_pov)
        if story_conflict:
            hold = False
        return _Editorial(
            desired=desired,
            editorial_pov=editorial_pov,
            alt_pov=alt,
            dual_story=dual or basis == "story_hold" and memory is not None and memory.alt_pov is not None,
            basis=basis,
            clutch=clutch_pov is not None,
            top1=top1,
            top2=top2,
            gap=gap,
            upgrade_fired=upgrade,
            hold_story=hold,
            engagement=engagement_flag,
            clear_p0=clear,
            p0=p0,
            winning_unit=unit,
            story_conflict=story_conflict,
        )

    def _fresh(
        self,
        state: GameState,
        tree_a: Mapping[str, Any],
        top1: str,
        top2: str | None,
        dual: bool,
    ) -> tuple[str, str | None, str, str | None, bool]:
        if dual and top2 is not None:
            primary, basis = _shorter_contact(top1, top2, _contact_index(tree_a))
            alt = top2 if primary == top1 else top1
        else:
            primary, basis, alt = top1, "choice", None
        fired = _upgrade_reason(primary, alt, state, tree_a, self.config)
        if fired and alt is not None:
            return alt, primary, fired, fired, False
        return primary, alt, basis, None, False

    def _from_memory(
        self,
        state: GameState,
        tree_a: Mapping[str, Any],
        judgment: _Judgment,
        memory: StoryMemory,
        top1: str,
        gap_limit: float,
        dual: bool,
    ) -> tuple[str, str | None, str, str | None, bool]:
        del dual  # stickiness does not depend on this tick's band alone
        primary = memory.pov
        alt = memory.alt_pov
        fired = _upgrade_reason(primary, alt, state, tree_a, self.config)
        if fired and alt is not None:
            return alt, primary, fired, fired, False
        lead = judgment.probabilities.get(top1, 0.0) - judgment.probabilities.get(primary, 0.0)
        if top1 != primary and lead > gap_limit:
            return top1, primary, "choice_gap_breaks", "choice_gap_breaks", False
        return primary, alt, "story_hold", None, True

    def _apply_guards(
        self,
        state: GameState,
        editorial: _Editorial,
        judgment: _Judgment,
    ) -> tuple[str, str, list[str], list[str]]:
        """Hard guards, then soft guards. A clear P0 may override soft guards."""
        current = state.current_pov
        target = editorial.desired

        if current is not None and not state.pov_is_live(current):
            holder = state.player_by_id(current)
            code = "DEAD_POV" if holder is not None and not holder.alive else "INVALID_POV"
            if not state.pov_is_live(target):
                alive = state.alive_players()
                if alive:
                    target = alive[0].id
            return "SWITCH", target, [code], []

        if (
            current is not None
            and self._hist.last_tick is not None
            and state.tick < self._hist.last_tick
            and state.pov_is_live(current)
        ):
            return "KEEP", current, ["TIME_TRAVEL"], []

        if not state.pov_is_live(target):
            if current is not None and state.pov_is_live(current):
                return "KEEP", current, ["INVALID_TARGET"], []
            alive = state.alive_players()
            if alive:
                return "SWITCH", alive[0].id, ["INVALID_TARGET"], []
            return "KEEP", target, ["INVALID_TARGET"], []

        if current is None:
            return "SWITCH", target, [], []

        if target == current:
            extra: list[str] = []
            if editorial.clutch:
                extra.append("CLUTCH")
            if editorial.engagement:
                extra.extend(["ENGAGEMENT_LOCK", "TRADE_WINDOW"])
            return "KEEP", current, extra, []

        dest_score = float(judgment.scores.get(target, 0.0))
        dest_noul = float(judgment.nouls.get(target, 0.0))
        cur_score = judgment.scores.get(current)
        score_floor = _meta_float(state, "score_switch_floor", self.config.score_switch_floor)
        score_rel_margin = _meta_float(state, "score_rel_margin", self.config.score_rel_margin)
        noul_threshold = _meta_float(state, "noul_switch_threshold", self.config.noul_switch_threshold)
        if editorial.p0:
            p0_noul = _meta_float(state, "p0_noul_threshold", self.config.p0_noul_threshold)
            noul_threshold = min(noul_threshold, p0_noul)
            if cur_score is not None and dest_score > float(cur_score) + 1e-9:
                noul_threshold = min(noul_threshold, max(0.22, p0_noul - 0.06))
        dwell_override = _meta_float(state, "noul_dwell_override", self.config.noul_dwell_override)
        min_dwell = int(state.meta.get("min_dwell_ticks", self.config.min_dwell_ticks))
        soft: list[str] = []
        if self._is_ping_pong(state, target):
            soft.extend(["SWITCH_COST", "PING_PONG"])
        if editorial.story_conflict:
            soft.append("STORY_CONTINUITY")
        if self._dwell_ticks(state) < min_dwell and dest_noul < dwell_override:
            soft.extend(["SWITCH_COST", "MIN_DWELL"])
        soft = _uniq(soft)

        if editorial.clear_p0:
            if soft:
                editorial.soft_overridden = list(soft)
                log_p0_soft_guard(
                    state,
                    target=target,
                    event=editorial.winning_unit,
                    overridden=soft,
                    blocked=[],
                )
            return "SWITCH", target, _p0_switch_codes(editorial), []

        model_blocks: list[str] = []
        # Absolute floor rejects near-zero junk; relative gate blocks a worse POV.
        if dest_score < score_floor:
            model_blocks.append("JEV_SCORE")
        elif cur_score is not None and dest_score + 1e-9 < float(cur_score) - score_rel_margin:
            model_blocks.append("JEV_SCORE")
        if dest_noul < noul_threshold:
            model_blocks.append("JEV_NOUL")
        if soft and editorial.p0:
            editorial.soft_blocked_p0 = list(soft)
            log_p0_soft_guard(
                state,
                target=target,
                event=editorial.winning_unit,
                overridden=[],
                blocked=soft,
            )
            soft = [*soft, "SOFT_BLOCKED_P0"]
        if soft or model_blocks:
            return "KEEP", current, soft, model_blocks
        return "SWITCH", target, ["JEV_NOUL"], []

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
        recent = [pov for (t, pov) in self._hist.recent_povs if state.tick - t <= window]
        if len(recent) >= 2 and preferred in recent and state.current_pov in recent:
            if recent[-1] != preferred and preferred in recent[:-1]:
                return True
        return False

    def _remember_camera(self, state: GameState, action: str, target: str) -> None:
        current = state.current_pov
        if action == "SWITCH" and target != current:
            self._hist.last_switch_tick = state.tick
            self._hist.pov_started_tick = state.tick
            self._hist.recent_povs.append((state.tick, target))
            self._hist.recent_povs = self._hist.recent_povs[-8:]
        elif self._hist.pov_started_tick is None:
            self._hist.pov_started_tick = (
                state.story.started_tick if state.story else state.tick
            )

    def _remember_story(
        self,
        state: GameState,
        tree_a: Mapping[str, Any],
        editorial: _Editorial,
        action: str,
        target: str,
    ) -> None:
        """Commit only when the camera is actually on the chosen story."""
        if target != editorial.desired:
            return
        if action == "KEEP" and target != state.current_pov:
            return
        self._story = _make_story(state, tree_a, editorial, self.config, self._story)


def _make_story(
    state: GameState,
    tree_a: Mapping[str, Any],
    editorial: _Editorial,
    config: JevEditorialConfig,
    previous: StoryMemory | None,
) -> StoryMemory:
    pov = editorial.desired
    alt = editorial.editorial_pov if editorial.clutch and editorial.editorial_pov != pov else editorial.alt_pov
    if alt == pov:
        alt = editorial.alt_pov
    line = _player_lines(tree_a).get(pov)
    if editorial.clutch:
        story_id = f"clutch:{pov}"
        why = "clutch"
    elif line:
        story_id = f"line:{line}"
        why = editorial.basis
    else:
        story_id = f"pov:{pov}"
        why = editorial.basis
    alt_line = _player_lines(tree_a).get(alt) if alt else None
    alt_story = None
    if alt:
        alt_story = {
            "pov": alt,
            "line_id": alt_line,
            "story_id": f"line:{alt_line}" if alt_line else f"pov:{alt}",
        }
    upgrades = _upgrade_specs(pov, alt, config)
    fails = [item for item in upgrades if item["kind"] in {"primary_dead", "gunfire"}]
    if alt:
        waiting = (
            f"watchlist {alt}: switch only on line overtake, gunfire, "
            f"or a Choice lead beyond {config.dual_story_gap}"
        )
    else:
        waiting = "no alternate story"
    started = previous.started_tick if previous and previous.pov == pov else state.tick
    return StoryMemory(
        current_story=story_id,
        pov=pov,
        why=why,
        waiting_for=waiting,
        alt_story=alt_story,
        upgrade_conditions=upgrades,
        fail_conditions=fails,
        next_recheck=state.tick + config.story_recheck_ticks,
        started_tick=started,
        committed=True,
    )


def _upgrade_specs(primary: str, alt: str | None, config: JevEditorialConfig) -> list[dict[str, Any]]:
    specs = [{"kind": "primary_dead", "pov": primary}]
    if not alt:
        return specs
    return [
        {
            "kind": "line_overtake",
            "margin": config.line_overtake_margin,
            "primary": primary,
            "alt": alt,
        },
        {"kind": "gunfire", "alt": alt, "primary": primary},
        {
            "kind": "choice_gap_breaks",
            "margin": config.dual_story_gap,
            "primary": primary,
            "alt": alt,
        },
        *specs,
    ]


def _upgrade_reason(
    primary: str,
    alt: str | None,
    state: GameState,
    tree_a: Mapping[str, Any],
    config: JevEditorialConfig,
) -> str | None:
    if not state.pov_is_live(primary):
        return "primary_dead"
    if alt is None:
        return None
    alt_fire = _latest_event_tick(state, alt, GUNFIRE_EVENT_TYPES)
    primary_fire = _latest_event_tick(state, primary, GUNFIRE_EVENT_TYPES)
    if alt_fire is not None and (primary_fire is None or alt_fire > primary_fire):
        return "gunfire"
    if _line_overtake(primary, alt, tree_a, config.line_overtake_margin) == alt:
        return "line_overtake"
    return None


def _latest_event_tick(state: GameState, player_id: str, types: frozenset[str]) -> int | None:
    best: int | None = None
    for ev in state.recent_events:
        if ev.type not in types or ev.player_id != player_id:
            continue
        if best is None or ev.tick >= best:
            best = ev.tick
    return best


def score_qid(player_id: str) -> str:
    return f"B2_score__{player_id}"


def noul_qid(player_id: str) -> str:
    return f"B3_noul_to__{player_id}"


def game_state_from_tree_a(
    tree_a: Mapping[str, Any],
    *,
    tree_b: Mapping[str, Any] | None = None,
    current_pov: str | None = None,
    tick: int | None = None,
    pov_started_tick: int | None = 0,
) -> GameState:
    """Build a causal GameState shell around a Tree A snapshot.

    ``pov_started_tick=0`` marks the POV as having started at freeze end, so a
    +10s snapshot is past the default minimum dwell. Pass ``None`` to leave
    dwell unset.
    """
    evidence = dict(tree_a)
    resolved_tick = _tick_from_tree(evidence, tick)
    pov = current_pov
    if pov is None and tree_b is not None and tree_b.get("current_pov"):
        pov = str(tree_b["current_pov"])
    meta: dict[str, Any] = {"tree_a": evidence}
    if tree_b is not None:
        meta["tree_b"] = dict(tree_b)
    if pov_started_tick is not None:
        meta["pov_started_tick"] = pov_started_tick
    t_sec = float(evidence.get("t_sec_rel") if evidence.get("t_sec_rel") is not None else 0.0)
    return GameState(
        tick=resolved_tick,
        t_sec=t_sec,
        map=str(evidence.get("map") or "de_mirage"),
        round=int(evidence.get("round") or 1),
        phase="live",
        current_pov=pov,
        players=_players_from_tree(evidence),
        meta=meta,
    )


def _require_tree_a(state: GameState) -> dict[str, Any]:
    raw = state.meta.get("tree_a")
    if raw is None or raw == "":
        raise JevEditorialConfigError(
            "GameState.meta['tree_a'] is required. "
            "Attach a Tree A evidence bundle before calling JevEditorialEngine."
        )
    if isinstance(raw, str):
        raw = json.loads(raw)
    if hasattr(raw, "model_dump"):
        raw = raw.model_dump()
    if not isinstance(raw, Mapping):
        raise JevEditorialConfigError("GameState.meta['tree_a'] must be an object.")
    return dict(raw)


def _template_from_state(state: GameState) -> dict[str, Any] | None:
    raw = state.meta.get("tree_b", state.meta.get("tree_b_questions"))
    if raw is None or raw == "":
        return None
    if isinstance(raw, str):
        raw = json.loads(raw)
    if hasattr(raw, "model_dump"):
        raw = raw.model_dump()
    if not isinstance(raw, Mapping):
        raise JevEditorialConfigError("GameState.meta['tree_b'] must be an object.")
    return dict(raw)


class _Omit:
    """Sentinel: a projected field must not appear in the model payload."""


_OMIT = _Omit()


def project_model_tree_a(raw: Mapping[str, Any], *, as_of_tick: int) -> dict[str, Any]:
    """World evidence Jev may see at ``as_of_tick``.

    Drops analyst notes. Keeps a timed note, evidence line, summary, or event
    only when its tick is an integer ≤ T. ``tick: null`` is not model-facing.
    The emitted top-level ``tick`` is always an integer.
    """
    if isinstance(as_of_tick, bool) or not isinstance(as_of_tick, int) or as_of_tick < 0:
        raise JevEditorialConfigError("as_of_tick must be an integer tick >= 0.")
    projected: dict[str, Any] = {}
    for key, value in raw.items():
        if key in _NON_MODEL_KEYS or key == "tick":
            continue
        if key in {"players", "lines"} and isinstance(value, list):
            projected[key] = [
                item
                for item in (
                    _project_record(entry, as_of_tick)
                    for entry in value
                    if isinstance(entry, Mapping)
                )
                if item
            ]
            continue
        kept = _project_field(value, as_of_tick)
        if kept is not _OMIT:
            projected[key] = kept
    projected["tick"] = _model_tick(raw, as_of_tick)
    return projected


def _project_field(value: Any, as_of_tick: int) -> Any:
    if isinstance(value, Mapping):
        projected = _project_record(value, as_of_tick)
        return projected if projected else _OMIT
    if isinstance(value, list):
        kept = _project_list(value, as_of_tick)
        return kept if kept else _OMIT
    return value


def _project_list(items: list[Any], as_of_tick: int) -> list[Any]:
    kept: list[Any] = []
    for item in items:
        if isinstance(item, str):
            if item:
                kept.append(item)
            continue
        if isinstance(item, Mapping):
            projected = _project_record(item, as_of_tick)
            if projected:
                kept.append(projected)
            continue
        if isinstance(item, list):
            nested = _project_list(item, as_of_tick)
            if nested:
                kept.append(nested)
            continue
        kept.append(item)
    return kept


def _project_record(item: Mapping[str, Any], as_of_tick: int) -> dict[str, Any] | None:
    if "tick" in item and not _tick_visible(item.get("tick"), as_of_tick):
        return None
    out: dict[str, Any] = {}
    for key, value in item.items():
        if key in _NON_MODEL_KEYS:
            continue
        projected = _project_field(value, as_of_tick)
        if projected is _OMIT:
            continue
        out[key] = projected
    return out


def _tick_visible(tick: Any, as_of_tick: int) -> bool:
    if isinstance(tick, bool) or not isinstance(tick, int):
        return False
    return tick <= as_of_tick


def _model_tick(raw: Mapping[str, Any], as_of_tick: int) -> int:
    raw_tick = raw.get("tick")
    if _tick_visible(raw_tick, as_of_tick):
        return int(raw_tick)
    t_sec = raw.get("t_sec_rel")
    if isinstance(t_sec, (int, float)) and not isinstance(t_sec, bool):
        derived = int(round(float(t_sec) * TICK_RATE))
        if derived <= as_of_tick:
            return derived
    return as_of_tick


def _switch_guard_log(state: GameState, config: JevEditorialConfig) -> dict[str, Any]:
    return {
        "version": SWITCH_GUARD_VERSION,
        "min_dwell_ticks": int(state.meta.get("min_dwell_ticks", config.min_dwell_ticks)),
        "ping_pong_window_ticks": int(
            state.meta.get("ping_pong_window_ticks", config.ping_pong_window_ticks)
        ),
        "trade_window_ticks": int(state.meta.get("trade_window_ticks", config.trade_window_ticks)),
    }


def _build_ask(
    state: GameState,
    tree_a: Mapping[str, Any],
    template: Mapping[str, Any] | None,
    generated: list[GeneratedCandidate],
) -> _Ask:
    tree_a = project_model_tree_a(tree_a, as_of_tick=state.tick)
    questions_spec = list((template or {}).get("questions") or [])
    by_primitive = {str(q.get("primitive")): q for q in questions_spec if isinstance(q, Mapping)}
    choice_q = by_primitive.get("Choice") or {}
    score_q = by_primitive.get("Score") or {}
    strip = _strip_cues_enabled(state)

    candidates = _candidates(state, tree_a, template, choice_q, generated)
    if state.current_pov and state.current_pov not in candidates:
        candidates.append(state.current_pov)
    if len(candidates) < 1:
        raise JevEditorialConfigError("Tree B Choice needs at least one candidate player.")

    blurbs = _player_blurbs(tree_a)
    criteria = _choice_criteria(candidates, choice_q.get("criteria"), blurbs)
    if not strip:
        _annotate_event_criteria(criteria, generated)
    choice_id = str(choice_q.get("id") or Q_CHOICE)
    choice_instructions = str(choice_q.get("instructions") or DEFAULT_CHOICE_INSTRUCTIONS)
    score_levels = _score_levels(score_q.get("levels"), score_q.get("criteria"))

    questions: dict[str, dict[str, Any]] = {
        choice_id: {
            "type": "choice",
            "instructions": choice_instructions,
            "criteria": criteria,
        }
    }
    score_ids: dict[str, str] = {}
    for pid in candidates:
        qid = score_qid(pid)
        score_ids[pid] = qid
        questions[qid] = {
            "type": "score",
            "instructions": (
                f"Score({pid}): expected viewing value over horizon H if the camera follows {pid}. "
                "Include the chance of seeing the bound event (a kill or multi-kill is only one part), "
                "how much that event matters to the round, whether a viewer can follow the cause, "
                "and whether this POV expresses the event. "
                "This is not kill-density alone. "
                f"Spectator value of FOLLOWING {pid} right now, with the camera held on {pid}. "
                "Judge only this player."
            ),
            "criteria": list(score_levels),
        }
    noul_ids: dict[str, str] = {}
    current = state.current_pov
    if current:
        for pid in candidates:
            if pid == current:
                continue
            qid = noul_qid(pid)
            noul_ids[pid] = qid
            questions[qid] = {
                "type": "noul",
                "instructions": (
                    f"Noul(Current→{pid}): does leaving {current} to follow {pid} "
                    "pay for the story it interrupts, over horizon H? "
                    f"Should the camera LEAVE {current} now to follow {pid}? "
                    "Yes means this specific switch is justified. Do not compare other players."
                ),
            }

    payload: dict[str, Any] = {
        "current_pov": current,
        "tick": state.tick,
        "t_sec": state.t_sec,
        "map": state.map,
        "round": state.round,
        "phase": state.phase,
        "tree_a": dict(tree_a),
        "generated_candidates": [item.as_dict() for item in generated],
        "recent_events": [
            {"tick": ev.tick, "type": ev.type, "player_id": ev.player_id}
            for ev in state.recent_events
            if ev.tick <= state.tick
        ][-8:],
        "question_binding": (
            "Questions are independent. Each Score and Noul names exactly one player "
            "and does not see the Choice answer. "
            "Choice options are POV candidates for the primary event when one is bound."
        ),
        "primary_event": _primary_payload(generated),
    }
    if strip:
        payload = _strip_model_cues(payload)
    return _Ask(
        payload=payload,
        questions=questions,
        choice_id=choice_id,
        score_ids=score_ids,
        noul_ids=noul_ids,
        candidates=candidates,
    )


# ---------------------------------------------------------------- 题面净化
#
# 动机（板子 2026-10-03 的质疑）：payload 里带着我们自己算好的 score，
# 候选还被贴上 `P0-2` 这种我们的优先级标签，criteria 里甚至拼进了
# `event=... P0-2 expression=0.62`。
#
# **等于把答案摆在模型面前，再问它怎么想。**
#
# 后果：DeepSeek 在脏题面下与 rule 重合 96.9%，于是无法区分
# 「它独立思考后同意我们的排名」与「它照抄我们的排名」。
#
# `state.meta["strip_model_cues"] = True` 打开后：
#   保留 —— 事实（谁在哪、距离多少、什么类型的事件、参与者、有效窗口）
#   删除 —— 我们的结论（score / priority / probability / impact / rank / expression）
#
# 注意：**默认关闭**，既有全部行为与测试不受影响。
_STRIP_KEYS = frozenset({"score", "priority", "probability", "impact", "rank", "expression"})


def _strip_cues_enabled(state: GameState) -> bool:
    return bool(state.meta.get("strip_model_cues"))


def _strip_model_cues(obj: Any) -> Any:
    """递归删除「我们的结论」字段；字符串型证据里的 `expression=...` 整条丢弃。"""
    if isinstance(obj, dict):
        return {k: _strip_model_cues(v) for k, v in obj.items() if k not in _STRIP_KEYS}
    if isinstance(obj, list):
        kept = []
        for item in obj:
            if isinstance(item, str) and item.startswith("expression="):
                continue
            stripped = _strip_model_cues(item)
            if stripped is None:
                continue
            kept.append(stripped)
        return kept
    return obj


def _parse_judgment(response: Any, ask: _Ask, fallback_model: str) -> _Judgment:
    choice_ans = _lookup_answer(response, ask.choice_id, "choices", "choice")
    probabilities = _float_map(_field(choice_ans, "probabilities"))
    choice = _field(choice_ans, "choice")
    if not choice:
        if not probabilities:
            raise JevEditorialError(f"Choice answer {ask.choice_id!r} has no choice or probabilities.")
        choice = max(probabilities, key=lambda name: probabilities[name])
    choice = str(choice)
    if choice not in probabilities:
        probabilities[choice] = 1.0 if not probabilities else probabilities.get(choice, 0.0)

    scores: dict[str, float] = {}
    score_confidence: dict[str, float] = {}
    for pid, qid in ask.score_ids.items():
        ans = _lookup_answer(response, qid, "scores", "score")
        raw_score = _field(ans, "score")
        if raw_score is None:
            raise JevEditorialError(f"Score answer {qid!r} has no score.")
        scores[pid] = float(raw_score)
        score_confidence[pid] = float(_field(ans, "confidence") or 0.0)

    nouls: dict[str, float] = {}
    for pid, qid in ask.noul_ids.items():
        ans = _lookup_answer(response, qid, "nouls", "noul")
        raw_noul = _field(ans, "noul")
        if raw_noul is None:
            raise JevEditorialError(f"Noul answer {qid!r} has no noul.")
        nouls[pid] = float(raw_noul)

    model = _field(response, "model") or fallback_model
    return _Judgment(
        choice=choice,
        choice_confidence=float(_field(choice_ans, "confidence") or 0.0),
        probabilities=probabilities,
        scores=scores,
        score_confidence=score_confidence,
        nouls=nouls,
        model=str(model),
    )


def _decision_meta(
    state: GameState,
    tree_a: Mapping[str, Any],
    judgment: _Judgment,
    editorial: _Editorial,
    action: str,
    target: str,
    rule_codes: list[str],
    model_blocks: list[str],
    story: StoryMemory | None,
    generated: list[GeneratedCandidate],
    switch_guard: Mapping[str, Any],
) -> dict[str, Any]:
    selected = editorial.desired
    rule_set = set(rule_codes)
    current = state.current_pov
    suggested = "KEEP" if current is not None and selected == current else "SWITCH"
    return {
        "rule_priority": {
            "clutch": editorial.clutch,
            "engagement_lock": editorial.engagement,
            "winning_unit": editorial.winning_unit,
            "clear_p0": editorial.clear_p0,
            "dead_pov": "DEAD_POV" in rule_set,
            "invalid_pov": "INVALID_POV" in rule_set,
            "trade_window": "TRADE_WINDOW" in rule_set,
            "min_dwell": "MIN_DWELL" in rule_set,
            "ping_pong": "PING_PONG" in rule_set,
            "soft_overridden": list(editorial.soft_overridden),
            "soft_blocked_p0": list(editorial.soft_blocked_p0),
            "codes": list(rule_codes),
        },
        "model_distributions": {
            "model": judgment.model,
            "choice": judgment.choice,
            "choice_confidence": judgment.choice_confidence,
            "probabilities": dict(judgment.probabilities),
            "scores": {
                pid: {
                    "score": judgment.scores.get(pid),
                    "confidence": judgment.score_confidence.get(pid, 0.0),
                }
                for pid in judgment.scores
            },
            "nouls": dict(judgment.nouls),
            "editorial_pov": editorial.editorial_pov,
            "top1": editorial.top1,
            "top2": editorial.top2,
            "top2_gap": editorial.gap,
        },
        "spectator_score": {
            "by_player": dict(judgment.scores),
            "current_pov": judgment.scores.get(state.current_pov) if state.current_pov else None,
            "selected_target": selected,
            "selected_score": judgment.scores.get(selected),
        },
        "suggested_action": {
            "action": suggested,
            "target": selected,
        },
        "final_action": {
            "action": action,
            "target": target,
            "desired_target": editorial.desired,
            "blocked_by": [*rule_codes, *model_blocks],
        },
        "switch_guard": dict(switch_guard),
        "story": story.as_dict() if story else _pending_story(editorial),
        "dual_story": editorial.dual_story,
        "dual_story_basis": editorial.basis,
        "watchlist": _watchlist(editorial),
        "upgrade_fired": editorial.upgrade_fired,
        "t_contact_s": _contact_index(tree_a),
        "generated_candidates": [item.as_dict() for item in generated],
        "current_pov": state.current_pov,
    }


def _pending_story(editorial: _Editorial) -> dict[str, Any]:
    return {
        "current_story": None,
        "pov": None,
        "why": editorial.basis,
        "waiting_for": "camera has not committed; legality blocked the cut",
        "alt_story": {"pov": editorial.alt_pov} if editorial.alt_pov else None,
        "upgrade_conditions": [],
        "fail_conditions": [],
        "next_recheck": None,
        "started_tick": None,
        "committed": False,
        "pending_pov": editorial.editorial_pov,
    }


def _watchlist(editorial: _Editorial) -> list[dict[str, Any]]:
    if not editorial.alt_pov:
        return []
    return [
        {
            "pov": editorial.alt_pov,
            "upgrade_conditions": ["line_overtake", "gunfire", "choice_gap_breaks"],
            "fail_conditions": ["primary_dead", "gunfire"],
        }
    ]


def _candidate_events(
    tree_a: Mapping[str, Any],
    judgment: _Judgment,
    generated: list[GeneratedCandidate],
) -> list[CandidateEvent]:
    events: list[CandidateEvent] = []
    for player_id, prob in sorted(judgment.probabilities.items(), key=lambda kv: -kv[1]):
        events.append(CandidateEvent(type="jev_choice", score=float(prob), player_id=player_id))
    for raw in tree_a.get("candidate_events_for_tree_b") or []:
        if not isinstance(raw, Mapping):
            continue
        events.append(
            CandidateEvent(
                type=str(raw.get("type") or "tree_a"),
                score=float(raw.get("score") or 0.0),
                player_id=raw.get("player_id"),
            )
        )
    return merge_candidate_events(events, generated)


def _candidates(
    state: GameState,
    tree_a: Mapping[str, Any],
    template: Mapping[str, Any] | None,
    choice_q: Mapping[str, Any],
    generated: list[GeneratedCandidate],
) -> list[str]:
    """POV options for the winning event, otherwise the template / alive list."""
    primary = select_primary_event(generated)
    if primary is not None and primary.pov_options and (
        str(primary.priority).startswith("P0") or primary.decision_unit in {"initiative", "early_round"}
    ):
        live = {player.id for player in state.alive_players()}
        names = [opt.player_id for opt in primary.pov_options if not live or opt.player_id in live]
        if names:
            return _uniq(names)
    alive = _alive_ids(tree_a)
    raw: list[Any] | None = None
    if template is not None and template.get("candidates"):
        raw = list(template["candidates"])
    elif isinstance(choice_q.get("criteria"), list):
        raw = list(choice_q["criteria"])
    elif isinstance(choice_q.get("criteria"), Mapping):
        raw = list(choice_q["criteria"].keys())
    if raw:
        names = [str(item) for item in raw]
        if alive:
            names = [name for name in names if name in alive]
        return _uniq(names)
    if alive:
        return alive
    return [p.id for p in state.alive_players()]


def _primary_payload(generated: list[GeneratedCandidate]) -> dict[str, Any] | None:
    primary = select_primary_event(generated)
    if primary is None:
        return None
    return primary.as_dict()


def _annotate_event_criteria(criteria: dict[str, str | None], generated: list[GeneratedCandidate]) -> None:
    """Label Choice options with the event they express. No-op when nothing is P0."""
    primary = select_primary_event(generated)
    if primary is None or not (
        str(primary.priority).startswith("P0") or primary.decision_unit in {"initiative", "early_round"}
    ):
        return
    by_id = {opt.player_id: opt for opt in primary.pov_options}
    for name in list(criteria):
        opt = by_id.get(name)
        label = f"event={primary.decision_unit} {primary.priority}"
        if opt is not None:
            label += f" expression={opt.expression:.2f}"
        previous = criteria.get(name)
        criteria[name] = label if not previous else f"{label}; {previous}"


def _choice_criteria(
    candidates: list[str],
    raw_criteria: Any,
    blurbs: Mapping[str, str],
) -> dict[str, str | None]:
    described: dict[str, Any] = {}
    if isinstance(raw_criteria, Mapping):
        described = dict(raw_criteria)
    criteria: dict[str, str | None] = {}
    for name in candidates:
        text = described.get(name)
        if text is None:
            text = blurbs.get(name)
        criteria[name] = None if text is None else str(text)
    return criteria


def _score_levels(levels: Any, criteria: Any) -> list[str]:
    if isinstance(levels, Mapping):
        def _key(item: tuple[Any, Any]) -> int:
            try:
                return int(item[0])
            except (TypeError, ValueError):
                return 0

        ordered = [str(text) for _, text in sorted(levels.items(), key=_key)]
        if ordered:
            return ordered
    if isinstance(levels, list) and levels:
        return [str(item) for item in levels]
    if isinstance(criteria, list) and criteria and all(isinstance(item, str) for item in criteria):
        return [str(item) for item in criteria]
    return list(DEFAULT_SCORE_LEVELS)


def _lookup_answer(response: Any, qid: str, bucket_name: str, kind: str) -> Any:
    bucket = _field(response, bucket_name) or {}
    if isinstance(bucket, Mapping) and qid in bucket:
        return bucket[qid]
    answers = _field(response, "answers") or {}
    if isinstance(answers, Mapping) and qid in answers:
        return answers[qid]
    raise JevEditorialError(f"TypeSafe response missing {kind} answer {qid!r}.")


def _shorter_contact(
    top1: str,
    top2: str,
    contacts: Mapping[str, float | None],
) -> tuple[str, str]:
    ta = contacts.get(top1)
    tb = contacts.get(top2)
    if tb is not None and (ta is None or tb < ta):
        return top2, "shorter_t_contact"
    if ta is not None and (tb is None or ta < tb):
        return top1, "shorter_t_contact"
    return top1, "choice"


def _line_overtake(chosen: str, other: str, tree_a: Mapping[str, Any], margin: float) -> str:
    line_of = _player_lines(tree_a)
    p_line = _line_probabilities(tree_a)
    chosen_line = line_of.get(chosen)
    other_line = line_of.get(other)
    if not chosen_line or not other_line or chosen_line == other_line:
        return chosen
    p_chosen = p_line.get(chosen_line)
    p_other = p_line.get(other_line)
    if p_chosen is None or p_other is None:
        return chosen
    if p_other >= p_chosen + margin:
        return other
    return chosen


def _engagement_beats(primary: GeneratedCandidate | None) -> bool:
    """Engagement lock outranks unrealized local events, not clutch or defuse."""
    if primary is None:
        return True
    return primary.decision_unit not in {"global_clutch", "defuse"}


def _p0_switch_codes(editorial: _Editorial) -> list[str]:
    if editorial.clutch:
        return ["CLUTCH"]
    if editorial.winning_unit == "engagement_lock":
        return ["ENGAGEMENT_LOCK", "TRADE_WINDOW"]
    if editorial.winning_unit == "defuse":
        return ["DEFUSE", "CLUTCH"]
    if editorial.winning_unit == "local_anchor":
        return ["LOCAL_ANCHOR", "JEV_NOUL"]
    if editorial.winning_unit == "approaching_contact":
        return ["APPROACHING_CONTACT", "JEV_NOUL"]
    if editorial.winning_unit == "early_round":
        return ["EARLY_ROUND_T_BIAS", "JEV_NOUL"]
    if editorial.winning_unit == "initiative":
        return ["INITIATIVE", "MID_ROUND", "JEV_NOUL"]
    return ["JEV_NOUL"]


def _contact_index(tree_a: Mapping[str, Any]) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for player in tree_a.get("players") or []:
        if not isinstance(player, Mapping) or not player.get("id"):
            continue
        raw = player.get("distance_time_proxy")
        if raw is None:
            raw = player.get("t_contact_s")
        out[str(player["id"])] = None if raw is None else float(raw)
    return out


def _player_lines(tree_a: Mapping[str, Any]) -> dict[str, str | None]:
    out: dict[str, str | None] = {}
    for player in tree_a.get("players") or []:
        if not isinstance(player, Mapping) or not player.get("id"):
            continue
        line_id = player.get("line_id")
        out[str(player["id"])] = None if line_id is None else str(line_id)
    return out


def _line_probabilities(tree_a: Mapping[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for line in tree_a.get("lines") or []:
        if not isinstance(line, Mapping) or not line.get("line_id"):
            continue
        if line.get("p_first_contact") is None:
            continue
        out[str(line["line_id"])] = float(line["p_first_contact"])
    return out


def _note_texts(notes: Any) -> list[str]:
    if isinstance(notes, str):
        return [notes] if notes else []
    if isinstance(notes, Mapping):
        text = notes.get("text")
        return [str(text)] if text else []
    if isinstance(notes, list):
        texts: list[str] = []
        for item in notes:
            texts.extend(_note_texts(item))
        return texts
    return []


def _player_blurbs(tree_a: Mapping[str, Any]) -> dict[str, str]:
    blurbs: dict[str, str] = {}
    for player in tree_a.get("players") or []:
        if not isinstance(player, Mapping) or not player.get("id"):
            continue
        bits: list[str] = []
        for key in ("team", "role_hint", "intent", "line_id"):
            if player.get(key):
                bits.append(f"{key}={player[key]}")
        proxy = player.get("distance_time_proxy")
        if proxy is None:
            proxy = player.get("t_contact_s")
        if proxy is not None:
            bits.append(f"distance_time_proxy={proxy}")
        # Alias kept so older criteria text and tests still match.
        if player.get("t_contact_s") is not None:
            bits.append(f"t_contact_s={player['t_contact_s']}")
        if player.get("is_c4_carrier"):
            bits.append("c4")
        bits.extend(_note_texts(player.get("notes")))
        blurbs[str(player["id"])] = "; ".join(bits)
    return blurbs


def _alive_ids(tree_a: Mapping[str, Any]) -> list[str]:
    ids: list[str] = []
    for player in tree_a.get("players") or []:
        if not isinstance(player, Mapping) or not player.get("id"):
            continue
        if player.get("alive", True):
            ids.append(str(player["id"]))
    return ids


def _players_from_tree(tree_a: Mapping[str, Any]) -> list[Player]:
    players: list[Player] = []
    for raw in tree_a.get("players") or []:
        if not isinstance(raw, Mapping) or not raw.get("id"):
            continue
        team = raw.get("team")
        if team not in ("CT", "T"):
            raise JevEditorialConfigError(f"Tree A player {raw.get('id')!r} has team {team!r}.")
        inventory = ["smoke"] if raw.get("has_smoke") else []
        players.append(
            Player(
                id=str(raw["id"]),
                name=str(raw.get("name") or raw["id"]),
                team=team,
                alive=bool(raw.get("alive", True)),
                armor=100.0 if raw.get("armor") else 0.0,
                inventory=inventory,
                role=raw.get("role_hint"),
            )
        )
    return players


def _tick_from_tree(tree_a: Mapping[str, Any], tick: int | None) -> int:
    if tick is not None:
        return int(tick)
    raw = tree_a.get("tick")
    if isinstance(raw, int):
        return raw
    t_sec = float(tree_a.get("t_sec_rel") or 0.0)
    return int(round(t_sec * TICK_RATE))


def _meta_float(state: GameState, key: str, default: float) -> float:
    if key in state.meta and state.meta[key] is not None:
        return float(state.meta[key])
    return default


def _field(obj: Any, key: str) -> Any:
    if obj is None:
        return None
    if isinstance(obj, Mapping):
        return obj.get(key)
    return getattr(obj, key, None)


def _float_map(raw: Any) -> dict[str, float]:
    if raw is None:
        return {}
    if isinstance(raw, Mapping):
        return {str(key): float(value) for key, value in raw.items()}
    items = getattr(raw, "items", None)
    if items is None:
        return {}
    return {str(key): float(value) for key, value in items()}


def _uniq(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item in seen:
            continue
        seen.add(item)
        out.append(item)
    return out


def _load_json(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise JevEditorialConfigError(f"{path} must contain a JSON object.")
    return data


def main(argv: list[str] | None = None) -> int:
    """Live smoke: Tree A/B fixtures → one JevEditorial decision.

    Requires ``TYPESAFE_API_KEY`` in the environment. Do not commit the key.
    """
    parser = argparse.ArgumentParser(
        description="Live Jev editorial smoke against a Tree A fixture (needs TYPESAFE_API_KEY)."
    )
    parser.add_argument(
        "--tree-a",
        type=Path,
        default=Path("data/fixtures/liquid-nrg-mirage-r1/tree_a_t10.json"),
    )
    parser.add_argument(
        "--tree-b",
        type=Path,
        default=Path("data/fixtures/liquid-nrg-mirage-r1/tree_b_questions_t10.json"),
    )
    parser.add_argument("--current-pov", default=None)
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args(argv)

    engine: JevEditorialEngine | None = None
    try:
        tree_a = _load_json(args.tree_a)
        tree_b = _load_json(args.tree_b)
        state = game_state_from_tree_a(
            tree_a,
            tree_b=tree_b,
            current_pov=args.current_pov,
            pov_started_tick=0,
        )
        engine = JevEditorialEngine(model=args.model)
        decision = engine.decide(state)
    except (OSError, json.JSONDecodeError, JevEditorialError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    finally:
        if engine is not None:
            engine.close()

    print(decision.model_dump_json(indent=2))
    meta = decision.meta
    distributions = meta.get("model_distributions") or {}
    print(
        f"{decision.action} → {decision.target_player_id}  "
        f"choice={distributions.get('choice')}  "
        f"score={(meta.get('spectator_score') or {}).get('selected_score')}  "
        f"dual_story={meta.get('dual_story')}  "
        f"reasons={','.join(decision.reason_codes)}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
