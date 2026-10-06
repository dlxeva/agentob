"""Isolated camera-task research review; never changes the default director."""
from __future__ import annotations

import argparse
import copy
import html
import importlib.util
import json
import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("camera_task_frozen_review", HERE / "build_delay_review.py")
base = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(base)
_BASE_PREPARE, _BASE_RENDER = base.prepare_study, base.render_review
_HUB_HREF = "../index.html"
TRACKS = {"baseline", "control", "wait", "defense", "multiline", "combined", "causal_control", "causal", "control_h0", "control_h5", "wait_h5", "defense_h5", "multiline_h5", "combined_h5"}


def control_track(study: dict) -> str:
    return next((key for key in ("control_h5", "control", "baseline") if key in study["tracks"]), "baseline")


def prepare_study(study: dict, world: dict):
    """Reuse source/clock/identity verification with a temporary baseline alias."""
    if not set(study["tracks"]) <= TRACKS or not ({"baseline", "control", "control_h5"} & set(study["tracks"])):
        raise ValueError("Camera-task review requires control and supported task tracks")
    default = control_track(study)
    checked, checked_world = copy.deepcopy(study), copy.deepcopy(world)
    added = "baseline" not in checked["tracks"]
    if added:
        checked["tracks"]["baseline"] = copy.deepcopy(checked["tracks"][default])
        checked["results"]["tracks"]["baseline"] = copy.deepcopy(checked["results"]["tracks"][default])
        checked_world["directorTracks"]["baseline"] = copy.deepcopy(checked_world["directorTracks"][default])
    previous = base.ALLOWED_TRACKS
    try:
        base.ALLOWED_TRACKS = TRACKS
        page, child, sources = _BASE_PREPARE(checked, checked_world)
    finally:
        base.ALLOWED_TRACKS = previous
    if added:
        for target in (page["tracks"], page["results"]["tracks"], child["directorTracks"]):
            del target["baseline"]
    strip_camera_tasks(child)
    page["meta"]["default_track"] = default
    return page, child, sources



WORDS = {
    "reference_wait": "当前片段的等待目的尚未确认", "duel": "跟随相关交战", "bomb": "交代炸弹动作",
    "supported": "有动作事实支持", "unknown": "等待目的尚未确认", "active": "进行中", "defense": "补充防守背景",
    "enter": "进入任务", "continue": "继续任务", "handoff": "交接任务", "exit": "离开原任务", "complete": "原过程完成", "recover": "恢复有效镜头",
    "round_or_initial_camera": "回合开始，建立当前镜头。",
    "current_camera_not_live": "原镜头对象已失效，恢复到存活选手。",
    "prior_raw_process_completed; camera_may_continue": "原有动作过程结束；仍需检查是否值得继续跟随。",
    "same_task_supported": "同一动作过程仍有源事实支持，继续跟随。",
    "waiting_quality_unknown": "当前片段的等待目的尚未确认。",
    "related_process_camera_changed": "切给同一相关过程的另一位参与者。",
    "bounded_plan_selected_competing_process_or_reference": "规划选择了另一段相关动作或参考镜头；被舍弃的副线单列。",
    "reference_or_guard_selection; expected_action_unknown": "参考选择或停留守卫保留此镜头；具体等待目的尚未确认。",
    "bounded_raw_process_support; intent_and_visibility_unknown": "源动作事实支持这一过程；战术意图和可见性尚未确认。",
    "actual_camera_min_dwell": "为避免快闪，当前镜头尚未达到实验停留时间。",
    "keep_on_equal_or_lower_value": "新选择没有足够优势，保留当前镜头。",
    "dead_or_invalid_camera": "原镜头对象已失效，恢复有效镜头。",
    "no_live_players": "当前没有可跟随的存活选手。",
    "weapon_fire": "开火", "player_hurt": "伤害", "player_death": "死亡", "player_blind": "被闪",
    "flashbang_detonate": "闪光弹爆开", "bomb_planted": "下包", "bomb_defused": "拆包", "bomb_exploded": "炸弹爆炸",
    "utility": "道具动作", "show defense": "补充防守方的信息", "engagement": "相关交战",
}


