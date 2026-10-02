"""Automatic Tree A for Mirage round 1.

``build_tree_a`` reads one causal ``GameState`` (the object ``StateBuilder.at``
already limited to tick ≤ T) and the candidate list from ``generate_candidates``.
It does not take a demo, a parquet path, or any event after T. A future event
left on the state is refused.

Lines are the three question-sheet lanes (``B_apps``, ``mid``,
``A_palace_ramp``). A player is assigned to the nearest anchor in the XY
plane. Anchors are published setpos points, plus approach points interpolated
between T spawn and those anchors. This is not a nav mesh.

``has_smoke`` is true only when the active weapon or ``inventory`` mentions a
smoke. ``parse_demo`` does not export holstered grenades, so a holstered smoke
stays false. The bomb carrier is whoever holds ``weapon_c4`` or
``bomb.carrier_id`` while the bomb is still carried.
"""

from __future__ import annotations

import math
from typing import Any

from agentob.candidates import (
    DISTANCE_TIME_DIVISOR,
    _closing_speed,
    event_payload,
    generate_candidates,
)
from agentob.models import Bomb, GameState, Player
from agentob.state_builder import CausalLeakError


TICK_RATE = 64.0
# Alias of ``candidates.DISTANCE_TIME_DIVISOR``. The quotient is
# ``distance_time_proxy`` (exposed on players as that field, with
# ``t_contact_s`` kept as a backward-compatible alias). Not contact time.
RUN_SPEED = DISTANCE_TIME_DIVISOR

# ``eta_mode="closing_speed"`` divides by the pair's measured closing rate
# (units/s) instead of the flat run speed, so a pair sprinting at each other
# reads as "closer in time" than a pair that is far apart standing still.
# Clamped both ways: a nearly-stationary pair must not report an unbounded ETA,
# and a fast approach must not shrink it without limit.
ETA_SPEED_FLOOR = 0.5   # x RUN_SPEED, when the pair is barely closing
ETA_SPEED_CEIL = 3.0    # x RUN_SPEED, when they are closing very fast

# T-spawn cluster from the public CS2 spawn guide (X about 1136–1376, Y about -352–32).
T_SPAWN = (1250.0, -150.0)
UNCOMMITTED_RADIUS = 500.0
# Farther than this from every anchor → no line (don't invent a lane).
MAX_ANCHOR_DISTANCE = 1800.0

# Sourced spots (community mirage hold cfg + spawn guide). Approach points are
# linear interpolations so a player walking a lane is nearer that lane than the
# destination they have not reached yet.
_B_APPS = (-1952.03, 850.0)
_B_SITE = (-2000.38, 374.64)
_BENCH = (-2502.77, 270.71)
_KITCHEN = (-2019.51, -471.64)
_SHORT = (-769.15, -16.39)
_WINDOW = (-1166.60, -763.03)
_CONNECTOR = (-496.01, -1309.00)
_A_SITE = (-289.30, -2173.16)
_CT = (-1050.53, -2306.23)
_JUNGLE = (-1266.47, -1522.48)
_TRIPLE = (-709.65, -2119.64)

LINE_IDS = ("B_apps", "mid", "A_palace_ramp")

# Map constants from the question sheet, not fit to this round's future.
MAP_PRIORS = {
    "P_early_B_apps": 0.35,
    "P_A_palace_ramp": 0.15,
    "P_default_mid_info": 0.40,
    "P_fast_rush": 0.20,
    "P_slow_default": 0.55,
}
_LINE_PRIOR = {
    "B_apps": MAP_PRIORS["P_early_B_apps"],
    "mid": MAP_PRIORS["P_default_mid_info"],
    "A_palace_ramp": MAP_PRIORS["P_A_palace_ramp"],
}
DUAL_STORY_GAP = 0.15


def _lerp(a: tuple[float, float], b: tuple[float, float], t: float) -> tuple[float, float]:
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


LINE_ANCHORS: dict[str, tuple[tuple[float, float], ...]] = {
    "B_apps": (
        _B_APPS,
        _B_SITE,
        _BENCH,
        _KITCHEN,
        _SHORT,
        _lerp(T_SPAWN, _B_APPS, 0.35),
    ),
    "mid": (
        _WINDOW,
        _CONNECTOR,
        _lerp(T_SPAWN, _WINDOW, 0.55),
    ),
    "A_palace_ramp": (
        _A_SITE,
        _CT,
        _JUNGLE,
        _TRIPLE,
        _lerp(T_SPAWN, _A_SITE, 0.45),
        _lerp(T_SPAWN, _A_SITE, 0.72),
    ),
}


class TreeAMapError(ValueError):
    """Tree A auto-build for this milestone is Mirage only."""


