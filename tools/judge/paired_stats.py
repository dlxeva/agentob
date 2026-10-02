#!/usr/bin/env python3
"""Evaluation Contract v1 §5 —— 可复现的配对统计。

> **契约要求：任何出现在报告里的数字，必须能由仓库内的一条命令重算。**

本工具取代"主脚本导出 CSV → 临时 notebook / 终端手算 → 写进文档"的链路
（本轮 `per-kill-verdict-v0.md` 的 `t=−8.13`、Bonferroni 阈值正是这样来的，事后无法复现）。

## 一次输出

| 输出 | 说明 |
|---|---|
| 各臂的率 + **按场次聚类的稳健 SE** + **DEFF** | cluster = 场次 |
| **配对差** + 配对 SE + `t` | 同场同事件配对 |
| **McNemar**：`+` / `−` 计数 + `χ²` + `p` | 报告翻转计数，不只报净值 |
| **多重比较阈值自动计算** | `family = (臂数−1) × 指标数`，阈值由 `α/family` 反推，**不手写** |
| 事件级原始 CSV | 供抽查；**结论不从它手算** |

## 用法

    paired_stats.py --csv per-kill-arms-v1.csv --ref orig \
        --metrics state_predict,state_react,state_miss --alpha 0.05
"""
from __future__ import annotations

import argparse
import math
import sys
from pathlib import Path
from statistics import NormalDist

import pandas as pd


def cluster_robust_mean(flags: pd.Series, groups: pd.Series) -> tuple[float, float, float]:
    """均值 + 按 group 聚类的稳健 SE + DEFF。"""
    x = flags.astype(float)
    n = len(x)
    if n == 0:
        return float("nan"), float("nan"), float("nan")
    p = float(x.mean())
    g = groups.nunique()
    if g < 2:
        se = math.sqrt(max(p * (1 - p), 1e-12) / n)
        return p, se, float("nan")
    tmp = pd.DataFrame({"g": groups.values, "x": x.values})
    s = sum((v["x"].sum() - p * len(v)) ** 2 for _, v in tmp.groupby("g"))
    var = (g / (g - 1)) * s / (n ** 2)
    se = math.sqrt(max(var, 0.0))
    srs = p * (1 - p) / n
    deff = (var / srs) if srs > 0 else float("nan")
    return p, se, deff


def paired_cluster(
    ref: pd.Series, arm: pd.Series, groups: pd.Series
) -> tuple[float, float, float, int, int]:
    """配对差 + 按场次聚类的配对 SE + t + McNemar 的 (−>+) / (+>−) 计数。"""
    d = arm.astype(float) - ref.astype(float)
    n = len(d)
    diff = float(d.mean())
    g = groups.nunique()
    if g < 2:
        se = math.sqrt(max(d.var(ddof=1), 1e-12) / n)
    else:
        tmp = pd.DataFrame({"g": groups.values, "d": d.values})
        s = sum((v["d"].sum() - diff * len(v)) ** 2 for _, v in tmp.groupby("g"))
        se = math.sqrt(max((g / (g - 1)) * s / (n ** 2), 0.0))
    t = (diff / se) if se > 0 else float("nan")
    gain = int(((ref == 0) & (arm == 1)).sum())    # 只 arm 命中
    loss = int(((ref == 1) & (arm == 0)).sum())    # 只 ref 命中
    return diff, se, t, gain, loss


def mcnemar(gain: int, loss: int) -> tuple[float, float]:
    """McNemar（连续性校正）→ χ², p（1 自由度）。"""
    b, c = gain, loss
    if b + c == 0:
        return 0.0, 1.0
    chi2 = (abs(b - c) - 1) ** 2 / (b + c)
    chi2 = max(chi2, 0.0)
    p = math.erfc(math.sqrt(chi2 / 2.0))  # χ²(1) 的生存函数
    return chi2, min(max(p, 0.0), 1.0)


def bonferroni_t(family: int, alpha: float) -> float:
    """双侧 Bonferroni 阈值：由 α/family 反推，不手写。"""
    if family < 1:
        return float("nan")
    return NormalDist().inv_cdf(1.0 - alpha / (2.0 * family))


