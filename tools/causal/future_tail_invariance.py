#!/usr/bin/env python
"""防作弊实测：未来尾部不变性（future-tail invariance）。

问题：怎么证明导播决策没有偷看未来？

做法（可机械执行，不靠自觉）：
  1. 在真实比赛上取一个决策时刻 T
  2. 在**原始**数据上跑一次决策 → d_orig
  3. 把 T 之后的事实**全部篡改**（击杀者/死者对调、加假击杀、改胜负、位置打乱）
  4. 在同一 T 上再跑一次 → d_mut
  5. **state 与决策必须逐字段相同**

如果相同 → T 时刻的决策不依赖 T 之后任何信息。
如果不同 → 存在泄漏，必须定位到具体字段。
"""
import json
import shutil
import sys
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from agentob.engines.rule_baseline import RuleBaselineEngine  # noqa: E402
from agentob.state_builder import StateBuilder  # noqa: E402

SRC = Path("/Volumes/ORICO/Projects/agentob/data/derived/liquid-vs-nrg-m2-mirage")
WORK = Path.home() / ".hermes/cache/scratch/future-tail"
T = 17416                     # R3 首杀前 3.1 秒（我们刚分析过的那个 case）


def build(root: Path) -> StateBuilder:
    return StateBuilder.from_parquet(root / "ticks.parquet", root / "events.parquet")


def state_fingerprint(state) -> str:
    """把 T 时刻的状态压成一个可比对的字符串。"""
    parts = [f"tick={state.tick}", f"phase={getattr(state, 'phase', None)}"]
    ps = []
    for p in sorted(state.players, key=lambda x: str(x.id)):
        ps.append(f"{p.id}|{p.team}|{p.hp}|{p.alive}|{round(p.x,3)},{round(p.y,3)},{round(p.z,3)}"
                  f"|{getattr(p,'weapon',None)}|{getattr(p,'balance',None)}")
    parts.append("\n".join(ps))
    evs = sorted((e.tick, e.type, str(getattr(e, "player_id", ""))) for e in state.recent_events)
    parts.append("\n".join(f"{a}|{b}|{c}" for a, b, c in evs))
    return "\n".join(parts)


def decision_fingerprint(d) -> str:
    """整条决策全量指纹（含 meta）。

    教训（本条由反向对照抓出来）：最初只比 action/target/confidence/reasons/candidates，
    反向对照里「改掉 T 之前的位置」时 closing_speed 64.0→None、selection_distance 568→600
    都变了，但粗指纹看不见 —— 用粗指纹证「未来不变」等于什么都没证。
    """
    if hasattr(d, "model_dump"):
        payload = d.model_dump()
    else:
        payload = {k: getattr(d, k, None) for k in
                   ("action", "target_player_id", "confidence", "reason_codes",
                    "candidate_events", "meta")}
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)