def build_tree_a(
    state: GameState,
    *,
    match_id: str = "liquid-vs-nrg-m2-mirage",
    tick_rate: float = TICK_RATE,
) -> dict[str, Any]:
    """Project ``state`` into a model-facing Tree A object.

    ``state`` must already be a ≤T snapshot. Timed fields on this object use
    ``state.tick`` only.
    """
    if "mirage" not in (state.map or "").lower():
        raise TreeAMapError(
            f"Auto Tree A is Mirage-only (got map {state.map!r}). "
            "Round-1 compare expects de_mirage."
        )
    for ev in state.recent_events:
        if ev.tick > state.tick:
            raise CausalLeakError(
                f"Tree A refused event {ev.type!r} at tick {ev.tick} > T={state.tick}"
            )

    rate = tick_rate if tick_rate else TICK_RATE
    since = state.meta.get("since_freeze_end")
    if isinstance(since, (int, float)) and not isinstance(since, bool):
        t_sec_rel = round(float(since) / rate, 3)
    else:
        t_sec_rel = round(float(state.t_sec), 3)

    generated = generate_candidates(state)
    contacts = _contact_seconds(state, state.meta.get("eta_mode"))
    assignments = {
        player.id: assign_line(player.x, player.y) if player.alive else None
        for player in state.players
    }
    economy = _economy_class(state)
    pace = _pace_prior(state, t_sec_rel)
    line_players = _players_by_line(state, assignments)
    probabilities = _line_probabilities(state, assignments, contacts)
    split = sum(1 for line in LINE_IDS if line_players["T"][line]) >= 2
    ranked = sorted(probabilities.items(), key=lambda kv: (-kv[1], kv[0]))
    gap = ranked[0][1] - ranked[1][1] if len(ranked) > 1 else 1.0
    occupied = [line for line in LINE_IDS if line_players["T"][line]]
    dual = split and gap <= DUAL_STORY_GAP and len(occupied) >= 2

    players_out: list[dict[str, Any]] = []
    for player in state.players:
        line_id = assignments.get(player.id)
        contact = contacts.get(player.id) if player.alive else None
        carrier = _is_c4(player, state.bomb)
        players_out.append(
            {
                "id": player.id,
                "name": player.name or player.id,
                "team": player.team,
                "alive": player.alive,
                "armor": player.armor > 0,
                "has_smoke": _has_smoke(player),
                "is_c4_carrier": carrier,
                "intent": _intent(player, state, contact),
                "role_hint": _role_hint(player, state, line_id, contacts, assignments, carrier),
                "line_id": line_id,
                "distance_time_proxy": None if contact is None else round(contact, 1),
                # Backward-compatible alias of distance_time_proxy. Same number.
                "t_contact_s": None if contact is None else round(contact, 1),
                "notes": _player_note(player, state, line_id, contact),
            }
        )

    lines_out = []
    for line in LINE_IDS:
        ts = line_players["T"][line]
        cts = line_players["CT"][line]
        on_line = [
            contacts[pid]
            for pid in ts
            if contacts.get(pid) is not None
        ]
        earliest = min(on_line) if on_line else None
        note = f"T={len(ts)} CT={len(cts)}"
        if earliest is not None:
            note += f" earliest_contact_s={earliest:.1f}"
        lines_out.append(
            {
                "line_id": line,
                "p_first_contact": probabilities[line],
                "t_players": list(ts),
                "ct_players": list(cts),
                "notes": note,
            }
        )

    evidence = [
        f"as_of_tick={state.tick}",
        f"t_sec_rel={t_sec_rel}",
        f"phase={state.phase}",
        f"economy={economy}",
        f"pace={pace}",
        f"bomb={state.bomb.state}",
        f"alive_ct={len(state.alive_players('CT'))}",
        f"alive_t={len(state.alive_players('T'))}",
        "lines=nearest Mirage anchor at T; priors are map constants",
    ]
    for ev in state.recent_events:
        if ev.tick > state.tick:
            continue
        evidence.append(f"event tick={ev.tick} type={ev.type} player={ev.player_id}")

    events: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()

    def _add(item: dict[str, Any]) -> None:
        if item.get("type") == "approaching_contact" and item.get("participants"):
            key: tuple[Any, ...] = (
                "approaching_contact",
                tuple(sorted(str(pid) for pid in item["participants"])),
            )
        else:
            key = (str(item.get("type")), item.get("player_id"))
        if key in seen:
            return
        seen.add(key)
        events.append(item)

    best_line = ranked[0][0]
    focus = _entry_on_line(best_line, line_players["T"][best_line], contacts)
    if focus is not None:
        _add(
            {
                "type": "first_contact_line",
                "player_id": focus,
                "score": probabilities[best_line],
                "area": best_line,
                "evidence": [f"p_first_contact={probabilities[best_line]}"],
                "valid_from_tick": state.tick,
                "valid_until_tick": state.tick,
            }
        )
    if len(line_players["T"]["mid"]) >= 2:
        for pid in line_players["T"]["mid"][:2]:
            _add(
                {
                    "type": "mid_info_cluster",
                    "player_id": pid,
                    "score": probabilities["mid"],
                    "area": "mid",
                    "evidence": [f"mid_t={len(line_players['T']['mid'])}"],
                    "valid_from_tick": state.tick,
                    "valid_until_tick": state.tick,
                }
            )
    for candidate in generated:
        _add(event_payload(candidate))

    return {
        "match_id": match_id,
        "map": state.map,
        "round": state.round,
        "t_sec_rel": t_sec_rel,
        "tick": state.tick,
        "builder": "auto_mirage_r1",
        "economy_class": economy,
        "pace_prior": pace,
        "split": split,
        "dual_story": dual,
        "players": players_out,
        "lines": lines_out,
        "priors": dict(MAP_PRIORS),
        "evidence": evidence,
        "candidate_events_for_tree_b": events,
    }


