"""Offline stand-in for CS2 demo playback: replay parsed tables as GSI pushes.

Purpose: exercise the phase-two realtime loop (clock -> GSI -> causal Rule ->
KEEP/SWITCH -> camera confirmation) on a machine without CS2 (e.g. macOS).

What is simulated, and therefore NOT evidence for the real game:
  * ``agentob_sim.tick``: real CS2 GSI carries no demo tick. The simulator
    attaches one so the existing tick-indexed feed can be driven; the real
    clock adapter is still an open gate.
  * ``SimulatedSpectator``: stands in for the unverified command channel. It
    executes a requested camera switch after a configurable latency, may drop
    commands, and auto-moves off dead players like the game does.

The payload itself is built only from rows with ``tick <= T``, so a
payload cannot carry future information either.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
import random

import polars as pl

TICK_RATE = 64
SIM_FIELD = "agentob_sim"


# ---------------------------------------------------------------- GSI payloads

def _latest_rows(ticks: pl.DataFrame, tick: int) -> list[dict]:
    prefix = ticks.filter(pl.col("tick") <= tick)
    if prefix.is_empty():
        return []
    key = "steamid" if "steamid" in prefix.columns else "player_id"
    return prefix.sort("tick").group_by(key, maintain_order=True).last().sort(key).to_dicts()


def _alive(row: dict) -> bool:
    hp = float(row.get("health") or row.get("hp") or 0)
    return bool(row.get("is_alive", row.get("alive", hp > 0)))


def _team(row: dict) -> str:
    raw = str(row.get("team") or row.get("team_name") or "").upper()
    return "T" if raw in {"T", "TERRORIST", "2"} else "CT"


def _forward(row: dict) -> str:
    yaw = math.radians(float(row.get("yaw") or 0))
    return f"{math.cos(yaw):.4f}, {math.sin(yaw):.4f}, 0.0000"


class GsiReplaySource:
    """Build GSI-shaped payloads from parsed demo tables, causally."""

    def __init__(self, ticks: pl.DataFrame, *, map_name: str = "de_mirage"):
        if ticks.is_empty() or "tick" not in ticks.columns or "steamid" not in ticks.columns:
            raise ValueError("Parsed ticks with tick and steamid columns are required")
        self.ticks = ticks
        self.map_name = map_name
        sids = sorted({str(s) for s in ticks["steamid"].to_list() if s is not None})
        # CS2 assigns observer slots 1..0 per team; a stable order is enough here.
        self.slots = {sid: (i + 1) % 10 for i, sid in enumerate(sids)}

    def roster_at(self, tick: int) -> list[dict]:
        return _latest_rows(self.ticks, tick)

    def payload_at(self, tick: int, observed_steamid: str | None, *, wall_time: float,
                   paused: bool = False) -> dict:
        rows = self.roster_at(tick)
        allplayers = {}
        for row in rows:
            sid = str(row["steamid"])
            allplayers[sid] = {
                "name": row.get("name") or row.get("player_id"),
                "observer_slot": self.slots.get(sid),
                "team": _team(row),
                "state": {"health": int(float(row.get("health") or row.get("hp") or 0)) if _alive(row) else 0,
                          "armor": int(float(row.get("armor_value") or row.get("armor") or 0))},
                "position": f"{float(row.get('X', row.get('x')) or 0):.2f}, "
                            f"{float(row.get('Y', row.get('y')) or 0):.2f}, "
                            f"{float(row.get('Z', row.get('z')) or 0):.2f}",
                "forward": _forward(row),
                "weapons": ({"weapon_0": {"name": row.get("active_weapon_name"), "state": "active"}}
                            if row.get("active_weapon_name") else {}),
            }
        player = {}
        if observed_steamid and observed_steamid in allplayers:
            player = {"steamid": observed_steamid, **allplayers[observed_steamid]}
        rnd = max((int(r["round"]) for r in rows if r.get("round") is not None), default=None)
        return {
            "provider": {"name": "Counter-Strike: Global Offensive", "appid": 730,
                         "timestamp": int(wall_time)},
            "map": {"name": self.map_name, "phase": "live", "round": rnd},
            "round": {"phase": "live"},
            "player": player,
            "allplayers": allplayers,
            "phase_countdowns": {"phase": "live"},
            SIM_FIELD: {"tick": tick, "paused": paused, "clock_source": "fixture",
                        "note": "simulation only; real CS2 GSI has no demo tick"},
        }


# ------------------------------------------------------------- spectator stub

@dataclass
class SimulatedSpectator:
    """Pretend CS2 observer camera. Replaces the unverified execution channel."""

    observed: str | None = None
    latency_s: float = 0.25
    drop_rate: float = 0.0
    seed: int = 0
    pending: tuple[str, float] | None = None
    log: list = field(default_factory=list)

    def __post_init__(self):
        self._rng = random.Random(self.seed)

    def request(self, steamid: str, now: float):
        if self._rng.random() < self.drop_rate:
            self.log.append(("dropped", steamid, now))
            return
        self.pending = (steamid, now + self.latency_s)

    def update(self, now: float, alive: list[str]):
        if self.pending and now >= self.pending[1]:
            target = self.pending[0]
            self.pending = None
            if target in alive:
                self.observed = target
                self.log.append(("executed", target, now))
        if alive and self.observed not in alive:
            # Game behaviour approximation: camera leaves a dead/missing player.
            self.observed = alive[0]
            self.log.append(("auto_dead_switch", self.observed, now))


# -------------------------------------------------------------------- clock

@dataclass
class SimClock:
    """Wall-clock -> demo tick, with optional scripted pause/jump/speed."""

    start_tick: int
    speed: float = 1.0
    pauses: list[tuple[float, float]] = field(default_factory=list)  # (wall_start, seconds)
    jumps: list[tuple[float, int]] = field(default_factory=list)     # (wall_at, new_tick)

    def at(self, wall: float) -> tuple[int, bool, bool]:
        """Return (tick, paused, jumped_since_last_call)."""
        base_wall, base_tick = 0.0, self.start_tick
        jumped = False
        for at, new_tick in sorted(self.jumps):
            if wall >= at:
                base_wall, base_tick = at, new_tick
        if getattr(self, "_last_base", None) not in (None, (base_wall, base_tick)):
            jumped = True
        self._last_base = (base_wall, base_tick)
        paused_for = 0.0
        paused_now = False
        for start, dur in self.pauses:
            if start < base_wall:
                continue
            if wall >= start + dur:
                paused_for += dur
            elif wall >= start:
                paused_for += wall - start
                paused_now = True
        elapsed = max(0.0, wall - base_wall - paused_for)
        return base_tick + int(elapsed * TICK_RATE * self.speed), paused_now, jumped


# ------------------------------------------------------------ synthetic data

def synthetic_tables(seconds: int = 60, *, sample_every: int = 8, seed: int = 7):
    """Small fake Mirage-like round so the loop runs without a parsed demo.

    Not a real match. Two teams walk toward a shared point; fights produce
    weapon_fire / player_hurt / player_death events.
    """
    rng = random.Random(seed)
    players = []
    for i in range(10):
        team = "CT" if i < 5 else "T"
        start = (-1500 + 150 * i, 400.0) if team == "CT" else (1200.0, -1600 + 150 * (i - 5))
        players.append({"steamid": str(76561190000000000 + i), "name": f"{team}{i % 5 + 1}",
                        "team": team, "start": start, "speed": rng.uniform(70, 140)})
    deaths = {players[7]["steamid"]: 22, players[2]["steamid"]: 31,
              players[9]["steamid"]: 38, players[4]["steamid"]: 45}
    rows, events = [], [{"tick": 0, "event_name": "round_freeze_end"}]
    end = seconds * TICK_RATE
    target = (-300.0, -500.0)
    for tick in range(0, end + 1, sample_every):
        t = tick / TICK_RATE
        for p in players:
            sx, sy = p["start"]
            dx, dy = target[0] - sx, target[1] - sy
            dist = math.hypot(dx, dy)
            k = min(1.0, p["speed"] * t / dist)
            died = deaths.get(p["steamid"])
            alive = died is None or t < died
            if died is not None and not alive:
                k = min(1.0, p["speed"] * died / dist)
            rows.append({"tick": tick, "player_id": p["name"], "steamid": p["steamid"],
                         "name": p["name"], "team": p["team"], "X": sx + dx * k, "Y": sy + dy * k,
                         "Z": 0.0, "health": 100 if alive else 0, "is_alive": alive,
                         "yaw": math.degrees(math.atan2(dy, dx)), "round": 1,
                         "active_weapon_name": "ak47" if p["team"] == "T" else "m4a1"})
    by_sid = {p["steamid"]: p for p in players}
    for sid, sec in deaths.items():
        victim = by_sid[sid]
        killer = next(p for p in players if p["team"] != victim["team"])
        tk = sec * TICK_RATE
        for off in (96, 48, 16):
            events.append({"tick": tk - off, "event_name": "weapon_fire", "user_name": killer["name"]})
        events.append({"tick": tk - 8, "event_name": "player_hurt", "user_name": victim["name"],
                       "attacker_name": killer["name"]})
        events.append({"tick": tk, "event_name": "player_death", "user_name": victim["name"],
                       "attacker_name": killer["name"]})
    ev = pl.DataFrame(sorted(events, key=lambda e: e["tick"]), infer_schema_length=None)
    return pl.DataFrame(rows), ev


# ------------------------------------------------------------------ the loop

class DirectTransport:
    """In-process delivery with virtual time (fast, deterministic tests)."""

    def __init__(self):
        self.last = None

    def deliver(self, payload: dict, now: float) -> dict:
        self.last = (payload, now)
        return self.observe(now)

    def observe(self, now: float) -> dict:
        payload, received = self.last
        return {"steamid": (payload.get("player") or {}).get("steamid"),
                "map": (payload.get("map") or {}).get("name"),
                "sim": payload.get(SIM_FIELD) or {}, "age": now - received}


class HttpTransport:
    """Round-trip through the real local GSI probe server (phase2_probe)."""

    def __init__(self, base_url: str, token: str):
        self.base_url, self.token = base_url.rstrip("/"), token

    def deliver(self, payload: dict, now: float) -> dict:
        import json
        from urllib.request import Request, urlopen
        body = json.dumps({**payload, "auth": {"token": self.token}}).encode()
        req = Request(self.base_url + "/gsi", data=body, method="POST",
                      headers={"Content-Type": "application/json"})
        with urlopen(req, timeout=2) as resp:
            resp.read()
        return self.observe(now)

    def observe(self, now: float) -> dict:
        import json
        import time
        from urllib.request import urlopen
        with urlopen(self.base_url + "/api/status", timeout=2) as resp:
            status = json.load(resp)
        last = status.get("last_received_monotonic")
        return {"steamid": (status.get("observed") or {}).get("steamid"),
                "map": (status.get("map") or {}).get("name"),
                "sim": status.get("simulation") or {},
                "age": time.monotonic() - last if last is not None else float("inf")}


def run_replay(feed, source: GsiReplaySource, *, clock: SimClock, spectator: SimulatedSpectator,
               duration_s: float, step_s: float = 0.1, transport=None, director=None,
               end_tick: int | None = None, realtime: bool = False, on_record=None):
    """Drive RealtimeDirector from simulated GSI pushes. Returns (records, summary).

    ``realtime=False`` uses virtual time (no sleeping). The director only ever
    sees what came back through the transport plus the causal feed prefix.
    """
    import time
    from agentob.cs2_realtime import ProbeClock, RealtimeDirector

    transport = transport or DirectTransport()
    director = director or RealtimeDirector(feed)
    t0 = time.monotonic()
    records = []
    session = "sim-1"
    steps = int(duration_s / step_s)
    for i in range(steps + 1):
        wall = i * step_s
        if realtime:
            delay = t0 + wall - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        tick, paused, jumped = clock.at(wall)
        if end_tick is not None and tick > end_tick:
            break
        alive = [str(r["steamid"]) for r in source.roster_at(tick) if _alive(r)]
        if spectator.observed is None and alive:
            spectator.observed = alive[0]
        spectator.update(wall, alive)
        payload = source.payload_at(tick, spectator.observed, wall_time=wall, paused=paused)
        seen = transport.deliver(payload, wall)
        if seen["map"] != "de_mirage" or "tick" not in seen["sim"]:
            result = {"tick": tick, "status": "no_sim_clock_hold"}
        else:
            # Director reads the clock from what came back, not from SimClock.
            result = director.step(
                ProbeClock(int(seen["sim"]["tick"]), session, paused=bool(seen["sim"].get("paused")),
                           jump=jumped, source="fixture"),
                seen["steamid"], observation_age=seen["age"],
                now=wall)
        executed = None
        if result.get("status") == "proposal_requires_manual_execution":
            spectator.request(result["target_steamid"], wall)
            executed = "sim_spectator_requested"
        rec = {"wall_s": round(wall, 3), "tick": tick, "observed": seen["steamid"],
               "sim_exec": executed, **{k: v for k, v in result.items() if k != "decision"}}
        if "decision" in result:
            d = result["decision"]
            rec["decision"] = {k: d.get(k) for k in ("action", "target_player_id", "reason", "event_type")
                               if k in d}
        records.append(rec)
        if on_record:
            on_record(rec)
    return records, summarize(records, spectator)


def summarize(records: list[dict], spectator: SimulatedSpectator | None = None) -> dict:
    from collections import Counter
    statuses = Counter(r.get("status") for r in records)
    segments = []  # (steamid, start_tick, end_tick) of what was actually on screen
    for r in records:
        if not r.get("observed"):
            continue
        if segments and segments[-1][0] == r["observed"] and r["tick"] >= segments[-1][2]:
            segments[-1][2] = r["tick"]
        else:
            segments.append([r["observed"], r["tick"], r["tick"]])
    dwell = [(b - a) / TICK_RATE for _, a, b in segments]
    latencies, pending_at = [], None
    for r in records:
        if r.get("status") == "proposal_requires_manual_execution":
            pending_at = r["wall_s"]
        elif r.get("status") == "confirmed_at_clock_sample" and pending_at is not None:
            latencies.append(round(r["wall_s"] - pending_at, 3))
            pending_at = None
        elif r.get("status") in {"confirmation_timeout", "manual_takeover_reset"}:
            pending_at = None
    span = (records[-1]["tick"] - records[0]["tick"]) / TICK_RATE if len(records) > 1 else 0
    causes = Counter(kind for kind, *_ in (spectator.log if spectator else []))
    return {
        "steps": len(records), "demo_seconds": round(span, 2),
        "status_counts": dict(statuses),
        "camera_changes": max(0, len(segments) - 1),
        "camera_change_causes": dict(causes),
        "shots_under_2s": sum(1 for d in dwell[:-1] if d < 2.0),
        "median_dwell_s": sorted(dwell)[len(dwell) // 2] if dwell else None,
        "confirm_latency_s": latencies,
        "simulated": ["demo tick (agentob_sim.tick)", "camera execution (SimulatedSpectator)"],
    }
