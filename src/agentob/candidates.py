"""Candidate Event Generator v0.

Turns a causal GameState (information at or before T only) into observer
candidates. Callers must not pass future events. Each candidate names who is
involved, where it is, why it was emitted, and the ticks it stays valid.

These feed RuleBaseline and JevEditorial through ``candidate_events`` and,
when a Tree A bundle is present, a copy under ``candidate_events_for_tree_b``.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any

from agentob.models import CandidateEvent, GameState, Player


CONTACT_DISTANCE = 1000.0
TRADE_WINDOW_TICKS = 128
CANDIDATE_HOLD_TICKS = 128
KILL_EVENT_TYPES = frozenset({"player_death", "kill", "player_killed"})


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

    def as_dict(self) -> dict[str, Any]:
        raw = asdict(self)
        return raw

    def as_event(self) -> CandidateEvent:
        return CandidateEvent(type=self.type, score=self.score, player_id=self.player_id)


def generate_candidates(state: GameState) -> list[GeneratedCandidate]:
    """Emit v0 candidates from this snapshot. Uses only fields already on ``state``."""
    found: list[GeneratedCandidate] = []
    found.extend(_approaching_contact(state))
    found.extend(_site_pressure(state))
    found.extend(_trade_windows(state))
    found.extend(_bomb_targets(state))
    found.extend(_clutch_targets(state))
    return _dedupe(found)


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
        events.append(
            {
                "type": candidate.type,
                "player_id": candidate.player_id,
                "score": candidate.score,
                "participants": list(candidate.participants),
                "area": candidate.area,
                "evidence": list(candidate.evidence),
                "valid_from_tick": candidate.valid_from_tick,
                "valid_until_tick": candidate.valid_until_tick,
            }
        )
    copied["candidate_events_for_tree_b"] = events
    return copied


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
        )
    ]


def _site_pressure(state: GameState) -> list[GeneratedCandidate]:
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
        attacker = None
        if ev.extra:
            attacker = ev.extra.get("attacker_id") or ev.extra.get("attacker_name")
        participants = [pid for pid in (ev.player_id, None if attacker is None else str(attacker)) if pid]
        # unique, keep order
        deduped: list[str] = []
        for pid in participants:
            if pid not in deduped:
                deduped.append(pid)
        focus = deduped[0] if deduped else None
        if attacker and ev.player_id:
            victim = state.player_by_id(ev.player_id)
            if victim is not None and not victim.alive:
                focus = str(attacker)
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
            )
        )
    return found


def _bomb_targets(state: GameState) -> list[GeneratedCandidate]:
    bomb = state.bomb
    area = bomb.site or "site"
    if bomb.state == "planted":
        cts = [p.id for p in state.alive_players("CT")[:3]]
        participants = [pid for pid in [bomb.carrier_id, *cts] if pid]
        return [
            GeneratedCandidate(
                type="plant",
                player_id=cts[0] if cts else bomb.carrier_id,
                participants=participants,
                area=area,
                evidence=["bomb=planted"],
                valid_from_tick=bomb.plant_tick or state.tick,
                valid_until_tick=(bomb.plant_tick or state.tick) + 40 * 64,
                score=0.8,
            )
        ]
    if bomb.state == "defusing" and bomb.defuser_id:
        return [
            GeneratedCandidate(
                type="defuse",
                player_id=bomb.defuser_id,
                participants=[bomb.defuser_id],
                area=area,
                evidence=["bomb=defusing"],
                valid_from_tick=state.tick,
                valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
                score=0.95,
            )
        ]
    return []


def _clutch_targets(state: GameState) -> list[GeneratedCandidate]:
    ct = state.alive_players("CT")
    t_side = state.alive_players("T")
    lone: Player | None = None
    if len(ct) == 1 and len(t_side) > 1:
        lone = ct[0]
    elif len(t_side) == 1 and len(ct) > 1:
        lone = t_side[0]
    if lone is None:
        return []
    alive = [p.id for p in ct + t_side]
    return [
        GeneratedCandidate(
            type="clutch",
            player_id=lone.id,
            participants=alive,
            area="clutch",
            evidence=[f"ct={len(ct)}", f"t={len(t_side)}"],
            valid_from_tick=state.tick,
            valid_until_tick=state.tick + CANDIDATE_HOLD_TICKS,
            score=0.9,
        )
    ]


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
