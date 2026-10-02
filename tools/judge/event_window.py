#!/usr/bin/env python3
"""Evaluation Contract v1 的共享实现 —— 事件锚点、窗口、到场四态。

**契约文档：`docs/evaluation-contract-v1.md`。本文件是它的唯一实现。**
`per_kill_audit.py` 与 `lead_time_attribution.py` 都必须从这里取定义，
不允许各自再写一份（契约 §4：评测与归因窗口定义逐字一致）。

## 三个时间锚点

| 锚点 | 本实现 |
|---|---|
| `event_start_tick` | **首个 `weapon_fire`（持枪）或 `player_hurt`，参与者 ∈ {killer, victim}**，在 `[death−lookback, death]` 内取最早；取不到则回退 `death_tick` |
| `damage_start_tick` | 首个 `player_hurt`（同上） |
| `death_tick` | `player_death`（= 本契约的 `peak_tick`）|

**`event_start_tick` 默认用 first shot 而非 first visibility** —— 决策（2026-10-03）：
`first visibility` 需要遮挡计算，当前算不了（`los_proxy` 无遮挡项，见 `docs/los-vs-spotted-v0.md`）。
`start_source` 字段记录实际来源，便于日后升级。

## 到场四态（互斥穷尽）

```
first_enter_tick 取不到            → miss
lead_time <= 0                     → react    （交火开始后才进，不是提前）
lead_time > 0 且 死亡时在场         → predict
lead_time > 0 但 死亡时已离开       → pass_by
```

四条不变式（有测试）：
1. `lead_time > 0` ⇔ `state ∈ {predict, pass_by}`
2. `react` ⇒ `lead_time <= 0`
3. `predict` 与 `pass_by` 的区别**只在** `stayed_through_event`
4. 四态计数之和 == 事件总数
"""
from __future__ import annotations

import bisect
from dataclasses import dataclass
from pathlib import Path

import polars as pl

TICK_RATE = 64
DEFAULT_EVENT_LOOKBACK = 3 * TICK_RATE   # 3s：在击杀前找"交火何时开始"
DEFAULT_LEAD_SEARCH = 6 * TICK_RATE      # 6s：往回找"镜头何时就已经在那儿"
DEFAULT_WINDOW = 3 * TICK_RATE           # 旧口径窗口，保留用于历史对比

# 投掷物/刀/C4 的 weapon_fire 不算"开火"，否则扔颗烟就当作交火开始
_UTILITY_PREFIXES = (
    "weapon_smoke", "weapon_flash", "weapon_he", "weapon_molotov", "weapon_incgrenade",
    "weapon_decoy", "weapon_knife", "weapon_c4", "weapon_tagrenade", "weapon_snowball",
    "weapon_breachcharge", "weapon_bumpmine",
)

STATES = ("predict", "pass_by", "react", "miss")


@dataclass(frozen=True)
class KillEvent:
    """一次击杀 = 一条事件。`peak_tick` 恒等于 `death_tick`。"""
    tick: int                 # death_tick / peak_tick
    killer: str
    victim: str
    event_start_tick: int
    start_source: str         # weapon_fire | player_hurt | none

    @property
    def peak_tick(self) -> int:
        return self.tick

    @property
    def party(self) -> set[str]:
        return {self.killer, self.victim}


def load_events(derived: Path, lookback: int = DEFAULT_EVENT_LOOKBACK) -> list[KillEvent]:
    """读事件流，为每次击杀定出 `event_start_tick`。"""
    ev = pl.read_parquet(derived / "events.parquet")
    name_col = "event_name" if "event_name" in ev.columns else "type"

    # 开火（排除投掷物/刀/C4）
    fires: list[tuple[int, str]] = []
    for r in ev.filter(pl.col(name_col) == "weapon_fire").iter_rows(named=True):
        w = str(r.get("weapon") or "")
        if any(w.startswith(p) for p in _UTILITY_PREFIXES):
            continue
        who = r.get("user_name")
        if who:
            fires.append((int(r["tick"]), str(who)))
    fires.sort()

    # 伤害：参与者两人中的任一方
    hurts: list[tuple[int, set[str]]] = []
    for r in ev.filter(pl.col(name_col) == "player_hurt").iter_rows(named=True):
        pair = {str(x) for x in (r.get("attacker_name"), r.get("user_name")) if x}
        if pair:
            hurts.append((int(r["tick"]), pair))
    hurts.sort()

    fire_ticks = [t for t, _ in fires]
    hurt_ticks = [t for t, _ in hurts]

    out: list[KillEvent] = []
    for r in ev.filter(pl.col(name_col) == "player_death").sort("tick").iter_rows(named=True):
        d = int(r["tick"])
        killer, victim = str(r.get("attacker_name") or ""), str(r.get("user_name") or "")
        party = {killer, victim}
        lo = d - lookback

        # 首个属于该 pair 的开火
        i = bisect.bisect_left(fire_ticks, lo)
        first_fire = None
        for t, who in fires[i:]:
            if t > d:
                break
            if who in party:
                first_fire = t
                break

        j = bisect.bisect_left(hurt_ticks, lo)
        first_hurt = None
        for t, pair in hurts[j:]:
            if t > d:
                break
            if pair & party:
                first_hurt = t
                break

        cands = [(t, src) for t, src in ((first_fire, "weapon_fire"), (first_hurt, "player_hurt"))
                 if t is not None]
        if cands:
            start, src = min(cands)
            out.append(KillEvent(d, killer, victim, start, src))
        else:
            out.append(KillEvent(d, killer, victim, d, "none"))
    return out


