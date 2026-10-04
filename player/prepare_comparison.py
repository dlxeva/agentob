"""Build source-checked synchronized research tracks on the existing player world.

Reads existing frozen logs/evaluations. Does not run an engine, re-score quality,
render native POV, or overwrite any source. Output directory must be new.
"""
from __future__ import annotations

import argparse
import bisect
from collections import Counter
import copy
import csv
import hashlib
import json
from pathlib import Path
from typing import Any

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
DERIVED = ROOT / "data/derived"
MATCH = "liquid-vs-nrg-m2-mirage"
DEMO_SHA = "d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f"
TRACKS = {
    "rule": ("fixed_pid", "rule_liveness_control", "Rule · 同生存修正"),
    "legacy_pid": ("legacy", "own_menu_guarded", "修正前 · pid菜单"),
    "fixed_pid": ("fixed_pid", "own_menu_guarded", "修正后 · pid菜单"),
    "fixed_engine": ("fixed_engine", "own_menu_guarded", "修正后 · 完整菜单"),
}
COMPARISONS = {
    "repair": {"left": "legacy_pid", "right": "fixed_pid", "label": "修正前后 · 同pid菜单"},
    "model": {"left": "rule", "right": "fixed_engine", "label": "与Rule比较 · 完整菜单修正版"},
}
BOUNDARY = ("同demo的提取世界数据与决策日志同步对照；并非原生POV像素。"
            "事件状态为既有参与者代理指标，案例为事后诊断选样；无真人验收或画面质量结论。")


def fingerprint(path: Path) -> dict[str, Any]:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": h.hexdigest()}


def checked_file(path: Path, expected: dict[str, Any]) -> dict[str, Any]:
    fact = fingerprint(path)
    if fact["sha256"] != expected.get("sha256") or fact["bytes"] != expected.get("bytes"):
        raise ValueError(f"Source SHA/bytes mismatch: {path}")
    return fact


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def resolve_code(fact: dict[str, Any], history_root: Path) -> dict[str, Any]:
    source = Path(fact["path"])
    try:
        relative = source.relative_to(ROOT)
    except ValueError as exc:
        raise ValueError(f"Unexpected source code root: {source}") from exc
    for status, candidate in (("current_source_verified", source),
                              ("historical_before_verified", history_root / "before" / relative),
                              ("historical_v2_verified", history_root / "v2-source" / relative)):
        if candidate.is_file():
            actual = fingerprint(candidate)
            if actual["sha256"] == fact["sha256"] and actual["bytes"] == fact["bytes"]:
                return {"recorded_source": fact, "verified_copy": actual, "status": status}
    raise ValueError(f"Current/historical code fingerprint unresolved: {source}")


def compact_rows(path: Path, players: list[dict[str, Any]]) -> list[dict[str, Any]]:
    indices = {p["name"]: i for i, p in enumerate(players)}
    rows = []
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            target = row.get("target_player_id")
            if target not in indices:
                raise ValueError(f"Unknown target player {target!r}: {path}")
            desired = row.get("desired_target")
            if desired is not None and desired not in indices:
                raise ValueError(f"Unknown desired player {desired!r}: {path}")
            trace = (row.get("meta") or {}).get("frozen_value") or {}
            replacement = trace.get("replacement_applied")
            if replacement is None:
                selected = trace.get("learned_selected")
                replacement = bool(selected and selected != (trace.get("original_choice") or {}).get("target"))
            rows.append({
                "tick": row.get("tick"), "target_player_id": target, "player_index": indices[target],
                "action": row.get("action"), "winning_unit": row.get("winning_unit"),
                "desired_target": desired, "blocked_by": row.get("blocked_by") or [],
                "p0_protected": bool(trace.get("p0_protected")),
                "replacement_applied": bool(replacement),
                "reason_codes": row.get("reason_codes") or [],
            })
    validate_track_rows(rows)
    return rows


def validate_track_rows(rows: list[dict[str, Any]], expected_grid: list[int] | None = None) -> list[int]:
    grid = [r.get("tick") for r in rows]
    if not grid or any(type(t) is not int for t in grid) or grid != sorted(set(grid)):
        raise ValueError("Invalid/duplicate/unordered decision grid")
    if expected_grid is not None and grid != expected_grid:
        raise ValueError("Decision grid mismatch")
    if any(r.get("action") not in {"KEEP", "SWITCH"} for r in rows):
        raise ValueError("Invalid decision action")
    return grid