def main() -> int:
    ap = argparse.ArgumentParser(description="Evaluation Contract v1 §5 配对统计")
    ap.add_argument("--csv", type=Path, required=True, help="逐事件 × 逐臂的长表")
    ap.add_argument("--ref", required=True, help="参照臂名")
    ap.add_argument("--arms", default=None, help="逗号分隔；默认取 CSV 中全部臂")
    ap.add_argument("--metrics", required=True, help="逗号分隔的布尔列名")
    ap.add_argument("--alpha", type=float, default=0.05)
    ap.add_argument("--out", type=Path, default=None, help="输出 JSON 路径")
    args = ap.parse_args()

    df = pd.read_csv(args.csv)
    for col in ("event_id", "match", "arm"):
        if col not in df.columns:
            print(f"CSV 缺少必需列 {col!r}", file=sys.stderr)
            return 2

    metrics = [m.strip() for m in args.metrics.split(",") if m.strip()]
    arms = ([a.strip() for a in args.arms.split(",") if a.strip()]
            if args.arms else sorted(df["arm"].unique()))
    ref = args.ref
    if ref not in arms:
        arms = [ref] + arms
    others = [a for a in arms if a != ref]

    # 只保留同场同事件在两臂都存在的配对
    piv: dict[str, pd.DataFrame] = {}
    for arm in arms:
        piv[arm] = (df[df["arm"] == arm]
                    .set_index("event_id")
                    .sort_index())

    family = len(others) * len(metrics)
    tcrit = bonferroni_t(family, args.alpha)

    print("=" * 78)
    print(f"Evaluation Contract v1 §5 —— 配对统计")
    print(f"  参照臂 = {ref}   对比臂 = {others}")
    print(f"  指标 = {metrics}   场次 = {df['match'].nunique()}   α = {args.alpha}")
    print(f"  **比较族 family = {len(others)} 臂 × {len(metrics)} 指标 = {family}**")
    print(f"  **Bonferroni 阈值 |t| > {tcrit:.3f}**（自动计算，非手写）")
    print("=" * 78)

    result: dict = {"ref": ref, "arms": arms, "metrics": metrics, "alpha": args.alpha,
                    "family": family, "t_critical": round(tcrit, 4), "tables": {}}

    for metric in metrics:
        print(f"\n### {metric}\n")
        print(f"{'臂':<12}{'率':>9}{'聚类SE':>9}{'DEFF':>7}"
              f"{'配对差':>10}{'配对SE':>9}{'t':>8}  {'+':>5}{'−':>5}{'χ²':>7}{'p':>8}  判定")
        table = {}
        for arm in arms:
            # 对齐到 ref 的事件集合
            common = piv[ref].index.intersection(piv[arm].index)
            r = piv[ref].loc[common, metric]
            a = piv[arm].loc[common, metric]
            groups = piv[ref].loc[common, "match"]

            p, se, deff = cluster_robust_mean(a, groups)
            if arm == ref:
                print(f"{arm:<12}{p*100:>8.2f}%{se*100:>8.2f}pp"
                      f"{(f'{deff:.2f}' if deff == deff else '—'):>7}"
                      f"{'—':>10}{'—':>9}{'—':>8}  {'—':>5}{'—':>5}{'—':>7}{'—':>8}  参照")
                table[arm] = {"rate": round(p, 6), "se": round(se, 6),
                              "deff": (round(deff, 4) if deff == deff else None),
                              "n": int(len(common))}
                continue

            diff, pse, t, gain, loss = paired_cluster(r, a, groups)
            chi2, pval = mcnemar(gain, loss)
            verdict = "过校正阈值" if abs(t) > tcrit else ("仅过 1.96" if abs(t) > 1.96 else "不显著")
            print(f"{arm:<12}{p*100:>8.2f}%{se*100:>8.2f}pp"
                  f"{(f'{deff:.2f}' if deff == deff else '—'):>7}"
                  f"{diff*100:>+9.2f}pp{pse*100:>8.2f}pp{t:>8.2f}"
                  f"{gain:>5}{loss:>5}{chi2:>7.2f}{pval:>8.4f}  {verdict}")
            table[arm] = {"rate": round(p, 6), "cluster_se": round(se, 6),
                          "deff": (round(deff, 4) if deff == deff else None),
                          "paired_diff": round(diff, 6), "paired_se": round(pse, 6),
                          "t": round(t, 4), "mcnemar_gain": gain, "mcnemar_loss": loss,
                          "chi2": round(chi2, 4), "p": round(pval, 6),
                          "n": int(len(common)), "verdict": verdict}
        result["tables"][metric] = table

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        import json
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n写出 {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