def assign_line(x: float, y: float) -> str | None:
    """Return the Mirage lane for an XY position, or None if still uncommitted."""
    if x == 0.0 and y == 0.0:
        return None
    spawn_d = _hypot(x, y, T_SPAWN[0], T_SPAWN[1])
    best_line: str | None = None
    best_d = float("inf")
    for line in LINE_IDS:
        for ax, ay in LINE_ANCHORS[line]:
            dist = _hypot(x, y, ax, ay)
            if dist < best_d:
                best_d = dist
                best_line = line
    if spawn_d <= UNCOMMITTED_RADIUS and spawn_d + 50.0 < best_d:
        return None
    if best_d > MAX_ANCHOR_DISTANCE:
        return None
    return best_line


def _players_by_line(
    state: GameState, assignments: dict[str, str | None]
) -> dict[str, dict[str, list[str]]]:
    out: dict[str, dict[str, list[str]]] = {
        team: {line: [] for line in LINE_IDS} for team in ("T", "CT")
    }
    for player in state.alive_players():
        line = assignments.get(player.id)
        if line is None:
            continue
        out[player.team][line].append(player.id)
    return out


def _line_probabilities(
    state: GameState,
    assignments: dict[str, str | None],
    contacts: dict[str, float | None],
) -> dict[str, float]:
    raw = {line: 0.0 for line in LINE_IDS}
    geometric = False
    for player in state.alive_players("T"):
        line = assignments.get(player.id)
        if line is None:
            continue
        contact = contacts.get(player.id)
        if contact is None:
            raw[line] += 0.25
        else:
            raw[line] += 1.0 / (1.0 + contact)
        geometric = True
    for player in state.alive_players("CT"):
        line = assignments.get(player.id)
        if line is None:
            continue
        raw[line] += 0.15
        geometric = True
    if not geometric:
        raw = dict(_LINE_PRIOR)
    total = sum(raw.values())
    if total <= 0:
        raw = dict(_LINE_PRIOR)
        total = sum(raw.values())
    ordered = list(LINE_IDS)
    probs: dict[str, float] = {}
    running = 0.0
    for line in ordered[:-1]:
        value = round(raw[line] / total, 4)
        probs[line] = value
        running += value
    last = ordered[-1]
    probs[last] = round(max(0.0, 1.0 - running), 4)
    return probs


def _contact_seconds(state: GameState, eta_mode: str | None = None) -> dict[str, float | None]:
    """Per-player ``distance_time_proxy``: nearest enemy distance / run speed.

    The dict values are not calibrated time-to-contact. Callers that still
    read ``t_contact_s`` are reading this same proxy.

    ``eta_mode="closing_speed"`` divides by the nearest pair's measured closing
    rate instead of the flat run speed; ``None`` (the default) reproduces the
    old number exactly.
    """
    alive = [p for p in state.alive_players() if _placed(p)]
    out: dict[str, float | None] = {}
    for player in state.players:
        if not player.alive or not _placed(player):
            out[player.id] = None
            continue
        enemies = [other for other in alive if other.team != player.team]
        if not enemies:
            out[player.id] = None
            continue
        nearest = min(enemies, key=lambda other: _distance(player, other))
        dist = _distance(player, nearest)
        speed = RUN_SPEED
        if eta_mode == "closing_speed":
            closing = _closing_speed(state, player, nearest)
            if closing is not None and closing > 0:
                speed = min(max(float(closing), RUN_SPEED * ETA_SPEED_FLOOR),
                            RUN_SPEED * ETA_SPEED_CEIL)
        out[player.id] = dist / speed
    return out