def human_text(value) -> str:
    if isinstance(value, list):
        return "；".join(human_text(item) for item in value)
    if not isinstance(value, str):
        return ""
    if value in WORDS:
        return WORDS[value]
    if any("\u4e00" <= char <= "\u9fff" for char in value):
        return value
    return "具体判断见研究日志。" if value else ""


def strip_camera_tasks(value):
    """Remove complete task audits everywhere in a copied viewer payload."""
    if isinstance(value, dict):
        value.pop("camera_task", None)
        for child in value.values():
            strip_camera_tasks(child)
    elif isinstance(value, list):
        for child in value:
            strip_camera_tasks(child)


def visible_task(task: dict | None, row_tick: int) -> dict:
    """Only commit explanations whose complete evidence was known by decision P.

    Future-aware tasks remain inspectable in source logs, but their prose is
    absent from this viewing payload even after seeking ahead. Missing evidence
    cutoffs fail closed. This is display anonymization, not a security boundary.
    """
    if not isinstance(task, dict):
        return {"status": "unavailable"}
    cutoff = task.get("max_support_tick", task.get("evidence_max_tick", task.get("available_tick")))
    if type(cutoff) is not int or cutoff > row_tick or cutoff < 0:
        return {"status": "future_or_unverified", "decision_tick": row_tick}
    support = [cutoff]
    nodes = [task]
    if isinstance(task.get("task"), dict):
        nodes.append(task["task"])
    for section in ("adjustments", "alternatives"):
        values = task.get(section, [])
        if not isinstance(values, list) or any(not isinstance(value, dict) for value in values):
            return {"status": "future_or_unverified", "decision_tick": row_tick}
        nodes.extend(values)
    for node in nodes:
        if "max_support_tick" in node:
            value = node["max_support_tick"]
            if type(value) is not int or value < 0:
                return {"status": "future_or_unverified", "decision_tick": row_tick}
            support.append(value)
        evidence = node.get("evidence", [])
        if not isinstance(evidence, list):
            return {"status": "future_or_unverified", "decision_tick": row_tick}
        for item in evidence:
            if not isinstance(item, dict) or type(item.get("tick")) is not int or item["tick"] < 0:
                return {"status": "future_or_unverified", "decision_tick": row_tick}
            support.append(item["tick"])
    if max(support) > cutoff:
        return {"status": "future_or_unverified", "decision_tick": row_tick}
    if isinstance(task.get("task"), dict):
        detail = task["task"]
        transition = task.get("transition", {})
        task = {**detail, "stage": "" if detail.get("kind") == "reference_wait" else human_text(detail.get("status", "")),
                "goal": human_text(detail.get("kind", "")) + (" · " + ", ".join(detail.get("participants", [])) if detail.get("participants") else ""),
                "reason": human_text(transition.get("reason", detail.get("reason", ""))),
                "sacrifice": [human_text(item.get("kind", "")) + " · " + ", ".join(item.get("participants", [])) for item in task.get("alternatives", []) if isinstance(item, dict)],
                "evidence": [{**item, "text": " · ".join((human_text(item.get(k, "")) if k == "kind" else str(item.get(k, ""))) for k in ("kind", "actor", "other") if item.get(k))} for item in detail.get("evidence", []) if isinstance(item, dict)]}
    fields = ("task_id", "kind", "goal", "stage", "reason", "continue_reason", "exit_reason", "sacrifice")
    result = {"status": "visible", "evidence_max_tick": cutoff, "decision_tick": row_tick}
    for name in fields:
        value = task.get(name)
        if isinstance(value, str):
            result[name] = value
        elif isinstance(value, list) and all(isinstance(item, str) for item in value):
            result[name] = value
    evidence = task.get("evidence", [])
    if isinstance(evidence, list):
        result["evidence"] = [{"tick": item["tick"], "text": item["text"]} for item in evidence
                              if isinstance(item, dict) and type(item.get("tick")) is int
                              and 0 <= item["tick"] <= cutoff and isinstance(item.get("text"), str)]
    return result


