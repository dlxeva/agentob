"""Mirage table → map_event_prior samples. Offline only; not a director import.

Reads tick/event tables already shaped like ``parse_demo`` / ``StateBuilder``
output (JSON, JSONL, or parquet). Snapshots are taken at a fixed cadence
(default 0.5s) with ``StateBuilder.at(T)``. Labels go through ``make_sample``.

``events_complete`` requires successful ``player_death`` and ``player_hurt``
receipts, matching raw export counts, and valid duel attribution. The requested
``event_names`` list is not a receipt. A caller-supplied boolean is refused.

Missing coordinates stay null (distance null). Every alive T×CT pair is kept.
Windows that cross round end, or incomplete event exports, censor every pair.
See docs/map-event-prior-adapter-v0.md.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any, Iterable

from agentob.map_event_prior import (
    DEVELOPMENT_DEMO,
    EVENT_ANCHOR,
    HORIZONS,
    SPLITS,
    _date,
    make_sample,
    validate_samples,
)
from agentob.mirage_zones import (
    MAP_NAME,
    MAP_REVISION,
    ZONE_SCHEMA,
    check_zone_fill,
    fit_zone_fill,
    label_zone,
    label_zone_v1,
)
from agentob.state_builder import StateBuilder

_REQUIRED_EVENTS = ("player_death", "player_hurt")
_WEAPON_NAMES: dict[str, set[str]] = {
    "sniper": {"awp", "ssg08", "scar20", "g3sg1"},
    "rifle": {"ak47", "m4a1", "m4a1silencer", "m4a4", "famas", "galilar", "aug", "sg556", "sg553"},
    "smg": {"mp9", "mac10", "mp7", "mp5sd", "ump45", "p90", "bizon"},
    "shotgun": {"nova", "xm1014", "mag7", "sawedoff"},
    "heavy": {"m249", "negev"},
    "pistol": {"deagle", "elite", "fiveseven", "glock", "hkp2000", "p250", "tec9", "uspsilencer", "cz75a", "revolver"},
    "grenade": {"hegrenade", "flashbang", "smokegrenade", "molotov", "incgrenade", "decoy"},
    "c4": {"c4"},
}
_WEAPON_ALIASES = {
    "m4a1s": "m4a1silencer",
    "usps": "uspsilencer",
    "glock18": "glock",
    "deserteagle": "deagle",
    "galil": "galilar",
    "galilar": "galilar",
    "p2000": "hkp2000",
    "ppbizon": "bizon",
    "cz75auto": "cz75a",
    "r8revolver": "revolver",
    "dualberettas": "elite",
    "incendiarygrenade": "incgrenade",
    "decoygrenade": "decoy",
    "highexplosivegrenade": "hegrenade",
}


def weapon_class(name: str | None) -> str | None:
    """Coarse weapon bucket. None if the weapon field is missing."""
    if name is None:
        return None
    key = str(name).strip().lower()
    if not key:
        return None
    if key.startswith("weapon_"):
        key = key[len("weapon_"):]
    key = key.replace("-", "").replace(" ", "").replace("_", "")
    # demoparser2 reports knife skins by display name (Karambit, Butterfly
    # Knife, M9 Bayonet, Shadow Daggers ...), not weapon_knife.
    if "knife" in key or "bayonet" in key or key in {"karambit", "shadowdaggers"} or key.endswith("daggers"):
        return "knife"
    if key in {"c4explosive"}:
        return "c4"
    key = _WEAPON_ALIASES.get(key, key)
    for label, names in _WEAPON_NAMES.items():
        if key in names:
            return label
    return "unknown"


def events_complete_from_receipt(receipt: Any) -> bool:
    """Check receipt metadata only; the adapter also checks the loaded table.

    ``rows: 0`` with ``ok: true`` is a successful empty export. A missing
    receipt, a stringly ok flag, or ``event_names`` alone is not complete.
    """
    return not _event_receipt_errors(receipt)


def cadence_step(cadence_s: float, tick_rate: int) -> int:
    if isinstance(cadence_s, bool) or not isinstance(cadence_s, (int, float)) or not math.isfinite(cadence_s) or cadence_s <= 0:
        raise ValueError("cadence_s must be a positive finite number")
    if type(tick_rate) is not int or tick_rate < 1:
        raise ValueError("tick_rate must be a positive integer")
    step = int(round(float(cadence_s) * tick_rate))
    if step < 1:
        raise ValueError("cadence is finer than one tick")
    return step


def _as_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be an integer")
    if isinstance(value, float) and not float(value).is_integer():
        raise ValueError(f"{name} must be an integer")
    return int(value)


def _event_type(row: dict[str, Any]) -> str:
    return str(row.get("type") or row.get("event_name") or "")


def _event_receipt_errors(receipt: Any, events: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """Compare the receipt with the raw table, before excluding non-duels."""
    actual = dict.fromkeys(_REQUIRED_EVENTS, 0)
    for event in events or ():
        name = _event_type(event)
        if name in actual:
            actual[name] += 1

    errors = []
    for name in _REQUIRED_EVENTS:
        count = actual[name] if events is not None else None
        row = receipt.get(name) if isinstance(receipt, dict) else None
        rows = row.get("rows") if isinstance(row, dict) else None
        expected = rows if type(rows) is int and rows >= 0 else None
        if not isinstance(row, dict):
            reason = "missing_event_receipt"
        elif row.get("ok") is False:
            reason = "event_parse_failed"
        elif row.get("ok") is not True or expected is None:
            reason = "invalid_event_receipt"
        elif count is not None and expected != count:
            reason = "row_count_mismatch"
        else:
            continue
        errors.append({"event_type": name, "expected_rows": expected, "actual_rows": count, "reason": reason})
    return errors


def _first_text(row: dict[str, Any], keys: tuple[str, ...]) -> str | None:
    for key in keys:
        if key not in row or row[key] is None:
            continue
        text = str(row[key]).strip()
        if text and text.lower() not in {"none", "nan"}:
            return text
    return None


def _number(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        return None
    number = float(value)
    return int(number) if number.is_integer() else number


def load_table(path: Path) -> list[dict[str, Any]]:
    """Load a tick or event table from JSON, JSONL, or parquet."""
    if not path.exists():
        raise ValueError(f"table not found: {path}")
    suffix = path.suffix.lower()
    if suffix == ".parquet":
        import polars as pl

        return pl.read_parquet(path).to_dicts()
    text = path.read_text(encoding="utf-8")
    if suffix == ".jsonl":
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    elif suffix == ".json":
        rows = json.loads(text)
    else:
        raise ValueError(f"unsupported table suffix {suffix}; use .json, .jsonl, or .parquet")
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ValueError(f"{path} must be a list of objects")
    return rows


def _resolve(base: Path, raw: str) -> Path:
    path = Path(raw)
    return path if path.is_absolute() else base / path


def _context_from_entry(entry: dict[str, Any]) -> dict[str, str]:
    if "events_complete" in entry:
        raise ValueError("events_complete is derived from event_parse, not a caller flag")
    context = dict(entry)
    for key in ("ticks_path", "events_path", "parse_meta_path", "event_parse", "tick_rate", "anchor_ticks_path"):
        context.pop(key, None)
    if not context.get("map"):
        raise ValueError("map is required")
    context.setdefault("map_revision", MAP_REVISION)
    context.setdefault("zone_schema", ZONE_SCHEMA)
    if context["map"] != MAP_NAME:
        raise ValueError(f"mirage adapter only accepts {MAP_NAME}")
    if context["map_revision"] != MAP_REVISION or context["zone_schema"] != ZONE_SCHEMA:
        raise ValueError(f"this package emits map_revision={MAP_REVISION} zone_schema={ZONE_SCHEMA}")
    for field in ("match_id", "series_id", "demo_sha256", "played_at", "split", "source_kind"):
        if not isinstance(context.get(field), str) or not context[field].strip():
            raise ValueError(f"{field} must be nonempty text")
    sha = context["demo_sha256"]
    if len(sha) != 64 or any(c not in "0123456789abcdef" for c in sha):
        raise ValueError("demo_sha256 must be lowercase SHA-256")
    if context["split"] not in SPLITS or context["source_kind"] not in {"real", "synthetic"}:
        raise ValueError("invalid split or source_kind")
    if sha == DEVELOPMENT_DEMO and context["split"] != "development":
        raise ValueError("Liquid-NRG development demo cannot enter train/validation/test")
    _date(context["played_at"])
    return {key: context[key] for key in (
        "match_id", "series_id", "demo_sha256", "map", "map_revision", "zone_schema",
        "played_at", "split", "source_kind",
    )}


def _receipt_from_entry(entry: dict[str, Any], base: Path) -> Any:
    if "parse_meta_path" in entry:
        if "event_parse" in entry:
            raise ValueError("pass event_parse in the manifest or parse_meta, not both")
        meta_path = _resolve(base, entry["parse_meta_path"])
        if not meta_path.exists():
            raise ValueError(f"parse_meta not found: {meta_path}")
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("parse_meta must be an object")
        return meta.get("event_parse")
    return entry.get("event_parse")


def load_manifest(path: Path) -> list[dict[str, Any]]:
    """Load match tables. Paths are relative to the manifest file."""
    document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict) or document.get("schema_version") != 1:
        raise ValueError("manifest schema_version must be 1")
    entries = document.get("entries")
    if not isinstance(entries, list) or not entries:
        raise ValueError("manifest entries must be a non-empty list")
    base = path.parent
    matches = []
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("manifest entry must be an object")
        if "tick_rate" not in entry:
            raise ValueError("tick_rate is required (do not guess 64 vs 128)")
        matches.append({
            "context": _context_from_entry(entry),
            "tick_rate": _as_int(entry["tick_rate"], "tick_rate"),
            "ticks": load_table(_resolve(base, entry["ticks_path"])),
            "events": load_table(_resolve(base, entry["events_path"])),
            "event_parse": _receipt_from_entry(entry, base),
            "anchor_ticks_path": str(_resolve(base, entry["anchor_ticks_path"])) if entry.get("anchor_ticks_path") else None,
        })
    return matches


def match_from_derived(derived: Path, context_path: Path) -> dict[str, Any]:
    """One already-parsed directory: ticks + events + optional parse_meta.json."""
    if not context_path.exists():
        raise ValueError(f"context not found: {context_path}")
    context_raw = json.loads(context_path.read_text(encoding="utf-8"))
    if not isinstance(context_raw, dict):
        raise ValueError("context must be an object")
    meta_path = derived / "parse_meta.json"
    meta: dict[str, Any] = {}
    if meta_path.exists():
        loaded = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(loaded, dict):
            raise ValueError("parse_meta must be an object")
        meta = loaded
    if not context_raw.get("map") and meta.get("map_name"):
        context_raw = {**context_raw, "map": meta["map_name"]}
    ticks_path = _existing_table(derived, ("ticks.json", "ticks.jsonl", "ticks.parquet"))
    events_path = _existing_table(derived, ("events.json", "events.jsonl", "events.parquet"))
    if "tick_rate" not in context_raw:
        raise ValueError("tick_rate is required (do not guess 64 vs 128)")
    entry = {**context_raw, "ticks_path": str(ticks_path), "events_path": str(events_path)}
    # Reuse the metadata already loaded from derived, without resolving its
    # path against derived a second time. Keep inline receipts supported.
    event_parse = (meta.get("event_parse") if "event_parse" not in entry and meta_path.exists()
                   else _receipt_from_entry(entry, derived))
    anchor_path = derived / "anchor_ticks.parquet"
    return {
        "context": _context_from_entry(entry),
        "tick_rate": _as_int(entry["tick_rate"], "tick_rate"),
        "ticks": load_table(ticks_path),
        "events": load_table(events_path),
        "event_parse": event_parse,
        "anchor_ticks_path": str(anchor_path) if anchor_path.exists() else None,
    }


def _existing_table(directory: Path, names: tuple[str, ...]) -> Path:
    for name in names:
        path = directory / name
        if path.exists():
            return path
    raise ValueError(f"{directory} needs one of {', '.join(names)}")


def _round_windows(events: list[dict[str, Any]]) -> list[dict[str, int]]:
    def ticks_of(kind: str) -> list[int]:
        return sorted(_as_int(row["tick"], "tick") for row in events if _event_type(row) == kind)

    ends = ticks_of("round_end") or ticks_of("round_officially_ended")
    anchors = ticks_of("round_freeze_end") or ticks_of("round_start")
    if not ends or not anchors:
        raise ValueError("need round_end and round_freeze_end or round_start")
    windows: list[dict[str, int]] = []
    prev = -1
    for end in ends:
        candidates = [tick for tick in anchors if prev < tick <= end]
        if not candidates:
            prev = end
            continue
        windows.append({"live_start": candidates[0], "round_end": end})
        prev = end
    if not windows:
        raise ValueError("no round window could be formed")
    return windows


def _round_of(tick: int, windows: list[dict[str, int]]) -> int | None:
    for window in windows:
        if window["live_start"] <= tick <= window["round_end"]:
            return window["round"]
    return None


def _coord(row: dict[str, Any], axis: str) -> Any:
    for key in (axis, axis.upper()):
        if key in row:
            return row[key]
    return _MISSING


_MISSING = object()


def _coords(row: dict[str, Any] | None) -> tuple[float | None, float | None, float | None]:
    if row is None:
        return (None, None, None)
    out: list[float | None] = []
    for axis in ("x", "y", "z"):
        value = _coord(row, axis)
        if value is _MISSING or value is None:
            out.append(None)
            continue
        number = _number(value)
        if number is None:
            raise ValueError(f"bad {axis} coordinate")
        out.append(float(number))
    return (out[0], out[1], out[2])


def _stable_id(player: Any, row: dict[str, Any] | None) -> str:
    steam = None
    if row is not None and row.get("steamid") not in (None, ""):
        steam = str(row["steamid"]).strip()
    elif player.steamid:
        steam = str(player.steamid).strip()
    if steam and steam.lower() not in {"none", "nan"}:
        return steam
    return str(player.id)


def _row_pid(row: dict[str, Any]) -> str:
    return str(row.get("player_id") or row.get("name") or row.get("steamid") or "P?")


def _in_post_round_gap(tick: int, windows: list[dict[str, int]]) -> bool:
    """True after a round_end and before the next live_start (or after the last round).

    Exit/hunting frags in the round-restart delay are real, attributed duels.
    No label window may cross round_end, so they can never be a label; they
    are dropped instead of failing the whole match closed. Events before the
    first live window still fail closed.
    """
    ordered = sorted(windows, key=lambda w: w["live_start"])
    for current, nxt in zip(ordered, [*ordered[1:], None]):
        if tick > current["round_end"] and (nxt is None or tick < nxt["live_start"]):
            return True
    return False


def normalize_duels(events: list[dict[str, Any]], windows: list[dict[str, int]],
                    dropped: dict[str, int] | None = None,
                    drop_pre_live: bool = False) -> tuple[list[dict[str, Any]], bool]:
    """Pair-label events. World/suicide rows are dropped. Broken attribution fails closed.

    Duels in the post-round gap are dropped and counted in ``dropped``
    (key ``post_round``); they cannot fall inside any uncensored window.
    Duels before the first live window (warmup) fail closed by default; with
    ``drop_pre_live`` they are dropped and counted (key ``pre_live``) instead.
    Every label window starts at or after round 1's live start, so they can
    never be a label either way.
    """
    first_live = min((window["live_start"] for window in windows), default=None)
    ok = True
    output: list[dict[str, Any]] = []
    for row in events:
        etype = _event_type(row)
        if etype not in {"player_death", "player_hurt"}:
            continue
        tick = _as_int(row["tick"], "tick")
        victim = _first_text(row, ("victim_id", "user_steamid", "user_name", "player_id"))
        attacker = _first_text(row, ("attacker_steamid", "attacker_id", "attacker_name"))
        damage = None
        if "damage" in row and row["damage"] is not None:
            damage = _number(row["damage"])
        elif "dmg_health" in row and row["dmg_health"] is not None:
            damage = _number(row["dmg_health"])
        if not victim or (etype == "player_hurt" and damage is None):
            ok = False
            continue
        if not attacker or attacker == victim:
            continue
        if "round" in row and row["round"] is not None:
            rnd: int | None = _as_int(row["round"], "round")
        else:
            rnd = _round_of(tick, windows)
        if rnd is None and _in_post_round_gap(tick, windows):
            if dropped is not None:
                dropped["post_round"] = dropped.get("post_round", 0) + 1
            continue
        if drop_pre_live and first_live is not None and tick < first_live and (rnd is None or rnd < 1):
            if dropped is not None:
                dropped["pre_live"] = dropped.get("pre_live", 0) + 1
            continue
        if rnd is None or rnd < 1:
            ok = False
            continue
        item: dict[str, Any] = {
            "round": rnd, "tick": tick, "type": etype,
            "attacker_id": attacker, "victim_id": victim,
        }
        if damage is not None:
            item["damage"] = damage
        output.append(item)
    return output, ok


def _observed_until(ticks: list[dict[str, Any]], events: list[dict[str, Any]]) -> int:
    values = [_as_int(row["tick"], "tick") for row in (*ticks, *events) if "tick" in row and row["tick"] is not None]
    if not values:
        raise ValueError("tables have no ticks")
    return max(values)


def _zone_fn(zone_fill: dict[str, Any] | None):
    if zone_fill is None:
        return lambda x, y, z: label_zone(x, y, z)
    check_zone_fill(zone_fill)
    return lambda x, y, z: label_zone_v1(x, y, z, zone_fill)


MOTION_LOOKBACK_TICKS = 32
DAMAGE_CAP_S = 30.0


def _motion_index(ticks: list[dict[str, Any]], duels: list[dict[str, Any]]) -> dict[str, Any]:
    """Causal lookup tables: alive positions per frame tick, player_hurt per round."""
    positions: dict[int, dict[str, tuple[float, float, float]]] = {}
    for row in ticks:
        if row.get("is_alive") is False or row.get("alive") is False:
            continue
        x, y, z = _coords(row)
        if None in (x, y, z):
            continue
        positions.setdefault(_as_int(row["tick"], "tick"), {})[_row_pid(row)] = (x, y, z)  # type: ignore[assignment]
    hurts: dict[int, list[tuple[int, str, str]]] = {}
    for duel in duels:
        if duel["type"] == "player_hurt" and (duel.get("damage") or 0) > 0:
            hurts.setdefault(duel["round"], []).append((duel["tick"], duel["attacker_id"], duel["victim_id"]))
    for rows in hurts.values():
        rows.sort()
    return {"positions": positions, "hurts": hurts}


def _motion_fields(motion: dict[str, Any], row: dict[str, Any] | None, sid: str, frame_tick: int | None,
                   tick: int, rnd: int, tick_rate: int) -> dict[str, Any]:
    """Velocity over [frame - 32, frame], view angles at frame, last damage <= tick."""
    out: dict[str, Any] = {"vx": None, "vy": None, "vz": None, "yaw": None, "pitch": None,
                           "since_damage_s": None, "damage_peers": {}}
    if row is not None:
        for key in ("yaw", "pitch"):
            value = _number(row.get(key))
            out[key] = None if value is None or not math.isfinite(value) else float(value)
        x, y, z = _coords(row)
        if frame_tick is not None and None not in (x, y, z):
            prev = motion["positions"].get(frame_tick - MOTION_LOOKBACK_TICKS, {}).get(_row_pid(row))
            if prev is not None:
                dt = MOTION_LOOKBACK_TICKS / tick_rate
                out["vx"], out["vy"], out["vz"] = ((x - prev[0]) / dt, (y - prev[1]) / dt, (z - prev[2]) / dt)
    for event_tick, attacker, victim in motion["hurts"].get(rnd, []):
        if event_tick > tick:
            break
        if sid not in (attacker, victim):
            continue
        since = min((tick - event_tick) / tick_rate, DAMAGE_CAP_S)
        out["since_damage_s"] = since
        out["damage_peers"][victim if attacker == sid else attacker] = since
    return out


def _snapshot_at(builder: StateBuilder, tick: int, window: dict[str, int], tick_rate: int,
                 match_id: str, zone_of: Any, zone_counts: dict[str, int] | None,
                 motion: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Causal snapshot at ``tick`` (StateBuilder.at). None when a side has 0 or >5 alive.

    With ``motion`` (from ``_motion_index``) each player also carries vx/vy/vz,
    yaw/pitch and last-damage fields, all from data at or before ``tick``.
    """
    state = builder.at(tick)
    current, _prev = builder._current_and_prev(tick)
    current_rows = current.to_dicts()
    by_pid = {_row_pid(row): row for row in current_rows}
    frame_ticks = {_as_int(row["tick"], "tick") for row in current_rows if row.get("tick") is not None}
    frame_tick = next(iter(frame_ticks)) if len(frame_ticks) == 1 else None
    if frame_tick is not None and frame_tick > tick:
        raise ValueError(f"{match_id}: frame after snapshot tick")
    players = []
    ids: set[str] = set()
    alive = {"T": 0, "CT": 0}
    counted: list[str] = []
    for player in state.players:
        row = by_pid.get(player.id)
        sid = _stable_id(player, row)
        if sid in ids:
            raise ValueError(f"{match_id}: duplicate player id {sid}")
        ids.add(sid)
        x, y, z = _coords(row)
        zone = zone_of(x, y, z) if None not in (x, y, z) else None
        if player.alive:
            alive[player.team] += 1
            counted.append(zone or "unknown")
        entry = {
            "id": sid, "team": player.team, "alive": player.alive,
            "x": x, "y": y, "z": z, "zone_id": zone,
            "weapon_class": weapon_class(player.weapon),
        }
        if motion is not None:
            entry.update(_motion_fields(motion, row, sid, frame_tick, tick, window["round"], tick_rate))
        players.append(entry)
    if not all(1 <= alive[side] <= 5 for side in ("T", "CT")):
        return None
    if zone_counts is not None:
        for zone in counted:
            zone_counts[zone] = zone_counts.get(zone, 0) + 1
    snapshot = {
        "round": window["round"], "tick": tick, "as_of_tick": tick,
        "round_elapsed_s": (tick - window["live_start"]) / tick_rate, "phase": state.phase or "live",
        "players": players,
    }
    if motion is not None:
        snapshot["motion"] = True
    return snapshot