def pov_timeline(decisions_path: Path) -> tuple[dict[int, str], list[int]]:
    """逐 tick 决策 → POV 阶跃函数（相机保持到下一条决策）。"""
    import json
    pov: dict[int, str] = {}
    for line in decisions_path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if "error" in r:
            continue
        pov[int(r["tick"])] = r.get("target_player_id")
    ticks = sorted(pov)
    return pov, ticks


def pov_at(pov: dict[int, str], ticks: list[int], t: int) -> str | None:
    i = bisect.bisect_right(ticks, t) - 1
    return pov[ticks[i]] if i >= 0 else None


def classify_state(
    ev: KillEvent,
    pov: dict[int, str],
    ticks: list[int],
    lead_search: int = DEFAULT_LEAD_SEARCH,
) -> dict:
    """按契约 §2 判定四态，并给出全部诊断字段。

    **关键：POV 是阶跃函数**（相机保持到下一条决策）。所以窗口内必须把
    **窗口起点生效的那个 POV** 也纳入采样 —— 否则"相机早在窗口前就设好了、
    窗口内没有新决策"会被误判成 `miss`。这是实现里踩过的坑。

    **`lead_time` 的上限是 `lead_search`**：相机若在窗口开始之前就已经在参与者身上，
    只能观测到"至少提前了 `lead_search`"，`lead_time_capped` 标记这种情况。
    """
    party = ev.party
    lo_cov = ticks[0] if ticks else 0
    hi_cov = ticks[-1] if ticks else 0

    lo = max(lo_cov, ev.tick - lead_search)
    # 窗口内的决策 tick ∪ 窗口起点（起点可能不是决策 tick，但那时生效的 POV 是已知的）
    sample = sorted({lo} | {t for t in ticks if lo <= t <= ev.tick})
    inside = [(t, pov_at(pov, ticks, t) in party) for t in sample]
    ins = [t for t, f in inside if f]

    first_enter = ins[0] if ins else None
    lead_time = (ev.event_start_tick - first_enter) if first_enter is not None else None
    lead_time_capped = bool(first_enter is not None and first_enter == lo and lo != lo_cov
                            and pov_at(pov, ticks, lo) in party)

    # 死亡当刻是否在场（= stayed_through_event 的判定量）
    on_peak = pov_at(pov, ticks, ev.tick) in party
    # 诊断用：进入后是否中途离开过
    left_before_peak = False
    if first_enter is not None:
        left_before_peak = any(not f for t, f in inside if t > first_enter)

    if first_enter is None:
        state = "miss"
    elif lead_time is not None and lead_time <= 0:
        state = "react"
    elif on_peak:
        state = "predict"
    else:
        state = "pass_by"

    # 覆盖边界：事件本身是否落在决策覆盖范围内
    in_coverage = lo_cov <= ev.tick <= hi_cov

    return {
        "event_tick": ev.tick,
        "event_start_tick": ev.event_start_tick,
        "peak_tick": ev.peak_tick,
        "start_source": ev.start_source,
        "in_coverage": bool(in_coverage),
        "state": state,
        "first_enter_tick": first_enter,
        "lead_time": lead_time,
        "lead_time_capped": lead_time_capped,
        "stayed_through_event": bool(on_peak),
        "leave_before_event": bool(left_before_peak),
        "event_started_before_enter": bool(first_enter is not None and first_enter >= ev.event_start_tick),
    }


def fixed_timepoint_hits(
    ev: KillEvent,
    pov: dict[int, str],
    ticks: list[int],
    offsets: tuple[float, ...] = (3.0, 2.0, 1.0, 0.5, 0.0),
) -> dict[float, bool]:
    """契约 §3：相对 `event_start_tick` 的固定提前时点命中。

    偏移为正 = 提前（早于事件开始）；0.0 = 事件开始当刻。
    **当刻切过去在 `lead_time` 里已归入 `react`，这里只回答"那一刻在不在"。**
    """
    out: dict[float, bool] = {}
    for off in offsets:
        t = ev.event_start_tick - int(round(off * TICK_RATE))
        out[off] = (pov_at(pov, ticks, t) in ev.party) if ticks and t >= ticks[0] else False
    return out
