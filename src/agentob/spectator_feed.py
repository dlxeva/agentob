"""Normalize externally tick-aligned CS2 spectator snapshots for live_sender."""
import json
import math
import sys

from agentob.engines.lookahead_input import normalize_event
from agentob.stream_maps import STREAM_MAPS
from agentob.window_stream import STEP


def _obj(value):
    if not isinstance(value, dict):
        raise ValueError("expected object")
    return value


def _number(value, maximum=2**53-1):
    if type(value) is not int or not 0 <= value <= maximum:
        raise ValueError("invalid integer")
    return value


def _label(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 128:
        raise ValueError("invalid label")
    return value


def _vector(text):
    values = [float(v) for v in _label(text).split(",")]
    if len(values) != 3 or not all(math.isfinite(v) for v in values):
        raise ValueError("invalid GSI vector")
    return values


def _player(entry, tick, rnd):
    name = _label(entry.get("name"))
    team = entry.get("team")
    if team not in ("T", "CT"):
        raise ValueError("missing or unknown team")
    state = _obj(entry.get("state"))
    health = _number(state.get("health"), 100)
    x, y, z = _vector(entry.get("position"))
    row = dict(tick=tick, round=rnd, player_id=name, team=team, health=health, x=x, y=y, z=z)
    for key in ("armor", "money"):
        if key in state:
            row[key] = _number(state[key])
    if health:
        dx, dy, dz = _vector(entry.get("forward"))
        if not .99 <= math.hypot(dx, dy, dz) <= 1.01:
            raise ValueError("non-unit forward vector")
        row.update(yaw=math.degrees(math.atan2(dy, dx)),
                   pitch=-math.degrees(math.atan2(dz, math.hypot(dx, dy))))
        active = [_label(w.get("name")) for w in _obj(entry.get("weapons", {})).values()
                  if _obj(w).get("state") == "active"]
        if len(active) > 1:
            raise ValueError("ambiguous active weapon")
        if active:
            row["weapon"] = active[0]
    return row


def _event(source, roster):
    """Discard unknown metadata, resolve any Steam IDs locally, keep causal facts."""
    kind = _label(source.get("event_name"))
    result = dict(event_name=kind, tick=_number(source.get("tick")))
    for role in ("attacker", "user", "assister"):
        key = role+"_name"
        name = source.get(key)
        sid = source.get(role+"_steamid")
        if sid is not None:
            resolved = roster.get(str(sid))
            if resolved is None or (name is not None and name != resolved):
                raise ValueError("inconsistent event identity")
            name = resolved
        if name is not None:
            if name not in roster.values():
                raise ValueError("player outside roster")
            result[key] = name
    if kind in ("player_death", "player_hurt") and not {"user_name", "attacker_name"} <= result.keys():
        raise ValueError("incomplete combat event")
    for key in ("weapon", "site"):
        if source.get(key) is not None:
            result[key] = _label(source[key])
    if source.get("dmg_health") is not None:
        result["dmg_health"] = _number(source["dmg_health"])
    if kind == "round_end" and "winner" in source:
        if source["winner"] not in ("CT", "T"):
            raise ValueError("invalid winner")
        result["winner"] = source["winner"]
    if normalize_event(result) is None and kind not in ("round_freeze_end", "round_officially_ended"):
        raise ValueError("unsupported event")
    return result


class SpectatorFeed:
    """One ordered stream per match. Validate before advancing the cursor."""
    def __init__(self):
        self.next_tick = 0
        self.map_name = self.roster = self.round = None

    def accept(self, envelope):
        tick = _number(_obj(envelope).get("tick"))
        if tick != self.next_tick:
            raise ValueError("expected contiguous 32-tick grid starting at zero")
        payload = _obj(envelope.get("payload"))
        if "agentob_sim" in payload or _number(_obj(payload.get("provider")).get("appid")) != 730:
            raise ValueError("expected native CS2 spectator payload")
        info = _obj(payload.get("map"))
        name = info.get("name")
        rnd = _number(info.get("round"))
        if name not in STREAM_MAPS or (self.map_name is not None and self.map_name != name):
            raise ValueError("unsupported or changed map")
        if self.round is not None and rnd not in (self.round, self.round+1):
            raise ValueError("round discontinuity")
        entries = _obj(payload.get("allplayers"))
        if len(entries) != 10 or not all(isinstance(k, str) and k.isascii() and k.isdecimal() for k in entries):
            raise ValueError("need ten keyed spectator slots")
        players = [_player(_obj(p), tick, rnd) for p in entries.values()]
        if sum(p["team"] == "T" for p in players) != 5:
            raise ValueError("expected 5v5 teams")
        roster = {sid: p["player_id"] for sid, p in zip(entries, players)}
        if len(set(roster.values())) != 10 or (self.roster is not None and self.roster != roster):
            raise ValueError("ambiguous or changed roster")
        raw = envelope.get("events")
        if not isinstance(raw, list) or len(raw) > 512:
            raise ValueError("expected explicit event delta")
        events = [_event(_obj(e), roster) for e in raw]
        last = tick-STEP+1
        for e in events:
            if not last <= e["tick"] <= tick:
                raise ValueError("unordered or out-of-window event")
            last = e["tick"]
        self.map_name, self.roster, self.round = name, roster, rnd
        self.next_tick += STEP
        return dict(tick=tick, map_name=name, players=players, events=events)


def main():
    feed = SpectatorFeed()
    for n, line in enumerate(sys.stdin.buffer, 1):
        try:
            packet = feed.accept(json.loads(line))
        except (ValueError, OverflowError, RecursionError):
            raise SystemExit(f"Rejected spectator input line {n}, expected tick {feed.next_tick}") from None
        print(json.dumps(packet, allow_nan=False), flush=True)


if __name__ == "__main__":
    main()
