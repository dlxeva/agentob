"""Export one source-checked Mirage demo into the existing research player shapes.

This reads already parsed data, frozen replay logs and evaluation receipts. It
does not run a policy, assign new event scores or render native CS2 pixels.
"""
from __future__ import annotations

import argparse
from collections import Counter
import copy
import csv
import importlib.util
import json
import math
from pathlib import Path
from typing import Any

import polars as pl


def _sibling(name: str):
    """Also support direct scripts and callers using spec_from_file_location."""
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_support = _sibling("prepare_comparison")
_results = _sibling("director_results")
_build = _sibling("build_comparison")
fingerprint = _support.fingerprint
checked_file = _support.checked_file
read_json = _support.read_json

STRIDE = 16
TICK_RATE = 64
TRACKS = {
    "rule": ("rule_liveness_control", "Rule · 同生存修正"),
    "fixed_engine": ("own_menu_guarded", "冻结模型 · 完整菜单"),
}
COMPARISONS = {
    "model": {"left": "rule", "right": "fixed_engine", "label": "Rule 与冻结模型 · 完整菜单"},
}
BOUNDARY = ("同一 demo 的真实战局、连续决策日志与交战覆盖统计同步展示。"
            "用2D核对选人、切镜时机和连续跟随；统计为事后检查，不参与选人。")


def _integer(value: Any, label: str) -> int:
    if type(value) is not int or value < 0:
        raise ValueError(f"Invalid nonnegative integer: {label}")
    return value


def _declared_source(fact: dict) -> dict:
    if not isinstance(fact, dict) or not isinstance(fact.get("path"), str):
        raise ValueError("Missing source fingerprint/path")
    if not Path(fact["path"]).is_absolute():
        raise ValueError("Declared source paths must be absolute")
    return checked_file(Path(fact["path"]), fact)