def _entry_on_line(
    line: str, t_ids: list[str], contacts: dict[str, float | None]
) -> str | None:
    del line
    if not t_ids:
        return None
    return min(t_ids, key=lambda pid: (contacts.get(pid) is None, contacts.get(pid) or 0.0, pid))


def _role_hint(
    player: Player,
    state: GameState,
    line_id: str | None,
    contacts: dict[str, float | None],
    assignments: dict[str, str | None],
    carrier: bool,
) -> str:
    if carrier:
        return "carrier"
    if not player.alive:
        return "unknown"
    if player.team == "CT":
        return "anchor"
    if line_id is None:
        return "unknown"
    mates = [
        other.id
        for other in state.alive_players("T")
        if assignments.get(other.id) == line_id
    ]
    entry = _entry_on_line(line_id, mates, contacts)
    if player.id == entry:
        return "entry"
    if line_id == "mid":
        return "mid_info"
    return "lurker"


def _intent(player: Player, state: GameState, contact: float | None) -> str:
    if not player.alive:
        return "unknown"
    if player.is_defusing or (
        state.bomb.state == "defusing" and state.bomb.defuser_id == player.id
    ):
        return "defuse"
    if state.bomb.state == "planted" and state.bomb.carrier_id == player.id:
        return "plant"
    if contact is not None and contact <= 2.0:
        return "peek"
    if player.team == "CT":
        return "hold"
    return "unknown"


def _player_note(
    player: Player,
    state: GameState,
    line_id: str | None,
    contact: float | None,
) -> str:
    if not player.alive:
        return "dead at T"
    bits = []
    if line_id is None:
        bits.append("line=uncommitted")
    else:
        bits.append(f"line={line_id}")
    if contact is None:
        bits.append("distance_time_proxy=unknown")
    else:
        bits.append(f"distance_time_proxy={contact:.1f}")
        bits.append(f"t_contact_s={contact:.1f}")
    nearest = _nearest_enemy_id(player, state)
    if nearest:
        bits.append(f"nearest_enemy={nearest}")
    return " ".join(bits)


def _nearest_enemy_id(player: Player, state: GameState) -> str | None:
    if not player.alive or not _placed(player):
        return None
    best: str | None = None
    best_d = float("inf")
    for other in state.alive_players():
        if other.team == player.team or not _placed(other):
            continue
        dist = _distance(player, other)
        if dist < best_d:
            best_d = dist
            best = other.id
    return best


def _economy_class(state: GameState) -> str:
    alive = state.alive_players()
    if not alive:
        return "pistol" if state.round == 1 else "eco"
    kinds = [_weapon_kind(p.weapon) for p in alive]
    armored = sum(1 for p in alive if p.armor > 0) / len(alive)
    if all(kind == "pistol" for kind in kinds):
        if state.round == 1 or armored >= 0.4:
            return "pistol"
        return "eco"
    if any(kind == "rifle" for kind in kinds) and armored >= 0.6:
        return "full"
    return "force"


def _pace_prior(state: GameState, t_sec_rel: float) -> str:
    placed = [p for p in state.alive_players("T") if _placed(p)]
    if not placed:
        return "unknown"
    mean = sum(_hypot(p.x, p.y, T_SPAWN[0], T_SPAWN[1]) for p in placed) / len(placed)
    if mean <= 450.0:
        return "late_execute"
    if t_sec_rel <= 20.0 and mean >= 1400.0:
        return "rushish"
    return "defaultish"


def _weapon_kind(weapon: str | None) -> str:
    name = (weapon or "").lower()
    rifles = ("ak47", "m4a1", "m4a4", "awp", "aug", "sg553", "galil", "famas", "scar20", "g3sg1", "ssg08")
    smgs = ("mac10", "mp9", "mp7", "mp5", "ump45", "bizon", "p90")
    shotguns = ("xm1014", "nova", "mag7", "sawedoff")
    if any(token in name for token in rifles):
        return "rifle"
    if any(token in name for token in smgs) or any(token in name for token in shotguns):
        return "smg"
    return "pistol"


def _is_c4(player: Player, bomb: Bomb) -> bool:
    if bomb.state == "carried" and bomb.carrier_id == player.id:
        return True
    name = (player.weapon or "").lower()
    return name in {"c4", "weapon_c4"} or name.endswith("_c4")


def _has_smoke(player: Player) -> bool:
    if "smoke" in (player.weapon or "").lower():
        return True
    return any("smoke" in item.lower() for item in player.inventory)


def _placed(player: Player) -> bool:
    return not (player.x == 0.0 and player.y == 0.0 and player.z == 0.0)


def _distance(a: Player, b: Player) -> float:
    return math.sqrt((a.x - b.x) ** 2 + (a.y - b.y) ** 2 + (a.z - b.z) ** 2)


def _hypot(x: float, y: float, ox: float, oy: float) -> float:
    return math.hypot(x - ox, y - oy)
