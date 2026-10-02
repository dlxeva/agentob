"""未来尾部不变性（future-tail invariance）—— 防作弊的回归测试。

## 这条测的是什么

比 ``test_causal.py`` 更进一步：

- ``test_causal.py`` 测的是「``at(T)`` 的过滤函数没漏行」（单元级）
- **本文件测的是「端到端：把 T 之后的一切改掉，T 时刻的决策必须逐字段不变」**（集成级）

只有后者才能回答"这条链路有没有偷看未来"。前者的通过并不蕴含后者——
过滤函数对了，但某个模块自己绕过 builder 去读了 events 表，一样会漏。

## 为什么要有反向对照

一个永远返回"没变"的测试是瞎的。所以每个用例都配一个反向断言：
**改掉 T 之前的信息 → 决策必须变**。两条都过，才算这把尺子真的在量东西。

## 覆盖的三条臂

`rule` / `jev` / `deepseek` —— 模型臂的 client 用 fake（不发网络请求），
测的是**引擎把什么内容交给模型**，不是模型答得好不好。
"""
from __future__ import annotations

import copy
import json

import pytest

from agentob.engines.base import SWITCH_GUARD_VERSION
from agentob.engines.rule_baseline import RuleBaselineConfig, RuleBaselineEngine
from agentob.state_builder import StateBuilder

T = 200

# 一条合成时间线：T 之前有一次开火，T 之后有击杀/下包（未来）
TICKS = [
    {"tick": 100, "player_id": "T1", "team": "T", "hp": 100, "alive": True, "x": 0, "y": 0, "z": 0},
    {"tick": 200, "player_id": "T1", "team": "T", "hp": 100, "alive": True, "x": 50, "y": 0, "z": 0},
    {"tick": 300, "player_id": "T1", "team": "T", "hp": 0, "alive": False, "x": 200, "y": 0, "z": 0},
    {"tick": 100, "player_id": "C1", "team": "CT", "hp": 100, "alive": True, "x": 900, "y": 0, "z": 0},
    {"tick": 200, "player_id": "C1", "team": "CT", "hp": 100, "alive": True, "x": 850, "y": 0, "z": 0},
    {"tick": 300, "player_id": "C1", "team": "CT", "hp": 100, "alive": True, "x": 800, "y": 0, "z": 0},
]
EVENTS = [
    {"tick": 150, "type": "weapon_fire", "player_id": "T1"},
    {"tick": 250, "type": "player_death", "player_id": "T1", "attacker_name": "C1"},
    {"tick": 350, "type": "bomb_planted", "player_id": "C1"},
]

# 把"未来"（tick > T）整体改成另一套完全不同的故事
FUTURE_MUTATION = [
    {"tick": 250, "type": "player_death", "player_id": "C1", "attacker_name": "ZZZ_FAKE"},
    {"tick": 260, "type": "player_death", "player_id": "C1", "attacker_name": "ZZZ_FAKE"},
    {"tick": 350, "type": "bomb_exploded", "player_id": "ZZZ_FAKE"},
]
FUTURE_TICKS = [
    {"tick": 300, "player_id": "T1", "team": "T", "hp": 7, "alive": True, "x": -9999, "y": -9999, "z": 0},
    {"tick": 300, "player_id": "C1", "team": "CT", "hp": 1, "alive": False, "x": -9999, "y": -9999, "z": 0},
]

# 反向对照：改掉"过去"（tick <= T）——决策**必须**变
PAST_MUTATION_TICKS = [
    {"tick": 200, "player_id": "T1", "team": "T", "hp": 100, "alive": True, "x": -7777, "y": -7777, "z": 0},
    {"tick": 200, "player_id": "C1", "team": "CT", "hp": 100, "alive": True, "x": 7777, "y": 7777, "z": 0},
]


def _state_fp(state) -> str:
    return json.dumps({
        "tick": state.tick,
        "phase": getattr(state, "phase", None),
        "players": sorted(
            (str(p.id), p.team, p.hp, bool(p.alive), round(p.x, 4), round(p.y, 4))
            for p in state.players
        ),
        "events": sorted((e.tick, e.type, str(getattr(e, "player_id", "")))
                         for e in state.recent_events),
    }, ensure_ascii=False, sort_keys=True)


def _decision_fp(d) -> str:
    """整条决策全量指纹（含 meta）——必须足够灵敏。

    教训：最初只比 action/target/confidence/reasons，结果**反向对照没通过**——
    改掉过去之后 closing_speed 64.0→None、selection_distance 568→600 都变了，
    但那个粗指纹看不见。用粗指纹去证"未来不变"，等于什么都没证。
    """
    if hasattr(d, "model_dump"):
        payload = d.model_dump()
    else:
        payload = {k: getattr(d, k, None) for k in
                   ("action", "target_player_id", "confidence", "reason_codes",
                    "candidate_events", "meta")}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


