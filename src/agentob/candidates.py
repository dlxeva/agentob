"""Candidate Event Generator.

Turns a causal GameState (information at or before T only) into observer
candidates. Callers must not pass future events.

Editorial order (docs/ob-priority-ladder-v0.md):

    Candidate Event Set → P0 event → POV that expresses that event → KEEP/SWITCH

v1 emits up to K spatially distinct approaching-contact events (default K=3)
instead of only the global nearest T–CT pair. ``player_id`` is the POV that
currently expresses that event best, not a server-wide frag ranking.

Jev still consumes one primary event (``select_primary_event``). Ranking
inside the contact set is not Tree B multi-event Choice.
"""

from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass, field, replace
from typing import Any

from agentob.models import CandidateEvent, GameState, Player
from agentob.contact_ranker import ranker_for


# Proximity for approaching_contact. 1200 catches mid-round near-misses
# (R4 voids sat just over 1000) without swallowing half the map.
# R4 tick 21080: NAF/Grim ~1094u is inside this radius on purpose. Do not
# lower it (or raise CLEAR_P0_EXPRESSION) to hide that early Grim cut.
# Real first damage / first blood is tick 21977, ~14s later, EliGE→Grim.
# See docs/first-blood-preroll-v0.md.
CONTACT_DISTANCE = 1200.0
# Drop near-threshold pairs that neither express nor close the gap —
# they used to force Rule SWITCH while Jev Noul correctly refused.
MIN_CONTACT_EXPRESSION = 0.20
MIN_CONTACT_PROXIMITY = 0.20  # distance <= 0.8 * CONTACT_DISTANCE
# Choke radius for P0-2. Tighter than approaching-contact so a nearby 1v1
# does not swallow a different site's players.
LOCAL_ANCHOR_RADIUS = 700.0
TRADE_WINDOW_TICKS = 128
CANDIDATE_HOLD_TICKS = 128
CLEAR_P0_EXPRESSION = 0.40  # shared: slightly more approaching_contact/local_anchor clear_p0
KILL_EVENT_TYPES = frozenset({"player_death", "kill", "player_killed"})
FIRE_EVENT_TYPES = frozenset({"weapon_fire", "player_hurt"})

# Top-K spatially distinct contact events. K is a set size, not a CLEAR_P0 knob.
# Median rank of the true kill pair among cross-team distances is ~3 at 1–3s
# before the kill (R1–R6 oracle), so Top-1 nearest-pair pruning drops the event.
DEFAULT_CANDIDATE_K = 3
# Units per second. distance / this value is ``distance_time_proxy``, a proximity
# stand-in (oracle corr ~0.416, MAE ~4.73s). It is not calibrated contact time.
# Same constant as ``tree_a.RUN_SPEED``.
DISTANCE_TIME_DIVISOR = 250.0
# Observed combat may outrank a slightly nearer silent pair inside the set.
# These credits are structural priors, not fitted to First Blood Pre-roll.
HURT_DISTANCE_CREDIT = 400.0
FIRE_DISTANCE_CREDIT = 200.0
CLOSING_CREDIT_SECONDS = 0.5

# v0 ranks with nearest_facing, enemies_in_view, t_contact, hp, and flash.
# weapon / crossfire / trade_exposed are computed and weighted 0 so a later
# pass can turn them up without changing the feature contract.
POV_READABILITY_WEIGHTS: dict[str, float] = {
    "nearest_facing": 0.35,
    "enemies_in_view": 0.40,
    "t_contact": 0.15,
    "hp": 0.05,
    "not_flashed": 0.05,
    "weapon": 0.0,
    "crossfire": 0.0,
    "trade_exposed": 0.0,
}

# Lower rank wins. Engagement lock is applied by the engines (it depends on
# the arm's current POV) and sits between defuse and execute.
P0_UNIT_RANK: dict[str, int] = {
    "global_clutch": 0,
    "defuse": 1,
    "execute_handoff": 2,
    "local_anchor": 3,
    "plant": 4,
    # Pre-plant 1v1 / proximity contact. Below plant so Global Clutch and
    # Local Anchor still win; fills the DEFAULT_KEEP hole when no pocket forms.
    "approaching_contact": 5,
    # P1 early-round T story (entry prior, else push tip). Shared candidate so
    # Rule and Jev Choice bind the same POV; still above mid-round initiative.
    "early_round": 6,
    # P1 mid-round initiative (T push tip / bomb story). Softest ranked unit;
    # engines prefer early_round while freeze+20s still applies.
    "initiative": 7,
}

logger = logging.getLogger("agentob.editorial")


@dataclass
class PovOption:
    """One POV that might express a candidate event."""

    player_id: str
    expression: float
    features: dict[str, float]
    evidence: list[str] = field(default_factory=list)


@dataclass
class GeneratedCandidate:
    type: str
    player_id: str | None
    participants: list[str]
    area: str | None
    evidence: list[str]
    valid_from_tick: int
    valid_until_tick: int
    score: float
    extra: dict[str, Any] = field(default_factory=dict)
    decision_unit: str = ""
    priority: str = ""
    probability: float = 0.0
    impact: float = 0.0
    pov_options: list[PovOption] = field(default_factory=list)
    clear_p0: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    def as_event(self) -> CandidateEvent:
        return CandidateEvent(type=self.type, score=self.score, player_id=self.player_id)


def generate_candidates(state: GameState) -> list[GeneratedCandidate]:
    """Emit v0 event candidates from this snapshot. Uses only fields on ``state``."""
    found: list[GeneratedCandidate] = []
    found.extend(_approaching_contact(state))
    found.extend(_site_pressure(state))
    found.extend(_trade_windows(state))
    found.extend(_bomb_targets(state))
    found.extend(_clutch_targets(state))
    found.extend(_local_anchors(state))
    found.extend(_execute_handoffs(state))
    found.extend(_early_round_line(state))
    found.extend(_initiative_line(state))
    return _dedupe(found)


def select_primary_event(candidates: list[GeneratedCandidate]) -> GeneratedCandidate | None:
    """Highest-priority P0 event. Engagement lock is not in this list.

    Engagement depends on which POV the arm is already on, so engines apply
    it after this pick: Global Clutch, then in-progress defuse, then
    Engagement Lock, then execute / local anchor / plant / approaching contact,
    then early_round, then mid-round initiative.
    """
    pool = [item for item in candidates if item.decision_unit in P0_UNIT_RANK and item.player_id]
    if not pool:
        return None
    pool.sort(key=_primary_sort_key)
    if pool[0].decision_unit == "local_anchor":
        lifted = _contact_ladder_lift(pool)
        if lifted is not None:
            return lifted
    return pool[0]


