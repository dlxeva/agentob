# AgentOB 指标口径定义 v0

English: single source of truth for every number AgentOB reports. Every metric carries its **denominator**, **match rule**, and **what it may / may not be compared with**. Motivated by a real unit error: subtracting "both fighters covered (8/23)" from "camera hit either fighter (9/23)" to conclude "no optimizable headroom".

中文：AgentOB 所有数字的口径基准。每个指标写明**分母**、**判定规则**、**可与 / 不可与什么比较**。起因是一次真实的口径错配：拿「交战双方都进入候选（8/23）」与「镜头命中任一方（9/23）」相减，得出「无可优化空间」的错误结论——这是两个不同口径。

> 状态：口径约定，不是结果。任何报告/脚本的数字若与本文冲突，以本文为准。

## 0. 规则（先读这个）

1. **命中类 ≠ 覆盖类**：不同分母、不同判定，**禁止相减 / 直接比较**。
2. **可回收空间**只在同一口径内计算：`上限 − 现状`，两者分母与判定必须完全一致。
3. 命中指标的**相关上限**是 `cover_loose`（pair 任一方在候选），**不是** `cover_strict`。
4. `cover_strict` 是**叙事质量**维度，独立报告，不参与命中类算术。
5. Oracle / 上帝视角**只界定上限**：不证明、也不排除实际收益。写 "not excluded (needs holdout)"，不写 "ruled out"。
6. 任何「可回收空间 / 提升 Xpp」的句子，必须显式带 ①指标名 ②分母 ③判定规则。

## 1. 命中类（outcome）

分母：样本（回合或击杀）。

| 指标 | 定义 | 分母 | 判定 |
| --- | --- | --- | --- |
| `first_blood_preroll(h)` | 每回合首杀前 h 秒，镜头是否已在击杀者或死者身上 | 回合数 | `pov ∈ {killer, victim}`；队友算 miss |
| `kill_preroll(h)` | 同上，对**每个**击杀，不只首杀 | 击杀数 | 同上 |
| `random_alive(h)` | 随机存活玩家的期望命中 | 样本数 | 审计基线，**不是产品分** |

主指标 = `first_blood_preroll(3)`（FB −3s）。

## 2. 覆盖类（Tree A 提供能力）

分母：样本。

| 指标 | 定义 | 用途 | 口径边界 |
| --- | --- | --- | --- |
| `cover_loose` | pair **任一方**出现在该快照候选集 | 命中类的**上限** | 可与命中类相减（同为「任一」粒度） |
| `cover_strict` | pair **双方**在**同一**候选 | **叙事质量**：能否完整讲清这场交战 | **不可**与命中类相减 |

`cover_loose ≥ cover_strict` 恒成立。两者都是**覆盖**，不是命中。

## 3. Oracle（上限界定）

| 指标 | 定义 | 用途 |
| --- | --- | --- |
| `oracle_story` | 用事后真值筛出含 pair 的候选，再跑当前 POV selector | 界定「若故事选对」的上限 |
| `oracle_guard_bypass` | 用 guard 前 `suggested_action` 代替 `final_action` | 界定 guard 压制量 |
| `oracle_lock_bypass` | 去掉 `engagement_lock` 后按 ladder 选 | 界定 lock 压制量 |

规则 5 适用：Oracle **只界定上限**，不是收益承诺，也不是排除理由。

## 4. 代价类

分母：全场 tick。

| 指标 | 定义 |
| --- | --- |
| `switch_count` | 相邻 tick 间 `target` 变化次数（切镜频率） |
| `dwell` | 平均镜头停留时长 |
| `false_cut_rate` | 切向预测事件后、目标窗口内未发生接触的比例 |

任何改动必须**同时**报告收益（命中类）与代价（代价类）。

## 5. 诊断类（**不是质量**）

| 读数 | 实际表示 | 不表示 |
| --- | --- | --- |
| `agree(Rule↔Jev)` | 两边最终动作相同的 tick 比例 | 镜头更好 |
| `candidate = 0` | 守卫前建议未分叉，或 compare 未标分歧 | 候选层已正确 |
| `DEFAULT_KEEP = 0` | 规则引擎没落到「无事件就留下」 | 空窗被讲对了 |

## 6. 已确认的口径错配（回归项）

**2026-10-02，Tree B 归因 v0 → v0.1**：把 `cover_strict 8/23` 与 `hit 9/23` 相减，得出 "headroom ≤ 0"。

- 违反：规则 1（命中 ≠ 覆盖）+ 规则 3（命中上限是 `cover_loose`）。
- 修正：`cover_loose 17 − hit 9 = 8`（`oracle_story 15 − 9 = 6`）。报告已改 v0.1（`tree-b-attribution-v0.md`）。
- **回归检查**：任何再次出现「覆盖 − 命中」的算法（无论顺序），一律先判为口径错配。

## 7. 引用

- 命中定义沿用：`first-blood-preroll-v0.md`、`eval-metrics-v0.md`
- 覆盖 / oracle 定义：`tree-b-attribution-v0.md`（v0.1）
- 脚本：`tools/tree-b-attribution/`、`src/agentob/eval_preroll.py`