def _prepare(match: dict[str, Any], zone_fill: dict[str, Any] | None, drop_pre_live: bool = False) -> dict[str, Any]:
    context = dict(match["context"])
    if zone_fill is not None:
        context["zone_schema"] = zone_fill["zone_schema"]
    tick_rate = match["tick_rate"]
    ticks = match["ticks"]
    events = match["events"]
    receipt_errors = _event_receipt_errors(match.get("event_parse"), events)
    builder = StateBuilder.from_frames(ticks, events, map_name=MAP_NAME, tick_rate=float(tick_rate))
    windows = _round_windows(events)
    for window in windows:
        window["round"] = builder.at(window["live_start"]).round
    if len({window["round"] for window in windows}) != len(windows):
        raise ValueError(f"{context['match_id']}: round numbers collided; add a round column")
    dropped: dict[str, int] = {}
    duels, attribution_ok = normalize_duels(events, windows, dropped, drop_pre_live)
    return {"context": context, "tick_rate": tick_rate, "builder": builder, "windows": windows,
            "duels": duels, "complete": not receipt_errors and attribution_ok, "dropped": dropped,
            "event_receipt_errors": receipt_errors, "event_attribution_complete": attribution_ok,
            "observed_until": _observed_until(ticks, events)}


def _check_identity(matches: list[dict[str, Any]]) -> None:
    seen_matches: set[str] = set()
    seen_demos: dict[str, str] = {}
    for match in matches:
        context = match["context"]
        match_id = context["match_id"]
        if match_id in seen_matches:
            raise ValueError("duplicate match_id")
        seen_matches.add(match_id)
        sha = context["demo_sha256"]
        if sha in seen_demos and seen_demos[sha] != match_id:
            raise ValueError("one demo cannot masquerade as multiple matches")
        seen_demos[sha] = match_id