def _contact_ladder_lift(pool: list[GeneratedCandidate]) -> GeneratedCandidate | None:
    """v5 policy A (opt-in): the top contact may outrank Local Anchor only.

    Fires only when the contact carries ``contact_ladder_tau`` (flag on), its
    train-calibrated probability is at least that threshold, and every unit
    sorted ahead of it is a local_anchor (never clutch, defuse, execute or
    plant). Engagement Lock is applied later by the engines and still wins.
    """
    contacts = [item for item in pool if item.decision_unit == "approaching_contact"]
    if not contacts:
        return None
    top = contacts[0]
    tau = top.extra.get("contact_ladder_tau")
    p_cal = top.extra.get("contact_rank_p_cal")
    if tau is None or p_cal is None or float(p_cal) < float(tau):
        return None
    ahead = pool[: pool.index(top)]
    if not ahead or any(item.decision_unit != "local_anchor" for item in ahead):
        return None
    reasons = [*(top.extra.get("reason_codes") or ["APPROACHING_CONTACT"]), "CONTACT_LADDER_OVER_ANCHOR"]
    return replace(top, extra={**top.extra, "reason_codes": reasons, "contact_ladder_lift": True})


def rank_contact_set(candidates: list[GeneratedCandidate]) -> list[GeneratedCandidate]:
    """Order the approaching-contact set the way ``select_primary_event`` does.

    The first item is the contact Rule will take when no higher-ranked unit
    (clutch, defuse, anchor, …) wins. This is still one primary event. Tree B
    multi-event Choice is not implemented here.
    """
    pool = [item for item in candidates if item.type == "approaching_contact" and item.player_id]
    pool.sort(key=_primary_sort_key)
    return pool


def candidate_log_rows(candidates: Any) -> list[dict]:
    """候选在**决策日志**里的精简视图。

    **必须带 ``pov_options``**：引擎真正允许切的 POV 是 ``pov_options[].player_id``，
    ``player_id`` 只是它的默认第一名 —— ``_contact_candidate`` 把 ``options`` 按
    ``expression`` 排序后取 ``options[0]`` 当 ``player_id``，**另一个 POV 留在
    ``pov_options`` 里，下游（引擎、评测）看不见**。

    缺了它，"菜单提到了谁"就只能用 ``participants`` 近似；两者对 contact 候选恰好
    相同，对别的候选类型不一定，于是 ``docs/menu-recall-attribution-v0.md`` 里的
    候选上限只能是近似值。

    两个跑批工具（``tools/arm-compare/run_arms.py`` 与
    ``tools/tree-b-attribution/ab_runner.py``）共用本函数，避免各写一份而漂移。
    """
    def g(c: Any, key: str, default: Any = None) -> Any:
        return c.get(key, default) if isinstance(c, dict) else getattr(c, key, default)

    rows: list[dict] = []
    for c in candidates or []:
        rows.append({
            "type": g(c, "type"),
            "participants": list(g(c, "participants", []) or []),
            "player_id": g(c, "player_id"),
            "pov_options": [
                {"player_id": (o.get("player_id") if isinstance(o, dict)
                               else getattr(o, "player_id", None)),
                 "expression": float((o.get("expression") if isinstance(o, dict)
                                      else getattr(o, "expression", 0.0)) or 0.0)}
                for o in (g(c, "pov_options", []) or [])
            ],
        })
    return rows


def candidate_identity(candidate: GeneratedCandidate) -> tuple[Any, ...]:
    """Identity for de-dupe. Contact events are pairs, not a single POV."""
    if candidate.type == "approaching_contact" and candidate.participants:
        return (candidate.type, tuple(sorted(candidate.participants)))
    return (candidate.type, candidate.player_id)


def distance_time_proxy(distance: float, *, speed: float = DISTANCE_TIME_DIVISOR) -> float:
    """Proximity proxy in seconds: distance / run-speed approximation.

    Backward-compatible name: ``t_contact_s``. Not a prediction of engagement time.
    """
    return float(distance) / float(speed)


def global_clutch_player(state: GameState) -> Player | None:
    """P0-1. One side has exactly one alive player and the other has at least two.

    A local 1-vs-many inside an even round is not a global clutch.
    """
    ct = state.alive_players("CT")
    t_side = state.alive_players("T")
    if len(ct) == 1 and len(t_side) >= 2:
        return ct[0]
    if len(t_side) == 1 and len(ct) >= 2:
        return t_side[0]
    return None


def engagement_lock_pov(state: GameState, *, window_ticks: int = TRADE_WINDOW_TICKS) -> str | None:
    """P0-3. Hold the POV that is already inside its own fire / trade window.

    An unrelated death elsewhere on the map does not lock the camera.
    ``meta['trade_window']`` and ``meta['engagement_lock']`` still force the
    lock for fixtures that name the window directly.
    """
    current = state.current_pov
    if not current or not state.pov_is_live(current):
        return None
    if state.meta.get("trade_window") or state.meta.get("engagement_lock"):
        return current
    window = int(state.meta.get("trade_window_ticks", window_ticks))
    fired = False
    for ev in state.recent_events:
        if ev.tick > state.tick:
            continue
        dt = state.tick - ev.tick
        if dt < 0 or dt > window:
            continue
        attacker = _attacker_id(ev.extra)
        if ev.type in KILL_EVENT_TYPES and attacker == current:
            return current
        if ev.type in FIRE_EVENT_TYPES and ev.player_id == current:
            fired = True
    holder = state.player_by_id(current)
    if fired and holder is not None and _enemy_within(state, holder, CONTACT_DISTANCE):
        return current
    return None


def expression_score(features: dict[str, float]) -> float:
    """Weighted readability. Zero-weight keys are reserved for later features."""
    total = 0.0
    for name, weight in POV_READABILITY_WEIGHTS.items():
        total += weight * float(features.get(name, 0.0))
    return total


