#!/usr/bin/env python3
"""Shadow audit of existing engagement-lock choices; no engine replay or policy edit."""
from __future__ import annotations

import argparse
import csv
import html
import importlib.util
import json
import math
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))


def module_from(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


loss = module_from(ROOT / "tools/visual-eval/diagnose_policy_losses.py", "_protected_loss_sources")
replay = module_from(ROOT / "tools/visual-eval/replay_frozen_policy.py", "_protected_replay_sources")
from agentob.candidates import (CONTACT_DISTANCE, FIRE_EVENT_TYPES, KILL_EVENT_TYPES,
    TRADE_WINDOW_TICKS, _attacker_id, _distance, _enemy_within, _placed,
    engagement_lock_pov)
from agentob.engines.frozen_value import ordinary_choice
from agentob.models import EventRecord, GameState, Story
from agentob.state_builder import StateBuilder, _event_extra, _event_player_id

BOUNDARY = ("只审计已冻结的engagement_lock时点，不切镜头、不重放完整引擎、不训练、不改策略。"
            "未来事件身份仅用于定位这批诊断记录；支持证据、存活与几何仅使用<=T输入。"
            "同tick原事件按现有输入合同纳入，不推断子tick顺序。"
            "符合规则不代表画面表达正确，另一条故事的视觉合理性保持unknown。")


def raw_record(raw: dict) -> EventRecord:
    return EventRecord(tick=int(raw["tick"]), type=str(raw.get("type", raw.get("event_name", "unknown"))),
                       player_id=_event_player_id(raw), extra=_event_extra(raw))


def related(event: EventRecord, player: str) -> bool:
    return event.player_id == player or _attacker_id(event.extra) == player or event.extra.get("user_name") == player


def evidence_row(event: EventRecord, now: int, raw_row: dict | None = None) -> dict:
    result = {"tick": event.tick, "type": event.type, "player_id": event.player_id,
              "attacker": _attacker_id(event.extra), "victim": event.extra.get("user_name"),
              "weapon": event.extra.get("weapon"), "age_ticks": now - event.tick,
              "age_seconds": (now - event.tick) / 64,
              "raw_row": None if raw_row is None else raw_row["source_row"],
              "raw_round": None if raw_row is None else raw_row.get("round")}
    if raw_row is not None:
        result["raw_event"] = {key: raw_row.get(key) for key in ("tick", "event_name", "type", "player_id",
            "user_name", "attacker_name", "dmg_health", "health", "weapon", "round")}
    return result


def geometry(state: GameState) -> dict:
    holder = state.player_by_id(state.current_pov)
    enemies = [] if holder is None or not _placed(holder) else [p for p in state.alive_players() if p.team != holder.team and _placed(p)]
    nearest = min(enemies, key=lambda p: (_distance(holder, p), p.id)) if enemies else None
    return {"holder_present": holder is not None, "holder_live": bool(holder and holder.alive),
            "holder_position": None if holder is None else [holder.x, holder.y, holder.z],
            "holder_placed": bool(holder and _placed(holder)),
            "enemy_within_1200": bool(holder and _enemy_within(state, holder, CONTACT_DISTANCE)),
            "nearest_live_enemy": None if nearest is None else nearest.id,
            "nearest_live_enemy_distance_3d": None if nearest is None else _distance(holder, nearest),
            "nearest_live_enemy_position": None if nearest is None else [nearest.x, nearest.y, nearest.z],
            "boundary": "<=T sampled geometry + same-round raw<=T death overlay; proximity is not line of sight or visible action"}


def audit_lock(state: GameState, raw_events: list[dict], *, observed_target: str,
               observed_score: float, observed_p0: bool, observed_clear_p0: bool) -> dict:
    """Call the exact lock predicate and describe the causal support, never change it."""
    now, current = state.tick, state.current_pov
    if not current:
        raise ValueError("a recorded engagement_lock needs input_pov")
    geom = geometry(state)
    window = int(state.meta.get("trade_window_ticks", TRADE_WINDOW_TICKS))
    if window < 0:
        raise ValueError("negative engagement window")
    forced = bool(state.meta.get("trade_window") or state.meta.get("engagement_lock"))
    eligible = engagement_lock_pov(state)
    past = [(raw, raw_record(raw)) for raw in raw_events if int(raw["tick"]) <= now]
    last_by_type = {}
    relevant, supports = [], []
    for raw, event in past:
        if event.type not in FIRE_EVENT_TYPES | KILL_EVENT_TYPES or not related(event, current):
            continue
        summary = evidence_row(event, now, raw)
        old = last_by_type.get(event.type)
        if old is None or summary["tick"] >= old["tick"]:
            last_by_type[event.type] = summary
        if now - event.tick <= 320:
            relevant.append(summary)
        is_kill = event.type in KILL_EVENT_TYPES and _attacker_id(event.extra) == current
        is_fire_or_taken_hurt = event.type in FIRE_EVENT_TYPES and event.player_id == current
        # The exact predicate reads builder.recent_events (5 seconds) before its
        # inclusive128 gate. Do not manufacture a longer event cache for overrides.
        in_builder = event.tick >= now - 320
        if in_builder and 0 <= now - event.tick <= window and (is_kill or is_fire_or_taken_hurt and geom["enemy_within_1200"]):
            support = dict(summary, mechanism="own_past_kill" if is_kill else "own_fire_with_near_enemy" if event.type == "weapon_fire" else "taken_hurt_with_near_enemy",
                           nominal_until_tick_inclusive=event.tick + window,
                           nominal_remaining_ticks=event.tick + window - now,
                           cross_round_evidence=raw.get("round") is not None and int(raw["round"]) != state.round)
            supports.append(support)
    supports.sort(key=lambda e: (e["tick"], e["raw_row"]))
    latest = supports[-1] if supports else None
    invariant_ok = (observed_target == current and observed_score == .88 and observed_p0 and observed_clear_p0)
    if eligible == current and invariant_ok:
        classification = "normal_rule_hold" if supports and not forced else "insufficient_evidence"
        explanation = "当刻仍满足原128 tick接触/击杀条件；没有可验证的过期缺陷。" if supports and not forced else "fixture强制保护或证据无法解释该保护；不能据此判断画面优劣。"
    else:
        # Distinguish actual expiry from dead POV, geometry loss and trace mismatch.
        old_triggers = [e for e in relevant if e["attacker"] == current and e["type"] in KILL_EVENT_TYPES or
                        e["player_id"] == current and e["type"] in FIRE_EVENT_TYPES and geom["enemy_within_1200"]]
        expired = eligible is None and geom["holder_live"] and old_triggers and max(e["tick"] for e in old_triggers) < now - window
        classification = "verified_expiry_defect" if expired else "verified_contract_defect"
        explanation = "冻结日志仍称lock，但最后符合条件的支持已超出128 tick。" if expired else "冻结lock与原精确predicate或固定Choice不一致，需先修复来源/还原错误。"
    return {"classification": classification, "explanation": explanation,
            "quality_status": "unknown_visual_expression", "policy_change_supported": False,
            "investigate_verifiable_defect": classification.startswith("verified_"),
            "exact_lock_target_at_T": eligible, "recorded_lock_target": observed_target,
            "recorded_choice_invariants_valid": invariant_ok, "fixture_force": forced,
            "geometry": geom, "raw_support_events": supports, "latest_qualifying_support": latest,
            "nominal_support_until_tick_inclusive": None if latest is None else latest["nominal_until_tick_inclusive"],
            "nominal_remaining_ticks": None if latest is None else latest["nominal_remaining_ticks"],
            "last_related_raw_events_by_type": last_by_type, "related_events_last_5_seconds": relevant,
            "window_ticks": window, "boundary": "no persisted lock_until exists; nominal TTL is last qualifying raw event+128, inclusive and conditional on live POV/current geometry; candidate.valid_until does not refresh it"}


def lock_episode_index(rows: list[dict]) -> dict[int, dict]:
    result, number, active = {}, 0, None
    for row in rows:
        choice = row["meta"]["frozen_value"]["original_choice"]
        key = (row["round"], row["input_pov"]) if choice["unit"] == "engagement_lock" else None
        if key is None:
            active = None
            continue
        if active != key:
            number += 1
            start = row["tick"]
        active = key
        result[row["tick"]] = {"episode_id": number, "first_emitted_lock_tick": start,
                               "boundary": "descriptive consecutive logged original lock decisions for same camera/round, not an internal timer or independent sample"}
    return result


def select_occurrences(diagnosis: dict, expected: int = 43) -> list[dict]:
    occurrences = []
    for case in diagnosis["cases"]:
        for point in case["decision_points"]:
            if (point["in_action_predeath"] and point["model_frozen_value"]["original_choice"]["unit"] == "engagement_lock"
                    and any(p["qualified_before_protection"] is True and p["protected_same_tick"] for p in point["participants"])):
                occurrences.append({"case": case, "point": point})
    if len(occurrences) != expected:
        raise ValueError(f"expected {expected} case×point occurrences, got {len(occurrences)}")
    return occurrences


def load_and_audit(diagnosis_path: Path, diagnosis_manifest: Path, replay_path: Path, expected: int = 43) -> dict:
    sources = {}
    for path in (diagnosis_manifest, replay_path, Path(__file__), ROOT / "tools/visual-eval/diagnose_policy_losses.py"):
        sources[str(path.resolve())] = loss.fingerprint(path)
    parent_manifest = loss.read_json(diagnosis_manifest)
    diagnosis_source = next((s for s in parent_manifest["outputs"] if Path(s["path"]).resolve() == diagnosis_path.resolve()), None)
    if diagnosis_source is None:
        raise ValueError("diagnosis JSON is not fingerprinted by its manifest")
    diag = loss.read_json(loss.checked_file(diagnosis_source, sources))
    if diag["status"] != "completed" or diag["model_arm"] != loss.MODEL_ARM:
        raise ValueError("wrong/incomplete parent diagnosis")
    manifest = loss.read_json(replay_path)
    if manifest["status"] != "completed" or manifest["menu_level"] != "engine" or manifest["selection_policy"] != "event_preserving":
        raise ValueError("wrong/incomplete frozen replay")
    for source in manifest["code"]:
        loss.checked_file(source, sources)
    for source in loss.IMPORTED_CODE.values():
        loss.checked_file(source, sources)
    parent_sources = {s["path"]: s for s in diag["sources"]}
    for key in ("ticks", "events"):
        if parent_sources.get(manifest["inputs"][key]["path"]) != manifest["inputs"][key]:
            raise ValueError("parent/replay raw source mismatch")
    ticks_path = loss.checked_file(manifest["inputs"]["ticks"], sources)
    events_path = loss.checked_file(manifest["inputs"]["events"], sources)
    rows_path = loss.checked_file(manifest["outputs"][loss.MODEL_ARM], sources)
    if parent_sources.get(str(rows_path)) != manifest["outputs"][loss.MODEL_ARM]:
        raise ValueError("parent/replay decision source mismatch")
    frozen = loss.read_json(loss.checked_file(manifest["inputs"]["frozen_manifest"], sources))
    parse_path = loss.checked_file(frozen["target_inputs"]["parse_meta"], sources)
    meta = loss.read_json(parse_path)
    builder = StateBuilder.from_parquet(ticks_path, events_path, map_name=meta.get("map_name", "de_mirage"), tick_rate=64)
    if not {"tick", "round", "name", "X", "Y", "Z", "is_alive", "team_name"} <= set(builder.ticks.columns):
        raise ValueError("raw geometry schema incomplete")
    raw_events = [dict(row, source_row=i) for i, row in enumerate(builder.events.to_dicts(), 1)]
    raw_ticks = builder.ticks.select("tick", "round").unique().to_dicts()
    deaths = replay.DeathIndex(raw_events, [(r["tick"], r["round"]) for r in raw_ticks])
    rows = loss.read_log(rows_path)
    by_tick = {r["tick"]: r for r in rows}
    episodes = lock_episode_index(rows)
    occurrences = select_occurrences(diag, expected)
    grouped = defaultdict(list)
    for item in occurrences:
        grouped[item["point"]["tick"]].append(item)
    audited = []
    for tick, items in sorted(grouped.items()):
        row, point = by_tick[tick], items[0]["point"]
        if row["source_line"] != point["model"]["source_line"] or row["meta"]["frozen_value"] != point["model_frozen_value"]:
            raise ValueError("parent/log tick or trace mismatch")
        state = builder.at(tick, assert_causal=True)
        if state.round != row["round"]:
            raise ValueError("raw/decision round mismatch")
        corrections = deaths.apply(state)
        state.current_pov = row["input_pov"]
        state.story = Story.model_validate(row["input_story"]) if row["input_story"] else None
        trace = row["meta"]["frozen_value"]
        original = trace["original_choice"]
        audit = audit_lock(state, raw_events, observed_target=original["target"], observed_score=trace["heuristic_choice_score"],
                           observed_p0=original["p0"], observed_clear_p0=original["clear_p0"])
        candidates, base = loss.generated_candidates(row), loss.base_choice(row)
        competing = []
        for item in items:
            for participant in item["point"]["participants"]:
                bind = ordinary_choice(state, candidates, participant["player"], base)
                binding = None if bind is None else bind[1]
                if binding != participant["ordinary_binding"]:
                    raise ValueError("parent ordinary evidence does not reproduce")
                last = {}
                for raw in raw_events:
                    event = raw_record(raw)
                    if event.tick > tick or event.type not in FIRE_EVENT_TYPES | KILL_EVENT_TYPES or not related(event, participant["player"]):
                        continue
                    if event.type not in last or event.tick >= last[event.type]["tick"]:
                        last[event.type] = evidence_row(event, tick, raw)
                competing.append({"case_id": item["case"]["event_id"], "player": participant["player"],
                                  "is_protected_story_player": participant["player"] == state.current_pov,
                                  "liveness": participant["liveness"], "ordinary_supported": bind is not None,
                                  "ordinary_binding": binding, "frozen_rank": participant["frozen_rank"],
                                  "frozen_score": participant["frozen_score"], "feature_status": participant["feature_status"],
                                  "features": participant["features"], "menu_membership": participant["menu_membership"],
                                  "qualified_before_protection": participant["qualified_before_protection"],
                                  "last_related_raw_events_by_type": last,
                                  "visual_expression": "unknown; future case participant identity does not prove a better story"})
        snapshot_tick = max(int(r["tick"]) for r in raw_ticks if r["tick"] <= tick)
        audited.append({"tick": tick, "round": state.round, "snapshot_tick": snapshot_tick,
                        "model_log_line": row["source_line"], "case_ids": [i["case"]["event_id"] for i in items],
                        "case_occurrences": len(items), "input_pov": row["input_pov"], "input_story": row["input_story"],
                        "original_choice": original, "original_heuristic_score": trace["heuristic_choice_score"],
                        "desired_target": row["desired_target"], "final_target": row["target_player_id"],
                        "blocked_by": row["blocked_by"], "episode": episodes[tick], "death_overlay_corrections": corrections,
                        "audit": audit, "ordinary_competitors": competing,
                        "current_generated_candidates": row["meta"]["generated_candidates"],
                        "player_link": f"http://127.0.0.1:8796/player/director.html?tick={tick}&round={state.round}"})
    counts = Counter(p["audit"]["classification"] for p in audited)
    normal = counts["normal_rule_hold"] == len(audited)
    support_types = Counter(p["audit"]["latest_qualifying_support"]["mechanism"] for p in audited if p["audit"]["latest_qualifying_support"])
    recommendation = ("保持现有策略不改：全部唯一时点仍满足原engagement_lock条件，未发现可验证过期缺陷。"
                      "128 tick名义寿命由原始接触事件滚动更新，当前候选valid_until并不延长它。"
                      "未来击杀和普通参与者候选都不能证明被保护故事不合理；画面表达仍unknown。" if normal else
                      "按逐点分类回查可验证的合同/过期缺陷；证据不足不能支持直接放开P0。保持其余策略与历史不变。")
    result = {"schema_version": 1, "kind": "engagement_lock_shadow_audit", "status": "completed",
              "created_at_utc": datetime.now(timezone.utc).isoformat(), "boundary": BOUNDARY,
              "source_diagnosis_sha256": diagnosis_source["sha256"], "match": diag["match"],
              "counts": {"case_point_occurrences": len(occurrences), "unique_decision_ticks": len(audited),
                         "unique_case_ids": len({i["case"]["event_id"] for i in occurrences}),
                         "selected_descriptive_lock_episodes": len({p["episode"]["episode_id"] for p in audited}),
                         "classification_unique_ticks": dict(counts), "latest_support_mechanisms_unique_ticks": dict(support_types),
                         "cross_round_support_points": sum(any(e["cross_round_evidence"] for e in p["audit"]["raw_support_events"]) for p in audited),
                         "independent_samples": False},
              "contract": {"window_ticks": TRADE_WINDOW_TICKS, "window_boundary": "0<=T-event.tick<=128; inclusive endpoint",
                           "lock_timer": "none; predicate recomputes each T, no persisted lock_until/lock_pov",
                           "own_past_kill": "attacker_id==current; no near-enemy requirement",
                           "fire_or_hurt": "EventRecord.player_id==current; hurt usually names the damage victim; requires live placed enemy within1200 at current sampled T",
                           "raw_history": "StateBuilder recent_events spans [T-320,T], no invented round filter; DeathIndex overlay is same-round",
                           "nominal_ttl": "latest qualifying raw event +128 inclusive; geometry/live/camera changes can end fire/hurt support earlier and new raw events can refresh",
                           "candidates": "candidate.valid_until_tick does not refresh engagement_lock TTL",
                           "choice": "global_clutch/defuse precede engagement; selected lock target=current, score0.88, p0=true, clear_p0=true"},
              "recommendation": recommendation, "policy_changed": False, "engine_replayed": False,
              "native_picture_status": "unknown", "human_acceptance": "unknown", "D_complete": False,
              "points": audited, "sources": list(sources.values())}
    for input_source in result["sources"]:
        loss.checked_file(input_source)
    return result


def summary_rows(result: dict) -> list[dict]:
    return [{"tick": p["tick"], "round": p["round"], "case_ids": ";".join(p["case_ids"]),
             "case_occurrences": p["case_occurrences"], "input_pov": p["input_pov"],
             "classification": p["audit"]["classification"],
             "latest_support_type": None if p["audit"]["latest_qualifying_support"] is None else p["audit"]["latest_qualifying_support"]["mechanism"],
             "latest_support_tick": None if p["audit"]["latest_qualifying_support"] is None else p["audit"]["latest_qualifying_support"]["tick"],
             "latest_support_age_ticks": None if p["audit"]["latest_qualifying_support"] is None else p["audit"]["latest_qualifying_support"]["age_ticks"],
             "nominal_remaining_ticks": p["audit"]["nominal_remaining_ticks"],
             "nearest_enemy": p["audit"]["geometry"]["nearest_live_enemy"],
             "nearest_enemy_distance": p["audit"]["geometry"]["nearest_live_enemy_distance_3d"],
             "model_log_line": p["model_log_line"], "player_link": p["player_link"]} for p in result["points"]]


def markdown(result: dict) -> str:
    counts = result["counts"]
    lines = ["# engagement_lock 保护故事影子审计 v1", "", result["recommendation"], "", BOUNDARY, "",
             f"43条case×时点对应 {counts['unique_decision_ticks']} 个唯一决策tick、{counts['unique_case_ids']} 个未来事件定位标签、{counts['selected_descriptive_lock_episodes']} 段描述性连续lock记录。这些不是独立样本。",
             "", "## 可验证结果", "", "```json", json.dumps(counts, ensure_ascii=False, indent=2), "```", "",
             "## 保护寿命的实际含义", "", "源码没有持久lock_until。每次决策重新检查当前POV存活和128 tick以内的原始事件，端点含128。当前玩家过去完成的kill直接支持；weapon_fire或以当前玩家为受伤者的player_hurt需要当前存活近敌距离≤1200。hurt的attacker不能当成这条条件的player_id。",
             "", "最后支持事件+128只给出条件性名义到期；当前POV死亡、切镜或fire/hurt近敌条件消失可提前结束，新原始事件可刷新。普通候选valid_until不刷新保护寿命。已有故事的started_tick只表示镜头延续，不能当最后接触时间。", "",
             "当前候选、冻结普通竞争POV、排名和feature逐点保留在JSON/HTML；另一条故事是否更有画面表达仍unknown。未来kill没有参与保护判定。", "",
             "## 唯一时点索引", "", "|T / R|保护镜头|最后支持 / age|名义剩余tick|近敌3D距离|分类|", "|---|---|---|---:|---:|---|"]
    for p, row in zip(result["points"], summary_rows(result)):
        lines.append(f"|[{row['tick']} / {row['round']}]({row['player_link']})|{row['input_pov']}|{row['latest_support_type']} @ {row['latest_support_tick']} / {row['latest_support_age_ticks']}|{row['nominal_remaining_ticks']}|{row['nearest_enemy_distance']}|{row['classification']}|")
    lines += ["", "## 来源", "", "所有实际读取输入与精确predicate/StateBuilder源码均检查SHA256/bytes，并在结束时复查。原诊断JSON以其manifest校验；原诊断中的其他UI来源不属于本次读取或执行范围。", "", "|文件|bytes|SHA256|", "|---|---:|---|"]
    lines += [f"|{s['path']}|{s['bytes']}|{s['sha256']}|" for s in result["sources"]]
    return "\n".join(lines) + "\n"


def page(result: dict) -> str:
    esc = lambda obj: html.escape(str(obj))
    blocks = ["<!doctype html><html lang=zh><meta charset=utf-8><meta name=viewport content='width=device-width,initial-scale=1'><title>保护故事影子审计</title><style>body{font:15px system-ui;background:#15191f;color:#e6edf5;margin:24px;max-width:1400px}a{color:#8fc9ff}pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:12px}details{background:#202731;padding:12px;margin:14px 0}summary{cursor:pointer}</style>",
              "<h1>engagement_lock 保护故事影子审计</h1><p>" + esc(result["recommendation"]) + "</p><p>" + esc(BOUNDARY) + "</p>",
              "<pre>" + esc(json.dumps(result["counts"], ensure_ascii=False, indent=2)) + "</pre>"]
    for point in result["points"]:
        support = point["audit"]["latest_qualifying_support"]
        blocks.append(f"<details id='tick-{point['tick']}'><summary>T{point['tick']} · R{point['round']} · {esc(point['input_pov'])} · {esc(point['audit']['classification'])} · age {support['age_ticks'] if support else 'unknown'} / 名义剩余 {point['audit']['nominal_remaining_ticks']}</summary><a href='{esc(point['player_link'])}'>播放器当刻</a><pre>{esc(json.dumps(point,ensure_ascii=False,indent=2))}</pre></details>")
    blocks.append("<details><summary>所有来源SHA</summary><pre>" + esc(json.dumps(result["sources"], indent=2)) + "</pre></details></html>")
    return "\n".join(blocks)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--diagnosis", type=Path, default=ROOT / "data/derived/policy-loss-diagnosis-v1/diagnosis.json")
    parser.add_argument("--diagnosis-manifest", type=Path, default=ROOT / "data/derived/policy-loss-diagnosis-v1/manifest.json")
    parser.add_argument("--replay-manifest", type=Path, default=ROOT / "data/derived/continuous-frozen-policy-v3-p0-engine/manifest.json")
    parser.add_argument("--report-prefix", type=Path, default=ROOT / "docs/visual-eval-v0/protected-story-audit-v1")
    parser.add_argument("--out", type=Path, default=ROOT / "data/derived/protected-story-audit-v1")
    args = parser.parse_args()
    if not Path("/Volumes/ORICO").is_mount():
        raise RuntimeError("ORICO not mounted")
    result = load_and_audit(args.diagnosis, args.diagnosis_manifest, args.replay_manifest)
    args.out.mkdir(parents=True, exist_ok=True)
    args.report_prefix.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    md, rendered = markdown(result), page(result)
    for path, content in ((args.out / "audit.json", payload), (args.out / "README.md", md), (args.out / "index.html", rendered),
                          (args.report_prefix.with_suffix(".json"), payload), (args.report_prefix.with_suffix(".md"), md), (args.report_prefix.with_suffix(".html"), rendered)):
        path.write_text(content)
    summaries = summary_rows(result)
    loss.write_csv(args.out / "summary.csv", summaries)
    loss.write_csv(args.report_prefix.with_suffix(".csv"), summaries)
    manifest = {"kind": result["kind"], "status": "completed", "sources": result["sources"], "counts": result["counts"],
                "outputs": [loss.fingerprint(p) for p in sorted(args.out.iterdir()) if p.is_file() and p.name != "manifest.json"],
                "boundary": BOUNDARY, "policy_changed": False, "D_complete": False}
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    print(json.dumps({"status": result["status"], "counts": result["counts"], "recommendation": result["recommendation"],
                      "out": str(args.out)}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