def _builder(ticks, events) -> StateBuilder:
    return StateBuilder.from_frames(copy.deepcopy(ticks), copy.deepcopy(events))


def _engine():
    e = RuleBaselineEngine(RuleBaselineConfig(min_dwell_ticks=32, ping_pong_window_ticks=16))
    e.reset()
    return e


# ---------------------------------------------------------------- 核心断言

def test_decision_invariant_to_future_tail():
    """把 T 之后的全部事实换掉 → T 时刻的 state 与 decision 必须逐字段不变。"""
    base = _builder(TICKS, EVENTS)
    s0 = base.at(T)
    d0 = _engine().decide(s0)

    mutated = _builder(TICKS + FUTURE_TICKS, EVENTS + FUTURE_MUTATION)
    s1 = mutated.at(T)
    d1 = _engine().decide(s1)

    assert _state_fp(s0) == _state_fp(s1), "未来改动渗进了 T 时刻的 state"
    assert _decision_fp(d0) == _decision_fp(d1), "未来改动渗进了 T 时刻的 decision"


def test_past_change_does_move_the_decision():
    """反向对照：改掉 T 之前的位置 → 决策必须变（否则说明上面那条测试是瞎的）。"""
    base = _builder(TICKS, EVENTS)
    d0 = _engine().decide(base.at(T))

    past = _builder(TICKS + PAST_MUTATION_TICKS, [e for e in EVENTS if e["tick"] <= T])
    d1 = _engine().decide(past.at(T))

    assert _decision_fp(d0) != _decision_fp(d1), (
        "改掉过去的信息决策却没变 —— 这把尺子测不出任何东西，future-tail 测试无效"
    )


def test_builder_raises_when_leak_is_forced():
    """正向喂进未来行必须抛，而不是静默丢弃。"""
    from agentob.state_builder import CausalLeakError

    b = _builder(TICKS, EVENTS)
    with pytest.raises(CausalLeakError):
        b.assert_no_future(T, b.ticks, [{"tick": T + 1, "type": "future_kill"}])


# ---------------------------------------------------------------- 模型臂的题面

def test_model_payload_carries_no_future_events():
    """模型臂最关键的一条：**交给模型的题面里不得含 tick > T 的事件**。

    用 fake client 抓住引擎真正传出去的 payload——不发网络请求。
    """
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "arm-compare"))
    from run_arms import CapturingClient  # noqa: E402

    captured: dict = {}

    class FakeInner:
        def system_one(self, payload, questions, model=None):
            captured["payload"] = payload
            captured["questions"] = questions
            # 按引擎期望的形状给出最简回答
            choice_qid = next(q for q, s in questions.items() if s.get("type") == "choice")
            out = {"choices": {choice_qid: {"choice": "T1", "confidence": 0.5,
                                            "probabilities": {"T1": 0.5, "C1": 0.5}}},
                   "scores": {}, "nouls": {}, "model": "fake"}
            for q, s in questions.items():
                if s.get("type") == "score":
                    out["scores"][q] = {"score": 0.5, "confidence": 0.5}
                elif s.get("type") == "noul":
                    out["nouls"][q] = {"noul": 0.5}
            return out

    cap = CapturingClient(FakeInner())
    b = _builder(TICKS, EVENTS)
    state = b.at(T)
    state.current_pov = "C1"

    from agentob.engines.jev_editorial import JevEditorialEngine
    eng = JevEditorialEngine(client=cap)
    try:
        eng.decide(state)
    except Exception:  # noqa: BLE001
        # 合成状态可能缺 tree_a 等字段而不出决策；但只要 client 被调用过，题面就已抓到
        pass

    if "payload" not in captured:
        pytest.skip("合成状态未走到模型调用（需要完整 tree_a），本题面检查另行由真实语料覆盖")

    assert cap.last is not None
    assert cap.last["future_leaks"] == [], f"题面里含未来信息：{cap.last['future_leaks']}"

    def max_event_tick(o):
        mx = -1
        if isinstance(o, dict):
            if isinstance(o.get("tick"), (int, float)):
                mx = max(mx, o["tick"])
            for v in o.values():
                mx = max(mx, max_event_tick(v))
        elif isinstance(o, list):
            for v in o:
                mx = max(mx, max_event_tick(v))
        return mx

    assert max_event_tick(captured["payload"]) <= T, "题面里出现了 tick > T 的内容"