def readability_features(player: Player, threats: list[Player], *, teammates: int = 0) -> dict[str, float]:
    """Feature vector for one POV against the threats it might have to show.

    ``nearest_facing`` is the v0 proximity × alignment term. ``enemies_in_view``
    lets a slightly farther POV that is actually aimed at the contact beat a
    nearer POV looking the wrong way.
    """
    blank = {name: 0.0 for name in POV_READABILITY_WEIGHTS}
    if not threats or not _placed(player):
        blank["hp"] = _hp_frac(player)
        blank["not_flashed"] = 0.0 if player.flash_duration > 0 else 1.0
        blank["weapon"] = 1.0 if player.weapon else 0.0
        return blank
    nearest = min(threats, key=lambda other: (_distance(player, other), other.id))
    dist = _distance(player, nearest)
    proximity = max(0.0, 1.0 - dist / CONTACT_DISTANCE)
    alignment = _facing_alignment(player, nearest)
    in_view = 0
    for threat in threats:
        if _distance(player, threat) > CONTACT_DISTANCE:
            continue
        if _facing_alignment(player, threat) >= 0.5:
            in_view += 1
    return {
        "nearest_facing": proximity * alignment,
        "enemies_in_view": min(1.0, in_view / 3.0),
        "t_contact": proximity,
        "hp": _hp_frac(player),
        "not_flashed": 0.0 if player.flash_duration > 0 else 1.0,
        "weapon": 1.0 if player.weapon else 0.0,
        "crossfire": 1.0 if teammates > 0 else 0.0,
        "trade_exposed": 1.0 if dist < 250.0 else 0.0,
    }


def log_p0_soft_guard(
    state: GameState,
    *,
    target: str | None,
    event: str | None,
    overridden: list[str],
    blocked: list[str],
) -> None:
    """Record when a soft guard yields to a clear P0, or actually blocks one."""
    if overridden:
        logger.info(
            "P0 overrode soft guard tick=%s current=%s target=%s event=%s guards=%s",
            state.tick,
            state.current_pov,
            target,
            event,
            ",".join(overridden),
        )
    if blocked:
        logger.info(
            "soft guard blocked P0 switch tick=%s current=%s target=%s event=%s guards=%s",
            state.tick,
            state.current_pov,
            target,
            event,
            ",".join(blocked),
        )


def merge_candidate_events(
    existing: list[CandidateEvent],
    generated: list[GeneratedCandidate],
) -> list[CandidateEvent]:
    """Append generated events that are not already present as (type, player_id)."""
    seen = {(ev.type, ev.player_id) for ev in existing}
    merged = list(existing)
    for candidate in generated:
        key = candidate_identity(candidate)
        # CandidateEvent has no participant list; fall back to POV identity
        # when the event object cannot tell two pairs apart.
        pov_key = (candidate.type, candidate.player_id)
        if key in seen or pov_key in seen:
            continue
        seen.add(key)
        seen.add(pov_key)
        merged.append(candidate.as_event())
    return merged


def merge_into_tree_a(
    tree_a: dict[str, Any],
    generated: list[GeneratedCandidate],
) -> dict[str, Any]:
    """Return a shallow copy of Tree A with generated candidates appended."""
    copied = dict(tree_a)
    events = [dict(item) for item in (copied.get("candidate_events_for_tree_b") or []) if isinstance(item, dict)]
    seen = {_payload_identity(item) for item in events}
    for candidate in generated:
        payload = _event_payload(candidate)
        key = _payload_identity(payload)
        if key in seen:
            continue
        seen.add(key)
        events.append(payload)
    copied["candidate_events_for_tree_b"] = events
    return copied


def event_payload(candidate: GeneratedCandidate) -> dict[str, Any]:
    return _event_payload(candidate)


def _event_payload(candidate: GeneratedCandidate) -> dict[str, Any]:
    payload = {
        "type": candidate.type,
        "player_id": candidate.player_id,
        "score": candidate.score,
        "participants": list(candidate.participants),
        "area": candidate.area,
        "evidence": list(candidate.evidence),
        "valid_from_tick": candidate.valid_from_tick,
        "valid_until_tick": candidate.valid_until_tick,
        "decision_unit": candidate.decision_unit,
        "priority": candidate.priority,
        "probability": candidate.probability,
        "impact": candidate.impact,
        "clear_p0": candidate.clear_p0,
        "pov_options": [asdict(opt) for opt in candidate.pov_options],
    }
    # Contact-set fields live in ``extra``; copy the ones Tree B can read
    # without depending on dataclass internals.
    for key in (
        "area_id",
        "distance",
        "distance_time_proxy",
        "t_contact_s",
        "closing_speed",
        "local_numerical_pressure",
        "local_t",
        "local_ct",
        "los",
        "nav_distance",
        "recent_weapon_fire",
        "recent_player_hurt",
        "selection_distance",
        "set_index",
        "candidate_set_k",
        "contact_rank_score",
        "contact_ranker",
    ):
        if key in candidate.extra:
            payload[key] = candidate.extra[key]
    return payload


def _approaching_contact(state: GameState) -> list[GeneratedCandidate]:
    """Up to K spatially distinct T–CT pairs, each with a best expressing POV.

    v0 kept only the global nearest pair. That pair is the true kill pair only
    ~42.6% of the time at -1s (median rank ~3), so the set keeps other fights
    that are not the same cluster. Local multi-contact stays Local Anchor
    (higher rank); Global Clutch stays above both.

    Ranking inside the set can prefer a pair that is already shooting or
    closing over a slightly nearer silent pair. It does not retune
    ``CLEAR_P0_EXPRESSION``. Jev still receives whichever single event
    ``select_primary_event`` picks.
    """
    ts = [p for p in state.alive_players("T") if _placed(p)]
    cts = [p for p in state.alive_players("CT") if _placed(p)]
    pairs: list[tuple[float, Player, Player]] = []
    for attacker in ts:
        for defender in cts:
            dist = _distance(attacker, defender)
            if dist > CONTACT_DISTANCE:
                continue
            pairs.append((dist, attacker, defender))
    pairs.sort(key=lambda item: (item[0], item[1].id, item[2].id))
    ranker = ranker_for(state)
    rank_scores: dict[tuple[str, str], float] = {}
    if ranker is not None:
        # Opt-in (--contact-ranker): learned score first, then the old
        # (distance, ids) order. The CONTACT_DISTANCE gate above, the
        # expression filter and CLEAR_P0 below are unchanged.
        scores = ranker.score_pairs(state, [(a, d) for _dist, a, d in pairs])
        rank_scores = {(a.id, d.id): p for (_dist, a, d), p in zip(pairs, scores)}
        pairs.sort(key=lambda item: (-rank_scores[(item[1].id, item[2].id)], item[0], item[1].id, item[2].id))
    chosen = _spatially_distinct_pairs(pairs, _candidate_k(state), mode=_dedup_mode(state))
    found: list[GeneratedCandidate] = []
    for index, (dist, attacker, defender) in enumerate(chosen):
        candidate = _contact_candidate(
            state,
            dist,
            attacker,
            defender,
            ts=ts,
            cts=cts,
            set_index=index,
            set_k=_candidate_k(state),
        )
        if candidate is not None:
            if ranker is not None:
                candidate.extra["contact_rank_score"] = rank_scores[(attacker.id, defender.id)]
                candidate.extra["contact_ranker"] = ranker.name
                policy = state.meta.get("contact_policy")
                if isinstance(policy, dict):
                    # v5 opt-in policies read a train-OOF calibrated probability.
                    candidate.extra["contact_rank_p_cal"] = ranker.calibrate(rank_scores[(attacker.id, defender.id)])
                    if policy.get("ladder_tau") is not None:
                        candidate.extra["contact_ladder_tau"] = float(policy["ladder_tau"])
                    if policy.get("margin_tau") is not None:
                        candidate.extra["contact_margin_tau"] = float(policy["margin_tau"])
            found.append(candidate)
    return found


