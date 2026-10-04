"""Source checked demo decorations for 2D playback; never consumed by a policy.

``parse_context(demo, derived)`` writes world-context.json beside parsed source
frames. ``read_context(derived, demo_sha=...)`` validates those source hashes
before export. Freeze-end equipment is a labelled snapshot, not a live inventory.
"""
from __future__ import annotations

import bisect
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
from typing import Any

import polars as pl

EVENTS = ("smokegrenade_detonate", "smokegrenade_expired", "flashbang_detonate",
          "hegrenade_detonate", "inferno_startburn", "inferno_expire", "bomb_pickup", "bomb_dropped")
COLORS = {"smoke": "#8FA3B8", "flash": "#FFD166", "he": "#E86D4A", "fire": "#F07A3C"}


def fingerprint(path: Path) -> dict:
    path = path.resolve()
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest.hexdigest()}


def _number(value: Any):
    try:
        value = float(value)
        return value if math.isfinite(value) else None
    except (ValueError, TypeError):
        return None


def _xy(row: dict, x="x", y="y"):
    a, b = _number(row.get(x)), _number(row.get(y))
    return (round(a), round(b)) if a is not None and b is not None else (None, None)


def _records(frame) -> list[dict]:
    if frame is None:
        return []
    if isinstance(frame, pl.DataFrame):
        return frame.to_dicts()
    return frame.to_dict("records")


class RoundMap:
    """Exact round_start boundaries, including events between sampled frames."""
    def __init__(self, ticks: pl.DataFrame, events: pl.DataFrame):
        self.bounds = {int(row["round"]): (int(row["lo"]), int(row["hi"])) for row in
            ticks.group_by("round").agg(pl.col("tick").min().alias("lo"), pl.col("tick").max().alias("hi")).to_dicts()}
        kind = "type" if "type" in events.columns else "event_name"
        self.kind = kind
        starts = [(int(r["tick"]), int(r["round"])) for r in events.to_dicts()
                  if r.get(kind) == "round_start" and r.get("round") in self.bounds]
        if not starts:
            starts = [(lo, rnd) for rnd, (lo, _) in self.bounds.items()]
        self.starts = sorted(set(starts))
        self.start_ticks = [tick for tick, _ in self.starts]
        self.last = max(hi for _, hi in self.bounds.values())
        self.ends = {rnd: hi for rnd, (_, hi) in self.bounds.items()}
        for row in events.to_dicts():
            if row.get(kind) == "round_end" and row.get("round") in self.bounds:
                rnd, tick = int(row["round"]), int(row["tick"])
                if tick >= self.bounds[rnd][0]:
                    self.ends[rnd] = min(self.ends[rnd], tick)

    def at(self, tick: int) -> int | None:
        index = bisect.bisect_right(self.start_ticks, tick) - 1
        return self.starts[index][1] if index >= 0 and tick <= self.last else None


class PastPositions:
    """Only same-round observed player positions at or before an event."""
    def __init__(self, ticks: pl.DataFrame):
        self.rows = defaultdict(list)
        for row in ticks.select("tick", "round", "name", "X", "Y").sort("tick").to_dicts():
            x, y = _xy(row, "X", "Y")
            if x is not None:
                self.rows[(int(row["round"]), row["name"])].append((int(row["tick"]), x, y))
        self.times = {key: [row[0] for row in rows] for key, rows in self.rows.items()}

    def at(self, name: str, tick: int, rnd: int | None):
        key = (rnd, name)
        index = bisect.bisect_right(self.times.get(key, []), tick) - 1
        if index < 0:
            return None, None, None
        observed, x, y = self.rows[key][index]
        return x, y, observed


def grenade_kind(value: str) -> str | None:
    value = str(value).lower()
    if "smoke" in value: return "smoke"
    if "flash" in value: return "flash"
    if "hegrenade" in value: return "he"
    if "molotov" in value or "incendiary" in value: return "fire"
    return None