def bounds_from_ticks(ticks: pl.DataFrame) -> dict[int, tuple[int, int]]:
    return {int(r): (int(lo), int(hi)) for r, lo, hi in
            ticks.group_by("round").agg(pl.col("tick").min(), pl.col("tick").max().alias("end"))
            .sort("round").iter_rows()}


def round_of(tick: int, bounds: dict[int, tuple[int, int]]) -> int:
    for rnd, (lo, hi) in bounds.items():
        if lo <= tick <= hi:
            return rnd
    raise ValueError(f"Tick outside source round bounds: {tick}")


def validate_world(world: dict[str, Any], ticks: pl.DataFrame, events: pl.DataFrame,
                   demo_sha: str = DEMO_SHA) -> dict[str, Any]:
    if world.get("meta", {}).get("demoSha") != demo_sha:
        raise ValueError("World demo SHA mismatch")
    if world.get("meta", {}).get("tickRate") != 64:
        raise ValueError("World tick rate mismatch")
    players = world.get("players") or []
    names = [p.get("name") for p in players]
    if len(set(names)) != len(names) or set(names) != set(ticks["name"].unique().to_list()):
        raise ValueError("World/source player mapping mismatch")
    bounds = bounds_from_ticks(ticks)
    if {int(k): tuple(v) for k, v in world.get("roundBounds", {}).items()} != bounds:
        raise ValueError("World/source round bounds mismatch")
    source = {(int(r["tick"]), r["name"]): r for r in ticks.iter_rows(named=True)}
    frames = world.get("frames") or []
    frame_grid = [fr[1][0] for fr in frames]
    stride = world.get("meta", {}).get("stride")
    if type(stride) is not int or stride <= 0:
        raise ValueError("World source stride missing")
    expected_grid = sorted(t for t in ticks["tick"].unique().to_list() if t % stride == 0)
    if frame_grid != expected_grid:
        raise ValueError("World frame grid mismatch")
    weapons = world.get("weapons") or []
    for rnd, values in frames:
        tick = values[0]
        if len(values) != 1 + 7 * len(names):
            raise ValueError("World frame layout mismatch")
        for index, name in enumerate(names):
            row = source[(tick, name)]
            weapon = str(row.get("active_weapon_name") or "")
            if weapon not in weapons:
                raise ValueError("World weapon index mismatch")
            expected = [round(float(row["X"])), round(float(row["Y"])), int(row["health"]),
                        int(bool(row["is_alive"])), round(float(row.get("yaw") or 0.0)),
                        weapons.index(weapon), 1 if row["team_name"] == "TERRORIST" else 0]
            if int(row["round"]) != rnd or values[1 + index * 7:8 + index * 7] != expected:
                raise ValueError(f"World frame/source mismatch: {tick}/{name}")
    death_type = "event_name" if "event_name" in events.columns else "type"
    deaths = events.filter(pl.col(death_type) == "player_death").to_dicts()
    expected_kills = sorted((int(r["tick"]), r.get("attacker_name"), r.get("user_name")) for r in deaths)
    actual_kills = sorted((int(r["tick"]), r.get("a"), r.get("v")) for r in world.get("kills", []))
    if actual_kills != expected_kills:
        raise ValueError("World kill/source identity mismatch")
    identities = []
    for name in names:
        pairs = ticks.filter(pl.col("name") == name).select("steamid", "player_id").unique().rows()
        if len(pairs) != 1 or not pairs[0][0] or not pairs[0][1]:
            raise ValueError(f"Source player identity ambiguous: {name}")
        identities.append({"name": name, "steamid": str(pairs[0][0]), "source_player_id": str(pairs[0][1])})
    if any(len({item[key] for item in identities}) != len(identities) for key in ("steamid", "source_player_id")):
        raise ValueError("Source player identity mapping is not one-to-one")
    return {"status": "world_association_verified", "frames": len(frames),
            "player_frame_fields_checked": len(frames) * len(names) * 7,
            "kill_identities": len(deaths), "identities": identities,
            "boundary": "Demo hash, round bounds, full extracted player frames and kill identities checked; native pixels not available. Grenade/world decorations reused without re-extraction."}