def _contact_candidate(
    state: GameState,
    dist: float,
    attacker: Player,
    defender: Player,
    *,
    ts: list[Player],
    cts: list[Player],
    set_index: int,
    set_k: int,
) -> GeneratedCandidate | None:
    proximity = max(0.0, 1.0 - dist / CONTACT_DISTANCE)
    options: list[PovOption] = []
    for player, threat in ((attacker, defender), (defender, attacker)):
        mates = (len(ts) - 1) if player.team == "T" else (len(cts) - 1)
        features = readability_features(player, [threat], teammates=max(0, mates))
        score = expression_score(features)
        options.append(
            PovOption(
                player_id=player.id,
                expression=score,
                features=features,
                evidence=[f"{name}={value:.2f}" for name, value in features.items()],
            )
        )
    options.sort(key=lambda opt: (-opt.expression, opt.player_id))
    focus = options[0]
    if focus.expression < MIN_CONTACT_EXPRESSION and proximity < MIN_CONTACT_PROXIMITY:
        return None
    clear = focus.expression >= CLEAR_P0_EXPRESSION
    cx = (attacker.x + defender.x) / 2.0
    cy = (attacker.y + defender.y) / 2.0
    cz = (attacker.z + defender.z) / 2.0
    proxy = distance_time_proxy(dist)
    closing = _closing_speed(state, attacker, defender)
    local_t, local_ct, pressure = _local_numerical_pressure(state, cx, cy, cz)
    fired, hurt = _pair_combat(state, attacker.id, defender.id)
    area_id = f"cell:{math.floor(cx / LOCAL_ANCHOR_RADIUS)}:{math.floor(cy / LOCAL_ANCHOR_RADIUS)}"
    selection = _selection_distance(dist, hurt=hurt, fire=fired, closing_speed=closing,
                                    eta_mode=state.meta.get("eta_mode"))
    return GeneratedCandidate(
        type="approaching_contact",
        player_id=focus.player_id,
        participants=[attacker.id, defender.id],
        area="proximity",
        evidence=[
            f"distance={dist:.0f}",
            f"threshold={CONTACT_DISTANCE:.0f}",
            f"expression={focus.expression:.2f}",
            f"distance_time_proxy={proxy:.2f}",
            f"area_id={area_id}",
            f"set_index={set_index}",
        ],
        valid_from_tick=state.tick,
        valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
        score=max(proximity, focus.expression),
        extra={
            "reason_codes": ["APPROACHING_CONTACT"],
            # 选择层开关：把 approaching_contact 的 ladder rank 临时提上来
            # （默认不设 → 用 P0_UNIT_RANK 里的 5，逐字等价旧行为）
            **({"contact_rank_override": state.meta["contact_rank_override"]}
               if state.meta.get("contact_rank_override") is not None else {}),
            "area_id": area_id,
            "distance": dist,
            "distance_time_proxy": proxy,
            # Alias kept so older readers of t_contact_s still see the proxy.
            "t_contact_s": proxy,
            "closing_speed": closing,
            "local_numerical_pressure": pressure,
            "local_t": local_t,
            "local_ct": local_ct,
            # Hooks for a later nav / LOS pass. Geometry-only v1 leaves them empty.
            "los": None,
            "nav_distance": None,
            "recent_weapon_fire": fired,
            "recent_player_hurt": hurt,
            "selection_distance": selection,
            "set_index": set_index,
            "candidate_set_k": set_k,
        },
        decision_unit="approaching_contact",
        priority="P0-2",
        probability=proximity,
        impact=0.55,
        pov_options=options,
        clear_p0=clear,
    )


def _site_pressure(state: GameState) -> list[GeneratedCandidate]:
    """Legacy count/role signal. Global 1vX is clutch, not this unit."""
    ct = state.alive_players("CT")
    t_side = state.alive_players("T")
    lone: Player | None = None
    many: list[Player] = []
    if len(ct) == 1 and len(t_side) >= 3:
        lone, many = ct[0], t_side
    elif len(t_side) == 1 and len(ct) >= 3:
        lone, many = t_side[0], ct
    else:
        for player in ct:
            if player.role == "site_anchor" or "site_anchor" in player.tags:
                if len(t_side) >= 3 and len(t_side) >= len(ct):
                    lone, many = player, t_side
                    break
    if lone is None:
        return []
    area = state.bomb.site or "site"
    return [
        GeneratedCandidate(
            type="site_pressure",
            player_id=lone.id,
            participants=[lone.id, *[p.id for p in many[:4]]],
            area=area,
            evidence=[f"many={len(many)}", f"lone={lone.id}"],
            valid_from_tick=state.tick,
            valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
            score=0.85,
            impact=0.5,
        )
    ]


def _trade_windows(state: GameState) -> list[GeneratedCandidate]:
    found: list[GeneratedCandidate] = []
    for ev in state.recent_events:
        if ev.type not in KILL_EVENT_TYPES:
            continue
        dt = state.tick - ev.tick
        if dt < 0 or dt > TRADE_WINDOW_TICKS:
            continue
        attacker = _attacker_id(ev.extra)
        participants = [pid for pid in (ev.player_id, attacker) if pid]
        deduped: list[str] = []
        for pid in participants:
            if pid not in deduped:
                deduped.append(pid)
        focus = deduped[0] if deduped else None
        if attacker and ev.player_id:
            victim = state.player_by_id(ev.player_id)
            if victim is not None and not victim.alive:
                focus = attacker
        found.append(
            GeneratedCandidate(
                type="trade_window",
                player_id=focus,
                participants=deduped,
                area="trade",
                evidence=[f"kill_tick={ev.tick}", f"event={ev.type}"],
                valid_from_tick=ev.tick,
                valid_until_tick=ev.tick + TRADE_WINDOW_TICKS,
                score=0.75,
                probability=0.8,
                impact=0.7,
            )
        )
    return found