def _world(ticks: pl.DataFrame, events: pl.DataFrame, demo_sha: str, match: str) -> dict:
    required = {"tick", "round", "name", "steamid", "player_id", "X", "Y", "health",
                "is_alive", "yaw", "active_weapon_name", "team_name"}
    if not required <= set(ticks.columns) or ticks.is_empty():
        raise ValueError("Missing player frame fields or empty parsed ticks")
    names = sorted(ticks["name"].unique().to_list(), key=str)
    if len(names) != 10 or any(not isinstance(name, str) or not name for name in names):
        raise ValueError("Expected exactly ten named source players")
    if ticks.select("tick", "name").unique().height != ticks.height:
        raise ValueError("Duplicate source tick/player rows")
    bounds = _support.bounds_from_ticks(ticks)
    if not bounds or any(number < 1 or lo < 0 or lo > hi for number, (lo, hi) in bounds.items()):
        raise ValueError("Invalid source round bounds")
    ordered_bounds = sorted(bounds.values())
    if any(left[1] >= right[0] for left, right in zip(ordered_bounds, ordered_bounds[1:])):
        raise ValueError("Overlapping source round bounds")
    sides = {}
    for row in ticks.select("round", "name", "team_name").unique().iter_rows(named=True):
        key = (int(row["round"]), row["name"])
        if key in sides or row["team_name"] not in {"CT", "TERRORIST"}:
            raise ValueError("Ambiguous/unsupported player side within source round")
        sides[key] = "T" if row["team_name"] == "TERRORIST" else "CT"
    first_round = min(bounds)
    players = []
    for name in names:
        identities = ticks.filter(pl.col("name") == name).select("steamid", "player_id").unique().rows()
        if len(identities) != 1 or any(value is None or str(value) in {"", "0"} for value in identities[0]):
            raise ValueError(f"Source player identity ambiguous: {name}")
        if (first_round, name) not in sides:
            raise ValueError("Source first round does not contain all ten players")
        steamid, player_id = identities[0]
        players.append({"name": name, "steamid": str(steamid), "source_player_id": str(player_id),
                        "team": sides[(first_round, name)]})
    for key in ("steamid", "source_player_id"):
        if len({player[key] for player in players}) != 10:
            raise ValueError("Source player identity mapping is not one-to-one")

    weapons, weapon_indices, frames = [], {}, []
    frame_rows = {}
    for row in ticks.filter(pl.col("tick") % STRIDE == 0).sort("tick", "name").iter_rows(named=True):
        tick = _integer(row["tick"], "source.tick")
        number = _integer(row["round"], "source.round")
        for field in ("X", "Y", "health"):
            if row[field] is None or not math.isfinite(float(row[field])):
                raise ValueError(f"Missing/nonfinite source frame field: {field}")
        if row["yaw"] is not None and not math.isfinite(float(row["yaw"])):
            raise ValueError("Nonfinite source yaw")
        if row["is_alive"] is None:
            raise ValueError("Missing source liveness")
        weapon = str(row["active_weapon_name"] or "")
        if weapon not in weapon_indices:
            weapon_indices[weapon] = len(weapons)
            weapons.append(weapon)
        frame = frame_rows.setdefault(tick, {"round": number, "players": {}})
        if frame["round"] != number:
            raise ValueError("Source tick belongs to multiple rounds")
        frame["players"][row["name"]] = [round(float(row["X"])), round(float(row["Y"])),
            int(row["health"]), int(bool(row["is_alive"])), round(float(row["yaw"] or 0.0)),
            weapon_indices[weapon], 1 if row["team_name"] == "TERRORIST" else 0]
    if not frame_rows:
        raise ValueError("No source frames on the player stride")
    for tick, frame in sorted(frame_rows.items()):
        if set(frame["players"]) != set(names):
            raise ValueError(f"Incomplete ten-player source frame: {tick}")
        frames.append([frame["round"], [tick, *(value for name in names for value in frame["players"][name])]])

    event_type = "event_name" if "event_name" in events.columns else "type"
    if event_type not in events.columns or "tick" not in events.columns:
        raise ValueError("Missing source event fields")
    deaths = events.filter(pl.col(event_type) == "player_death").sort("tick").to_dicts()
    kills = []
    for row in deaths:
        tick = _integer(row["tick"], "death.tick")
        number = next((rnd for rnd, (lo, hi) in bounds.items() if lo <= tick <= hi), None)
        attacker, victim = row.get("attacker_name"), row.get("user_name")
        # Preserve every source death, including a null/world attacker. A death
        # outside sampled round coverage keeps r=None instead of disappearing.
        kills.append({"tick": tick, "r": number, "a": attacker, "v": victim,
                      "w": str(row.get("weapon") or ""), "hs": bool(row.get("headshot")),
                      "pen": bool(row.get("penetrated")), "smoke": bool(row.get("thrusmoke")),
                      "blind": bool(row.get("attackerblind")), "noscope": bool(row.get("noscope")),
                      "dist": round(float(row["distance"]), 1) if row.get("distance") is not None else None,
                      "dmg": int(row["dmg_health"]) if row.get("dmg_health") is not None else None,
                      "assist": row.get("assister_name"), "aTeam": sides.get((number, attacker)),
                      "vTeam": sides.get((number, victim))})
    first_kill = {}
    for kill in kills:
        if kill["r"] is not None:
            first_kill.setdefault(kill["r"], kill)
    damage = Counter()
    for row in events.filter(pl.col(event_type) == "player_hurt").iter_rows(named=True):
        if row.get("attacker_name") in names and row.get("dmg_health") is not None:
            damage[row["attacker_name"]] += int(row["dmg_health"])
    round_results, freeze_end = {}, {}
    for row in events.filter(pl.col(event_type).is_in(["round_end", "round_freeze_end"])).iter_rows(named=True):
        number = next((rnd for rnd, (lo, hi) in bounds.items() if lo <= row["tick"] <= hi), None)
        if number is not None:
            if row[event_type] == "round_end":
                round_results[number] = {"winner": row.get("winner"), "reason": row.get("reason")}
            else:
                freeze_end[str(number)] = int(row["tick"])
    stats_players = []
    for player in players:
        name = player["name"]
        own_kills = [kill for kill in kills if kill["a"] == name]
        own_deaths = [kill for kill in kills if kill["v"] == name]
        multis = Counter(kill["r"] for kill in own_kills if kill["r"] is not None)
        stats_players.append({"name": name, "team": player["team"], "k": len(own_kills), "d": len(own_deaths),
            "a": sum(kill["assist"] == name for kill in kills), "hs": sum(kill["hs"] for kill in own_kills),
            "ok": sum((first_kill.get(kill["r"]) or {}).get("tick") == kill["tick"] for kill in own_kills),
            "od": sum((first_kill.get(kill["r"]) or {}).get("tick") == kill["tick"] for kill in own_deaths),
            "dmg": damage[name], "adr": round(damage[name] / len(bounds), 1),
            "k2": sum(count == 2 for count in multis.values()), "k3": sum(count == 3 for count in multis.values()),
            "k4": sum(count >= 4 for count in multis.values()), "util": None})
    stats_rounds = [{"r": rnd, "winner": round_results.get(rnd, {}).get("winner"),
                     "reason": round_results.get(rnd, {}).get("reason"),
                     "kills": sum(kill["r"] == rnd for kill in kills),
                     "fb": (first_kill.get(rnd) or {}).get("a"), "econ": {}} for rnd in sorted(bounds)]
    return {"meta": {"match": match, "map": "de_mirage", "demoSha": demo_sha,
                      "rounds": sorted(bounds), "stride": STRIDE, "tickRate": TICK_RATE,
                      "mode": "comparison", "comparisonBoundary": BOUNDARY,
                      "comparisonSourceSha": demo_sha, "comparisonSchemaVersion": 1,
                      "rawDeathEventCount": len(kills), "decorations_available": False,
                      "world_fields_boundary": "Player frames and source deaths exported; utility, equipment and bomb decorations omitted."},
            "players": players, "teamNames": {"0": "CT", "1": "T"}, "weapons": weapons,
            "frames": frames, "kills": kills, "scoreRounds": [],
            "grenades": {"colors": {"smoke": "#8FA3B8", "flash": "#FFD166", "he": "#E86D4A", "fire": "#F07A3C"},
                         "throws": [], "trajs": [], "effects": [], "c4_events": [],
                         "freeze": {"end_tick": freeze_end, "loadout": {}}, "economy": {}},
            "roundBounds": {str(rnd): list(values) for rnd, values in bounds.items()},
            "stats": {"players": stats_players, "rounds": stats_rounds, "roundCount": len(bounds)},
            "teamByRound": {str(rnd): {name: side for (number, name), side in sides.items() if number == rnd}
                            for rnd in sorted(bounds)}}