def build_samples(matches: list[dict[str, Any]], *, cadence_s: float = 0.5,
                  targets: Iterable[str] = ("kill",), horizons: Iterable[int] = (3,),
                  zone_fill: dict[str, Any] | None = None, motion_features: bool = False,
                  drop_pre_live_duels: bool = False,
                  ) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Return schema v1 samples, normalized duel events, and a count summary."""
    target_list, horizon_list = _check_targets(targets, horizons)
    zone_of = _zone_fn(zone_fill)
    samples: list[dict[str, Any]] = []
    sidecars: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    _check_identity(matches)
    for match in matches:
        prep = _prepare(match, zone_fill, drop_pre_live_duels)
        context, tick_rate, builder = prep["context"], prep["tick_rate"], prep["builder"]
        match_id = context["match_id"]
        motion = _motion_index(match["ticks"], prep["duels"]) if motion_features else None
        step = cadence_step(cadence_s, tick_rate)
        skipped = emitted = censored = 0
        zone_counts: dict[str, int] = {}
        for window in prep["windows"]:
            tick = window["live_start"]
            while tick <= window["round_end"]:
                snapshot = _snapshot_at(builder, tick, window, tick_rate, match_id, zone_of, zone_counts, motion)
                if snapshot is None:
                    skipped += 1
                    tick += step
                    continue
                for target in target_list:
                    for horizon in horizon_list:
                        sample = make_sample(
                            context, snapshot, prep["duels"], target=target, horizon_s=horizon,
                            tick_rate=tick_rate, observed_until_tick=prep["observed_until"],
                            round_end_tick=window["round_end"], events_complete=prep["complete"],
                        )
                        samples.append(sample)
                        emitted += 1
                        if sample["pairs"][0]["label"] is None:
                            censored += 1
                tick += step
        for duel in prep["duels"]:
            sidecars.append({"match_id": match_id, **duel})
        summaries.append({
            "match_id": match_id, "split": context["split"], "source_kind": context["source_kind"],
            "events_complete": prep["complete"], "step_ticks": step, "samples": emitted,
            "event_receipt_errors": prep["event_receipt_errors"],
            "event_attribution_complete": prep["event_attribution_complete"],
            "censored_samples": censored, "skipped_snapshots": skipped,
            "post_round_duels_dropped": prep["dropped"].get("post_round", 0),
            **({"pre_live_duels_dropped": prep["dropped"].get("pre_live", 0)} if drop_pre_live_duels else {}),
            "zone_counts": zone_counts,
        })
    if not samples:
        raise ValueError("no samples")
    validate_samples(samples)
    summary = {
        "adapter": "map_event_prior_adapter",
        "schema_version": 1,
        "map": MAP_NAME,
        "map_revision": MAP_REVISION,
        "zone_schema": zone_fill["zone_schema"] if zone_fill else ZONE_SCHEMA,
        "cadence_s": cadence_s,
        "motion_features": motion_features,
        "samples": len(samples),
        "censored_samples": sum(row["censored_samples"] for row in summaries),
        "matches": summaries,
        "evidence": "extraction chain only; not OB watch quality and not First Blood pre-roll",
    }
    return samples, sidecars, summary


def _check_targets(targets: Iterable[str], horizons: Iterable[int]) -> tuple[tuple[str, ...], tuple[int, ...]]:
    target_list = tuple(targets)
    horizon_list = tuple(horizons)
    if not target_list or any(target not in {"damage", "kill"} for target in target_list):
        raise ValueError("targets must be damage and/or kill")
    if not horizon_list or any(type(horizon) is not int or horizon not in HORIZONS for horizon in horizon_list):
        raise ValueError("horizons must be 1, 2, 3, or 5")
    return target_list, horizon_list


def build_anchor_samples(matches: list[dict[str, Any]], *, targets: Iterable[str] = ("kill",),
                         horizons: Iterable[int] = (3,), zone_fill: dict[str, Any] | None = None,
                         motion_features: bool = False, drop_pre_live_duels: bool = False,
                         ) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Exact event-anchor query snapshots: one per distinct ``event_tick - H * tick_rate``.

    Uses the match's fixed-cadence frames plus its ``anchor_ticks`` table (from
    ``parse_demo --anchor-horizons``). The snapshot is ``StateBuilder.at(anchor)``,
    so it is causal; it is emitted only when a frame exists at exactly the anchor
    tick and the anchor lies in the same round's live window. Rows are flagged
    ``sample_kind=event_anchor`` and must never be fitted or mixed into
    fixed-snapshot Recall. Fixed-cadence samples are not affected.
    """
    target_list, horizon_list = _check_targets(targets, horizons)
    zone_of = _zone_fn(zone_fill)
    kinds = {"kill": "player_death", "damage": "player_hurt"}
    _check_identity(matches)
    samples: list[dict[str, Any]] = []
    summaries: list[dict[str, Any]] = []
    for match in matches:
        anchor_rows = load_table(Path(match["anchor_ticks_path"])) if match.get("anchor_ticks_path") else []
        merged = dict(match)
        if anchor_rows:
            grid = {_as_int(row["tick"], "tick") for row in match["ticks"]}
            extra = [row for row in anchor_rows if _as_int(row["tick"], "tick") not in grid]
            merged["ticks"] = sorted([*match["ticks"], *extra], key=lambda row: (row["tick"], _row_pid(row)))
        prep = _prepare(merged, zone_fill, drop_pre_live_duels)
        context, tick_rate, builder = prep["context"], prep["tick_rate"], prep["builder"]
        match_id = context["match_id"]
        frame_ticks = {_as_int(row["tick"], "tick") for row in merged["ticks"]}
        motion = _motion_index(merged["ticks"], prep["duels"]) if motion_features else None
        by_round = {window["round"]: window for window in prep["windows"]}
        counts = {"events": 0, "anchors": 0, "emitted": 0, "no_exact_frame": 0,
                  "outside_live_window": 0, "bad_roster": 0, "censored": 0}
        for target in target_list:
            for horizon in horizon_list:
                wanted: dict[tuple[int, int], dict[str, Any]] = {}
                for duel in prep["duels"]:
                    if duel["type"] != kinds[target]:
                        continue
                    if target == "damage" and not (duel.get("damage") or 0) > 0:
                        continue
                    counts["events"] += 1
                    anchor = duel["tick"] - horizon * tick_rate
                    wanted.setdefault((duel["round"], anchor), duel)
                for (rnd, anchor), duel in sorted(wanted.items()):
                    counts["anchors"] += 1
                    window = by_round.get(rnd)
                    if window is None or not window["live_start"] <= anchor <= window["round_end"]:
                        counts["outside_live_window"] += 1
                        continue
                    if anchor not in frame_ticks:
                        counts["no_exact_frame"] += 1
                        continue
                    snapshot = _snapshot_at(builder, anchor, window, tick_rate, match_id, zone_of, None, motion)
                    if snapshot is None:
                        counts["bad_roster"] += 1
                        continue
                    sample = make_sample(
                        context, snapshot, prep["duels"], target=target, horizon_s=horizon,
                        tick_rate=tick_rate, observed_until_tick=prep["observed_until"],
                        round_end_tick=window["round_end"], events_complete=prep["complete"],
                    )
                    sample["sample_kind"] = EVENT_ANCHOR
                    sample["anchor_frame_tick"] = anchor
                    samples.append(sample)
                    counts["emitted"] += 1
                    if sample["pairs"][0]["label"] is None:
                        counts["censored"] += 1
        summaries.append({"match_id": match_id, "split": context["split"],
                          "anchor_ticks_table": bool(anchor_rows), "events_complete": prep["complete"],
                          "event_receipt_errors": prep["event_receipt_errors"],
                          "event_attribution_complete": prep["event_attribution_complete"], **counts})
    if samples:
        validate_samples(samples)
    return samples, {"adapter": "map_event_prior_adapter", "sample_kind": EVENT_ANCHOR,
                     "zone_schema": zone_fill["zone_schema"] if zone_fill else ZONE_SCHEMA,
                     "samples": len(samples), "matches": summaries,
                     "evidence": "event-anchored query set only; not fitted, not fixed-snapshot Recall"}