def _bomb_targets(state: GameState) -> list[GeneratedCandidate]:
    bomb = state.bomb
    area = bomb.site or "site"
    if bomb.state == "planted":
        lone = global_clutch_player(state)
        planter = bomb.carrier_id or _recent_bomb_player(state, "bomb_planted")
        cts = [p.id for p in state.alive_players("CT")[:3]]
        if lone is not None:
            focus = lone.id
            evidence = ["bomb=planted", "pov=global_clutch"]
        else:
            focus = cts[0] if cts else planter
            evidence = ["bomb=planted"]
        participants = [pid for pid in [planter, focus, *cts] if pid]
        deduped = list(dict.fromkeys(participants))
        options = _static_options(deduped, focus)
        return [
            GeneratedCandidate(
                type="plant",
                player_id=focus,
                participants=deduped,
                area=area,
                evidence=evidence,
                valid_from_tick=bomb.plant_tick or state.tick,
                valid_until_tick=(bomb.plant_tick or state.tick) + 40 * 64,
                score=0.8,
                extra={"reason_codes": ["PLANT"]},
                decision_unit="plant",
                priority="P0-4",
                probability=0.7,
                impact=0.75,
                pov_options=options,
                clear_p0=True,
            )
        ]
    if bomb.state == "defusing":
        hero = _defuse_hero(state)
        if hero is None:
            return []
        return [
            GeneratedCandidate(
                type="defuse",
                player_id=hero.id,
                participants=[hero.id],
                area=area,
                evidence=["bomb=defusing"],
                valid_from_tick=state.tick,
                valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
                score=0.95,
                extra={"reason_codes": ["DEFUSE", "CLUTCH"]},
                decision_unit="defuse",
                priority="P0-4",
                probability=0.9,
                impact=0.95,
                pov_options=_static_options([hero.id], hero.id),
                clear_p0=True,
            )
        ]
    return []


def _clutch_targets(state: GameState) -> list[GeneratedCandidate]:
    lone = global_clutch_player(state)
    if lone is None:
        return []
    alive = [p.id for p in state.alive_players()]
    return [
        GeneratedCandidate(
            type="clutch",
            player_id=lone.id,
            participants=alive,
            area="clutch",
            evidence=[
                f"ct={len(state.alive_players('CT'))}",
                f"t={len(state.alive_players('T'))}",
                "scope=global",
            ],
            valid_from_tick=state.tick,
            valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
            score=0.9,
            extra={"reason_codes": ["CLUTCH", "FEW_SIDE_PRIORITY"]},
            decision_unit="global_clutch",
            priority="P0-1",
            probability=0.95,
            impact=1.0,
            pov_options=_static_options([lone.id], lone.id),
            clear_p0=True,
        )
    ]


def _local_anchors(state: GameState) -> list[GeneratedCandidate]:
    """P0-2. Local 1–2 vs many. Never emitted for a global clutch."""
    if global_clutch_player(state) is not None:
        return []
    found: list[GeneratedCandidate] = []
    for pocket in _anchor_pockets(state):
        found.append(pocket)
    found.extend(_role_anchor(state, existing={item.player_id for item in found}))
    return found


def _anchor_pockets(state: GameState) -> list[GeneratedCandidate]:
    placed = [p for p in state.alive_players() if _placed(p)]
    found: list[GeneratedCandidate] = []
    for component in _components(placed, LOCAL_ANCHOR_RADIUS):
        cts = [p for p in component if p.team == "CT"]
        ts = [p for p in component if p.team == "T"]
        if not cts or not ts:
            continue
        few, many = (cts, ts) if len(cts) <= len(ts) else (ts, cts)
        if not (1 <= len(few) <= 2 and len(many) >= 2):
            continue
        options: list[PovOption] = []
        for player in component:
            threats = ts if player.team == "CT" else cts
            mates = len(cts) - 1 if player.team == "CT" else len(ts) - 1
            features = readability_features(player, threats, teammates=max(0, mates))
            score = expression_score(features)
            options.append(
                PovOption(
                    player_id=player.id,
                    expression=score,
                    features=features,
                    evidence=[f"{name}={value:.2f}" for name, value in features.items()],
                )
            )
        options.sort(key=lambda opt: (-opt.expression, opt.player_id))
        best = options[0]
        area = state.bomb.site or "choke"
        clear = best.expression >= CLEAR_P0_EXPRESSION
        found.append(
            GeneratedCandidate(
                type="local_anchor",
                player_id=best.player_id,
                participants=[p.id for p in component],
                area=area,
                evidence=[
                    f"few={len(few)}",
                    f"many={len(many)}",
                    f"expression={best.expression:.2f}",
                    "scope=local",
                ],
                valid_from_tick=state.tick,
                valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
                score=max(best.expression, 0.5),
                extra={"reason_codes": ["LOCAL_ANCHOR"]},
                decision_unit="local_anchor",
                priority="P0-2",
                probability=min(1.0, 0.4 + 0.2 * len(many)),
                impact=0.8,
                pov_options=options,
                clear_p0=clear,
            )
        )
    return found


def _role_anchor(state: GameState, *, existing: set[str | None]) -> list[GeneratedCandidate]:
    """Tag/role anchor used by the Stage-0 site fixtures. Clear P0."""
    ct_n, t_n = state.alive_counts()
    found: list[GeneratedCandidate] = []
    for player in state.alive_players("CT"):
        if player.role != "site_anchor" and "site_anchor" not in player.tags:
            continue
        counts = t_n >= 3 and t_n >= ct_n
        tagged = "execute_buildup" in state.tags or "site_pressure" in state.tags
        if not counts and not tagged:
            continue
        if player.id in existing:
            continue
        many = [p.id for p in state.alive_players("T")[:4]]
        found.append(
            GeneratedCandidate(
                type="local_anchor",
                player_id=player.id,
                participants=[player.id, *many],
                area=state.bomb.site or "site",
                evidence=["role=site_anchor", "scope=local"],
                valid_from_tick=state.tick,
                valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
                score=0.85,
                extra={"reason_codes": ["SITE_ANCHOR", "EXECUTE_BUILDUP", "LOCAL_ANCHOR"]},
                decision_unit="local_anchor",
                priority="P0-2",
                probability=0.7,
                impact=0.85,
                pov_options=_static_options([player.id], player.id),
                clear_p0=True,
            )
        )
        existing.add(player.id)
    return found