def load_eval(path: Path, replay: dict[str, Any], events_sha: str) -> tuple[dict, dict[str, dict[str, dict]], dict]:
    summary = read_json(path / "summary.json")
    if (summary.get("kind") != "frozen_policy_participant_proxy_evaluation"
            or summary.get("source_event_count") != 146 or summary.get("covered_event_count") != 146
            or summary.get("decision_count_per_arm") != 3902
            or summary.get("parameters", {}).get("tick_rate") != 64
            or summary.get("sources", {}).get("events", {}).get("sha256") != events_sha):
        raise ValueError("Evaluation denominator/source contract mismatch")
    for arm, fact in replay["outputs"].items():
        if summary.get("sources", {}).get(arm, {}).get("sha256") != fact["sha256"]:
            raise ValueError("Evaluation/replay decision SHA mismatch")
    grouped: dict[str, dict[str, dict]] = {}
    with (path / "events.csv").open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row.get("match") != MATCH or row.get("in_coverage") != "True":
                raise ValueError("Evaluation event coverage mismatch")
            arm, identity = row["arm"], row["event_id"]
            group = grouped.setdefault(arm, {})
            if identity in group:
                raise ValueError("Duplicate evaluation event")
            group[identity] = row
    for arm in replay["outputs"]:
        rows = grouped.get(arm, {})
        counts = dict(Counter(r["state"] for r in rows.values()))
        if len(rows) != 146 or any(counts.get(k, 0) != n for k, n in summary["arms"][arm]["state_counts"].items()):
            raise ValueError("Evaluation CSV/summary state counts mismatch")
        for row in rows.values():
            if row["state_predict"] != str(row["state"] == "predict"):
                raise ValueError("Evaluation predict flag mismatch")
    return summary, grouped, {"summary": fingerprint(path / "summary.json"), "events_csv": fingerprint(path / "events.csv")}


def changes(rows: list[dict]) -> list[list[Any]]:
    return [[r["tick"], r["player_index"], r["action"], r["winning_unit"], r["reason_codes"]]
            for i, r in enumerate(rows) if i == 0 or r["target_player_id"] != rows[i - 1]["target_player_id"]]


def departure_anchors(rows: list[dict], eval_rows: dict[str, dict], bounds: dict, track: str) -> list[dict]:
    clock = [r["tick"] for r in rows]
    anchors = []
    for identity, event in eval_rows.items():
        start, peak = int(event["event_start_tick"]), int(event["peak_tick"])
        party = {event["killer"], event["victim"]}
        pos = bisect.bisect_right(clock, start) - 1
        if pos < 0:
            raise ValueError("Departure event outside decision coverage")
        count = 0
        for index in range(pos + 1, bisect.bisect_left(clock, peak)):
            if rows[index - 1]["target_player_id"] in party and rows[index]["target_player_id"] not in party:
                tick = clock[index]
                anchors.append({"tick": tick, "round": round_of(tick, bounds), "track": track,
                                "label": f"{TRACKS[track][2]} · 交火窗口内离开参与者",
                                "source": "log participant exit on [event_start,peak); death-tick switches excluded",
                                "event_id": identity})
                count += 1
        if count != int(event["participant_exits_during_action"]):
            raise ValueError("Departure navigation differs from source evaluation")
    return anchors


def navigation(track_data: dict, evaluations: dict, bounds: dict) -> dict:
    result = {}
    for mode, pair in COMPARISONS.items():
        groups = {"switches": [], "ping_pong": [], "departures": []}
        for track in (pair["left"], pair["right"]):
            rows = track_data[track]["rows"]
            recent = []
            for row in rows:
                if row["action"] != "SWITCH":
                    continue
                tick, target = row["tick"], row["target_player_id"]
                anchor = {"tick": tick, "round": round_of(tick, bounds), "track": track,
                          "label": f"{TRACKS[track][2]} · 切镜至 {target}", "source": "decision action=SWITCH"}
                groups["switches"].append(anchor)
                if any(tick - t <= 128 and p == target for t, p in recent):
                    groups["ping_pong"].append({**anchor, "label": f"{TRACKS[track][2]} · 2秒内返回已选玩家",
                                                "source": "same definition as source ping_pong_rate: repeated SWITCH target within 128 ticks"})
                recent.append((tick, target))
                recent = [(t, p) for t, p in recent if tick - t <= 128]
            groups["departures"].extend(departure_anchors(rows, evaluations[track], bounds, track))
        result[mode] = {key: sorted(values, key=lambda a: (a["tick"], a["track"], a.get("event_id", "")))
                        for key, values in groups.items()}
    return result


