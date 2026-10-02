# 提案：架构 review 吸收清单 v0（architecture review absorption）

> **状态：proposal，未验证（not validated）。** 本文记录一次外部架构 review 的逐条对账结论与吸收方案，
> 不改任何代码或默认行为。落不落地、怎么落地，都要先预注册、用新 holdout、flag 默认 OFF。
> 相关：`round-plan-recognition-v0.md`（计划层）、`weapon-economy-context-v0.md`（特征层）。

## 1. 来源

一次外部架构 review（主题：树 A / 树 B 的职责边界与候选事件结构），核心论点是：

> 树 A 判断"比赛世界正在发生什么、接下来可能发生什么"；树 B 判断"这件事值不值得看、用谁的视角表达、此刻要不要切"。
> 树 A 错了，跟错战场；树 B 错了，战场对了但镜头丑。

本文不是照单全收——是拿这份 review 逐条对账了当前代码（`main@c132f42`），分出"已处理"和"真缺口"，再给吸收方案。

## 2. 对账结果

### 2.1 已处理（review 点到的，代码里已经是对的）

| 点 | 现状 | 位置 |
|---|---|---|
| `t_contact` 应叫"距离代理" | 已是 `distance_time_proxy`，`t_contact_s` 是向后兼容 alias | `candidates.py:182` |
| 先验要明确命名 | `_pace_prior` 已命名 prior，注释"structural priors, not fitted" | `tree_a.py:143` |
| 因果泄漏 | `CausalLeakError` 已有 | `state_builder.py` |

### 2.2 真缺口（review 说中，需处理）

| 缺口 | 证据 | 严重度 |
|---|---|---|
| `probability` 字段名误导——全是硬编码启发式值（0.8/0.9/0.95），却叫 probability，调试时会误当校准概率 | `candidates.py` 大量 `probability=0.8` 等 | 中（命名/调试） |
| P0 排序混在树 A——`P0_UNIT_RANK`、`priority="P0-2"` 是"谁更值得看"的编辑判断，却写在候选生成里 | `candidates.py:79-91`、`priority` 字段 | 高（职责边界） |
| 候选类型混层级——`decision_unit` 混了上下文（global_clutch）/回合阶段（early_round）/客观动作（plant·defuse）/故事（local_anchor）/接近导播动作（execute_handoff） | `candidates.py` 各 `decision_unit` | 高 |
| 无接触图——`_approaching_contact` 仍输出"单一最近 T–CT 对"，不是每对边的多 horizon 预测 | `candidates.py:391` | 高 |
| 无 BroadcastState——树 B 缺"自己的历史状态"这一正式输入，Engagement Lock 锁的是 POV 不是故事 | `r1_compare.py` 的 `_ArmMemory` | 高 |

## 3. 核心诊断：story_id 绑镜头，而非故事

review 最后问的问题：`candidate_events_for_tree_b` 里有没有稳定的 `story_id + stage`，还是扁平候选事件？

**对账答案：扁平候选事件，没有真正的 `story_id + stage`。**

- 现在的 `story_id = cam:{target}`（`r1_compare.py:907`），绑定"镜头在谁身上"，不是"哪条故事"；
- 每次切到新玩家，`story_id` 就变；
- 所以"同一条 A 点进攻，从 entry 换到补枪视角"会被当成**新故事**，而不是同一条故事换视角。

这正是 review 预言的"故事刚铺好就被抛弃"的结构根源，也和 PR #17 的结论同一条线：
**下游 ranker 不够，是因为候选对象本身错了——它没有稳定的故事身份。**

## 4. 吸收方案（三层）

### 第一层 · 立即命名/澄清（零行为风险，先修口径）

1. `probability` → `score` 或 `rank_score`，并给每个候选加 `source_type: observed / derived / prior / model`；
2. 在文档/注释里明确：P0 排序是**树 B 的编辑输入**，树 A 只提供事实（clutch / 人数差 / 经济 / 回合阶段）。

### 第二层 · 工作2 架构第一优先级（回导播线时做）

1. **StoryCandidate + 稳定 `story_id` + `stage`**（setup → approach → commit → contact → resolution）：
   同一故事更新 stage、不换 story_id；`dual_story` 输出两条真实故事（主 + 副），不是布尔；
2. **接触图**：每对 T–CT 边 + 多 horizon 概率 + ETA 区间 + `blocked_by_smoke`；`line_id` 是接触图的上层聚合，不是底层预测单位；
3. **BroadcastState** 形式化：`shot_age / reason_for_current_shot / unresolved_payoff / engagement_lock / recent_switches / watchlist`；
   **Engagement Lock 锁故事不锁玩家**（选手死亡，故事继续，可在同故事内换视角）；
4. **树 B 拆三步**：Story Choice → View Choice → Transition Decision（`Score(story, view, horizon)`，不是 `Score(player)`）。

### 第三层 · 验证方法采纳

review 第 8 点（因果回放，每 200–250ms 一个预测快照）：

- 树 A 看：正确故事是否进 Top-3、正确参与者是否进候选、提前量、接触概率是否校准、ETA 误差、关键事件是否被候选阶段过滤掉；
- 树 B 看：关键行动捕获率、镜头是否在事件前到位、是否在 payoff 前离开、无效切换次数、平均停留、同故事内切换 vs 跨故事切换；
- 人类 OB 轨迹只当参考，不当标准答案（人类导播也漏镜头、也有不同风格）。

这跟 `weapon-economy-context-v0.md` 的 v6 实验设计（新 holdout + 主指标）是同一套方法论，可合并。

## 5. 与现有提案的关系

- 本文是**架构层**的清单，横切 `round-plan-recognition`（计划层）和 `weapon-economy`（特征层）；
- 计划层（plan carrier）落地时，要依赖本文的"接触图 + story_id + stage"，否则计划识别出的"谁在执行计划"没有稳定的故事对象承接；
- 建议顺序：**先 story_id/stage 结构，再接触图，再计划层**——没有稳定故事身份，往上叠任何"谁先接触"的预测都会继续长乱切。

## 6. 证据纪律

本文所有"已处理 / 真缺口"都标注了代码位置（`candidates.py:182` 等），可复核。review 本身是定性架构判断，不是实验结论；任何一条要落地，都要先预注册、用新 holdout、flag 默认 OFF。