def _execute_handoffs(state: GameState) -> list[GeneratedCandidate]:
    if "execute_imminent" not in state.tags and state.meta.get("execute_imminent") is not True:
        return []
    anchor: Player | None = None
    for player in state.alive_players("CT"):
        if player.role == "site_anchor" or "site_anchor" in player.tags or "ct_anchor" in player.tags:
            anchor = player
            break
    if anchor is None:
        cts = state.alive_players("CT")
        anchor = cts[0] if cts else None
    if anchor is None:
        return []
    return [
        GeneratedCandidate(
            type="execute_handoff",
            player_id=anchor.id,
            participants=[anchor.id],
            area=state.bomb.site or "site",
            evidence=["execute_imminent"],
            valid_from_tick=state.tick,
            valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
            score=0.82,
            extra={"reason_codes": ["EXECUTE_HANDOFF", "SITE_ANCHOR"]},
            decision_unit="execute_handoff",
            priority="P0-2",
            probability=0.75,
            impact=0.84,
            pov_options=_static_options([anchor.id], anchor.id),
            clear_p0=True,
        )
    ]



def is_early_round(state: GameState) -> bool:
    """True for freeze+~20s while bomb is still the pre-plant story."""
    return (
        "round_phase=early" in state.tags
        or state.meta.get("round_phase") == "early"
        or "early_round" in state.tags
        or (state.phase == "live" and state.round_clock is not None and state.round_clock >= 100)
    )


def early_round_focus(state: GameState) -> Player | None:
    """Shared early-round POV: tagged entry/mid_controller, else T push tip.

    Without roles (live demos), list-order first-T disagreed with Jev Choice on
    the initiative tip and cascaded hold. Tip fallback keeps early_round above
    initiative as a *unit* while binding both engines to the same player.
    """
    if not is_early_round(state):
        return None
    for player in state.alive_players("T"):
        if player.role == "entry" or "entry" in player.tags or "mid_controller" in player.tags:
            return player
    return _initiative_tip(state)


def _early_round_line(state: GameState) -> list[GeneratedCandidate]:
    """P1 early-round candidate. Rank above initiative; entry prior else tip."""
    focus = early_round_focus(state)
    if focus is None:
        return []
    tip = _initiative_tip(state)
    evidence = [f"focus={focus.id}"]
    if tip is not None:
        evidence.append(f"tip={tip.id}")
        if tip.id == focus.id:
            evidence.append("focus=tip")
        else:
            evidence.append("focus=entry_prior")
    options = [
        PovOption(
            player_id=focus.id,
            expression=0.70,
            features={"early_round": 1.0},
            evidence=list(evidence),
        )
    ]
    return [
        GeneratedCandidate(
            type="early_round",
            player_id=focus.id,
            participants=[focus.id],
            area="early_round",
            evidence=evidence,
            valid_from_tick=state.tick,
            valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
            score=0.70,
            extra={"reason_codes": ["EARLY_ROUND_T_BIAS"]},
            decision_unit="early_round",
            priority="P1",
            probability=0.6,
            impact=0.35,
            pov_options=options,
            clear_p0=False,
        )
    ]


def _initiative_tip(state: GameState) -> Player | None:
    """Tip of the T push (or bomb carrier when known). None if sides not placed."""
    if state.bomb.state not in ("carried", "dropped"):
        return None
    if global_clutch_player(state) is not None:
        return None
    ts = [p for p in state.alive_players("T") if _placed(p)]
    cts = [p for p in state.alive_players("CT") if _placed(p)]
    if not ts or not cts:
        return None
    ranked: list[tuple[float, Player]] = []
    for attacker in ts:
        nearest = min(_distance(attacker, defender) for defender in cts)
        ranked.append((nearest, attacker))
    ranked.sort(key=lambda item: (item[0], item[1].id))
    carrier_id = state.bomb.carrier_id
    if carrier_id:
        for _, player in ranked:
            if player.id == carrier_id:
                return player
    return ranked[0][1]


def _initiative_line(state: GameState) -> list[GeneratedCandidate]:
    """P1 mid-round story: tip of the T push when no closer P0 contact exists.

    Emits whenever bomb is still carried/dropped and both sides have placed
    alive players. Rank 7 so clutch / anchor / approaching_contact / early_round
    win first. Engines keep early_round ahead of this unit for the first ~20s.
    """
    focus = _initiative_tip(state)
    if focus is None:
        return []
    ts = [p for p in state.alive_players("T") if _placed(p)]
    cts = [p for p in state.alive_players("CT") if _placed(p)]
    ranked: list[tuple[float, Player]] = []
    for attacker in ts:
        nearest = min(_distance(attacker, defender) for defender in cts)
        ranked.append((nearest, attacker))
    ranked.sort(key=lambda item: (item[0], item[1].id))
    carrier_id = state.bomb.carrier_id

    options: list[PovOption] = []
    seen: set[str] = set()
    ordered: list[tuple[float, Player]] = []
    if carrier_id:
        for dist, player in ranked:
            if player.id == carrier_id:
                ordered.append((dist, player))
                seen.add(player.id)
                break
    for dist, player in ranked:
        if player.id in seen:
            continue
        ordered.append((dist, player))
        seen.add(player.id)
        if len(ordered) >= 3:
            break

    for dist, player in ordered:
        features = readability_features(player, cts[:3], teammates=max(0, len(ts) - 1))
        # Advancement: closer to CT line reads as holding initiative.
        advance = max(0.0, 1.0 - dist / 3000.0)
        features = dict(features)
        features["t_contact"] = max(float(features.get("t_contact", 0.0)), advance)
        score = expression_score(features)
        # Prefer carrier slightly when known.
        if carrier_id and player.id == carrier_id:
            score = min(1.0, score + 0.08)
        options.append(
            PovOption(
                player_id=player.id,
                expression=score,
                features=features,
                evidence=[
                    f"advance={advance:.2f}",
                    f"dist_ct={dist:.0f}",
                    *(["bomb_carrier"] if carrier_id and player.id == carrier_id else []),
                ],
            )
        )
    options.sort(key=lambda opt: (-opt.expression, opt.player_id))
    # Keep focus as event POV: tip of push (or carrier), not merely best aim.
    focus_opt = next((opt for opt in options if opt.player_id == focus.id), None)
    if focus_opt is None:
        return []
    tip_dist = next(dist for dist, player in ranked if player.id == focus.id)
    return [
        GeneratedCandidate(
            type="initiative",
            player_id=focus.id,
            participants=[p.id for _, p in ordered],
            area="mid_round",
            evidence=[
                f"tip={focus.id}",
                f"dist_ct={tip_dist:.0f}",
                f"t_alive={len(ts)}",
                f"ct_alive={len(cts)}",
            ],
            valid_from_tick=state.tick,
            valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
            # ~early_round (0.7): enough margin vs empty story to leave DEFAULT_KEEP,
            # but clear_p0=False so Soft Guard still holds a live engagement story.
            score=max(0.68, focus_opt.expression),
            extra={"reason_codes": ["INITIATIVE", "MID_ROUND"]},
            decision_unit="initiative",
            priority="P1",
            probability=0.55,
            impact=0.4,
            pov_options=options,
            clear_p0=False,
        )
    ]