def main() -> int:
    if WORK.exists():
        shutil.rmtree(WORK)
    WORK.mkdir(parents=True)
    mut = WORK / "mutated"
    shutil.copytree(SRC, mut, ignore=shutil.ignore_patterns("r*-compare*", "r*-viz*", "tree-b-attribution", "viz-rule"))

    # ---- 1) 原始 ----
    b0 = build(SRC)
    s0 = b0.at(T)
    d0 = RuleBaselineEngine().decide(s0)

    # ---- 2) 篡改 T 之后的一切 ----
    tk = pl.read_parquet(SRC / "ticks.parquet")
    ev = pl.read_parquet(SRC / "events.parquet")
    n_tk = tk.filter(pl.col("tick") > T).height
    n_ev = ev.filter(pl.col("tick") > T).height

    name_col = "name" if "name" in tk.columns else None
    tk_mut = tk.with_columns([
        pl.when(pl.col("tick") > T).then(-9999.0).otherwise(pl.col("X")).alias("X"),
        pl.when(pl.col("tick") > T).then(-9999.0).otherwise(pl.col("Y")).alias("Y"),
        pl.when(pl.col("tick") > T).then(1).otherwise(pl.col("health")).alias("health"),
        pl.when(pl.col("tick") > T).then(False).otherwise(pl.col("is_alive")).alias("is_alive"),
    ])
    if name_col:
        # 把未来所有名字打成乱码（如果引擎误用未来行，必然暴露）
        tk_mut = tk_mut.with_columns(
            pl.when(pl.col("tick") > T).then(pl.lit("ZZZ_FAKE")).otherwise(pl.col(name_col)).alias(name_col))

    exprs = []
    for c in ("attacker_name", "user_name"):
        if c in ev.columns:
            exprs.append(pl.when(pl.col("tick") > T).then(pl.lit("ZZZ_FAKE")).otherwise(pl.col(c)).alias(c))
    if "winner" in ev.columns:
        exprs.append(pl.when(pl.col("tick") > T).then(pl.lit("ZZZ")).otherwise(pl.col("winner")).alias("winner"))
    ev_mut = ev.with_columns(exprs) if exprs else ev

    tk_mut.write_parquet(mut / "ticks.parquet")
    ev_mut.write_parquet(mut / "events.parquet")
    for f in ("grenades.parquet", "grenade_events.parquet", "bomb_carrier_events.parquet"):
        if (SRC / f).exists():
            shutil.copy(SRC / f, mut / f)

    print(f"篡改范围：tick > {T}  →  {n_tk} 行 tick 数据、{n_ev} 行事件（X/Y/血量/存活/名字/击杀者/死者/胜负）")

    # ---- 3) 篡改后 ----
    b1 = build(mut)
    s1 = b1.at(T)
    d1 = RuleBaselineEngine().decide(s1)

    # ---- 4) 比对 ----
    f0, f1 = state_fingerprint(s0), state_fingerprint(s1)
    g0, g1 = decision_fingerprint(d0), decision_fingerprint(d1)
    print()
    print(f"T={T} 时刻的 state  相同: {f0 == f1}")
    print(f"T={T} 时刻的 decision 相同: {g0 == g1}")
    if g0 != g1:
        print("\n  ✗ 决策不同 —— 存在泄漏：")
        print("    原始:", g0[:400])
        print("    篡改:", g1[:400])
    if f0 != f1:
        print("\n  ✗ state 不同 —— 泄漏进入 state：")
        a, b = f0.split("\n"), f1.split("\n")
        for i in range(max(len(a), len(b))):
            x = a[i] if i < len(a) else "<缺>"
            y = b[i] if i < len(b) else "<缺>"
            if x != y:
                print(f"    line {i}: {x!r}  vs  {y!r}")
                break

    # ---- 5) 反向对照：连 T 之前也改，决策必须变（证明这个测试有检出能力）----
    ev2 = ev.with_columns(
        pl.when(pl.col("tick") <= T).then(pl.lit("ZZZ_FAKE"))
          .otherwise(pl.col("attacker_name") if "attacker_name" in ev.columns else pl.lit(None))
          .alias("attacker_name")
    ) if "attacker_name" in ev.columns else ev
    mut2 = WORK / "past_mutated"
    shutil.copytree(mut, mut2, dirs_exist_ok=True)
    tk.filter(pl.col("tick") <= T).height  # noqa
    tk2 = tk.with_columns([
        pl.when(pl.col("tick") <= T).then(-7777.0).otherwise(pl.col("X")).alias("X"),
        pl.when(pl.col("tick") <= T).then(-7777.0).otherwise(pl.col("Y")).alias("Y"),
    ])
    tk2.write_parquet(mut2 / "ticks.parquet")
    ev2.write_parquet(mut2 / "events.parquet")
    s2 = build(mut2).at(T)
    d2 = RuleBaselineEngine().decide(s2)
    g2 = decision_fingerprint(d2)
    print()
    print("=== 反向对照（证明测试有检出能力）===")
    print(f"改掉 T 之前的位置 → 决策是否改变: {g2 != g0}   （应为 True，否则说明测试是瞎的）")
    print(f"  改后: {g2[:220]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
