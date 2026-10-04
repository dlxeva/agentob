"""Source-bound analysis statistics; playback events remain separate from combat totals."""
from __future__ import annotations

from collections import Counter
import hashlib
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
DAMAGE_BASIS = "回合开始至 round_end 的敌方实际掉血代理：开局采样 HP 减逐条 player_hurt.health；先更新所有受伤，再排除队伤、自伤。非官方 ADR。"
EQUIPMENT_BASIS = "冻结结束 loadout.json 快照的最高价主武器/手枪 + 实际有甲按 650 + 拆弹器 400；不计投掷物、头盔差价与后续拾枪，属装备价值代理。缺少快照时未知。"


def event_kind(row: dict) -> str | None:
    return row.get("type") or row.get("event_name")


def combat_rounds(events: pl.DataFrame, ticks: pl.DataFrame) -> list[dict]:
    rows = events.to_dicts()
    starts: dict[int, list[int]] = {}
    for row in rows:
        if event_kind(row) == "round_start" and row.get("round") is not None:
            starts.setdefault(int(row["round"]), []).append(int(row["tick"]))
    out = []
    for row in rows:
        if event_kind(row) != "round_end" or not row.get("round") or int(row["round"]) < 1:
            continue
        rn, end = int(row["round"]), int(row["tick"])
        candidates = [t for t in starts.get(rn, []) if t < end]
        if not candidates:
            # No inferred boundary can be called a verified combat window.
            continue
        out.append({"r": rn, "start_tick": max(candidates), "end_tick": end,
                    "winner": row.get("winner"), "reason": row.get("reason")})
    return sorted(out, key=lambda r: (r["r"], r["end_tick"]))


def enemy_health_damage(ticks: pl.DataFrame, events: pl.DataFrame, rounds: list[dict]) -> tuple[dict, dict]:
    """Bound damage by observed health. Ambiguous enemy rows make that attacker's total unknown.

    Multiple hurt rows for the same victim/tick have no trustworthy within-tick order;
    do not arbitrarily attribute the drop to an attacker. Resume tracking from the
    minimum observed health, while explicitly reporting excluded enemy credit.
    """
    totals: Counter = Counter()
    unknown: Counter = Counter()
    quality: Counter = Counter()
    hurt = [r for r in events.to_dicts() if event_kind(r) == "player_hurt"]
    hurt.sort(key=lambda r: int(r["tick"]))
    for rnd in rounds:
        sub = ticks.filter((pl.col("round") == rnd["r"]) & (pl.col("tick") >= rnd["start_tick"])
                           & (pl.col("tick") <= rnd["end_tick"]))
        first = {}
        for row in sub.sort("tick").iter_rows(named=True):
            first.setdefault(row["name"], row)
        hp = {name: int(row["health"]) if row.get("health") is not None else None
              for name, row in first.items()}
        teams = {name: ("T" if row.get("team_name") == "TERRORIST" else row.get("team_name"))
                 for name, row in first.items()}
        seen_victims = set()
        groups = {}
        for row in hurt:
            if rnd["start_tick"] <= int(row["tick"]) <= rnd["end_tick"]:
                groups.setdefault((int(row["tick"]), row.get("user_name")), []).append(row)
        for (tick, victim), group in groups.items():
            previous = hp.get(victim)
            if victim not in seen_victims and victim in first and int(first[victim]["tick"]) >= tick:
                previous = None  # A same-tick sample may already include this hurt.
                quality["opening_sample_not_before_hurt"] += 1
            seen_victims.add(victim)
            afters = [int(r["health"]) for r in group if r.get("health") is not None]
            if len(group) > 1:
                quality["same_tick_victim_groups"] += 1
                hp[victim] = min(afters) if afters else None
                for row in group:
                    attacker = row.get("attacker_name")
                    if attacker in teams and victim in teams and attacker != victim and teams[attacker] != teams[victim]:
                        unknown[attacker] += 1
                continue
            row = group[0]
            attacker = row.get("attacker_name")
            after = afters[0] if afters else None
            hp[victim] = after  # Update even world damage, self damage and friendly fire.
            invalid = None
            if previous is None:
                invalid = "missing_previous_health"
            elif after is None:
                invalid = "missing_event_health"
            elif after < 0 or previous < 0 or after > previous:
                invalid = "health_increase_or_invalid"
            if invalid:
                quality[invalid] += 1
            if attacker not in teams or victim not in teams or not teams.get(attacker) or not teams.get(victim):
                quality["unresolved_team_rows"] += 1
                if attacker in teams:
                    unknown[attacker] += 1
                continue
            if attacker == victim or teams[attacker] == teams[victim]:
                quality["excluded_self_or_team_rows"] += 1
                continue
            if invalid:
                unknown[attacker] += 1
                continue
            totals[attacker] += previous - after
            quality["credited_enemy_rows"] += 1
    return dict(totals), {"method": "round_enemy_health_delta_v1", "official_adr": False,
                          "fallback_rows": 0, "counts": dict(quality),
                          "unknown_rows_by_attacker": dict(unknown)}


def fingerprint(path: Path) -> dict:
    path = path.resolve()
    if not path.is_file():
        return {"path": str(path), "bytes": None, "sha256": None, "available": False}
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": digest.hexdigest(), "available": True}


def match_sources(match_dir: Path, meta: dict) -> dict:
    sources = {name: fingerprint(match_dir / f"{name}.parquet") for name in ("ticks", "events")}
    sources["loadout"] = fingerprint(match_dir / "loadout.json")
    demo_name = meta.get("demo")
    if demo_name:
        demo = Path(demo_name).expanduser()
        if not demo.is_absolute():
            candidates = [ROOT / demo, match_dir / demo]
            demo = next((p for p in candidates if p.is_file()), candidates[0])
        sources["demo"] = fingerprint(demo)
    else:
        sources["demo"] = {"path": None, "bytes": None, "sha256": None, "available": False}
    return sources