def trajectories(rows: list[dict], rounds: RoundMap, gap: int = 64) -> tuple[list, list, dict]:
    groups = defaultdict(list)
    skipped = 0
    for row in rows:
        kind = grenade_kind(row.get("grenade_type"))
        if "projectile" not in str(row.get("grenade_type", "")).lower() or kind is None:
            continue
        tick = int(row["tick"])
        rnd = rounds.at(tick)
        if rnd is None or _xy(row)[0] is None:
            skipped += 1
            continue
        groups[(row.get("grenade_entity_id"), kind, rnd)].append(row)
    throws, paths = [], []
    for (entity, kind, rnd), group in sorted(groups.items(), key=lambda item: str(item[0])):
        segments, run, previous = [], [], None
        for row in sorted(group, key=lambda row: int(row["tick"])):
            tick = int(row["tick"])
            if previous is not None and tick - previous > gap:
                if run: segments.append(run)
                run = []
            if not run or int(run[-1]["tick"]) != tick:
                run.append(row)
            previous = tick
        if run: segments.append(run)
        for segment in segments:
            t0, t1 = int(segment[0]["tick"]), int(segment[-1]["tick"])
            owner = next((row.get("name") for row in segment if row.get("name")), None)
            step = max(1, math.ceil(len(segment) / 24))
            pts = [[int(row["tick"]), *_xy(row)] for row in segment[::step]]
            if pts[-1][0] != t1: pts.append([t1, *_xy(segment[-1])])
            common = {"kind": kind, "owner": owner, "round": rnd, "entity_id": entity}
            throws.append({"tick": t0, **common})
            paths.append({"t0": t0, "t1": t1, "pts": pts, **common})
    return sorted(throws, key=lambda r: r["tick"]), sorted(paths, key=lambda r: r["t0"]), {"invalid_projectile_rows": skipped}


def effects_from_events(rows: list[dict], rounds: RoundMap) -> tuple[list, dict]:
    kinds = {"smokegrenade_detonate": "smoke", "smokegrenade_expired": "smoke_end",
             "flashbang_detonate": "flash", "hegrenade_detonate": "he",
             "inferno_startburn": "fire_start", "inferno_expire": "fire_end"}
    effects, skipped = [], 0
    for row in sorted(rows, key=lambda r: int(r["tick"])):
        kind = kinds.get(row.get("event_name"))
        if kind is None: continue
        rnd = rounds.at(int(row["tick"]))
        x, y = _xy(row)
        if rnd is None or x is None:
            skipped += 1
            continue
        effects.append({"tick": int(row["tick"]), "kind": kind, "x": x, "y": y,
                        "round": rnd, "entity_id": row.get("entityid"), "owner": row.get("user_name")})
    durations = Counter()
    for start in effects:
        if start["kind"] not in {"smoke", "fire_start"}: continue
        ending = "smoke_end" if start["kind"] == "smoke" else "fire_end"
        next_reuse = min((other["tick"] for other in effects
            if other["kind"] == start["kind"] and other["round"] == start["round"]
            and other["tick"] > start["tick"] and start["entity_id"] is not None
            and other["entity_id"] == start["entity_id"]), default=math.inf)
        candidates = []
        for end in effects:
            if (end["kind"] != ending or end["round"] != start["round"]
                    or end["tick"] < start["tick"] or end["tick"] >= next_reuse): continue
            if start["entity_id"] is not None and end["entity_id"] is not None:
                matched = start["entity_id"] == end["entity_id"]
            else:
                matched = abs(start["x"] - end["x"]) <= 1 and abs(start["y"] - end["y"]) <= 1
            if matched: candidates.append(end["tick"])
        cap = max(start["tick"], min(rounds.ends[start["round"]], next_reuse))
        if candidates:
            end = min(candidates)
            start["end_tick"] = min(end, cap)
            start["duration_source"] = "expiry_event" if end <= cap else "expiry_event_capped_round_end"
        else:
            ttl = 18 * 64 if start["kind"] == "smoke" else 7 * 64
            start["end_tick"] = min(start["tick"] + ttl, cap)
            start["duration_source"] = "estimated_duration_capped_round_end"
        durations[start["duration_source"]] += 1
    return effects, {"invalid_effect_rows": skipped, "effect_durations": dict(durations)}


