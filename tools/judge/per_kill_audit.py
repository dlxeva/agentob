#!/usr/bin/env python3
"""逐击杀判决口径 —— 把评估单元从「回合」拆细到「击杀」。

## 为什么要拆

在此之前我们的口径是：
  - 留出集判决：**每回合一个二值**（463 个单元）
  - R1-R6 研究：**每场首杀一个事件**（22 个单元）

而 liquid-nrg 一场就有 **146 次击杀**，全 51 场约 **7,400 次**。
按首杀算等于把 99% 的信息扔掉了。

更关键的是：**每次击杀都是一个"镜头该不该在场"的机械可判事件** ——
killer 与 victim 的名字、tick 都在数据里，不需要任何人类主观判断。
（人类导播读数只在"与人对照"时才需要，不是这个口径的前提。）

## 为什么不能只看名义样本量

同一回合的击杀高度相关（一个崩盘的回合往往一边连着死好几个人），
回合又嵌套在场次里。所以：

    名义 n = 7,400    但有效 n 远小于此

本工具一律用**按场次聚类的稳健标准误**（cluster-robust SE，cluster = 场次）：

    SE = sqrt( G/(G-1) * Σ_g n_g (p_g - p)^2 ) / n

G = 场次数。这样"拆细"带来的额外单元不会被当成独立信息滥用。
同时输出 DEFF 供判断：DEFF 大说明单元间相关性高，名义样本量的增益是虚的。

## 三个指标（全部机械可算）

1. `cover_t0`    —— 击杀发生那一刻，镜头是否在 killer 或 victim 上
2. `cover_pre`   —— 击杀前 W tick 内，镜头是否曾覆盖参与者（提前量）
3. `arrive`      —— 击杀后镜头多久才落到参与者上（截尾 W tick；未到达记截尾）
4. `any_in_win`  —— 整个 [T-W, T+W] 窗口内是否覆盖过（最宽松）

## 用法

    per_kill_audit.py --corpus /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
        --arms rule=auto

    per_kill_audit.py --one data/derived/liquid-vs-nrg-m2-mirage \
        --arms clean=arms-clean, dirty=arms-3way
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import pandas as pd


def load_pov_timeline(decisions_path: Path) -> tuple[dict[int, str], list[int]]:
    """把逐 tick 决策压成 POV 阶跃函数：{tick: 该 tick 起生效的 POV}。"""
    rows = []
    for line in decisions_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if "error" in r:
            continue
        rows.append((int(r["tick"]), r.get("target_player_id")))
    rows.sort()
    pov: dict[int, str] = {}
    ticks: list[int] = []
    for t, p in rows:
        pov[t] = p
        ticks.append(t)
    return pov, ticks


def pov_at(pov: dict[int, str], ticks: list[int], t: int) -> str | None:
    """t 时刻的 POV = 最近一个 <= t 的决策（相机保持到下一条决策）。"""
    import bisect
    i = bisect.bisect_right(ticks, t) - 1
    if i < 0:
        return None
    return pov[ticks[i]]


def load_kills(derived: Path) -> pd.DataFrame:
    """击杀事件：tick + killer + victim。"""
    ev = pd.read_parquet(derived / "events.parquet")
    name_col = "event_name" if "event_name" in ev.columns else "type"
    k = ev[ev[name_col].astype(str).str.contains("player_death", case=False, na=False)].copy()
    if k.empty or "attacker_name" not in k.columns:
        return pd.DataFrame(columns=["tick", "killer", "victim"])
    k = k.rename(columns={"attacker_name": "killer", "user_name": "victim"})
    k = k[["tick", "killer", "victim"]].dropna()
    return k.sort_values("tick").reset_index(drop=True)


def audit_match(derived: Path, arms: dict[str, Path], window: int, stride: int) -> tuple[list[dict], dict]:
    """逐击杀审计。**只统计决策覆盖范围内的击杀** —— 覆盖范围外的击杀用的是陈旧 POV，
    算进去会污染结果（这个 bug 第一版就有：全场 146 击杀被全算进去，而决策只覆盖 R1-R6）。"""
    kills_all = load_kills(derived)
    out: list[dict] = []
    stats: dict = {"kills_total": int(len(kills_all)), "per_arm": {}}
    for arm, dpath in arms.items():
        if not dpath.exists():
            continue
        pov, ticks = load_pov_timeline(dpath)
        if not ticks:
            continue
        lo, hi = ticks[0], ticks[-1]
        kills = kills_all[(kills_all["tick"] >= lo) & (kills_all["tick"] <= hi)]
        n_out = len(kills_all) - len(kills)
        stats["per_arm"][arm] = {
            "coverage": [int(lo), int(hi)],
            "kills_in_coverage": int(len(kills)),
            "kills_excluded": int(n_out),
        }
        for _, row in kills.iterrows():
            t = int(row["tick"])
            party = {str(row["killer"]), str(row["victim"])}
            seq = [(t + d, d) for d in range(-window, window + 1)]
            seq = [(tt, d) for tt, d in seq if tt >= lo]
            hits = {d: (pov_at(pov, ticks, tt) in party) for tt, d in seq}
            post = sorted(d for d, h in hits.items() if d >= 0 and h)
            # 后窗口是否被覆盖边界截断（截断就不能当"从未到达"）
            truncated = (t + window) > hi
            out.append({
                "match": derived.name,
                "arm": arm,
                "tick": t,
                "cover_t0": bool(hits.get(0, False)),
                "cover_pre": bool(any(h for d, h in hits.items() if d < 0)),
                "any_in_win": bool(any(hits.values())),
                "arrive": (float(min(post)) if post else float("nan")),
                "arrive_censored": (not bool(post)) and (not truncated),
                "arrive_truncated": bool(truncated),
            })
    return out, stats


def cluster_robust(p: float, rows: pd.DataFrame, value_col: str, group_col: str = "match") -> tuple[float, float]:
    """按 group 聚类的稳健标准误（比例的线性化版本）。"""
    if not len(rows):
        return float("nan"), float("nan")
    n = len(rows)
    groups = rows.groupby(group_col)[value_col]
    g = groups.ngroups
    if g < 2:
        # 单场次：退化为二项标准误（并在输出里标注不可聚类）
        return math.sqrt(max(p * (1 - p), 1e-12) / n), 1.0
    # 线性化：对每个 cluster 求 sum(x_i - p)，平方后求和
    s = 0.0
    for _, vals in groups:
        s += (vals.sum() - p * len(vals)) ** 2
    var = (g / (g - 1)) * s / (n ** 2)
    se = math.sqrt(max(var, 0.0))
    # 设计效应：聚类方差 / 简单随机抽样方差
    srs = p * (1 - p) / n
    deff = (var / srs) if srs > 0 else float("nan")
    return se, deff


def report(rows_df: pd.DataFrame) -> dict:
    out: dict = {"units": len(rows_df), "matches": rows_df["match"].nunique()}
    for metric in ("cover_t0", "cover_pre", "any_in_win"):
        out[metric] = {}
        for arm, sub in rows_df.groupby("arm"):
            v = sub[metric].astype(float)
            p = v.mean()
            se, deff = cluster_robust(p, sub.assign(_v=v), "_v")
            out[metric][arm] = {"p": round(float(p), 4), "se": round(float(se), 4),
                                "deff": round(float(deff), 2) if deff == deff else None,
                                "n": int(len(sub))}
    out["arrive"] = {}
    for arm, sub in rows_df.groupby("arm"):
        # 只统计「后窗口完整且确实到达」的击杀：
        #  - truncated（后窗口被覆盖边界截断）→ 不能算"从未到达"
        #  - censored（窗口完整但从没到）→ 计入"未到达率"，不进均值
        comp = sub[~sub["arrive_truncated"]]
        arrived = comp[comp["arrive"].notna()]
        n_comp = int(len(comp))
        n_never = int((~comp["arrive"].notna()).sum())
        out["arrive"][arm] = {
            "mean_ticks": round(float(arrived["arrive"].mean()), 1) if len(arrived) else None,
            "median_ticks": round(float(arrived["arrive"].median()), 1) if len(arrived) else None,
            "never_arrived_rate": round(n_never / n_comp, 4) if n_comp else None,
            "n_complete_window": n_comp,
            "n_truncated_excluded": int(sub["arrive_truncated"].sum()),
            "n": int(len(sub)),
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="逐击杀判决口径（聚类稳健 SE）")
    ap.add_argument("--corpus", type=Path, default=None, help="derived-v2 目录（含多个场次）")
    ap.add_argument("--one", type=Path, default=None, help="单场次目录")
    ap.add_argument("--arms", default="rule=auto",
                    help="臂定义：name=auto（用该目录下 decisions_<name>.jsonl）"
                         " 或 name=<输出子目录>  多个用逗号分隔")
    ap.add_argument("--window", type=int, default=192, help="窗口半径（tick），默认 192 = 3 秒")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args()

    # 解析臂定义：支持三种写法
    #   name                       → <场次>/decisions_<name>.jsonl
    #   name=auto                  → 同上
    #   name=dir                   → <场次>/dir/decisions_<name>.jsonl
    #   name=dir:arm               → <场次>/dir/decisions_<arm>.jsonl   （标签与文件名解耦）
    #   name=path/x.jsonl          → 直接指定文件
    arm_spec: list[tuple[str, str, str | None]] = []
    for part in args.arms.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" not in part:
            arm_spec.append((part, "auto", None))
            continue
        label, val = (x.strip() for x in part.split("=", 1))
        if val.endswith(".jsonl"):
            arm_spec.append((label, "file", val))
        elif ":" in val:
            sub, real = (x.strip() for x in val.split(":", 1))
            arm_spec.append((label, "sub", f"{sub}:{real}"))
        elif val == "auto":
            arm_spec.append((label, "auto", None))
        else:
            arm_spec.append((label, "dir", val))

    # 收集场次
    if args.corpus:
        matches = sorted(d for d in args.corpus.iterdir()
                         if d.is_dir() and (d / "ticks.parquet").exists())
    elif args.one:
        matches = [args.one]
    else:
        print("需要 --corpus 或 --one", file=sys.stderr)
        return 2

    all_rows: list[dict] = []
    skipped: list[str] = []
    coverage_stats: dict = {}
    for d in matches:
        arms: dict[str, Path] = {}
        for arm, mode, val in arm_spec:
            if mode == "file":
                cand = Path(str(val))
            elif mode == "sub":
                sub, real = str(val).split(":", 1)
                cand = d / sub / f"decisions_{real}.jsonl"
            elif mode == "dir":
                cand = d / str(val) / f"decisions_{arm}.jsonl"
            else:
                cand = d / f"decisions_{arm}.jsonl"
            if cand.exists():
                arms[arm] = cand
        if not arms:
            skipped.append(d.name)
            continue
        rows, stats = audit_match(d, arms, args.window, 0)
        all_rows.extend(rows)
        coverage_stats[d.name] = stats

    if not all_rows:
        print(f"没有任何场次含所需决策日志。已跳过 {len(skipped)} 场", file=sys.stderr)
        return 1

    df = pd.DataFrame(all_rows)
    res = report(df)
    res["window_ticks"] = args.window
    res["skipped_matches"] = len(skipped)

    print(json.dumps(res, ensure_ascii=False, indent=1))
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
        df.to_csv(args.out.with_suffix(".csv"), index=False, encoding="utf-8")
        print(f"\n写出 {args.out} 与 {args.out.with_suffix('.csv')}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