def select_cases(track_data: dict, evaluations: dict, bounds: dict, first: int, last: int) -> tuple[list, dict]:
    cases, categories = [], {}
    specs = [("repair", "gain"), ("repair", "loss"), ("model", "gain"), ("model", "loss"), ("model", "unchanged")]
    used = set()
    for mode, outcome in specs:
        pair = COMPARISONS[mode]
        left, right = evaluations[pair["left"]], evaluations[pair["right"]]
        eligible = []
        for identity, event in left.items():
            before, after = event["state"] == "predict", right[identity]["state"] == "predict"
            category = "gain" if after and not before else "loss" if before and not after else "unchanged"
            if category == outcome:
                eligible.append(event)
        eligible.sort(key=lambda e: (int(e["event_start_tick"]), int(e["peak_tick"]), e["event_id"]))
        categories[f"{mode}_{outcome}"] = {"eligible_events": len(eligible), "selected": None}
        for event in eligible:
            identity, peak, start = event["event_id"], int(event["peak_tick"]), int(event["event_start_tick"])
            rnd = round_of(peak, bounds)
            lo, hi = max(first, bounds[rnd][0], start - 5 * 64), min(last, bounds[rnd][1], peak + 6 * 64)
            lrows, rrows = track_data[pair["left"]]["rows"], track_data[pair["right"]]["rows"]
            diffs = [a["tick"] for a, b in zip(lrows, rrows)
                     if lo <= a["tick"] <= hi and a["target_player_id"] != b["target_player_id"]]
            if not diffs or identity in used:
                continue
            cid = f"{mode}-{outcome}-r{rnd}-t{peak}"
            cases.append({"id": cid, "comparison": mode, "round": rnd, "start_tick": lo, "end_tick": hi,
                          "anchor_tick": diffs[0], "event_tick": peak, "event_start_tick": start,
                          "label": f"{pair['label']} · {dict(gain='代理提前覆盖收益',loss='代理提前覆盖损失',unchanged='代理状态不变但镜头不同')[outcome]} · R{rnd}",
                          "selection_reason": "按现成评测predict状态类别，时间顺序选首个未使用且存在连续镜头分歧的事件；非画面好坏判定。",
                          "event_id": identity, "category": outcome,
                          "states": {"left": event["state"], "right": right[identity]["state"]},
                          "human_review": None, "native_visibility_verified": False})
            categories[f"{mode}_{outcome}"]["selected"] = cid
            used.add(identity)
            break
    return cases, categories


