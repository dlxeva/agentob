"""Evaluation Contract v1 的不变式测试。

契约：`docs/evaluation-contract-v1.md` §2 / §4。
实现：`tools/judge/event_window.py`。

**这些测试是契约的一部分，不是可选项** —— 四态分类如果破坏了任一不变式，
所有"提前量"数字都会失去含义。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "judge"))

from event_window import (  # noqa: E402
    STATES,
    KillEvent,
    classify_state,
    fixed_timepoint_hits,
    pov_at,
)

S = 10_000          # event_start_tick
D = 10_192          # death_tick（event_start 之后 3 秒）


def timeline(segments: list[tuple[int, str]]) -> tuple[dict[int, str], list[int]]:
    """segments = [(tick, pov), ...]，按 tick 升序；相机保持到下一条。"""
    pov = dict(segments)
    return pov, sorted(pov)


def ev() -> KillEvent:
    return KillEvent(tick=D, killer="K", victim="V", event_start_tick=S, start_source="weapon_fire")


# ---------------------------------------------------------------- 不变式 1

def test_invariant_1_positive_lead_iff_predict_or_pass_by():
    """`lead_time > 0` ⇔ `state ∈ {predict, pass_by}`。"""
    # 注意：窗口起点 = peak − 384 = 9808。所以"进入/离开"必须发生在 9808 之后
    # 才观测得到；9808 之前发生的事只能看到其**结果**（窗口起点的 POV）。
    cases = [
        # 早就到了，且留到死亡 → predict
        [(9700, "K")],
        # 窗口内离开且没回来 → pass_by
        [(9700, "K"), (9900, "X")],
        # event_start 之后才到 → react
        [(9700, "X"), (10100, "K")],
        # 从没到 → miss
        [(9700, "X")],
    ]
    for segs in cases:
        pov, ticks = timeline(segs)
        st = classify_state(ev(), pov, ticks)
        positive = st["lead_time"] is not None and st["lead_time"] > 0
        in_pair = st["state"] in ("predict", "pass_by")
        assert positive == in_pair, f"{segs} → {st}"


# ---------------------------------------------------------------- 不变式 2

def test_invariant_2_react_never_has_positive_lead():
    """`react` ⇒ `lead_time <= 0`。**这是旧口径最大的漏洞**：交火开始后才反应，
    旧 `cover_pre` 会把它记成"提前"。"""
    pov, ticks = timeline([(9700, "X"), (S + 50, "K")])
    st = classify_state(ev(), pov, ticks)
    assert st["state"] == "react"
    assert st["lead_time"] is not None and st["lead_time"] <= 0
    assert st["event_started_before_enter"] is True


def test_t0_arrival_is_react_not_predict():
    """契约 §3：**T0 当刻切过去不算提前。**"""
    pov, ticks = timeline([(9700, "X"), (S, "K")])
    st = classify_state(ev(), pov, ticks)
    assert st["state"] == "react", f"在 event_start 当刻进入应判 react，实得 {st['state']}"
    assert st["lead_time"] == 0


# ---------------------------------------------------------------- 不变式 3

def test_invariant_3_predict_vs_pass_by_differ_only_in_stayed():
    """两者都满足 `lead_time > 0`，唯一区别是 `stayed_through_event`。"""
    pov_p, t_p = timeline([(9700, "K")])                    # 留到死亡
    pov_b, t_b = timeline([(9700, "K"), (9900, "X")])       # 窗口内提前离开
    a = classify_state(ev(), pov_p, t_p)
    b = classify_state(ev(), pov_b, t_b)
    assert a["state"] == "predict" and b["state"] == "pass_by"
    assert a["lead_time"] > 0 and b["lead_time"] > 0
    assert a["stayed_through_event"] is True and b["stayed_through_event"] is False
    # 除 stayed 与派生字段外，判定依据相同
    assert a["first_enter_tick"] == b["first_enter_tick"]


# ---------------------------------------------------------------- 不变式 4

def test_invariant_4_states_are_exhaustive_and_mutually_exclusive():
    """四态互斥穷尽：每条事件恰好落入一个态。"""
    for segs, expect in [
        ([(9700, "K")], "predict"),
        ([(9700, "K"), (9900, "X")], "pass_by"),
        ([(9700, "X"), (S + 50, "K")], "react"),
        ([(9700, "X")], "miss"),
    ]:
        pov, ticks = timeline(segs)
        st = classify_state(ev(), pov, ticks)
        assert st["state"] == expect
        assert st["state"] in STATES
        # 每个态恰好被一个布尔列命中（由 eval_v1 展开；这里直接校验取值域）
        assert sum(st["state"] == s for s in STATES) == 1


def test_multikill_same_tick_is_a_valid_case():
    """同一 tick 两个人同时死 —— 事件键必须能区分。
    （这个 case 曾让 paired_stats 的主键撞键，是真实数据里存在的。）"""
    a = KillEvent(tick=D, killer="K1", victim="V1", event_start_tick=S, start_source="weapon_fire")
    b = KillEvent(tick=D, killer="K2", victim="V2", event_start_tick=S, start_source="weapon_fire")
    assert a.tick == b.tick
    assert a.party != b.party
    # 事件键必须含 victim，否则撞键
    assert f"{a.tick}:{a.victim}" != f"{b.tick}:{b.victim}"


# ---------------------------------------------------------------- 边界纪律

def test_fail_closed_outside_coverage():
    """契约 §4：事件落在决策覆盖范围外 → `in_coverage=False`（调用方必须排除）。"""
    pov, ticks = timeline([(10000, "K")])       # 覆盖只到 10000
    st = classify_state(ev(), pov, ticks)
    assert st["in_coverage"] is False, "覆盖范围外的事件必须被标记，不能沿用最后 POV"


def test_pov_set_before_window_is_counted():
    """**实现踩过的坑**：POV 是阶跃函数，相机若在窗口开始前就设好了、
    窗口内没有新决策，仍必须算作"在场"。否则会被误判成 miss。"""
    pov, ticks = timeline([(9000, "K")])   # 远早于窗口起点 9808，之后没有新决策
    st = classify_state(ev(), pov, ticks)
    assert st["state"] == "predict", f"应为 predict，实得 {st['state']}"
    assert st["first_enter_tick"] == 9808, "应取窗口起点（那时生效的 POV 就是 K）"
    assert st["lead_time_capped"] is True, "应标记 lead_time 被窗口上限截断"


def test_fixed_timepoints_are_relative_to_event_start():
    """契约 §3：固定时点相对 `event_start_tick`，不是 death_tick。"""
    # event_start = 10000，进入点 9900：晚于 T-3s(9808)，早于 event_start
    pov, ticks = timeline([(9000, "X"), (9900, "K")])
    tp = fixed_timepoint_hits(ev(), pov, ticks, (3.0, 2.0, 1.0, 0.0))
    assert tp[3.0] is False, "T-3s = 9808 在进入(9900)之前 → False"
    assert tp[2.0] is False, "T-2s = 9872 在进入之前 → False"
    assert tp[1.0] is True,  "T-1s = 9936 在进入之后 → True"
    assert tp[0.0] is True