def fit_fill_from_matches(matches: list[dict[str, Any]], *, k: int = 16, z_scale: float = 2.0,
                          seed: int = 0, tag: str | None = None) -> dict[str, Any]:
    """Fit the v1 zone fill on TRAIN matches only (alive rows with x/y/z)."""
    points: list[tuple[float, float, float]] = []
    ids: list[str] = []
    for match in matches:
        if match["context"]["split"] != "train":
            continue  # validation/test/development never shape the codebook
        ids.append(match["context"]["match_id"])
        for row in match["ticks"]:
            if row.get("is_alive") is False or row.get("alive") is False:
                continue
            x, y, z = _coords(row)
            if None not in (x, y, z):
                points.append((x, y, z))
    if not ids:
        raise ValueError("no train matches to fit a zone fill")
    return fit_zone_fill(points, k=k, z_scale=z_scale, seed=seed, train_match_ids=ids, tag=tag)


def _write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    if path.exists():
        raise ValueError("choose a new output path; inputs and old runs are never overwritten")
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = "".join(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n" for row in rows)
    path.write_text(payload, encoding="utf-8")


def _parse_targets(raw: str) -> tuple[str, ...]:
    values = tuple(part.strip() for part in raw.split(",") if part.strip())
    if not values:
        raise ValueError("targets must be damage and/or kill")
    return values


def _parse_horizons(raw: str) -> tuple[int, ...]:
    values = []
    for part in raw.split(","):
        part = part.strip()
        if not part or not part.isdigit():
            raise ValueError("horizons must be 1, 2, 3, or 5")
        values.append(int(part))
    if not values:
        raise ValueError("horizons must be 1, 2, 3, or 5")
    return tuple(values)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--manifest", type=Path, help="JSON manifest of tick/event tables")
    source.add_argument("--derived", type=Path, help="Directory with ticks + events tables")
    parser.add_argument("--context", type=Path, help="Labeling context JSON (required with --derived)")
    parser.add_argument("--out", type=Path, required=True,
                        help="Sample JSONL (or the zone-fill JSON with --fit-zone-fill)")
    parser.add_argument("--fit-zone-fill", action="store_true",
                        help="Fit the v1 train-only zone fill from --manifest train entries, write --out, exit")
    parser.add_argument("--fill-k", type=int, default=16)
    parser.add_argument("--fill-tag", help="Suffix for the fitted zone_schema (e.g. the train corpus id)")
    parser.add_argument("--events-out", type=Path, help="Normalized duel JSONL for event-anchored Recall")
    parser.add_argument("--cadence-s", type=float, default=0.5)
    parser.add_argument("--targets", default="kill")
    parser.add_argument("--horizons", default="3")
    parser.add_argument("--anchor-out", type=Path,
                        help="Also write exact event-anchor query snapshots (sample_kind=event_anchor)")
    parser.add_argument("--zone-fill", type=Path,
                        help="Train-fitted zone fill JSON (mirage_zones fit-fill); stamps its zone_schema")
    parser.add_argument("--motion-features", action="store_true",
                        help="Add causal motion/view pair features (velocity over 32 ticks, yaw/pitch offsets, "
                             "LOS proxy, time since damage); anchors need parse_demo --anchor-lookback-ticks 32")
    parser.add_argument("--drop-pre-live-duels", action="store_true",
                        help="Drop and count warmup duels before round 1's live start instead of failing closed")
    args = parser.parse_args(argv)
    try:
        if args.derived is not None and args.context is None:
            raise ValueError("--derived requires --context")
        if args.manifest is not None:
            matches = load_manifest(args.manifest)
        else:
            matches = [match_from_derived(args.derived, args.context)]
        if args.fit_zone_fill:
            if args.out.exists():
                raise ValueError("choose a new output path; inputs and old runs are never overwritten")
            fill = fit_fill_from_matches(matches, k=args.fill_k, tag=args.fill_tag)
            args.out.write_text(json.dumps(fill, indent=2), encoding="utf-8")
            print(json.dumps({key: fill[key] for key in ("zone_schema", "max_assign_units", "fit")}))
            return 0
        zone_fill = json.loads(args.zone_fill.read_text(encoding="utf-8")) if args.zone_fill else None
        samples, events, summary = build_samples(
            matches, cadence_s=args.cadence_s,
            targets=_parse_targets(args.targets), horizons=_parse_horizons(args.horizons),
            zone_fill=zone_fill, motion_features=args.motion_features,
            drop_pre_live_duels=args.drop_pre_live_duels,
        )
        anchors = None
        if args.anchor_out is not None:
            if args.anchor_out.resolve() in {args.out.resolve(), *( [args.events_out.resolve()] if args.events_out else [])}:
                raise ValueError("choose a new output path; inputs and old runs are never overwritten")
            anchors, anchor_summary = build_anchor_samples(
                matches, targets=_parse_targets(args.targets), horizons=_parse_horizons(args.horizons),
                zone_fill=zone_fill, motion_features=args.motion_features,
                drop_pre_live_duels=args.drop_pre_live_duels,
            )
            summary["anchor"] = anchor_summary
        _write_jsonl(args.out, samples)
        if args.events_out is not None:
            if args.events_out.resolve() == args.out.resolve():
                raise ValueError("choose a new output path; inputs and old runs are never overwritten")
            _write_jsonl(args.events_out, events)
        if anchors is not None:
            _write_jsonl(args.anchor_out, anchors)
        print(json.dumps(summary, ensure_ascii=False, sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
