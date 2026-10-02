# Tree B 抖动发现 v0（P0 硬化 / closing_speed / score-proxy 同源）

> 状态：**离线实测，未进入任何引擎默认行为**。数据 = Liquid–NRG 全场 23 回合、FB −3s 样本 23。
> **±1 样本 = 4.3pp，所有 ±1~2 的结论都在噪声内**；这些数字只用于"搭 flag"，不足以拍板。
> 口径：见 [`metric-definitions-v0.md`](metric-definitions-v0.md)。

本文把一次会话内实测出的三项发现固化下来（此前只存在于对话，不可复现）。

## 1. 三项发现

### 1.1 `score` 与 `contact_seconds` 同源 → 紧急覆盖无效

整场 7836 个 `approaching_contact` 候选里：`score ≥ 0.75` 有 **608 个**，
而 `score ≥ 0.75 且 distance_time_proxy ≤ 1.5` **也是 608 个**——**完全重合**。
原因：`score = 1 − dist/1200`（proximity）是距离的单调函数，两个条件写了两遍。

实测"紧急覆盖"（让高 `score` 的接触越过 `local_anchor`）：**FB −3s 8/23（−4.3%）**，
0.30–0.75 全参数区间**都不优于 baseline**。它会覆盖掉本来命中的镜头（R12、R20 变 miss）。

### 1.2 P0 硬化（软 clear_p0 不再覆盖 MIN_DWELL）

实测：过滤掉"距上次切换 < 192 tick"的快速切换后：

```
FB −3s:  9/23 → 11/23   (+8.7pp)
全场切换: 509 → 362      (−29%)
逐样本:  回收 R8/R11/R17，损失 R2（净 +2）
```

即：那 147 次快速切换里，净效果是 **−2 个样本**——纯抖动，没有产出。

### 1.3 `closing_speed` 已在数据里

`extra.closing_speed` 是**实际接近速度**（实测样本 328 u/s vs `distance/250` 假定的固定 250 u/s）。
`distance / closing_speed` 比 `distance/250`（`distance_time_proxy`）更接近真实 ETA，**零框架成本**。

## 2. clear_p0 的实际范围（P0 硬化的边界）

| `decision_unit` | rank | `clear_p0` | 来源 |
| --- | --- | --- | --- |
| `global_clutch` | 0 | True | 硬编码 |
| `defuse` | 1 | True | 硬编码 |
| `execute_handoff` | 2 | True | 硬编码 |
| `local_anchor` | 3 | `expression≥0.40` / True | 两处生成器 |
| **`plant`** | **4** | **True** | **硬编码** |
| `approaching_contact` | 5 | `expression≥0.40` | 软 |
| `early_round` | 6 | False | 软 |
| `initiative` | 7 | False | 软 |

**按 rank 数值切会误伤 `plant`**（rank 4 却是硬 clear_p0）。正确切法 = **decision_unit 白名单**。

建议：**保留旁路权**（硬事件）= `global_clutch, defuse, plant`；
**可硬化**（软 P0）= `execute_handoff, local_anchor, approaching_contact, early_round, initiative`。

## 3. flag（引擎层已加，默认 OFF）

`RuleBaselineConfig.p0_hardened_units: frozenset[str] = frozenset()`；
guard 分支：`if clear_p0 and would and not hardened:`。**空集 = 原逻辑逐字等价。**

CLI 接线与 A/B 待语料（111 样本）到位后执行。
