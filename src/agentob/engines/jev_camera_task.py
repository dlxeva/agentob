"""Pure, opt-in Jev camera-task contract; no SDK calls or default wiring.

The caller supplies causal facts and finite task alternatives. Model advice and
the guard-allowed camera action are recorded separately. Tests of this contract
establish input/output safety only, never Jev's directing quality.
"""

from __future__ import annotations

import copy
import json
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any

QUESTION_ID = "JEV_TASK_CHOICE"
INSTRUCTIONS = (
    "你为CS2导播选择当前要继续或接入的镜头任务及合法观看对象。"
    "只使用给出的截至当前播放tick的事实和实际已展示镜头历史。"
    "考虑观众已理解哪些背景、当前过程是否仍有等待依据、是否需要接续配合。"
    "完成条件只是计划，不能当作已经发生的事实。"
    "距离、阵营、道具和伤害不证明真实视线或意图；未知项保持未知。"
    "无需追逐所有击杀，也无需总选另一个人。证据不足选ABSTAIN，"
    "当前镜头仍合适可选KEEP。只能返回一个给定选项，不能自造人物或任务。"
)


class TaskContractError(ValueError):
    """Invalid source facts, action menu, SDK answer, or execution state."""


def _tick(value: Any, path: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TaskContractError(f"{path}: expected an integer tick")
    if not math.isfinite(value) or int(value) != value or value < 0:
        raise TaskContractError(f"{path}: expected a nonnegative finite integer tick")
    return int(value)


def _audit(value: Any, cutoff: int, path: str = "payload") -> None:
    if isinstance(value, Mapping):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TaskContractError(f"{path}: field names must be strings")
            name = key.lower().replace("-", "_")
            prohibited = ("score", "priority", "expression", "probability", "probabilities",
                          "rank", "posthoc", "post_hoc", "oracle", "reference_answer")
            if any(part in name.split("_") or part in name for part in prohibited):
                raise TaskContractError(f"{path}.{key}: prohibited judgment field")
            if (name == "tick" or name.endswith("_tick")) and item is not None:
                if _tick(item, f"{path}.{key}") > cutoff:
                    raise TaskContractError(f"{path}.{key}: future fact beyond playback tick {cutoff}")
            _audit(item, cutoff, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _audit(item, cutoff, f"{path}[{index}]")
    elif value is not None and not isinstance(value, (str, bool, int, float)):
        raise TaskContractError(f"{path}: facts must be JSON-compatible")
    elif isinstance(value, float) and not math.isfinite(value):
        raise TaskContractError(f"{path}: nonfinite fact")


def _identifier(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TaskContractError(f"{path}: expected a nonempty player identifier")
    return value


def _players(payload: Mapping[str, Any]) -> dict[str, bool]:
    world = payload.get("world")
    if not isinstance(world, Mapping):
        raise TaskContractError("payload.world: expected game facts")
    raw = world.get("players")
    if isinstance(raw, Mapping):
        entries = [(key, item) for key, item in raw.items()]
    elif isinstance(raw, list):
        entries = [(None, item) for item in raw]
    else:
        raise TaskContractError("payload.world.players: expected a list or keyed player records")
    roster: dict[str, bool] = {}
    for index, (key, player) in enumerate(entries):
        if not isinstance(player, Mapping):
            raise TaskContractError(f"players[{index}]: expected a record")
        pid = _identifier(player.get("id", player.get("player_id", key)), f"players[{index}].id")
        if pid in roster:
            raise TaskContractError(f"players: duplicate identifier {pid!r}")
        alive = player.get("alive", player.get("is_alive"))
        hp = player.get("hp", player.get("health"))
        if alive is None and isinstance(hp, (int, float)) and not isinstance(hp, bool):
            alive = hp > 0
        if not isinstance(alive, bool):
            raise TaskContractError(f"players[{index}]: alive status is unknown")
        if alive and isinstance(hp, (int, float)) and hp <= 0:
            raise TaskContractError(f"players[{index}]: alive conflicts with health")
        roster[pid] = alive
    return roster


def _current_player(payload: Mapping[str, Any]) -> str | None:
    value = payload.get("current_player_id", payload.get("current_pov", payload.get("current_player")))
    current_task = payload.get("current_task")
    if value is None and isinstance(current_task, Mapping):
        value = current_task.get("pov", current_task.get("target_player_id"))
    if value is None:
        return None
    return _identifier(value, "current_player")


def build_task_question(payload: Mapping[str, Any]) -> dict[str, Any]:
    """Return ``state``, TypeSafe ``questions``, and an explicit action map.

    Task IDs are data identifiers, not SDK option labels: options use positional
    ``task_N::pov_N`` codes. POV options must be known, alive participants. Dead
    options cause validation errors instead of disappearing from the contract.
    """
    if not isinstance(payload, Mapping):
        raise TaskContractError("payload: expected a mapping")
    allowed = {"tick", "round", "round_number", "phase", "world", "observed_events", "tasks",
               "camera_history", "current_task", "current_player_id", "current_pov", "current_player"}
    unexpected = set(payload) - allowed
    if unexpected:
        raise TaskContractError(f"payload: fields outside source-fact whitelist {sorted(unexpected)!r}")
    cutoff = _tick(payload.get("tick"), "payload.tick")
    _audit(payload, cutoff)
    roster = _players(payload)
    tasks = payload.get("tasks")
    if not isinstance(tasks, list):
        raise TaskContractError("payload.tasks: expected a finite list")
    actions: dict[str, dict[str, Any]] = {
        "ABSTAIN": {"kind": "abstain", "task_id": None, "target_player_id": None},
    }
    criteria: dict[str, str] = {"ABSTAIN": "事实不足，弃权；由当前合法镜头或确定性恢复处理。"}
    current = _current_player(payload)
    if current is not None and roster.get(current, False):
        current_task = payload.get("current_task")
        task_id = current_task.get("task_id") if isinstance(current_task, Mapping) else None
        actions["KEEP"] = {"kind": "keep", "task_id": task_id, "target_player_id": current}
        criteria["KEEP"] = f"保留当前合法镜头 {current}，继续已展示的过程。"
    seen: set[str] = set()
    for index, task in enumerate(tasks):
        if not isinstance(task, Mapping):
            raise TaskContractError(f"tasks[{index}]: expected a task record")
        tid = _identifier(task.get("task_id"), f"tasks[{index}].task_id")
        if re.fullmatch(r"task_\d+", tid) is None:
            raise TaskContractError(f"tasks[{index}]: task_id must be a neutral task_N identifier")
        if tid in seen:
            raise TaskContractError(f"tasks: duplicate task_id {tid!r}")
        seen.add(tid)
        participants = task.get("participants")
        options = task.get("pov_options")
        if not isinstance(participants, list) or not isinstance(options, list):
            raise TaskContractError(f"tasks[{index}]: participants and pov_options must be lists")
        for pov in options:
            _identifier(pov, f"tasks[{index}].pov_options")
        if len(set(options)) != len(options):
            raise TaskContractError(f"tasks[{index}]: duplicate POV option")
        for player in participants:
            _identifier(player, f"tasks[{index}].participants")
            if player not in roster:
                raise TaskContractError(f"tasks[{index}]: unknown participant {player!r}")
        for pov_index, pov in enumerate(options):
            _identifier(pov, f"tasks[{index}].pov_options")
            if pov not in participants or not roster.get(pov, False):
                raise TaskContractError(f"tasks[{index}]: POV {pov!r} must be an alive participant")
            code = f"task_{index}::pov_{pov_index}"
            actions[code] = {"kind": "task", "task_id": tid, "target_player_id": pov}
            description = {
                "任务类型": task.get("kind"), "观看对象": pov,
                "参与者": participants, "事实依据": task.get("evidence", []),
                "计划完成条件": task.get("completion_signal", "未知"),
                "未知项": task.get("unknowns", []),
            }
            criteria[code] = json.dumps(description, ensure_ascii=False, sort_keys=True)
    return {
        "state": copy.deepcopy(dict(payload)),
        "questions": {QUESTION_ID: {"type": "choice", "instructions": INSTRUCTIONS, "criteria": criteria}},
        "actions": actions,
    }


def _field(value: Any, name: str) -> Any:
    return value.get(name) if isinstance(value, Mapping) else getattr(value, name, None)


def decode_task_answer(response: Any, payload: Mapping[str, Any]) -> dict[str, Any]:
    """Decode an SDK ``choices`` or ``answers`` bucket; reject missing/illegal advice."""
    contract = build_task_question(payload)
    answer = None
    for name in ("choices", "answers"):
        bucket = _field(response, name)
        if isinstance(bucket, Mapping) and QUESTION_ID in bucket:
            answer = bucket[QUESTION_ID]
            break
    if answer is None:
        raise TaskContractError(f"response: missing Choice answer {QUESTION_ID!r}")
    choice = _field(answer, "choice")
    if not isinstance(choice, str) or choice not in contract["actions"]:
        raise TaskContractError(f"response: invalid Choice option {choice!r}")
    action = contract["actions"][choice]
    return {"action_code": choice, **action, "target": action["target_player_id"]}


def apply_task_action(
    decoded: Mapping[str, Any], current_player: str | None,
    alive_players: Sequence[str] | set[str], last_switch_tick: int | None,
    tick: int, min_dwell_ticks: int = 128,
) -> dict[str, Any]:
    """Apply ordinary dwell or mandatory recovery, preserving raw model advice.

    Recovery picks a still-alive suggested target, otherwise the first alive
    player in caller order. No live player raises an explicit validation error. This is an
    explicit execution fallback, never an invented model choice.
    """
    now = _tick(tick, "tick")
    dwell = _tick(min_dwell_ticks, "min_dwell_ticks")
    if last_switch_tick is not None and _tick(last_switch_tick, "last_switch_tick") > now:
        raise TaskContractError("last_switch_tick: future switch history")
    if isinstance(alive_players, (str, bytes)):
        raise TaskContractError("alive_players: expected player identifiers")
    alive = list(dict.fromkeys(sorted(alive_players) if isinstance(alive_players, set) else alive_players))
    for pid in alive:
        _identifier(pid, "alive_players")
    kind = decoded.get("kind")
    if kind not in {"task", "keep", "abstain"}:
        raise TaskContractError("decoded: unknown action kind")
    desired = decoded.get("target_player_id")
    if kind == "task":
        _identifier(desired, "decoded.target_player_id")
    elif kind == "keep" and desired != current_player:
        raise TaskContractError("decoded KEEP target does not match execution current player")
    elif kind == "abstain" and desired is not None:
        raise TaskContractError("decoded ABSTAIN cannot name a target")
    if not alive:
        raise TaskContractError("execution: no alive target for legal camera recovery")
    target, reason = current_player, "keep_current"
    if current_player not in alive:
        target = desired if desired in alive else (alive[0] if alive else None)
        reason = "invalid_current_recovery" if target is not None else "no_alive_target"
    elif kind == "abstain":
        reason = "model_abstained"
    elif desired not in alive:
        reason = "suggested_target_unavailable"
    elif desired == current_player:
        reason = "same_player_task" if kind == "task" else "keep_current"
    elif last_switch_tick is not None and now - last_switch_tick < dwell:
        reason = "minimum_dwell"
    else:
        target, reason = desired, "task_selected"
    action = "NO_TARGET" if target is None else ("KEEP" if target == current_player else "SWITCH")
    return {
        "suggested_action": copy.deepcopy(dict(decoded)), "final_action": action,
        "target_player_id": target, "guard_reason": reason,
        "last_switch_tick": now if action == "SWITCH" else last_switch_tick,
        "task_id": decoded.get("task_id") if kind == "task" and desired == target else None,
    }
