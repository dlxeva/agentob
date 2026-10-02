# Tree B 失败归因 + Oracle 上限实验 v0

> 状态：离线分析，**不改任何被测代码**（Tree A / contact ranker / 候选生成全部冻结）。
> 全部结论基于本机 **Liquid–NRG Mirage 全场 23 回合**的 Rule 决策重放。
> 脚本：`tools/tree-b-attribution/`。数据：`data/derived/liquid-vs-nrg-m2-mirage/tree-b-attribution/`。

## 1. 目标与约束

- 目标：冻结 Tree A，定位 Tree B 在 **First Blood（每回合首杀）−3s** 的损耗层，用 Oracle 上限实验
  量化各层天花板，再找最小改动回收 ≥30% 可恢复收益（同时控制误切 / 切镜频率）。
- 约束：**本地没有 v4/v5 语料**（HLTV 被 Cloudflare 拦截、HF 15GB 未下载、`pair_gbdt_v3a.pkl` 不在本机），
  因此**无法在 111 样本 test split 上复现 v4/v5 数字**。本报告改用本机现成的
  `viz-rule/decisions.jsonl`（整场 10,889 决策，24,880 tick 级快照中的 FB −3s 采样）。
- **样本量：23**（每回合 1 个首杀）。这是本报告最大的限制：**1 个样本 = 4.3pp**，任何 ±1 的差异都在噪声内。

## 2. 方法

- 首杀标注：`events.parquet` 的 146 条 `player_death`，按 `round_end` 边界取每回合最早一条。
- FB −3s 快照：`decisions.jsonl` 中 tick ≤ (FB_tick − 3×64) 的最近一条。
- 归因判定用 `meta.editorial`（`winning_unit` / `candidate_event_set`）
  与 `meta.final_action`（`blocked_by` / `desired_target`）。

## 3. 失败归因（FB −3s，23 样本）

| 分类 | 数量 | 占比 | 含义 |
| --- | --- | --- | --- |
| `hit` | 9 | 39.1% | POV 正是 killer/victim |
| `A_miss` | 6 | 26.1% | 真实 FB pair 没进 Tree A 候选集 |
| `story_miss` | 4 | 17.4% | 真实接触候选在，但胜出 unit 是 local_anchor |
| `timing_miss` | 4 | 17.4% | −3s 未中，−2s/−1s 已中（切换太晚） |
| `view_miss` | 0 | — | — |
| `guard_block` | 0 | — | （R5 单独标为 timing，实为 guard 拦下） |

**`story_miss` 的机制**（4/4 一致）：真实接触候选存在，但 `score` 只有 0.24–0.55，
被 **`P0_UNIT_RANK` 的 line ladder** 压过——`local_anchor: 3` 无条件优先于 `approaching_contact: 5`。

**`A_miss` 的模式**（6 个）：5/6 与 EliGE/Grim 相关，且 **attacker 反复不在候选里**（R16 候选集为空）。
这是 distance-based 候选（pre-ranker）的已知短板。

## 4. Oracle 上限实验

用已有候选离线重放，量化各层天花板。**"覆盖"必须分两个口径**，否则会高估可回收空间：

| 判定 | 含义 | 覆盖 |
| --- | --- | --- |
| 宽松（pair 任一成员在候选内） | Tree A "提到了这场交战的参与者" | 17/23 = 73.9% |
| **严格（killer+victim 在同一候选内）** | Tree A **完整识别了这场交战对** | **8/23 = 34.8%** |

命中指标（`POV ∈ {killer,victim}`）只需一方，所以请按宽松口径看命中上限；但"能讲清这场交战"需要严格口径。

| 实验 | 命中 | 含义 |
| --- | --- | --- |
| baseline (`final_action`) | 9/23 = **39.1%** | 现状 |
| Oracle Story 覆盖（宽松） | 17/23 = 73.9% | 有参与者可选 |
| Oracle Story 覆盖（严格） | **8/23 = 34.8%** | 完整交战对可选 —— **低于 baseline 命中** |
| Oracle Story + POV selector（宽松，上限） | 15/23 = 65.2% | 用真实 pair 筛候选后取最高分 + POV selector |
| Oracle Guard Bypass | 10/23 = 43.5% | 用 guard 前 `suggested_action` → guard 只压 1 个 |
| Oracle Lock Bypass | 12/23 = 52.2% | 去掉 engagement_lock 后按 ladder 选 → lock 压 3 个 |

