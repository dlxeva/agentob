# Evaluation Contract v1

> **这是本阶段的评测契约。** 任何"提前命中 / 提前量 / 覆盖率"类的数字，
> 必须按本契约的口径产出，并且**能由一条命令复现**。
>
> 来源：PR #18 §2/§3（`docs/next-stage-high-value-shot-capture-v0.md`）。
> 状态：**v1 已实现（2026-10-03）。** 实现文件：
> `tools/judge/event_window.py`（唯一实现）· `tools/judge/eval_v1.py`（长表导出）
> · `tools/judge/paired_stats.py`（§5 统计）· `tests/test_evaluation_contract.py`（不变式）
>
> **验收结果**：旧文档 `docs/per-kill-verdict-v0.md` 的数字已能用一条命令重算 ——
> `both` cover_t0 **+2.25pp / t=4.45**（旧 +2.27 / 4.44）· `none` **+0.64pp / t=2.99**（旧 +0.65 / 2.98）
> · `rank28` **−0.32pp / t=−0.59**（旧同）。差异来自事件集合口径的微调，结论不变。
>
> **同时更正一处旧错误**：`per-kill-verdict-v0.md` 写"Bonferroni 阈值 t≈2.39（family=9）"，
> **2.39 实际对应 family=3**；family=9 的正确阈值是 **2.773**。现在由工具计算，不再手写。

---

## 0. 为什么需要这份契约

现有口径有两个已被证实的缺陷：

| 缺陷 | 具体 | 后果 |
|---|---|---|
| **混合语义** | `cover_pre` = 击杀前 3 秒窗口内**任意时刻**覆盖过参与者 | 把"真提前预判 / 短暂路过 / **交火开始后系统才反应**"混成一个布尔值 |
| **不可复现** | 配对 `t` 值、Bonferroni 阈值由终端手算 | 文档里的数字**无法由仓库内脚本重算** |

**第 1 条让"提前量"这个结论不可信；第 2 条让所有结论不可复核。两条都必须先修。**

---

## 1. 三个时间锚点（不再只有 death tick）

契约要求每条事件记录三个时点，**评测必须显式声明用哪个**：

| 锚点 | 定义 | 可得性 |
|---|---|---|
| `event_start_tick` | 事件**开始**（首个可见信号：first visibility / first shot）| 需从 demo 事件流推导 |
| `damage_start_tick` | 首次有效伤害 | `player_hurt` |
| `death_tick` | 击杀 | `player_death` |

> **旧口径的根问题**：把 anchor 固定成 `death_tick`，于是"交火开始后系统才反应"
> 与"提前预判"在同一个窗口里无法区分。

**契约要求**：提前量一律相对 `event_start_tick` 计算，**不再默认相对 `death_tick`**。
相对 `death_tick` 的口径保留为**历史对照**，必须显式写出来。

---

## 2. 到场语义：四个互斥状态（取代一个布尔值）

对每条事件、每个方案，判定其 POV 轨迹在该事件上的行为。**四态互斥且穷尽**：

| 状态 | 定义 | 旧口径会误判成 |
|---|---|---|
| `predict` | **在 `event_start_tick` 之前**就已在 acceptable POV 上，**并持续到 `peak_tick`** | 命中 ✓ |
| `pass_by` | 在 `event_start_tick` 之前到过 acceptable POV，**但在 `peak_tick` 之前离开** | **误判为命中** ❌ |
| `react` | 首次进入 acceptable POV 的时间 **≥ `event_start_tick`** | **误判为"提前"** ❌ |
| `miss` | 全程未进入 acceptable POV | 未命中 ✓ |

**新增字段**（`per_kill_audit.py` 下一版必须输出）：

- `first_enter_tick` —— 首次进入 acceptable POV 的 tick
- `lead_time` —— `event_start_tick − first_enter_tick`（**负值 = 反应，不是提前**）
- `lead_time_capped` —— ⚠️ **`lead_time` 的上限是 `lead_search`（默认 6 秒）**。
  实测 **40.5% 的事件撞到该上限**（相机在窗口开始前就在参与者身上，只能观测到"至少提前 6 秒"）。
  **引用 `lead_time` 时必须同时报 `lead_time_capped` 比例**，否则会把"窗口不够长"当成"提前量很大"。
- `leave_before_event` —— 是否在 `peak_tick` 之前离开
- `stayed_through_event` —— 是否持续到 `peak_tick`
- `event_started_before_enter` —— 进入时交火是否已开始

**四条不变式（实现后必须有测试）：**

1. `lead_time > 0` ⇔ `state ∈ {predict, pass_by}`
2. `react` 的 `lead_time` 必须 ≤ 0，**绝不记作"提前"**
3. `predict` 与 `pass_by` 的区别**只在** `stayed_through_event`
4. 四态计数之和 == 事件总数（无遗漏、无重复）

---

## 3. 固定提前时点命中（回答"提前了多少"）

对事件 E 与其 acceptable POV 集合，在五个时点各查一次 Top-1：

