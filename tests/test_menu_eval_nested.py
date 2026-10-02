"""菜单宽窄对照的正确性约束。

## 事故背景

`evaluate` 里 `menu_col` 既用来筛行、又当"能不能选"的掩码，一列干两件事：
行集变了 → `oracle_mean`（上限）和 `random_mean`（随机基线）跟着变 → **分母不同**，
于是「44.4% vs 71.3%」这两个百分比根本不可比。
见 docs/menu-recall-attribution-v0.md。

## 两条断言，注意它们的适用范围不同

1. **同一批行**（`row_col` 固定）：两臂的 `oracle_mean` / `random_mean` / `n` 必须**完全相同**。
   这是所有菜单对照成立的前提。

2. **oracle 臂单调**：oracle 拿 `y` 本身当分数，放宽可选集合 → `max y` 只能升。
   **模型臂没有这条性质** —— 它的分数是 `f(特征)`，放宽后多出来的高分玩家未必真好，
   `picked_mean` 可以合法下降。`GBDT 34.4% → 30.9%` 就是这么来的，
   那不是 bug，是「模型没在这个更宽的问题上训过」的直接证据（见计划 Step 5）。
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "oracle"))
from learned_value import evaluate  # noqa: E402


def _df():
    """2 场 × 2 时点 × 3 玩家。menu_known 全 True，in_menu_any ⊇ in_menu。

    真正的第一名 "c" 只在 in_menu_any 里 → 宽臂能挑到它、窄臂挑不到。
    """
    rows = []
    for m in ("m1", "m2"):
        for t in (100, 200):
            spec = [
                # player, y,   in_menu, in_menu_any, score
                ("a", 0.2, True,  True,  0.50),
                ("b", 0.3, True,  True,  0.40),
                ("c", 1.0, False, True,  0.90),   # 只有宽菜单能选到
            ]
            for p, y, im, ia, s in spec:
                rows.append({"match": m, "tick": t, "player": p, "y": y,
                             "oracle_top": 1.0, "has_signal": True,
                             "menu_known": True, "in_menu": im, "in_menu_any": ia,
                             "s": s, "is_distance_pick": False, "is_rule_pick": False})
    return pd.DataFrame(rows)


def _narrow(df):
    return evaluate(df, "s", "narrow", menu_col="in_menu", row_col="in_menu_any")


def _wide(df):
    return evaluate(df, "s", "wide", menu_col="in_menu_any", row_col="in_menu_any")


def test_arms_share_the_same_row_set():
    """两臂同一批行 → 分母（上限 / 随机）必须逐位相同，否则百分比不可比。"""
    df = _df()
    n_, w_ = _narrow(df), _wide(df)
    assert n_["n"] == w_["n"], f"时点数不同：{n_['n']} vs {w_['n']}"
    assert n_["oracle_mean"] == w_["oracle_mean"], (
        f"上限被行集换了：{n_['oracle_mean']} vs {w_['oracle_mean']} → 两个百分比不可比")
    assert n_["random_mean"] == w_["random_mean"], (
        f"随机基线被行集换了：{n_['random_mean']} vs {w_['random_mean']}")


def test_narrow_arm_cannot_pick_outside_its_mask():
    """窄臂只能在 in_menu 里挑 → 拿不到 y=1.0 的 c。"""
    assert _narrow(_df())["picked_mean"] == 0.2   # a 的 s 最高 → y=0.2


def test_wide_arm_reaches_the_player_only_it_may_pick():
    """宽臂能挑到 c。"""
    assert _wide(_df())["picked_mean"] == 1.0


def test_oracle_arm_is_monotone_under_widening():
    """oracle 拿 y 当分数 → 放宽可选集合，picked_mean 只能升。这是唯一有单调性的臂。"""
    df = _df()
    n_ = evaluate(df, "y", "oracle-narrow", menu_col="in_menu", row_col="in_menu_any")
    w_ = evaluate(df, "y", "oracle-wide", menu_col="in_menu_any", row_col="in_menu_any")
    assert n_["picked_mean"] == 0.3
    assert w_["picked_mean"] == 1.0
    assert w_["picked_mean"] >= n_["picked_mean"]