def export(args: argparse.Namespace) -> tuple[dict, dict]:
    if args.out.exists():
        raise ValueError("Output directory must be new; sources are never overwritten")
    frozen = read_json(args.frozen / "manifest.json")
    if (frozen.get("kind") != "frozen_causal_snapshot_ranking_inputs" or type(frozen.get("schema_version")) is not int or frozen.get("schema_version") != 1
            or frozen.get("status") != "complete_inputs_native_capture_pending"
            or frozen.get("counts", {}).get("target_decision_ticks") != 3902
            or frozen.get("recipe", {}).get("tick_rate") != 64):
        raise ValueError("Unexpected frozen input manifest")
    source = {"frozen_manifest": fingerprint(args.frozen / "manifest.json"),
              "demo": checked_file(args.demo, frozen["target_inputs"]["demo"]),
              "ticks": checked_file(args.derived / "ticks.parquet", frozen["target_inputs"]["ticks"]),
              "events": checked_file(args.derived / "events.parquet", frozen["target_inputs"]["events"]),
              "parse_meta": checked_file(args.derived / "parse_meta.json", frozen["target_inputs"]["parse_meta"]),
              "world": fingerprint(args.world), "exporter": fingerprint(Path(__file__)), "replays": {}, "evaluations": {}}
    source["frozen_predictions"] = checked_file(args.frozen / "predictions.jsonl", frozen["outputs"]["predictions.jsonl"])
    with (args.frozen / "predictions.jsonl").open(encoding="utf-8") as handle:
        grid = [json.loads(line)["tick"] for line in handle if line.strip()]
    if len(grid) != 3902 or grid != sorted(set(grid)):
        raise ValueError("Invalid original frozen prediction grid")
    if source["demo"]["sha256"] != DEMO_SHA or read_json(args.derived / "parse_meta.json").get("map_name") != "de_mirage":
        raise ValueError("Wrong target demo/map")
    ticks, events = pl.read_parquet(args.derived / "ticks.parquet"), pl.read_parquet(args.derived / "events.parquet")
    world = read_json(args.world)
    world_validation = validate_world(world, ticks, events)
    bounds = bounds_from_ticks(ticks)
    replays, eval_summaries, eval_groups = {}, {}, {}
    for key in ("legacy", "fixed_pid", "fixed_engine"):
        path, eval_path = getattr(args, key + "_replay"), getattr(args, key + "_eval")
        manifest = read_json(path / "manifest.json")
        if (manifest.get("kind") != "controlled_frozen_value_continuous_replay" or manifest.get("status") != "completed"
                or type(manifest.get("schema_version")) is not int or manifest.get("schema_version") != 1 or manifest.get("match") != MATCH
                or manifest.get("menu_level") != ("engine" if key == "fixed_engine" else "pid")
                or manifest.get("baseline_acceptance", {}).get("records") != 3902
                or manifest.get("baseline_acceptance", {}).get("status") != "accepted"
                or (key != "legacy" and manifest.get("selection_policy") != "event_preserving")):
            raise ValueError(f"Replay contract mismatch: {key}")
        if key == "legacy" and manifest.get("selection_policy") not in {None, "legacy_target_replace"}:
            raise ValueError("Unexpected legacy policy")
        for name, fact in manifest["inputs"].items():
            checked_file(Path(fact["path"]), fact)
            if name in {"ticks", "events", "frozen_manifest"} and fact["sha256"] != source[name]["sha256"]:
                raise ValueError("Replay source mismatch")
        code = [resolve_code(fact, args.history_root) for fact in manifest["code"]]
        replays[key] = manifest
        source["replays"][key] = {"manifest": fingerprint(path / "manifest.json"), "code_verification": code}
        eval_summaries[key], eval_groups[key], source["evaluations"][key] = load_eval(eval_path, manifest, source["events"]["sha256"])
        source["evaluations"][key]["code_verification"] = [resolve_code(eval_summaries[key]["sources"][name], args.history_root)
                                                           for name in ("contract_implementation", "evaluator")]
    control_shas = {m["outputs"]["rule_liveness_control"]["sha256"] for m in replays.values()}
    if len(control_shas) != 1:
        raise ValueError("Same-liveness Rule controls differ across versions")
    tracks, evaluations = {}, {}
    for track, (key, arm, label) in TRACKS.items():
        path = Path(replays[key]["outputs"][arm]["path"])
        fact = checked_file(path, replays[key]["outputs"][arm])
        rows = compact_rows(path, world["players"])
        validate_track_rows(rows, grid)
        for row in rows:
            row["round"] = round_of(row["tick"], bounds)
        switched = changes(rows)
        tracks[track] = {"label": label, "pov": [[r[0], r[1]] for r in switched], "rows": rows,
                         "switches": switched, "fbs": [], "source": fact,
                         "summaries": {"replay": replays[key]["summaries"][arm], "evaluation": eval_summaries[key]["arms"][arm]}}
        evaluations[track] = eval_groups[key][arm]
    event_keys = [set(group) for group in evaluations.values()]
    if any(keys != event_keys[0] for keys in event_keys) or len(event_keys[0]) != 146:
        raise ValueError("Unequal common event denominator")
    expected_deaths = {f"{MATCH}:{r['tick']}:{r['user_name']}": r for r in
                       events.filter(pl.col("event_name") == "player_death").to_dicts()}
    if event_keys[0] != set(expected_deaths):
        raise ValueError("Evaluation event identities differ from source deaths")
    for group in evaluations.values():
        for identity, row in group.items():
            event = expected_deaths[identity]
            if (int(row["peak_tick"]) != event["tick"] or row["killer"] != event["attacker_name"]
                    or row["victim"] != event["user_name"]):
                raise ValueError("Evaluation event source identity mismatch")
    render_bounds = {}
    for rnd, values in world["frames"]:
        render_bounds.setdefault(rnd, [values[0], values[0]])[1] = values[0]
    cases, case_categories = select_cases(tracks, evaluations, render_bounds, grid[0], grid[-1])
    nav = navigation(tracks, evaluations, render_bounds)
    for case in cases:
        lo, hi = render_bounds[case["round"]]
        if not lo <= case["start_tick"] <= case["anchor_tick"] <= case["end_tick"] <= hi:
            raise ValueError("Comparison case outside rendered frame bounds")
    meta = {"match": MATCH, "map": "de_mirage", "tick_rate": 64, "first_tick": grid[0], "last_tick": grid[-1],
            "players": world["players"], "source_sha": DEMO_SHA, "source": source, "boundary": BOUNDARY,
            "world_validation": world_validation, "decision_count": len(grid), "common_event_count": 146,
            "selection_boundary": "按现成predict标记做事后诊断类别选样；未重新运行评分算法。"}
    comparison = {"schema_version": 1, "meta": meta, "tracks": tracks, "comparisons": COMPARISONS,
                  "cases": cases, "case_categories": case_categories,
                  "navigation": nav,
                  "navigation_definitions": {"switches": "日志SWITCH动作，含初始化镜头；不是像素中的切镜次数",
                                             "ping_pong": "现成metric同定义：128tick内返回重复SWITCH目标",
                                             "departures": "只统计[event_start,peak)参与者退出；不将死亡当刻切镜计作提前离开"}}
    output_world = copy.deepcopy(world)
    output_world.pop("director", None)
    output_world["directorTracks"] = tracks
    output_world["meta"].update({"map": "de_mirage", "mode": "comparison", "comparisonBoundary": BOUNDARY,
                                "comparisonSourceSha": DEMO_SHA, "comparisonSchemaVersion": 1})
    args.out.mkdir(parents=True)
    for name, payload in (("comparison.json", comparison), ("comparison-world.json", output_world)):
        (args.out / name).write_text(json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n", encoding="utf-8")
    return comparison, output_world


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--out", type=Path, required=True)
    result.add_argument("--world", type=Path, default=ROOT / "player/data.json")
    result.add_argument("--derived", type=Path, default=DERIVED / MATCH)
    result.add_argument("--demo", type=Path, default=ROOT / "data/demos" / (MATCH + ".dem"))
    result.add_argument("--frozen", type=Path, default=DERIVED / "algorithm-inputs-v0/frozen-ranking")
    result.add_argument("--history-root", type=Path, default=Path("/Volumes/ORICO/Workspace/shared/agentob-p0-fix-20261004"))
    for key, replay, evaluation in (("legacy", "continuous-frozen-policy-v1", "continuous-frozen-policy-v1-eval-p0-final"),
                                   ("fixed_pid", "continuous-frozen-policy-v3-p0", "continuous-frozen-policy-v3-p0-eval"),
                                   ("fixed_engine", "continuous-frozen-policy-v3-p0-engine", "continuous-frozen-policy-v3-p0-engine-eval")):
        result.add_argument("--" + key.replace("_", "-") + "-replay", type=Path, default=DERIVED / replay)
        result.add_argument("--" + key.replace("_", "-") + "-eval", type=Path, default=DERIVED / evaluation)
    return result


def main() -> int:
    args = parser().parse_args()
    try:
        comparison, _ = export(args)
    except (ValueError, KeyError) as exc:
        print(f"ERROR: {exc}")
        return 2
    print(json.dumps({"outputs": [fingerprint(args.out / name) for name in ("comparison.json", "comparison-world.json")],
                      "tracks": list(comparison["tracks"]), "decisions": comparison["meta"]["decision_count"],
                      "events": comparison["meta"]["common_event_count"], "cases": len(comparison["cases"])}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