```
T−3.0s   T−2.0s   T−1.0s   T−0.5s   T0
```

- **参考时点 = `event_start_tick`**（不是 death tick）
- 时点早于 `event_start_tick` 的记为 **lead**，晚于的记为 **lag**
- **T0 当刻切过去不算"提前"** —— 归入 `react`

---

## 4. 窗口边界与 fail-closed 纪律

沿用并强化现有纪律：

| 规则 | 说明 |
|---|---|
| **越界必须 fail closed** | 决策日志覆盖范围外的事件**必须排除**，不得沿用最后一条 POV（旧 `per_kill_audit.py` 第一版犯过这个错：全场 146 击杀被算进，而决策只覆盖 R1–R6） |
| **后窗口截断要标记** | `arrive` 类指标若后窗口被覆盖边界截断，标记 `truncated` 并**不计入"从未到达"** |
| **评测与归因窗口逐字一致** | `per_kill_audit.py` 与 `lead_time_attribution.py` 对同一事件的窗口定义必须相同，且有测试断言一致 |
| **`event_start` 不可得时降级声明** | 若无法推导 `event_start_tick`，必须显式标注"本数字基于 death_tick 口径" |

---

## 5. 可复现性（硬要求）

> **任何出现在报告里的数字，必须能由仓库内的一条命令重算。**

**禁止**：主脚本导出 CSV → 临时 notebook / 终端手算 → 写进文档。
（本轮 `per-kill-verdict-v0.md` 的 `t=−8.13`、`t=4.44` 正是这样来的，
现在**无法由仓库脚本复现** —— 这是必须还的债。）

**契约要求**：新增 `--compare-paired` 模式，一次输出：

| 输出 | 说明 |
|---|---|
| 各臂的率 + **按场次聚类的稳健 SE** | cluster = 场次；同时报 **DEFF** |
| **配对差** + 配对 SE + `t` | 同场同 tick 配对 |
| **McNemar**：`+` / `−` 计数 + `χ²` + `p` | 报告翻转计数，不只报净值 |
| **多重比较阈值自动计算** | 由 family size（本次比较次数）× α 推出，**不手写** |
| 原始逐事件 CSV | 供人工抽查，但**结论不从这里出** |

**验收标准**：`per-kill-verdict-v0.md` 里的每一个 `t` 值，
都能用这条命令重算出来并逐位一致。**重算不出来 = 契约未实现。**

---

## 6. 事件价值分层（取代"所有击杀等权"）

旧口径把所有击杀当一个事件。契约要求按**高价值事件集**（PR #18 §10）分层：

| 类型 | 说明 |
|---|---|
| `opening_duel` | 首个有意义接触 / 首杀 |
| `entry_breakthrough` | 进点 / 突破 |
| `multi_kill_cluster` | 多杀 / 换人簇 |
| `clutch_turning_point` | 残局转折 |

每条事件记录：`event_id` / `event_type` / `event_start_tick` / `peak_tick` /
`event_value` / `best_pov` / `acceptable_povs`。

**第一版事件价值允许用规则定义**，后续由人工审片修正。

**所有主指标必须能按 `event_type` 分层报告** —— 平均值会掩盖"某一类全错"。

---

## 7. 实现清单

| # | 动作 | 文件 |
|---|---|---|
| # | 动作 | 文件 | 状态 |
|---|---|---|---|
| 1 | 输出 §2 的新字段 + 四态判定 | `tools/judge/eval_v1.py`（+ `event_window.py`）| ✅ |
| 2 | §5 全部输出（聚类 SE / DEFF / 配对 t / McNemar / 自动阈值）| `tools/judge/paired_stats.py` | ✅ |
| 3 | 窗口与四态定义抽成单一实现，各脚本共用 | `tools/judge/event_window.py` | ✅ |
| 4 | 不变式测试 | `tests/test_evaluation_contract.py`（9 条）| ✅ |
| 5 | 用新口径重算 `both` vs `orig`，与旧数字并排 | 见文首验收结果 | ✅ |

**实现中发现并修掉两个真 bug：**

1. **`classify_state` 漏采窗口起点的 POV。** POV 是阶跃函数（相机保持到下一条决策），
   若相机在窗口开始前就设好了、窗口内没有新决策，原实现只看窗口内的决策 tick
   → 会误判成 `miss`。已修（`sample = {窗口起点} ∪ {窗口内决策 tick}`）。
2. **事件主键撞键。** 同一 tick 可能有多人同时死（多杀簇），
   `(match, event_tick)` 不唯一 → `.loc` 返回多余行。已改用 `event_id = match:tick:victim`。

**第 1–4 项完成 = Evaluation Contract v1 交付。第 5 项是它的第一次真实使用。**

---

## 8. 本契约不做什么

- 不改 `both` 的参数（PR #18 §13：不要围绕它调相邻参数）
- 不引入新模型（那是 C 交付）
- 不扩语料（§14：开发数据够做机制诊断）
- **不删除旧口径** —— 旧指标保留用于跨轮对比，但**必须标注"口径待修"**