def track_navigation(rows: list[dict], evaluation_rows: dict[str, dict], bounds: dict,
                     track: str, label: str) -> dict:
    """Retain the existing SWITCH/128-tick return/participant-exit definitions."""
    groups = {"switches": [], "ping_pong": [], "departures": []}
    recent = []
    for row in rows:
        if row["action"] != "SWITCH":
            continue
        tick, target = row["tick"], row["target_player_id"]
        anchor = {"tick": tick, "round": _support.round_of(tick, bounds), "track": track,
                  "label": f"{label} · 切镜至 {target}", "source": "decision action=SWITCH"}
        groups["switches"].append(anchor)
        if any(tick - previous_tick <= 128 and previous_target == target for previous_tick, previous_target in recent):
            groups["ping_pong"].append({**anchor, "label": f"{label} · 2秒内返回已选玩家",
                                       "source": "same definition as source ping_pong_rate: repeated SWITCH target within 128 ticks"})
        recent.append((tick, target))
        recent = [(old_tick, old_target) for old_tick, old_target in recent if tick - old_tick <= 128]
    groups["departures"] = _support.departure_anchors(rows, evaluation_rows, bounds, track)
    for anchor in groups["departures"]:
        anchor["label"] = f"{label} · 交火窗口内离开参与者"
    return groups