def _defuse_hero(state: GameState) -> Player | None:
    bomb = state.bomb
    if bomb.state not in ("planted", "defusing"):
        return None
    if bomb.state != "defusing" and not bomb.defuser_id:
        return None
    if bomb.defuser_id:
        player = state.player_by_id(bomb.defuser_id)
        if player and player.alive:
            if state.alive_players("T") or "defuse_hero" in state.tags:
                return player
    for player in state.alive_players("CT"):
        if "defusing" in player.tags or player.role == "defuser":
            return player
    return None


def _recent_bomb_player(state: GameState, event_type: str) -> str | None:
    best: tuple[int, str] | None = None
    for ev in state.recent_events:
        if ev.type != event_type or not ev.player_id or ev.tick > state.tick:
            continue
        if best is None or ev.tick >= best[0]:
            best = (ev.tick, ev.player_id)
    return None if best is None else best[1]


def _static_options(player_ids: list[str], focus: str | None) -> list[PovOption]:
    options: list[PovOption] = []
    for pid in dict.fromkeys(player_ids):
        score = 1.0 if pid == focus else 0.4
        options.append(
            PovOption(
                player_id=pid,
                expression=score,
                features={"event_focus": score},
                evidence=["event_bound"],
            )
        )
    return options


def _components(players: list[Player], radius: float) -> list[list[Player]]:
    remaining = {player.id: player for player in players}
    groups: list[list[Player]] = []
    for start_id in list(remaining):
        if start_id not in remaining:
            continue
        stack = [remaining.pop(start_id)]
        group = [stack[0]]
        while stack:
            current = stack.pop()
            for other_id, other in list(remaining.items()):
                if _distance(current, other) <= radius:
                    group.append(other)
                    stack.append(other)
                    del remaining[other_id]
        groups.append(group)
    return groups


def _enemy_within(state: GameState, player: Player, radius: float) -> bool:
    if not _placed(player):
        return False
    for other in state.alive_players():
        if other.team == player.team or not _placed(other):
            continue
        if _distance(player, other) <= radius:
            return True
    return False


def _attacker_id(extra: dict[str, Any] | None) -> str | None:
    if not extra:
        return None
    raw = extra.get("attacker_id") or extra.get("attacker_name")
    if raw is None:
        return None
    return str(raw)


def _dedupe(found: list[GeneratedCandidate]) -> list[GeneratedCandidate]:
    seen: set[tuple[Any, ...]] = set()
    out: list[GeneratedCandidate] = []
    for candidate in found:
        key = candidate_identity(candidate)
        if key in seen:
            continue
        seen.add(key)
        out.append(candidate)
    return out


def _primary_sort_key(item: GeneratedCandidate) -> tuple[Any, ...]:
    """P0 rank, then clear_p0, then contact-set selection distance.

    Non-contact units leave ``selection_distance`` unset, so they keep the
    previous impact/score order among themselves. Contact units use it so a
    slightly farther pair that is already fighting can beat the global nearest
    silent pair. ``CLEAR_P0_EXPRESSION`` is not part of this key's tuning.
    """
    extra = item.extra or {}
    if item.type == "approaching_contact" and extra.get("contact_rank_score") is not None:
        # Only with the opt-in contact ranker: higher learned score first.
        distance_key = -float(extra["contact_rank_score"])
    elif item.type == "approaching_contact" and extra.get("selection_distance") is not None:
        distance_key = float(extra["selection_distance"])
    else:
        distance_key = 0.0
    rank = P0_UNIT_RANK[item.decision_unit]
    if item.decision_unit == "approaching_contact":
        ov = extra.get("contact_rank_override")
        if ov is not None:
            rank = float(ov)
    return (
        rank,
        0 if item.clear_p0 else 1,
        distance_key,
        -item.impact,
        -item.score,
        item.player_id or "",
    )


def _payload_identity(item: dict[str, Any]) -> tuple[Any, ...]:
    if str(item.get("type")) == "approaching_contact" and item.get("participants"):
        parts = tuple(sorted(str(pid) for pid in item["participants"]))
        return ("approaching_contact", parts)
    return (str(item.get("type")), item.get("player_id"))


def _candidate_k(state: GameState) -> int:
    raw = state.meta.get("candidate_set_k", DEFAULT_CANDIDATE_K)
    try:
        k = int(raw)
    except (TypeError, ValueError):
        k = DEFAULT_CANDIDATE_K
    return max(1, k)


def _dedup_mode(state: GameState) -> str:
    """候选去重模式（默认 strict = 原行为）。

    ``strict``      共享参与者或中心点 < separation 都丢弃（历史行为）
    ``allow_shared`` 只按中心点丢弃（允许同一玩家同时出现在多条边上）
    ``none``        不做空间去重，纯按距离取 Top-K
    """
    raw = state.meta.get("candidate_dedup_mode", "strict")
    return raw if raw in ("strict", "allow_shared", "none") else "strict"


