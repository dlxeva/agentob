#!/usr/bin/env python3
"""Build small, auditable camera-task references from existing frozen evidence.

Candidate task conditions are Assistant hypotheses. This tool never produces
human labels, visibility, inferred tactical intent, or policy decisions.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = ROOT / "data/derived/directing-standard-v1/context-reference-v1/cases"
STUDY = ROOT / "data/derived/delayed-process-study-20261005"
DEFAULT_OUTPUT = ROOT / "data/derived/camera-task-study-20261005/cases"

SPECS = [
    {"id": "WAIT-SPINX-R5", "reference": "WAIT-R5", "topic": "waiting",
     "role": "exit_question", "title": "Spinx 38.5秒持镜：退出后增加了什么？",
     "task": "交代当前路线／等待接触；等待目的本身未被源日志证明。",
     "enter": "源相机在32088进入Spinx，原因码EARLY_ROUND_T_BIAS。",
     "continue": "需要持续可用的接触或配合证据，不能仅由原相机仍在此人推导。",
     "exit": "等待依据发生可核实变化，且新镜头增加具体行动或背景；普通换镜遵守可读性。",
     "paths": ["保留Spinx，说明继续等待的具体事实", "转向另一条已发生行动，说明新增信息和放弃内容"]},
    {"id": "WAIT-CONTINUE-R3", "reference": "CAND-009", "topic": "waiting",
     "role": "counterexample_to_duration_only", "title": "soulfly连续12秒且参与伤害：长镜头不能自动判错",
     "task": "持续交代soulfly参与的交战过程。",
     "enter": "参考P时已给soulfly；保留该人作为可复查连续跟随。",
     "continue": "同一参与者持续出现源动作／伤害时，检查过程是否仍未完成。",
     "exit": "过程结束或新镜头补充更必要信息；不得只因达到最长秒数退出。",
     "paths": ["保留当前参与者直到阶段结束", "在明确交棒点换到同一过程的另一人"]},
    {"id": "WAIT-QUIET-R3", "reference": "CAND-015", "topic": "waiting",
     "role": "counterexample_to_no_fire_is_useless", "title": "JT安静12秒：无记录交火不能推导镜头无价值",
     "task": "当前等待／背景任务未知。",
     "enter": "原相机持续JT；P时三名存活者，不补写战术意图。",
     "continue": "源事实不足以确认该持镜合理，也不足以证明应立即退出。",
     "exit": "需指出新镜头增加的事实；无开火记录不能单独充当退出理由。",
     "paths": ["保留当前视角并审阅其背景价值", "候选切换须说明具体新增信息"]},
    {"id": "DEF-R2", "reference": "READ-R2", "topic": "defensive_context",
     "role": "background_question", "title": "R2 Brollan 6秒：防守方应何时补充？",
     "task": "交代进攻准备与相关防守人物／道具应对。",
     "enter": "存在源位置、阵营和动作；具体防区、射线可见性和架枪机会未认证。",
     "continue": "检查当前进攻镜头仍在增加信息，防守人物是否已在相机中展示。",
     "exit": "当防守视角有尚未交代的可核实信息时，在能看懂的阶段交接。",
     "paths": ["保留进攻过程并明确已交代的防守事实", "切到相关CT补充背景并记录为何是此人"]},
    {"id": "DEF-ALREADY-R4", "reference": "COOP-R4", "topic": "defensive_context",
     "role": "counterexample_to_forced_side_rotation", "title": "R4已给Wicadia 3秒：CT存在镜头不代表背景任务已完成",
     "task": "交代CT准备和与执行者的交棒。",
     "enter": "原Rule在26768–26960给Wicadia，P快照其阵营CT。",
     "continue": "说明已经展示哪位防守者及准备；此人出现不证明观众已理解配合。",
     "exit": "投掷／执行阶段的源事实支持交棒时再换，避免仅按阵营轮换。",
     "paths": ["准备者到执行者的源支持路径", "保留原路径作为比较，质量接受仍未知"]},
    {"id": "MULTI-LIQUID-R3", "reference": "METRIC-R11", "topic": "multiple_stories",
     "role": "explicit_sacrifice", "title": "Liquid R3：NAF线与EliGE线同时发生",
     "external_window": [17460, 17616, 3],
     "task": "给一条连贯主线，同时明确另一条线的损失。",
     "enter": "回看源关联显示两条参与者互不相交的动作窗重叠；故事标签为posthoc。",
     "continue": "保持所选过程的阶段连续，不能用未来赢家作为唯一依据。",
     "exit": "合适的阶段边界交接；新段必须能被读懂，记录失去的动作覆盖。",
     "paths": ["保留NAF／Grim线", "保留EliGE／nitr0／jeorge线", "在足够可读的边界交接并列出损失"]},
    {"id": "MULTI-SHARED-R3", "reference": "CAND-009", "topic": "multiple_stories",
     "role": "counterexample_to_each_event_is_story", "title": "同一参与者连续动作：多个事件不自动成为竞争故事",
     "task": "合并参与者相关的动作，避免每次伤害都切向另一人。",
     "enter": "此窗同一被拍者有多个伤害参与事实。",
     "continue": "共享参与者是机械关联线索，故事归属仍需检视空间和时间。",
     "exit": "具体独立过程成立才比较主线；不能把事件数量直接等同竞争线数量。",
     "paths": ["保留共同参与者的连续过程", "经明确关联和阶段检查后交棒"]},
]


def fingerprint(path: Path) -> dict:
    raw = path.read_bytes()
    return {"path": str(path.resolve()), "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}


def verify_binding(binding: dict) -> dict:
    actual = fingerprint(Path(binding["path"]))
    if actual["sha256"] != binding["sha256"]:
        raise ValueError(f"source hash drift: {binding['path']}")
    return actual


def permitted(unit: dict, publish_tick: int, horizon: int, tick_rate: int, round_end: int) -> bool:
    """Compound evidence is available only at its final support tick."""
    support = unit.get("max_support_tick")
    return isinstance(support, int) and support <= min(publish_tick + horizon * tick_rate, round_end)


def camera_segments(rows: list[dict], start: int, end: int, round_number: int) -> list[dict]:
    """Clip actual half-open camera intervals; a clipped tail is not a short shot."""
    if start >= end:
        raise ValueError("empty camera window")
    ordered = [r for r in rows if r["round"] == round_number]
    if any(a["tick"] >= b["tick"] for a, b in zip(ordered, ordered[1:])):
        raise ValueError("non-monotonic decision ticks")
    if not ordered or ordered[-1]["tick"] < end:
        raise ValueError("no decision anchor at or after window end")
    segments = []
    for index, row in enumerate(ordered):
        right = ordered[index + 1]["tick"] if index + 1 < len(ordered) else end
        left = max(row["tick"], start)
        right = min(right, end)
        if left >= right:
            continue
        target = row["target_player_id"]
        if segments and segments[-1]["target_player_id"] == target and segments[-1]["end_tick"] == left:
            segments[-1]["end_tick"] = right
        else:
            segments.append({"start_tick": left, "end_tick": right, "target_player_id": target,
                             "source_entry_tick": row["tick"], "reason_codes": row.get("reason_codes", []),
                             "entry_action": row.get("action")})
    if not segments or segments[0]["start_tick"] != start or segments[-1]["end_tick"] != end:
        raise ValueError("incomplete camera source coverage")
    return segments


def exposure(segments: list[dict], participants: list[str], start: int, end: int) -> int:
    return sum(max(0, min(end, s["end_tick"]) - max(start, s["start_tick"]))
               for s in segments if s["target_player_id"] in participants)


def render(card: dict) -> str:
    lines = [f"# {card['case_id']}：{card['title']}", "",
             "事实提取完成；Assistant任务假设待验证；人类接受判断为空。", "",
             f"比赛：{card['match']} R{card['round']}；窗口{card['window'][0]}–{card['window'][1]}；P={card['publish_tick']}。",
             f"[同源回放]({card['playback_url']})", "", "## 原相机与控制轨", "",
             "|轨迹|镜头区间|", "|---|---|"]
    for name, segs in card["actual_camera_segments"].items():
        lines.append(f"|{name}|" + "; ".join(f"{s['start_tick']}–{s['end_tick']} {s['target_player_id']}" for s in segs) + "|")
    lines += ["", "## 可知事实", "", "|档位|P时许可的事实数|", "|---|---|"]
    for name, ids in card["available_units_by_horizon"].items():
        lines.append(f"|{name}|{len(ids)}|")
    lines += ["", "事实发生与支持截止、源SHA在同名JSON中逐条保存。完整窗口统计只有窗末才可知。", "",
              "## 候选任务与退出", ""]
    for key in ("task", "enter", "continue", "exit"):
        lines.append(f"- {key}：{card['hypothesis'][key]}")
    lines += ["", "## 已核实摘要", "", "```json", json.dumps(card["verified_summary"], ensure_ascii=False, indent=2), "```",
              "", "## 未知", ""]
    lines += [f"- {u}" for u in card["unknowns"]]
    return "\n".join(lines) + "\n"


def build(output: Path, root: Path = ROOT) -> dict:
    if output.exists() and any(output.iterdir()):
        raise ValueError("output must be new or empty; preserve accepted versions")
    references = root / REFERENCE.relative_to(ROOT)
    study = root / STUDY.relative_to(ROOT)
    bindings: dict[str, dict] = {}
    row_cache: dict[str, list] = {}
    json_cache: dict[str, dict] = {}

    def bind(path: Path, expected: dict | None = None) -> dict:
        key = str(path.resolve())
        if key not in bindings:
            bindings[key] = verify_binding(expected) if expected else fingerprint(path)
        elif expected and bindings[key]["sha256"] != expected["sha256"]:
            raise ValueError("conflicting source binding")
        return bindings[key]

    def read_json(path: Path) -> dict:
        bind(path)
        key = str(path.resolve())
        if key not in json_cache:
            json_cache[key] = json.loads(path.read_text())
        return json_cache[key]

    def read_rows(path: Path, expected: dict | None = None) -> list:
        bind(path, expected)
        key = str(path.resolve())
        if key not in row_cache:
            row_cache[key] = [json.loads(line) for line in path.read_text().splitlines() if line]
        return row_cache[key]

    manifest = read_json(references.parent / "manifest.json")
    # Bind the existing manifest and then independently validate the selected
    # context files and every fact/actual-camera source used below.
    cards = []
    for spec in SPECS:
        ref_path = references / f"{spec['reference']}.json"
        ref = read_json(ref_path)
        # The parent manifest is generated by annotate_case_context.py.
        recorded = next((item for item in manifest.get("outputs", [])
                         if item.get("path") == str(ref_path.resolve())), None)
        if recorded is None:
            raise ValueError("selected reference absent from frozen context manifest")
        bind(ref_path, recorded)
        provenance = ref["provenance"]
        start = ref["publish_tick"]
        end = provenance["window_end_tick"]
        round_number = provenance["round"]
        if "external_window" in spec:
            start, end, round_number = spec["external_window"]
        world_binding = next(b for b in provenance["source_files_and_sha256"] if b["path"].endswith("comparison-world.json"))
        bind(Path(world_binding["path"]), world_binding)
        world = read_json(Path(world_binding["path"]))
        bounds = world["roundBounds"][str(round_number)]
        if not bounds[0] <= start < end <= bounds[1]:
            raise ValueError("case outside its source round")
        rule_binding = ref["actual_camera_segments"]["rule"][0]["source"]
        rule_rows = read_rows(Path(rule_binding["path"]), rule_binding)
        tracks = {"rule": camera_segments(rule_rows, start, end, round_number)}
        short_match = provenance["match"].split("-vs-")[0]
        probe = read_json(study / f"{short_match}-live-control-v1/probe-receipt.json")
        if probe["source_sha"] != provenance["demo_sha256"] or probe["recipe"] != "control":
            raise ValueError("control track demo/recipe differs from reference")
        for horizon in (0, 5, 10):
            track = study / f"{short_match}-live-control-v1/decisions_h{horizon}.jsonl"
            tracks[f"control_h{horizon}"] = camera_segments(read_rows(track), start, end, round_number)
        units = [u for u in ref["source_information_units"] if u["start_tick"] <= end]
        for unit in units:
            bind(Path(unit["source"]["path"]), unit["source"])
        for quote in ref.get("user_evidence", {}).get("verbatim_and_source", []):
            bind(Path(quote["source"]["path"]), quote["source"])
        if "external_window" not in spec:
            original = [(s["start_tick"], s["end_tick"], s["target_player_id"]) for s in ref["actual_camera_segments"]["rule"]]
            actual = [(s["start_tick"], s["end_tick"], s["target_player_id"]) for s in tracks["rule"]]
            if original != actual:
                raise ValueError("raw Rule camera differs from context reference")
        else:
            # Reuse the established posthoc diagnostic window without assigning
            # it the unrelated R11 context or inventing causal intentions.
            units = []
            diag_path = study / "tradeoff-diagnostics-v1/accepted-v2/liquid-live-control-v1.json"
            diag = read_json(diag_path)
            for story in diag["multi_line"]["stories"]:
                if story["round"] == round_number and story["start"] < end and story["end"] > start:
                    units.append({"unit_id": story["id"], "kind": "posthoc_related_action_story", "start_tick": story["start"],
                                  "max_support_tick": story["end"], "players": story["participants"], "payload": story,
                                  "source": bindings[str(diag_path.resolve())], "evidence_role": "posthoc_proxy", "quality_judgment": None})
            handoff = study / "verified-liquid-live-handoff-v2/decisions_h10.jsonl"
            handoff_probe = read_json(handoff.parent / "probe-receipt.json")
            if handoff_probe["source_sha"] != provenance["demo_sha256"] or handoff_probe["recipe"] != "handoff":
                raise ValueError("handoff track demo/recipe differs from reference")
            tracks["verified_handoff_h10"] = camera_segments(read_rows(handoff), start, end, round_number)
        facts = []
        for unit in units:
            item = {k: unit[k] for k in ("unit_id", "kind", "start_tick", "max_support_tick", "players", "payload", "source", "evidence_role")}
            item["permissions"] = {f"h{h}": permitted(item, start, h, 64, bounds[1]) for h in (0, 5, 10, 30)}
            item["quality_judgment"] = None
            facts.append(item)
        summary = {"window_duration_seconds": (end - start) / 64,
                   "rule_targets": list(dict.fromkeys(s["target_player_id"] for s in tracks["rule"])),
                   "camera_intervals_half_open": True,
                   "future_quality_is_not_verified": True}
        if "external_window" not in spec:
            sides = {p["player"]: p["side"] for p in ref["causal_context_summary"]["alive_players_at_publish"]}
            summary["rule_CT_camera_intervals_from_source_side"] = [
                {"start_tick": s["start_tick"], "end_tick": s["end_tick"], "player": s["target_player_id"]}
                for s in tracks["rule"] if sides.get(s["target_player_id"]) == "CT"]
            summary["CT_camera_presence_does_not_certify_background_completion"] = True
        if spec["id"] == "WAIT-SPINX-R5":
            spinx = next(s for s in tracks["rule"] if s["target_player_id"] == "Spinx" and s["start_tick"] == 32088)
            if spinx["end_tick"] != 34552:
                raise ValueError("Spinx regression window drift")
            summary["Spinx_hold"] = {"start_tick": 32088, "end_tick": 34552, "seconds": 38.5}
            summary["other_actor_weapon_fire_in_hold"] = sum(u["kind"] == "weapon_fire" and 32088 <= u["start_tick"] < 34552 and "Spinx" not in u["players"] for u in facts)
            summary["absence_of_Spinx_fire_is_not_exit_judgment"] = True
        if spec["reference"] == "CAND-009":
            summary["soulfly_hold_seconds"] = exposure(tracks["rule"], ["soulfly"], start, end) / 64
            summary["soulfly_hurt_involvement_count"] = sum(u["kind"] == "player_hurt" and start <= u["start_tick"] < end and "soulfly" in u["players"] for u in facts)
        if spec["id"] == "DEF-R2":
            seg = next(s for s in tracks["rule"] if s["target_player_id"] == "Brollan" and s["start_tick"] == 11408)
            if seg["end_tick"] != 11792:
                raise ValueError("DEF-R2 regression window drift")
            summary["Brollan_hold"] = {"start_tick": 11408, "end_tick": 11792, "seconds": 6.0}
        if spec["id"] == "MULTI-LIQUID-R3":
            summary["participants"] = [u["players"] for u in facts]
            summary["disjoint_participants"] = not bool(set(facts[0]["players"]) & set(facts[1]["players"]))
            summary["NAF_Grim_exposure_ticks"] = {name: exposure(segs, ["NAF", "Grim"], start, end) for name, segs in tracks.items()}
            if summary["NAF_Grim_exposure_ticks"]["control_h10"] != 20 or summary["NAF_Grim_exposure_ticks"]["verified_handoff_h10"] != 0:
                raise ValueError("Liquid R3 documented tradeoff drift")
        hypothesis = {k: spec[k] for k in ("task", "enter", "continue", "exit")}
        hypothesis.update({"acceptable_path_candidates": spec["paths"], "acceptance": None, "author": "Assistant", "status": "provisional_unjudged"})
        card = {"schema": "camera_task_reference_v1", "case_id": spec["id"], "title": spec["title"], "topic": spec["topic"],
                "contrast_role": spec["role"], "match": provenance["match"], "demo_sha256": provenance["demo_sha256"],
                "round": round_number, "tick_rate": 64, "publish_tick": start, "window": [start, end], "round_bounds": bounds,
                "selection": "existing_frozen_diagnostic" if "external_window" in spec else "existing_36_story_pool",
                "parent_reference_id": ref["case_id"], "parent_story_id": None if "external_window" in spec else ref["independent_story_id"],
                "playback_url": provenance["playback_url"].split("?tick=")[0] + f"?tick={start}",
                "source_reference": fingerprint(ref_path), "source_information_units": facts,
                "available_units_by_horizon": {f"h{h}": [u["unit_id"] for u in facts if u["permissions"][f"h{h}"]] for h in (0, 5, 10, 30)},
                "actual_camera_segments": tracks, "verified_summary": summary, "hypothesis": hypothesis,
                "human_quality_annotation": None, "is_gold_standard": False,
                "unknowns": ["镜头路径的人类接受判断", "墙体射线可见性与第一人称架枪空间", "战术意图与等待目的", "必要背景是否被观众理解", "代理动作窗不等于实际可见动作窗"],
                "user_evidence": [] if "external_window" in spec else ref.get("user_evidence", []),
                "source_bindings": []}
        cards.append(card)
    # All sources are fingerprinted again before publishing; every card binds
    # the complete small study source set for a simple independent audit.
    for source in list(bindings.values()):
        verify_binding(source)
    source_list = sorted(bindings.values(), key=lambda b: b["path"])
    output.mkdir(parents=True, exist_ok=True)
    for card in cards:
        card["source_bindings"] = source_list
        (output / f"{card['case_id']}.json").write_text(json.dumps(card, ensure_ascii=False, indent=2) + "\n")
        (output / f"{card['case_id']}.md").write_text(render(card))
    index = ["# 镜头任务事实与对照案例 v1", "", "7张候选条件卡；6张取自既有36窗，另1张取自冻结多线诊断。CAND-009的两张卡属于同一个故事。接受判断全部为空。", "", "|主题|角色|案例|", "|---|---|---|"]
    for card in cards:
        index.append(f"|{card['topic']}|{card['contrast_role']}|[{card['title']}]({card['case_id']}.md)|")
    (output / "index.md").write_text("\n".join(index) + "\n")
    receipt = {"schema": "camera_task_reference_receipt_v1", "case_count": len(cards),
               "unique_existing_pool_stories": len({c["parent_story_id"] for c in cards if c["parent_story_id"]}),
               "external_frozen_diagnostic_windows": 1, "human_accepted_case_count": 0,
               "source_bindings": source_list, "outputs": [fingerprint(p) for p in sorted(output.iterdir()) if p.is_file()],
               "builder": fingerprint(Path(__file__)), "sources_reverified_before_publication": True}
    (output / "manifest.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    result = build(args.output.resolve())
    print(json.dumps({"cases": result["case_count"], "sources": len(result["source_bindings"]), "outputs": len(result["outputs"]), "human_accepted": 0}))