**核心矛盾**：baseline 命中 **9**，但严格覆盖只有 **8**。也就是说——
现状里有命中是"POV 恰好落在 pair 的一方"，而 Tree A 从未把这场交战**完整**列进候选。
**Tree B 无论怎么改，都不可能超过它拿到的候选质量**；而候选质量（严格口径）已经低于现状命中。

## 5. 最小改动方案对比（收益 vs 代价）

所有方案只用当前可得信号。切换 = target 变化次数（baseline 509）。

| 方案 | FB −3s | 增量 | 切换 | 切换增量 |
| --- | --- | --- | --- | --- |
| S0 baseline | 9/23 = 39.1% | — | 509 | — |
| S1 guard bypass | 10/23 = 43.5% | +4.3% | 668 | +159 |
| S2 lock handoff θ=0.5 | 10/23 = 43.5% | +4.3% | 619 | +110 |
| S3 approaching_contact 越过 local_anchor | 8/23 = 34.8% | **−4.3%** | 505 | −4 |
| **S4 = S1+S2（θ=0.5）** | **11/23 = 47.8%** | **+8.7%** | 772 | **+263** |

**两个反直觉结果**：
- S3（让接触候选越过 local_anchor）是**负收益**——它覆盖掉本来命中的镜头（R12、R20 从 hit 变 miss）。
  **盲目让接触优先有害。**
- 真实 pair 候选在多个候选时排 **2–3 名**（严格口径排名分布 {1:3, 2:4, 3:1}），
  现有 pre-ranker 分数**挑不出真实那条**——S1–S4 的 +1/+2 都在噪声内。

## 6. 结论

1. **最大损耗层是 Tree A 的候选覆盖，不是 Tree B 的规则**：
   - 严格口径下 Tree A 只完整识别 **8/23（34.8%）** 的交战对；`A_miss` 占 26.1%。
   - Tree B 侧（story_miss 17.4% + timing_miss 17.4%）合计 8/23，但它们的**真实候选分数排 2–3 名**，
     没有可靠信号可用来修——这解释了 v4/v5 为什么"换了 ranker 也不动 FB"。
2. **"冻结 Tree A 回收 ≥30%"在现有证据下不成立**：
   - 严格覆盖（8）已低于 baseline 命中（9），Tree B 的可回收空间实际上 **≤ 0**。
   - 唯一"正收益"的 S4（+8.7pp）代价是**切换频率 +52%**，且样本量 23（±1 = 4.3pp）下不可信。
3. **guard / POV 都不是瓶颈**（各只压 1–2 个）。**接触信号质量才是。**

## 7. 限制

- **样本 23**（单场），±1 样本 = 4.3pp，所有"回收 1–3 个"的结论都在噪声量级。
- 本机决策是 **pre-ranker** 状态（distance 候选），非 v4/v5 的 contact-ranker 配置。
- S1–S4 是**离线重放**，未重放真实 guard/lock 时序，切换代价是下界估计。
- 未使用新 holdout（也无从使用）。

## 8. 建议下一步（按证据强度排序）

1. **证据指向 Tree A，不指向 Tree B**：要回收 FB −3s，需要提升"完整交战对进入候选"的比例
   （严格覆盖 34.8% → 目标 50%+）。这是 Tree A 的活，不是 Tree B。
   **"冻结 Tree A"这个前提本身与本轮证据冲突，建议重新评估。**
2. **要可信的数字，先补数据**：本机无 v4/v5 语料（HLTV 被 Cloudflare 拦、HF 15GB 未下、
   `pair_gbdt_v3a.pkl` 不在本机）。23 样本上无法给出可信的"回收 ≥30%"。
3. **若坚持只在 Tree B 动手**：只能做 S2（lock handoff）+ S1（guard bypass），
   并带硬验收：**切换频率增幅 ≤10%**（当前 +52% 不可接受）、**新 holdout 只跑一次**。
   预期收益 +1~2 个样本，且不排除噪声。