TASK_SCRIPT = r"""
function paintCameraTask(row){
 const card=$('cameraTask');if(BLIND){card.hidden=true;card.style.display='none';return;}
 const info=row?TASKS[track]?.[String(row.tick)]:null;
 for(const id of ['taskGoal','taskEvidence','taskReason','taskSacrifice'])$(id).textContent='';
 if(!info||info.status==='unavailable'){$('taskGoal').textContent='本轨没有任务解释；保留控制回放。';return;}
 if(info.status!=='visible'){$('taskGoal').textContent='这次决策的解释包含未来信息或缺少可用时间，画面侧不展示。';$('taskEvidence').textContent=`决策 P=${info.decision_tick}；仅允许依据 ≤P 的解释。`;return;}
 $('taskGoal').textContent=[info.goal||info.kind||'镜头任务',info.stage].filter(Boolean).join(' · ');
 $('taskEvidence').textContent=`依据最晚 tick ${info.evidence_max_tick} ≤ 决策 P ${info.decision_tick}。 `+(info.evidence||[]).map(x=>`${x.tick}: ${x.text}`).join('；');
 $('taskReason').textContent=[info.reason,info.continue_reason,info.exit_reason].filter(Boolean).join('；');
 $('taskSacrifice').textContent='具体牺牲：'+(Array.isArray(info.sacrifice)?(info.sacrifice.length?info.sacrifice.join('；'):'日志未标明，不能据此认定无损失'):info.sacrifice||'日志未标明，不能据此认定无损失');
}
$('controlVersion').onclick=()=>{$('policy').value=CONTROL;$('policy').dispatchEvent(new Event('change'));};
if(BLIND){
 for(const selector of ['.result-card','#cameraTask','#resultKind','#changes','#decision','#versionLinks']){
  for(let n of document.querySelectorAll(selector)){if(['resultKind','changes'].includes(n.id))n=n.closest('section');n.hidden=true;n.style.display='none';n.setAttribute('aria-hidden','true');}
 }
 document.title='AgentOB · 匿名任务回放';document.querySelector('h1').textContent='AgentOB · 匿名任务回放';
 $('controlVersion').textContent='返回起始对照';document.body.dataset.viewingOnlyAnonymized='true';
}
"""