def export_generic(derived: Path, replay: Path, evaluation: Path, demo: Path, out: Path) -> dict:
    """Write comparison-world.json/comparison.json to a new dir; return comparison."""
    derived, replay, evaluation, demo, out = map(Path, (derived, replay, evaluation, demo, out))
    if out.exists():
        raise ValueError("Output directory must be new; sources are never overwritten")
    replay_path = replay / "manifest.json"
    manifest = read_json(replay_path)
    if (manifest.get("kind") != "controlled_frozen_value_continuous_replay"
            or type(manifest.get("schema_version")) is not int or manifest["schema_version"] != 1
            or manifest.get("status") != "completed" or manifest.get("menu_level") != "engine"
            or manifest.get("selection_policy") != "event_preserving"
            or manifest.get("baseline_acceptance", {}).get("status") != "accepted"
            or manifest.get("match") != derived.name):
        raise ValueError("Generic replay contract/match mismatch")
    input_facts = {name: _declared_source(fact) for name, fact in manifest.get("inputs", {}).items()}
    if not {"frozen_manifest", "ticks", "events"} <= set(input_facts):
        raise ValueError("Replay is missing parsed/frozen source fingerprints")
    frozen = read_json(Path(input_facts["frozen_manifest"]["path"]))
    if (frozen.get("kind") != "frozen_causal_snapshot_ranking_inputs"
            or type(frozen.get("schema_version")) is not int or frozen["schema_version"] != 1
            or frozen.get("status") != "complete_inputs_native_capture_pending"
            or type(frozen.get("recipe", {}).get("tick_rate")) is not int
            or frozen["recipe"]["tick_rate"] != TICK_RATE):
        raise ValueError("Frozen input/tick rate contract mismatch")
    target = frozen.get("target_inputs", {})
    source = {"replay_manifest": fingerprint(replay_path), "frozen_manifest": input_facts["frozen_manifest"],
              "exporter": fingerprint(Path(__file__)), "replays": {}, "evaluations": {}}
    for key, path in (("demo", demo), ("ticks", derived / "ticks.parquet"),
                      ("events", derived / "events.parquet"), ("parse_meta", derived / "parse_meta.json")):
        if key not in target:
            raise ValueError(f"Frozen inputs missing {key} source fingerprint")
        source[key] = checked_file(path, target[key])
        if key in input_facts and input_facts[key]["sha256"] != source[key]["sha256"]:
            raise ValueError(f"Replay/frozen source mismatch: {key}")
    parse_meta = read_json(derived / "parse_meta.json")
    if (parse_meta.get("map_name") != "de_mirage"
            or type(parse_meta.get("tick_rate")) is not int or parse_meta["tick_rate"] != TICK_RATE):
        raise ValueError("Only source-verified Mirage at 64 ticks/second is supported")
    if parse_meta.get("header", {}).get("map_name", "de_mirage") != "de_mirage":
        raise ValueError("Parse header/map mismatch")
    if parse_meta.get("demo") and Path(parse_meta["demo"]).resolve() != demo.resolve():
        raise ValueError("Parse metadata/raw demo path mismatch")
    ticks, events = pl.read_parquet(derived / "ticks.parquet"), pl.read_parquet(derived / "events.parquet")
    for key, actual in (("ticks_rows", ticks.height), ("events_rows", events.height),
                        ("tick_min", ticks["tick"].min()), ("tick_max", ticks["tick"].max())):
        if key in parse_meta and parse_meta[key] != actual:
            raise ValueError(f"Parse metadata/source mismatch: {key}")
    world = _world(ticks, events, source["demo"]["sha256"], manifest["match"])
    context_path = derived / "world-context.json"
    if context_path.is_file():
        context = read_json(context_path)
        if context.get("schema_version") != 1 or not isinstance(context.get("grenades"), dict):
            raise ValueError("Unsupported world context schema")
        for key in ("demo", "ticks", "events"):
            fact = _declared_source(context.get("sources", {}).get(key))
            if fact["sha256"] != source[key]["sha256"]:
                raise ValueError(f"World context/source mismatch: {key}")
        source["world_context"] = fingerprint(context_path)
        world["grenades"] = context["grenades"]
        world["meta"].update(decorations_available=True, context_counts=context.get("counts", {}),
            world_fields_boundary="同源demo的位置、方向、武器、死亡、投掷物、C4及开局装备；开局装备为冻结结束快照。")
    validation = _support.validate_world(world, ticks, events, source["demo"]["sha256"])
    validation["boundary"] = "Demo SHA, player frames, identities, round bounds and every source death checked; optional world context bound to the same demo/ticks/events."
    bounds = _support.bounds_from_ticks(ticks)
    tracks, grid = {}, None
    for track, (arm, label) in TRACKS.items():
        if arm not in manifest.get("outputs", {}) or arm not in manifest.get("summaries", {}):
            raise ValueError(f"Replay missing required arm: {arm}")
        fact = _declared_source(manifest["outputs"][arm])
        rows = _support.compact_rows(Path(fact["path"]), world["players"])
        grid = _support.validate_track_rows(rows, grid)
        if manifest["summaries"][arm].get("records") != len(grid):
            raise ValueError("Replay summary/actual decision count mismatch")
        for row in rows:
            row["round"] = _support.round_of(row["tick"], bounds)
        switches = _support.changes(rows)
        tracks[track] = {"label": label, "pov": [[row[0], row[1]] for row in switches],
                         "rows": rows, "switches": switches, "fbs": [], "source": fact,
                         "summaries": {"replay": copy.deepcopy(manifest["summaries"][arm])}}
    if manifest["baseline_acceptance"].get("records") != len(grid):
        raise ValueError("Baseline/actual decision count mismatch")
    frozen_count = frozen.get("counts", {}).get("target_decision_ticks")
    if frozen_count is not None and frozen_count != len(grid):
        raise ValueError("Frozen/actual decision count mismatch")
    summary_path, csv_path = evaluation / "summary.json", evaluation / "events.csv"
    summary = read_json(summary_path)
    event_type = "event_name" if "event_name" in events.columns else "type"
    deaths = events.filter(pl.col(event_type) == "player_death").to_dicts()
    total = len(deaths)
    evaluated_source_count = _integer(summary.get("source_event_count"), "evaluation.source_event_count")
    covered = _integer(summary.get("covered_event_count"), "evaluation.covered_event_count")
    if (summary.get("kind") != "frozen_policy_participant_proxy_evaluation"
            or not 0 < covered <= evaluated_source_count <= total
            or summary.get("decision_count_per_arm") != len(grid)
            or type(summary.get("parameters", {}).get("tick_rate")) is not int
            or summary["parameters"]["tick_rate"] != TICK_RATE):
        raise ValueError("Evaluation source/decision/tick rate denominator mismatch")
    _declared_source(summary.get("sources", {}).get("events"))
    if summary["sources"]["events"]["sha256"] != source["events"]["sha256"]:
        raise ValueError("Evaluation/source events mismatch")
    evaluation_facts = {"summary": fingerprint(summary_path), "events_csv": fingerprint(csv_path)}
    source["evaluations"] = {"fixed_pid": copy.deepcopy(evaluation_facts), "fixed_engine": copy.deepcopy(evaluation_facts)}
    source["replays"]["fixed_engine"] = {"manifest": source["replay_manifest"]}
    groups = {track: {} for track in TRACKS}
    arms_to_tracks = {arm: track for track, (arm, _) in TRACKS.items()}
    with csv_path.open(encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            track = arms_to_tracks.get(row.get("arm"))
            if track is None:
                continue
            identity = row.get("event_id")
            if not identity or identity in groups[track]:
                raise ValueError("Missing/duplicate evaluation event identity")
            groups[track][identity] = row
    expected_deaths = {f"{manifest['match']}:{row['tick']}:{row.get('user_name')}": row for row in deaths}
    if len(expected_deaths) != total:
        raise ValueError("Duplicate source death identity")
    common = set(groups["rule"])
    covered_source_ids = {identity for identity, row in expected_deaths.items() if grid[0] <= row["tick"] <= grid[-1]}
    if (len(common) != covered or set(groups["fixed_engine"]) != common or not common <= covered_source_ids
            or (evaluated_source_count == total and common != covered_source_ids)):
        raise ValueError("Evaluation common event identities/denominator mismatch")
    excluded = summary.get("excluded_events", [])
    excluded_ids = {row.get("event_id") for row in excluded}
    if (len(excluded_ids) != len(excluded) or len(excluded_ids) + len(common) != evaluated_source_count
            or not excluded_ids <= set(expected_deaths) or excluded_ids & covered_source_ids):
        raise ValueError("Evaluation excluded event identities/denominator mismatch")
    for track, (arm, _) in TRACKS.items():
        _declared_source(summary.get("sources", {}).get(arm))
        if summary["sources"][arm]["sha256"] != tracks[track]["source"]["sha256"]:
            raise ValueError("Evaluation/replay decision source mismatch")
        for identity, row in groups[track].items():
            raw = expected_deaths[identity]
            if (int(row["peak_tick"]) != raw["tick"] or row["killer"] != raw.get("attacker_name")
                    or row["victim"] != raw.get("user_name")):
                raise ValueError("Evaluation/source death identity mismatch")
        tracks[track]["summaries"]["evaluation"] = copy.deepcopy(summary["arms"][arm])
    meta = {"match": manifest["match"], "map": "de_mirage", "tick_rate": TICK_RATE,
            "first_tick": grid[0], "last_tick": grid[-1], "players": world["players"],
            "source_sha": source["demo"]["sha256"], "source": source, "boundary": BOUNDARY,
            "world_validation": validation, "decision_count": len(grid),
            "raw_death_event_count": total, "source_event_count": evaluated_source_count,
            "common_event_count": covered, "decorations_available": world["meta"]["decorations_available"],
            "world_fields_boundary": world["meta"]["world_fields_boundary"],
            "unevaluated_raw_death_event_ids": sorted(set(expected_deaths) - common - excluded_ids),
            "selection_boundary": "未选择诊断案例；导航只来自实际决策日志与现成评测。"}
    navigation = {kind: [] for kind in ("switches", "ping_pong", "departures")}
    for track, (_, label) in TRACKS.items():
        for kind, anchors in track_navigation(tracks[track]["rows"], groups[track], bounds, track, label).items():
            navigation[kind].extend(anchors)
    navigation = {kind: sorted(anchors, key=lambda row: (row["tick"], row["track"], row.get("event_id", "")))
                  for kind, anchors in navigation.items()}
    comparison = {"schema_version": 1, "meta": meta, "tracks": tracks, "comparisons": copy.deepcopy(COMPARISONS),
                  "cases": [], "case_categories": {}, "navigation": {"model": navigation},
                  "navigation_definitions": {"switches": "日志SWITCH动作，含初始化镜头；不证明像素切镜次数",
                                             "ping_pong": "128tick内返回重复SWITCH目标",
                                             "departures": "[event_start,peak)参与者退出；排除死亡当刻切镜"}}
    world["directorTracks"] = tracks
    # Validate through the same loader used by the director page, including CSV
    # state flags, recorded summaries, per-event exits and navigation counts.
    _results.load_results(_build.prepare_page(comparison, world))
    facts_to_recheck = [*input_facts.values(), *(source[key] for key in ("demo", "ticks", "events", "parse_meta")),
                        source["replay_manifest"], *evaluation_facts.values(), *(track["source"] for track in tracks.values())]
    if "world_context" in source:
        facts_to_recheck.append(source["world_context"])
    for fact in facts_to_recheck:
        checked_file(Path(fact["path"]), fact)
    encoded = {name: json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n"
               for name, payload in (("comparison.json", comparison), ("comparison-world.json", world))}
    out.mkdir(parents=True)
    for name, payload in encoded.items():
        (out / name).write_text(payload, encoding="utf-8")
    return comparison


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("derived", "replay", "evaluation", "demo", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    comparison = export_generic(args.derived, args.replay, args.evaluation, args.demo, args.out)
    print(json.dumps({"match": comparison["meta"]["match"], "decisions": comparison["meta"]["decision_count"],
                      "raw_death_events": comparison["meta"]["raw_death_event_count"],
                      "source_events": comparison["meta"]["source_event_count"],
                      "covered_events": comparison["meta"]["common_event_count"],
                      "outputs": [fingerprint(args.out / name) for name in ("comparison.json", "comparison-world.json")]},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