def read_context(derived: Path, *, demo_sha: str | None = None) -> dict:
    context = json.loads((Path(derived) / "world-context.json").read_text(encoding="utf-8"))
    if context.get("schema_version") != 1:
        raise ValueError("Unsupported world context schema")
    sources = context.get("sources", {})
    for key in ("demo", "ticks", "events"):
        source = sources.get(key)
        if not isinstance(source, dict) or not source.get("path"):
            raise ValueError(f"Missing world context source: {key}")
        actual = fingerprint(Path(source["path"]))
        if actual != source:
            raise ValueError(f"World context source changed: {key}")
    for key in ("ticks", "events"):
        if Path(sources[key]["path"]).resolve() != (Path(derived) / f"{key}.parquet").resolve():
            raise ValueError(f"World context belongs to different derived source: {key}")
    if demo_sha is not None and sources["demo"]["sha256"] != demo_sha:
        raise ValueError("World context demo SHA mismatch")
    return context


def parse_context(demo: Path, derived: Path, *, parser=None) -> dict:
    """Parse real utility, bomb events and equipment; injectable parser for tests."""
    demo, derived = Path(demo).resolve(), Path(derived).resolve()
    sources = {"demo": fingerprint(demo), "ticks": fingerprint(derived / "ticks.parquet"),
               "events": fingerprint(derived / "events.parquet")}
    ticks, events = pl.read_parquet(derived / "ticks.parquet"), pl.read_parquet(derived / "events.parquet")
    rounds, positions = RoundMap(ticks, events), PastPositions(ticks)
    identities = {str(row["steamid"]): row["name"] for row in ticks.select("steamid", "name").unique().to_dicts()}
    if parser is None:
        from demoparser2 import DemoParser
        parser = DemoParser(str(demo))
    warnings, statuses = [], {}
    grenade_frame = parser.parse_grenades()
    # parse_grenades also reports held inventory entities with NaN coordinates.
    if hasattr(grenade_frame, "loc") and "grenade_type" in grenade_frame.columns:
        grenade_frame = grenade_frame.loc[grenade_frame["grenade_type"].str.contains("Projectile", case=False, na=False)]
    grenade_rows = _records(grenade_frame)
    throws, paths, counts = trajectories(grenade_rows, rounds)
    raw_events = []
    try:
        parsed = dict(parser.parse_events(list(EVENTS)))
    except Exception as exc:
        warnings.append(f"Grouped event parse failed: {type(exc).__name__}; retried separately")
        parsed = {}
        for event in EVENTS:
            try: parsed[event] = parser.parse_event(event)
            except Exception as error:
                statuses[event] = {"ok": False, "rows": 0, "error": type(error).__name__}
    for event in EVENTS:
        if event in statuses: continue
        rows = _records(parsed.get(event))
        statuses[event] = {"ok": True, "rows": len(rows)}
        raw_events.extend({**row, "event_name": event} for row in rows)
    effects, effect_counts = effects_from_events(raw_events, rounds)
    counts.update(effect_counts)
    freeze_end = {}
    for row in events.to_dicts():
        if row.get(rounds.kind) == "round_freeze_end":
            rnd = rounds.at(int(row["tick"]))
            if rnd is not None: freeze_end[str(rnd)] = int(row["tick"])
    first_ticks = {str(rnd): lo for rnd, (lo, _) in rounds.bounds.items()}
    wanted = sorted(set(first_ticks.values()) | set(freeze_end.values()))
    props = ["balance", "armor_value", "has_defuser", "inventory", "active_weapon_name", "team_name"]
    equipment_status = {"ok": True, "fields": props, "missing_fields": []}
    try:
        equipment_frame = parser.parse_ticks(props, ticks=wanted)
    except Exception as exc:
        warnings.append(f"Grouped equipment parse failed: {type(exc).__name__}; retried available fields")
        frames = []
        for prop in props:
            try: frames.append(pl.from_dicts(_records(parser.parse_ticks([prop], ticks=wanted))))
            except Exception: equipment_status["missing_fields"].append(prop)
        equipment_frame = None
        for frame in frames:
            if frame.is_empty(): continue
            if equipment_frame is None: equipment_frame = frame
            else:
                keys = [key for key in ("tick", "steamid", "name") if key in frame.columns and key in equipment_frame.columns]
                extra = [col for col in frame.columns if col not in equipment_frame.columns]
                if keys and extra: equipment_frame = equipment_frame.join(frame.select(keys + extra), on=keys, how="full", coalesce=True)
        equipment_status["ok"] = bool(frames)
    equipment = _records(equipment_frame)
    exported_fields = {key for row in equipment for key in row}
    equipment_status["missing_fields"] = sorted(set(equipment_status["missing_fields"]) |
        (set(props) - exported_fields))
    equipment_status["rows"] = len(equipment)
    equipment_status["complete"] = bool(equipment) and not equipment_status["missing_fields"]
    loadout, snapshot_tick, c4 = {}, {}, []
    for row in sorted(equipment, key=lambda r: int(r["tick"])):
        tick = int(row["tick"])
        rnd = rounds.at(tick)
        name = identities.get(str(row.get("steamid")), row.get("name"))
        if rnd is None or name not in identities.values(): continue
        inventory = row.get("inventory")
        weapons = list(inventory) if isinstance(inventory, (list, tuple)) else []
        # Some pandas exports store the list in an ndarray.
        if hasattr(inventory, "tolist"): weapons = inventory.tolist()
        weapons = [str(w) for w in weapons if w is not None]
        if tick == freeze_end.get(str(rnd)):
            loadout.setdefault(str(rnd), {})[name] = {"weapons": weapons,
                "balance": int(row["balance"]) if _number(row.get("balance")) is not None else None,
                "armor": int(row["armor_value"]) if _number(row.get("armor_value")) is not None else None,
                "defuser": bool(row["has_defuser"]) if _number(row.get("has_defuser")) is not None else None,
                "team": {"TERRORIST": "T", "CT": "CT"}.get(row.get("team_name"))}
            snapshot_tick[str(rnd)] = tick
        if any("c4" in weapon.lower() for weapon in weapons):
            x, y, observed = positions.at(name, tick, rnd)
            c4.append({"tick": tick, "round": rnd, "type": "pickup", "player": name,
                       "x": x, "y": y, "position_tick": observed, "source": "inventory_snapshot"})
    bomb_kinds = {"bomb_pickup": "pickup", "bomb_dropped": "dropped", "bomb_planted": "planted",
                  "bomb_defused": "defused", "bomb_exploded": "exploded"}
    bomb_rows = [row for row in raw_events if row["event_name"] in bomb_kinds]
    bomb_rows.extend({**row, "event_name": row.get(rounds.kind)} for row in events.to_dicts()
                     if row.get(rounds.kind) in {"bomb_planted", "bomb_defused", "bomb_exploded"})
    for row in bomb_rows:
        tick = int(row["tick"])
        rnd = rounds.at(tick)
        if rnd is None: continue
        name = identities.get(str(row.get("user_steamid")), row.get("user_name"))
        x, y, observed = positions.at(name, tick, rnd)
        c4.append({"tick": tick, "round": rnd, "type": bomb_kinds[row["event_name"]], "player": name,
                   "x": x, "y": y, "position_tick": observed, "source": row["event_name"]})
    c4.sort(key=lambda row: (row["tick"], row["source"] != "inventory_snapshot"))
    counts.update({"projectile_source_rows": len(grenade_rows), "throws": len(throws), "trajectories": len(paths),
                   "effects": len(effects), "effects_by_kind": dict(Counter(row["kind"] for row in effects)),
                   "c4_events": len(c4), "c4_by_type": dict(Counter(row["type"] for row in c4)),
                   "c4_unknown_position": sum(row["x"] is None for row in c4),
                   "equipment_rows": len(equipment), "loadout_rounds": len(loadout),
                   "loadout_players": sum(len(row) for row in loadout.values())})
    context = {"schema_version": 1, "sources": sources, "event_parse": statuses,
               "equipment_parse": equipment_status, "counts": counts, "warnings": warnings,
               "boundary": "Display-only real demo decorations; freeze-end equipment snapshot does not enter decisions. Bomb coordinates use same-round source frames at or before their event.",
               "grenades": {"colors": COLORS, "throws": throws, "trajs": paths, "effects": effects, "c4_events": c4,
                            "freeze": {"end_tick": freeze_end, "loadout": loadout, "snapshot_tick": snapshot_tick,
                                       "causal_carrier": True}, "economy": {}}}
    # Refuse an artifact assembled while source files changed underneath us.
    if sources != {"demo": fingerprint(demo), "ticks": fingerprint(derived / "ticks.parquet"),
                   "events": fingerprint(derived / "events.parquet")}:
        raise ValueError("World context source changed during parsing")
    temporary = derived / "world-context.json.tmp"
    temporary.write_text(json.dumps(context, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf-8")
    temporary.replace(derived / "world-context.json")
    return context
