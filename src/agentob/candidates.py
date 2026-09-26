"""Candidate Event Generator v0.

Turns a causal GameState (information at or before T only) into observer
candidates. Callers must not pass future events.

Editorial order (docs/ob-priority-ladder-v0.md):

    Candidate Events → P0 event → POV that expresses that event → KEEP/SWITCH

Each candidate is an event with bound POV options. ``player_id`` is the POV
that currently expresses the event best, not a server-wide frag ranking.
"""

from __future__ import annotations

import logging
import math
from dataclasses import asdict, dataclass, field
from typing import Any

from agentob.models import CandidateEvent, GameState, Player


CONTACT_DISTANCE = 1000.0
# Choke radius for P0-2. Tighter than approaching-contact so a nearby 1v1
# does not swallow a different site's players.
LOCAL_ANCHOR_RADIUS = 700.0
TRADE_WINDOW_TICKS = 128
CANDIDATE_HOLD_TICKS = 128
CLEAR_P0_EXPRESSION = 0.45
KILL_EVENT_TYPES = frozenset({"player_death", "kill", "player_killed"})
FIRE_EVENT_TYPES = frozenset({"weapon_fire", "player_hurt"})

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
    return _dedupe(found)


def select_primary_event(candidates: list[GeneratedCandidate]) -> GeneratedCandidate | None:
    """Highest-priority P0 event. Engagement lock is not in this list.

    Engagement depends on which POV the arm is already on, so engines apply
    it after this pick: Global Clutch, then in-progress defuse, then
    Engagement Lock, then execute / local anchor / plant.
    """
    pool = [item for item in candidates if item.decision_unit in P0_UNIT_RANK and item.player_id]
    if not pool:
        return None
    pool.sort(
        key=lambda item: (
            P0_UNIT_RANK[item.decision_unit],
            0 if item.clear_p0 else 1,
            -item.impact,
            -item.score,
            item.player_id or "",
        )
    )
    return pool[0]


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
        key = (candidate.type, candidate.player_id)
        if key in seen:
            continue
        seen.add(key)
        merged.append(candidate.as_event())
    return merged


def merge_into_tree_a(
    tree_a: dict[str, Any],
    generated: list[GeneratedCandidate],
) -> dict[str, Any]:
    """Return a shallow copy of Tree A with generated candidates appended."""
    copied = dict(tree_a)
    events = [dict(item) for item in (copied.get("candidate_events_for_tree_b") or []) if isinstance(item, dict)]
    seen = {(str(item.get("type")), item.get("player_id")) for item in events}
    for candidate in generated:
        key = (candidate.type, candidate.player_id)
        if key in seen:
            continue
        seen.add(key)
        events.append(_event_payload(candidate))
    copied["candidate_events_for_tree_b"] = events
    return copied


def event_payload(candidate: GeneratedCandidate) -> dict[str, Any]:
    return _event_payload(candidate)


def _event_payload(candidate: GeneratedCandidate) -> dict[str, Any]:
    return {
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


def _approaching_contact(state: GameState) -> list[GeneratedCandidate]:
    ts = [p for p in state.alive_players("T") if _placed(p)]
    cts = [p for p in state.alive_players("CT") if _placed(p)]
    best: tuple[float, Player, Player] | None = None
    for attacker in ts:
        for defender in cts:
            dist = _distance(attacker, defender)
            if dist > CONTACT_DISTANCE:
                continue
            if best is None or dist < best[0]:
                best = (dist, attacker, defender)
    if best is None:
        return []
    dist, attacker, defender = best
    return [
        GeneratedCandidate(
            type="approaching_contact",
            player_id=attacker.id,
            participants=[attacker.id, defender.id],
            area="proximity",
            evidence=[f"distance={dist:.0f}", f"threshold={CONTACT_DISTANCE:.0f}"],
            valid_from_tick=state.tick,
            valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
            score=max(0.0, 1.0 - dist / CONTACT_DISTANCE),
            probability=max(0.0, 1.0 - dist / CONTACT_DISTANCE),
            impact=0.4,
        )
    ]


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
    seen: set[tuple[str, str | None]] = set()
    out: list[GeneratedCandidate] = []
    for candidate in found:
        key = (candidate.type, candidate.player_id)
        if key in seen:
            continue
        seen.add(key)
        out.append(candidate)
    return out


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
