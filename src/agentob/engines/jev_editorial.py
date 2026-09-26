"""JevEditorial — Tree B observer decisions on top of Tree A evidence.

Tree A (world model) answers what the round is about to do. This engine does
not predict that itself. It reads a Tree A bundle from ``GameState.meta["tree_a"]``
and asks TypeSafe Jev three Tree B questions in one ``system_one`` call:

* **Choice** (B1) — who should be on camera
* **Score** (B2) — how worth watching the moment is (0 / 1 / 2)
* **Noul** (B3) — whether leaving the current POV is justified

Code, not the model, applies the dual-story rule, minimum dwell, ping-pong
guard, post-kill trade window, and 1vX clutch priority. See
``docs/question-sheet-v0.md``.

Live calls need ``typesafe-sdk`` and ``TYPESAFE_API_KEY`` (model
``jev-1.13.0``). Unit tests inject ``client`` and never touch the network.
Questions are sent as dictionaries, which the Python SDK accepts directly.

``GameState.meta`` keys this engine reads:

* ``tree_a`` (required) — Tree A snapshot object, or a JSON string
* ``tree_b`` (optional) — question template; ``tree_b_questions`` is also accepted
* ``pov_started_tick``, ``min_dwell_ticks``, ``ping_pong_risk``, ``trade_window``
* ``dual_story_gap``, ``noul_switch_threshold``, ``score_switch_floor``,
  ``noul_dwell_override``, ``line_overtake_margin``, ``trade_window_ticks``
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Mapping

from agentob.models import CandidateEvent, Decision, GameState, Player


DEFAULT_MODEL = "jev-1.13.0"
TICK_RATE = 64

Q_CHOICE = "B1_pov_choice"
Q_SCORE = "B2_spectator_value"
Q_NOUL = "B3_switch_from_current"

KILL_EVENT_TYPES = frozenset({"player_death", "kill", "player_killed"})
GUNFIRE_EVENT_TYPES = KILL_EVENT_TYPES | frozenset({"weapon_fire", "player_hurt"})

DEFAULT_CHOICE_INSTRUCTIONS = (
    "You are a professional CS2 broadcast observer. Pick the single best player "
    "to show RIGHT NOW so viewers are most likely to see the next fight and "
    "understand skill. Prefer players on lines about to contact. If two stories "
    "compete, still pick one but low confidence is OK."
)
DEFAULT_SCORE_INSTRUCTIONS = (
    "How valuable is the current moment for a spectator who wants fights, skill, and tension?"
)
DEFAULT_SCORE_LEVELS = [
    "Quiet setup with little chance of a fight soon",
    "Building tension or information play; fight possible soon",
    "Imminent or ongoing fight / high skill moment worth prioritizing",
]
DEFAULT_DUAL_STORY_POLICY = (
    "If top-2 Choice probabilities within 0.15, set dual_story=true; "
    "follow shorter t_contact line by default; keep other on watchlist."
)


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
    noul_switch_threshold: float = 0.55
    score_switch_floor: float = 1.0
    noul_dwell_override: float = 0.85
    min_dwell_ticks: int = 192  # ~3s @ 64 tick, same order as RuleBaseline
    ping_pong_window_ticks: int = 128  # ~2s
    trade_window_ticks: int = 128


@dataclass
class _History:
    last_switch_tick: int | None = None
    pov_started_tick: int | None = None
    recent_povs: list[tuple[int, str]] = field(default_factory=list)


@dataclass
class _Judgment:
    choice: str
    choice_confidence: float
    probabilities: dict[str, float]
    score: float
    score_confidence: float
    noul: float
    model: str


@dataclass
class _Policy:
    target: str
    dual_story: bool
    watchlist: list[str]
    basis: str
    editorial_target: str
    top1: str
    top2: str | None
    gap: float
    clutch: bool = False


@dataclass
class _Ask:
    payload: dict[str, Any]
    questions: dict[str, dict[str, Any]]
    choice_id: str
    score_id: str
    noul_id: str
    candidates: list[str]


class JevEditorialEngine:
    """DecisionEngine: Tree A evidence in, KEEP/SWITCH out, via Jev when configured."""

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
        # None → read TYPESAFE_API_KEY at call time. Explicit "" does not fall back.
        self._api_key = api_key
        self._hist = _History()

    def reset(self) -> None:
        self._hist = _History()

    def close(self) -> None:
        """Close a client this engine constructed. Injected clients are left open."""
        if self._owns_client and self._client is not None:
            closer = getattr(self._client, "close", None)
            if closer is not None:
                closer()
            self._client = None
            self._owns_client = False

    def decide(self, state: GameState) -> Decision:
        tree_a = _require_tree_a(state)
        template = _template_from_state(state)
        ask = _build_ask(state, tree_a, template)
        response = self._client_or_create().system_one(
            ask.payload,
            ask.questions,
            model=self.config.model,
        )
        judgment = _parse_judgment(response, ask, self.config.model)
        policy = _resolve_policy(state, tree_a, judgment, self.config)
        action, target, guard_reasons = self._apply_guards(state, policy, judgment)

        reasons = ["JEV_CHOICE"]
        if policy.dual_story:
            reasons.append("DUAL_STORY")
        reasons.extend(guard_reasons)

        self._remember(state, action, target)

        editorial_prob = judgment.probabilities.get(
            policy.editorial_target, judgment.choice_confidence
        )
        confidence = min(1.0, max(0.0, float(editorial_prob)))
        return Decision(
            tick=state.tick,
            t_sec=state.t_sec,
            action=action,
            target_player_id=target,
            candidate_events=_candidate_events(tree_a, judgment),
            reason_codes=_uniq(reasons),
            confidence=confidence,
            story_id=state.story.story_id if state.story else None,
            engine=self.name,
            meta=_decision_meta(state, tree_a, judgment, policy),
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

    def _apply_guards(
        self,
        state: GameState,
        policy: _Policy,
        judgment: _Judgment,
    ) -> tuple[str, str, list[str]]:
        """Score, Noul, min dwell, ping-pong, trade window → KEEP or SWITCH."""
        current = state.current_pov
        target = policy.target
        holder = state.player_by_id(current) if current else None
        must_leave = current is None or (holder is not None and not holder.alive)

        if must_leave:
            extra = ["CLUTCH"] if policy.clutch else ["JEV_NOUL"]
            return "SWITCH", target, extra

        if target == current:
            return "KEEP", current, ["CLUTCH"] if policy.clutch else []

        blocks: list[str] = []
        if self._in_trade_window(state):
            blocks.append("TRADE_WINDOW")
        if self._is_ping_pong(state, target):
            blocks.extend(["SWITCH_COST", "PING_PONG"])

        if not policy.clutch:
            score_floor = _meta_float(state, "score_switch_floor", self.config.score_switch_floor)
            noul_threshold = _meta_float(
                state, "noul_switch_threshold", self.config.noul_switch_threshold
            )
            dwell_override = _meta_float(
                state, "noul_dwell_override", self.config.noul_dwell_override
            )
            min_dwell = int(state.meta.get("min_dwell_ticks", self.config.min_dwell_ticks))
            if judgment.score < score_floor:
                blocks.append("JEV_SCORE")
            if judgment.noul < noul_threshold:
                blocks.append("JEV_NOUL")
            if self._dwell_ticks(state) < min_dwell and judgment.noul < dwell_override:
                blocks.extend(["SWITCH_COST", "MIN_DWELL"])

        if blocks:
            prefix = ["CLUTCH"] if policy.clutch else []
            return "KEEP", current, prefix + blocks
        extra = ["CLUTCH"] if policy.clutch else ["JEV_NOUL"]
        return "SWITCH", target, extra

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

    def _in_trade_window(self, state: GameState) -> bool:
        if state.meta.get("trade_window"):
            return True
        window = int(state.meta.get("trade_window_ticks", self.config.trade_window_ticks))
        for ev in state.recent_events:
            if ev.type not in KILL_EVENT_TYPES:
                continue
            dt = state.tick - ev.tick
            if 0 <= dt <= window:
                return True
        return False

    def _remember(self, state: GameState, action: str, target: str) -> None:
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


def _build_ask(
    state: GameState,
    tree_a: Mapping[str, Any],
    template: Mapping[str, Any] | None,
) -> _Ask:
    questions_spec = list((template or {}).get("questions") or [])
    by_primitive = {str(q.get("primitive")): q for q in questions_spec if isinstance(q, Mapping)}
    choice_q = by_primitive.get("Choice") or {}
    score_q = by_primitive.get("Score") or {}
    noul_q = by_primitive.get("Noul") or {}

    candidates = _candidates(state, tree_a, template, choice_q)
    if len(candidates) < 1:
        raise JevEditorialConfigError("Tree B Choice needs at least one candidate player.")

    blurbs = _player_blurbs(tree_a)
    criteria = _choice_criteria(candidates, choice_q.get("criteria"), blurbs)
    choice_id = str(choice_q.get("id") or Q_CHOICE)
    score_id = str(score_q.get("id") or Q_SCORE)
    noul_id = str(noul_q.get("id") or Q_NOUL)

    choice_instructions = str(choice_q.get("instructions") or DEFAULT_CHOICE_INSTRUCTIONS)
    score_instructions = str(score_q.get("instructions") or DEFAULT_SCORE_INSTRUCTIONS)
    noul_instructions = str(
        noul_q.get("instructions")
        or (
            "Should the camera LEAVE the current POV "
            f"({state.current_pov or 'none'}) now to chase a better story? "
            "Yes means switch is justified."
        )
    )
    if state.current_pov and state.current_pov not in noul_instructions:
        noul_instructions = f"{noul_instructions}\nCurrent POV is {state.current_pov}."

    score_levels = _score_levels(score_q.get("levels"), score_q.get("criteria"))
    questions: dict[str, dict[str, Any]] = {
        choice_id: {
            "type": "choice",
            "instructions": choice_instructions,
            "criteria": criteria,
        },
        score_id: {
            "type": "score",
            "instructions": score_instructions,
            "criteria": score_levels,
        },
        noul_id: {
            "type": "noul",
            "instructions": noul_instructions,
        },
    }
    noul_criteria = noul_q.get("criteria")
    if isinstance(noul_criteria, Mapping):
        questions[noul_id]["criteria"] = dict(noul_criteria)

    policy_text = None
    if template is not None:
        policy_text = template.get("dual_story_policy")
    payload: dict[str, Any] = {
        "current_pov": state.current_pov,
        "tick": state.tick,
        "t_sec": state.t_sec,
        "map": state.map,
        "round": state.round,
        "phase": state.phase,
        "tree_a": dict(tree_a),
        "recent_events": [
            {"tick": ev.tick, "type": ev.type, "player_id": ev.player_id}
            for ev in state.recent_events[-8:]
        ],
        "dual_story_policy": policy_text or DEFAULT_DUAL_STORY_POLICY,
    }
    return _Ask(
        payload=payload,
        questions=questions,
        choice_id=choice_id,
        score_id=score_id,
        noul_id=noul_id,
        candidates=candidates,
    )


def _parse_judgment(response: Any, ask: _Ask, fallback_model: str) -> _Judgment:
    choice_ans = _lookup_answer(response, ask.choice_id, "choices", "choice")
    score_ans = _lookup_answer(response, ask.score_id, "scores", "score")
    noul_ans = _lookup_answer(response, ask.noul_id, "nouls", "noul")

    probabilities = _float_map(_field(choice_ans, "probabilities"))
    choice = _field(choice_ans, "choice")
    if not choice:
        if not probabilities:
            raise JevEditorialError(f"Choice answer {ask.choice_id!r} has no choice or probabilities.")
        choice = max(probabilities, key=lambda name: probabilities[name])
    choice = str(choice)
    if choice not in probabilities:
        probabilities[choice] = 1.0 if not probabilities else probabilities.get(choice, 0.0)

    score = _field(score_ans, "score")
    noul = _field(noul_ans, "noul")
    if score is None or noul is None:
        raise JevEditorialError("TypeSafe response is missing Score.score or Noul.noul.")

    model = _field(response, "model") or fallback_model
    return _Judgment(
        choice=choice,
        choice_confidence=float(_field(choice_ans, "confidence") or 0.0),
        probabilities=probabilities,
        score=float(score),
        score_confidence=float(_field(score_ans, "confidence") or 0.0),
        noul=float(noul),
        model=str(model),
    )


def _resolve_policy(
    state: GameState,
    tree_a: Mapping[str, Any],
    judgment: _Judgment,
    config: JevEditorialConfig,
) -> _Policy:
    ranked = sorted(judgment.probabilities.items(), key=lambda kv: (-kv[1], kv[0]))
    if not ranked:
        raise JevEditorialError("Choice probabilities are empty.")
    top1, p1 = ranked[0]
    top2 = ranked[1][0] if len(ranked) > 1 else None
    p2 = ranked[1][1] if len(ranked) > 1 else 0.0
    gap = float(p1) - float(p2)
    gap_limit = _meta_float(state, "dual_story_gap", config.dual_story_gap)

    if top2 is None or gap > gap_limit:
        editorial = top1
        policy = _Policy(
            target=editorial,
            dual_story=False,
            watchlist=[],
            basis="choice",
            editorial_target=editorial,
            top1=top1,
            top2=top2,
            gap=gap,
        )
    else:
        contacts = _contact_index(tree_a)
        chosen, basis = _shorter_contact(top1, top2, contacts)
        other = top2 if chosen == top1 else top1
        margin = _meta_float(state, "line_overtake_margin", config.line_overtake_margin)
        overtaken = _line_overtake(chosen, other, tree_a, margin)
        if overtaken != chosen:
            chosen = overtaken
            basis = "line_overtake"
            other = top2 if chosen == top1 else top1
        fired = _gunfire_player(state, {top1, top2})
        if fired is not None:
            chosen = fired
            basis = "gunfire"
            other = top2 if chosen == top1 else top1
        policy = _Policy(
            target=chosen,
            dual_story=True,
            watchlist=[other],
            basis=basis,
            editorial_target=chosen,
            top1=top1,
            top2=top2,
            gap=gap,
        )

    clutch = _clutch_target(state)
    if clutch is not None:
        policy.target = clutch
        policy.clutch = True
    return policy


def _decision_meta(
    state: GameState,
    tree_a: Mapping[str, Any],
    judgment: _Judgment,
    policy: _Policy,
) -> dict[str, Any]:
    lines = []
    for line in tree_a.get("lines") or []:
        if not isinstance(line, Mapping) or "line_id" not in line:
            continue
        lines.append(
            {
                "line_id": line.get("line_id"),
                "p_first_contact": line.get("p_first_contact"),
            }
        )
    return {
        "model": judgment.model,
        "choice": judgment.choice,
        "choice_confidence": judgment.choice_confidence,
        "probabilities": dict(judgment.probabilities),
        "score": judgment.score,
        "score_confidence": judgment.score_confidence,
        "noul": judgment.noul,
        "dual_story": policy.dual_story,
        "dual_story_basis": policy.basis,
        "clutch": policy.clutch,
        "watchlist": list(policy.watchlist),
        "policy_target": policy.target,
        "editorial_target": policy.editorial_target,
        "top1": policy.top1,
        "top2": policy.top2,
        "top2_gap": policy.gap,
        "t_contact_s": _contact_index(tree_a),
        "lines": lines,
        "current_pov": state.current_pov,
    }


def _candidate_events(tree_a: Mapping[str, Any], judgment: _Judgment) -> list[CandidateEvent]:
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
    return events


def _candidates(
    state: GameState,
    tree_a: Mapping[str, Any],
    template: Mapping[str, Any] | None,
    choice_q: Mapping[str, Any],
) -> list[str]:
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


def _line_overtake(
    chosen: str,
    other: str,
    tree_a: Mapping[str, Any],
    margin: float,
) -> str:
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


def _gunfire_player(state: GameState, candidates: set[str]) -> str | None:
    best: str | None = None
    best_tick = -1
    for ev in state.recent_events:
        if ev.type not in GUNFIRE_EVENT_TYPES or ev.player_id not in candidates:
            continue
        if ev.tick >= best_tick:
            best = ev.player_id
            best_tick = ev.tick
    return best


def _clutch_target(state: GameState) -> str | None:
    ct = state.alive_players("CT")
    t_side = state.alive_players("T")
    if len(ct) == 1 and len(t_side) > 1:
        return ct[0].id
    if len(t_side) == 1 and len(ct) > 1:
        return t_side[0].id
    return None


def _contact_index(tree_a: Mapping[str, Any]) -> dict[str, float | None]:
    out: dict[str, float | None] = {}
    for player in tree_a.get("players") or []:
        if not isinstance(player, Mapping) or not player.get("id"):
            continue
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


def _player_blurbs(tree_a: Mapping[str, Any]) -> dict[str, str]:
    blurbs: dict[str, str] = {}
    for player in tree_a.get("players") or []:
        if not isinstance(player, Mapping) or not player.get("id"):
            continue
        bits: list[str] = []
        for key in ("team", "role_hint", "intent", "line_id"):
            if player.get(key):
                bits.append(f"{key}={player[key]}")
        if player.get("t_contact_s") is not None:
            bits.append(f"t_contact_s={player['t_contact_s']}")
        if player.get("is_c4_carrier"):
            bits.append("c4")
        if player.get("notes"):
            bits.append(str(player["notes"]))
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
    print(
        f"{decision.action} → {decision.target_player_id}  "
        f"choice={meta.get('choice')}  score={meta.get('score')}  "
        f"noul={meta.get('noul')}  dual_story={meta.get('dual_story')}  "
        f"reasons={','.join(decision.reason_codes)}",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