def _spatially_distinct_pairs(
    pairs: list[tuple[float, Player, Player]],
    k: int,
    *,
    separation: float = LOCAL_ANCHOR_RADIUS,
    mode: str = "strict",
) -> list[tuple[float, Player, Player]]:
    """Greedy nearest-first pick of pairs that are not the same fight.

    A later pair is dropped when it shares a participant or its centroid sits
    inside ``separation`` of an already chosen fight. ``separation`` is the
    local-anchor radius used as a same-fight dedup, not a contact-time knob.

    ``mode`` relaxes those two drops for diagnosis (see ``_dedup_mode``);
    ``strict`` reproduces the historical behaviour exactly.
    """
    chosen: list[tuple[float, Player, Player, tuple[float, float, float], set[str]]] = []
    for dist, attacker, defender in pairs:
        centroid = (
            (attacker.x + defender.x) / 2.0,
            (attacker.y + defender.y) / 2.0,
            (attacker.z + defender.z) / 2.0,
        )
        parts = {attacker.id, defender.id}
        same_fight = False
        if mode != "none":
            for _dist, _a, _b, prev_c, prev_parts in chosen:
                if mode == "strict" and parts & prev_parts:
                    same_fight = True
                    break
                if _xyz_distance(centroid, prev_c) < separation:
                    same_fight = True
                    break
        if same_fight:
            continue
        chosen.append((dist, attacker, defender, centroid, parts))
        if len(chosen) >= k:
            break
    return [(dist, attacker, defender) for dist, attacker, defender, _c, _parts in chosen]


def _selection_distance(
    dist: float,
    *,
    hurt: bool,
    fire: bool,
    closing_speed: float | None,
    eta_mode: str | None = None,
) -> float:
    """Lower is better inside the contact set. Not a CLEAR_P0 threshold.

    ``eta_mode="closing_speed"`` ranks by measured time-to-contact
    (``dist / closing_rate``, clamped) instead of distance-minus-credit, so a
    pair sprinting at each other outranks a nearer pair that is standing still.
    Default ``None`` keeps the old key exactly.
    """
    if eta_mode == "closing_speed" and closing_speed is not None and closing_speed > 0:
        speed = min(max(float(closing_speed), DISTANCE_TIME_DIVISOR * 0.5),
                    DISTANCE_TIME_DIVISOR * 3.0)
        return dist / speed
    credit = 0.0
    if hurt:
        credit += HURT_DISTANCE_CREDIT
    elif fire:
        credit += FIRE_DISTANCE_CREDIT
    if closing_speed is not None and closing_speed > 0:
        credit += min(float(closing_speed), DISTANCE_TIME_DIVISOR) * CLOSING_CREDIT_SECONDS
    return max(0.0, dist - credit)


def _closing_speed(state: GameState, attacker: Player, defender: Player) -> float | None:
    """Positive when the pair's separation is shrinking, units per second.

    Uses ``state.meta['prev_positions']`` when StateBuilder (or a fixture)
    stored the previous sample. Returns None when no tick delta is available.
    """
    prev = state.meta.get("prev_positions")
    if not isinstance(prev, dict):
        return None
    pa = prev.get(attacker.id)
    pb = prev.get(defender.id)
    if not isinstance(pa, dict) or not isinstance(pb, dict):
        return None
    try:
        prev_dist = math.sqrt(
            (float(pa["x"]) - float(pb["x"])) ** 2
            + (float(pa["y"]) - float(pb["y"])) ** 2
            + (float(pa["z"]) - float(pb["z"])) ** 2
        )
        prev_tick = int(pa.get("tick", pb.get("tick")))
    except (KeyError, TypeError, ValueError):
        return None
    dt_ticks = state.tick - prev_tick
    if dt_ticks <= 0:
        return None
    rate = _tick_rate(state)
    dt = dt_ticks / rate
    if dt <= 0:
        return None
    return (prev_dist - _distance(attacker, defender)) / dt


def _tick_rate(state: GameState) -> float:
    raw = state.meta.get("tick_rate")
    try:
        rate = float(raw) if raw is not None else 0.0
    except (TypeError, ValueError):
        rate = 0.0
    if rate > 0:
        return rate
    if state.t_sec:
        return state.tick / state.t_sec
    return 64.0


def _local_numerical_pressure(
    state: GameState, cx: float, cy: float, cz: float
) -> tuple[int, int, float]:
    """0 = locally even, 1 = one side holds every alive player in the radius."""
    local_t = 0
    local_ct = 0
    for player in state.alive_players():
        if not _placed(player):
            continue
        dist = math.sqrt((player.x - cx) ** 2 + (player.y - cy) ** 2 + (player.z - cz) ** 2)
        if dist > LOCAL_ANCHOR_RADIUS:
            continue
        if player.team == "T":
            local_t += 1
        elif player.team == "CT":
            local_ct += 1
    total = local_t + local_ct
    pressure = (abs(local_t - local_ct) / total) if total else 0.0
    return local_t, local_ct, pressure


def _pair_combat(state: GameState, attacker_id: str, defender_id: str) -> tuple[bool, bool]:
    """Whether this pair, not some other fight, recently fired or took damage."""
    pair = {attacker_id, defender_id}
    fired = False
    hurt = False
    for ev in state.recent_events:
        if ev.tick > state.tick:
            continue
        actors = _event_actors(ev)
        if not actors & pair:
            continue
        if ev.type == "weapon_fire" and actors & pair:
            fired = True
        elif ev.type == "player_hurt" and actors and actors <= pair:
            hurt = True
    return fired, hurt


def _event_actors(ev: Any) -> set[str]:
    actors: set[str] = set()
    if getattr(ev, "player_id", None):
        actors.add(str(ev.player_id))
    attacker = _attacker_id(getattr(ev, "extra", None))
    if attacker:
        actors.add(attacker)
    return actors


def _xyz_distance(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + (a[2] - b[2]) ** 2)


def _placed(player: Player) -> bool:
    return not (player.x == 0.0 and player.y == 0.0 and player.z == 0.0)


def _distance(a: Player, b: Player) -> float:
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


def _hp_frac(player: Player) -> float:
    return max(0.0, min(1.0, player.hp / 100.0))


def _facing_alignment(player: Player, other: Player) -> float:
    """1 when ``player`` yaw looks at ``other``. v0 yaw: 0 = +x, 90 = +y."""
    dx = other.x - player.x
    dy = other.y - player.y
    if dx == 0.0 and dy == 0.0:
        return 1.0
    desired = math.degrees(math.atan2(dy, dx))
    delta = abs((player.yaw - desired + 180.0) % 360.0 - 180.0)
    if delta >= 90.0:
        return 0.0
    return 1.0 - delta / 90.0