def render_review(study: dict, mapping: dict) -> str:
    default = control_track(study)
    tasks = {key: {str(row["tick"]): visible_task(row.get("camera_task", row.get("meta", {}).get("camera_task")), row["tick"])
                   for row in track["rows"]} for key, track in study["tracks"].items()}
    # Contract metadata is retained in the receipt, not the display payload.
    page = copy.deepcopy(study)
    strip_camera_tasks(page)
    rendered = _BASE_RENDER(page, mapping)
    rendered = base.replace_once(rendered, "track='baseline'", f"track='{default}'")
    rendered = base.replace_once(rendered, 'director-player.html?embed=1&track=baseline', f'director-player.html?embed=1&track={default}')
    rendered = rendered.replace('<option value="baseline" selected>', '<option value="baseline">')
    rendered = base.replace_once(rendered, f'<option value="{default}">', f'<option value="{default}" selected>')
    rendered = base.replace_once(rendered, '<title>AgentOB · 延迟导播研究</title>', '<title>AgentOB · 镜头任务研究</title>')
    rendered = base.replace_once(rendered, '<h1>AgentOB · 延迟导播研究</h1>', '<h1>AgentOB · 镜头任务研究</h1>')
    rendered = base.replace_once(rendered, '<button id="restart">从头播放</button>', '<button id="restart">从头播放</button><button id="controlVersion">返回控制版本</button><span id="versionLinks"><a href="../index.html">研究入口</a> · <a href="?blind=1">匿名观看</a></span>')
    rendered = base.replace_once(rendered, 'href="../index.html">研究入口', f'href="{html.escape(_HUB_HREF, quote=True)}">研究入口')
    card = '<section id="cameraTask" class="card"><div class="k">当前镜头任务 · 研究解释</div><div id="taskGoal" class="why"></div><p id="taskEvidence" class="result-note"></p><div id="taskReason" class="why"></div><p id="taskSacrifice" class="result-note"></p></section>'
    rendered = base.replace_once(rendered, '<section class="card result-card"', card + '<section class="card result-card"')
    payload = json.dumps(tasks, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    rendered = base.replace_once(rendered, "screen.onload=()=>", f"const TASKS={payload},CONTROL={json.dumps(default)};\n" + TASK_SCRIPT + "screen.onload=()=>")
    rendered = base.replace_once(rendered, " paintResults();checks++;", " paintCameraTask(row);paintResults();checks++;")
    return rendered


def build(study_path: Path, world_path: Path, out: Path) -> dict:
    global _HUB_HREF
    original_hub = _HUB_HREF
    hub_root = out.resolve().parent.parent.parent if out.resolve().parent.parent.name == "matches" else out.resolve().parent.parent
    _HUB_HREF = os.path.relpath(hub_root / "index.html", out.resolve())
    original_prepare, original_render = base.prepare_study, base.render_review
    wrapper = base.fingerprint(Path(__file__))
    try:
        base.prepare_study, base.render_review = prepare_study, render_review
        receipt = base.build(study_path, world_path, out)
    finally:
        base.prepare_study, base.render_review = original_prepare, original_render
        _HUB_HREF = original_hub
    base.check_source(wrapper)
    study = json.loads(study_path.read_text())
    task_visibility = {}
    for key, track in study["tracks"].items():
        counts = {"visible": 0, "future_or_unverified": 0, "unavailable": 0}
        for row in track["rows"]:
            projected = visible_task(row.get("camera_task", row.get("meta", {}).get("camera_task")), row["tick"])
            counts[projected["status"]] += 1
        task_visibility[key] = counts
    receipt.update(task_explanation_counts=task_visibility, wrapper=wrapper, kind="camera_task_review", default_track=control_track(study),
                   camera_task_contract={"future_reason_policy": "permanently_omit_explanations_not_known_by_decision_P", "missing_cutoff": "omit", "child_has_task_metadata": False,
                                         "blind": "hide_task_result_navigation_and_reason", "human_blind_review_completed": False, "payload_remains_inspectable": True})
    (out.resolve() / "review-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


def build_hub(out: Path, entries: list[dict]) -> Path:
    """Create a new hub; links point to independently built review directories."""
    path = out / "index.html"
    if path.exists():
        raise ValueError("Use a fresh hub path")
    cards = []
    for entry in entries:
        target = Path(entry["review"]).resolve()
        if not (target / "director.html").is_file() or not (target / "review-receipt.json").is_file():
            raise ValueError("Missing built review")
        href = os.path.relpath(target / "director.html", out)
        anchors = []
        for anchor in entry.get("anchors", []):
            if type(anchor.get("tick")) is not int or anchor["tick"] < 0:
                raise ValueError("Invalid case anchor")
            anchors.append(f'<a href="{html.escape(href, quote=True)}?tick={anchor["tick"]}">{html.escape(anchor["label"])}</a>')
        cards.append(f'<li><a href="{html.escape(href, quote=True)}">{html.escape(entry["label"])}</a> · <a href="{html.escape(href, quote=True)}?blind=1">匿名观看</a>' + ('<br>' + ' · '.join(anchors) if anchors else '') + '</li>')
    out.mkdir(parents=True, exist_ok=True)
    path.write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>镜头任务研究</title><style>body{background:#121310;color:#eee;max-width:900px;margin:40px auto;font:16px sans-serif;line-height:1.9}a{color:#91bdd9}</style><h1>镜头任务研究</h1><p>研究候选，默认导播没有改动。主对照固定未来 5 秒；0 秒因果对照单列。控制、等待、防守、多线和组合轨共用同一本地 demo。切换版本保留播放位置，随时返回控制。</p><p>理由仅展示决策当时已经可用的依据；匿名观看隐藏理由、分数和异常列表。匿名只涉及页面展示，来源数据仍可检查。没有完成真人盲评。</p><ul>' + ''.join(cards) + '</ul></html>')
    return path


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--world", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(args.study, args.world, args.out)
