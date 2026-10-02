# AgentOB 下一阶段：高价值镜头捕获与评测重构 v0

日期：2026-10-03

> 目的：基于当前仓库、第二轮实验结果与后续讨论，给下一阶段研发提供方向约束。
> 本文只提需求、研究问题、实验设计与验收标准，不包含代码实现。

---

## 0. 先重新钉住当前阶段目标

当前阶段暂不解决完整赛事叙事、长线故事连续性、情绪铺垫和复杂镜头语言。

当前只验证一件事：

> **AI 能否利用时刻 T 之前的比赛状态，在高价值事件发生前预测“哪里要出事、这件事值不值得看、哪个 POV 最能表达”，并显著提高高价值镜头捕获率。**

可以把当前阶段理解为 **High-value Shot Capture（高价值镜头捕获）**。

这里的核心对象是“高价值画面”，不是“所有击杀平均覆盖”。

当前问题可拆成三问：

1. **哪里要出事？** 预测未来 1 / 2 / 3 / 5 秒内可能发生的关键交火或关键事件。
2. **值不值得看？** 区分普通收尾、突破首杀、多人交火、残局关键击杀等事件价值。
3. **看谁？** 在同一事件下，选择最能表达该事件的 POV。

连续性叙事、明星选手偏置、情绪线、全局故事线、镜头节奏，全部留到下一阶段。

---

## 1. 当前项目判断：方向没有跑偏，实验问题还需要进一步收紧

### 已经成立的部分

当前仓库已经完成了一套相当完整的研究底座：

- 30 场开发集 + 21 场留出集，全部完成解析。
- Rule baseline 已经可以在因果约束下独立运行完整时序。
- 已经有 Candidate Event、POV expression、切镜 guard、AB runner、逐击杀审计、归因工具。
- 玩家回放 / 分析台已经能用于定位案例与审片。
- 多轮实验已经证明：一些看起来合理的 heuristic（启发式规则）会带来可测的负收益。
- `both` 是目前唯一在开发集上报告出统计正向结果的配置：`cover_t0 +2.27pp`，但 `cover_pre +0.63pp` 未显著。
- 模型题面污染已经被发现并部分处理，后续对“模型独立判断”的实验纪律明显提高。

这些都说明项目已经跨过“能不能跑起来”的阶段，进入“到底在优化什么、怎么证明”的阶段。

### 当前最值得警惕的部分

下一阶段不能继续默认以下强结论已经完全成立：

- “召回层已经被彻底否证”
- “守卫层已经被彻底否证”
- “选择层是唯一剩下的瓶颈”
- “现有 51 场以后都不需要新增验证数据”

更准确的读法应当是：

> **在当前候选表示、选择策略、guard 语义与评测口径下，继续单独调已经试过的候选去重 / guard 参数，预期收益有限；选择层应优先研究。**

这给下一步排序，但不封死其他层。

---

## 2. 先修评测：当前 `cover_pre` 仍然不等于“提前抓到高价值镜头”

这是下一阶段最先需要解决的问题。

当前逐击杀指标 `cover_pre` 的语义是：

> 击杀前 3 秒内，镜头是否曾经覆盖 killer / victim 任意一人。

这个指标适合衡量“窗口内是否碰到参与者”，但它会把多种实际体验混在一起：

- 提前 2 秒看到了人，随后切走，关键枪完全没拍到。
- 交火已经开始，系统因为 `player_hurt` / `weapon_fire` 才反应过去，仍然可能记作“提前”。
- 普通 5v2 收尾击杀和一个决定局势的 opening duel 权重一样。
- POV 在 killer / victim 身上，也不代表画面真的能看到关键动作。

### 需求：评测改成分层指标，不再让一个布尔值承担全部含义

保留现有指标用于历史连续对比，同时新增：

#### A. 固定提前时点命中

对高价值事件 E，分别检查：

- T-3s
- T-2s
- T-1s
- T-0.5s
- T0

在每个时点，Top-1 POV 是否属于该事件的 acceptable POV（可接受视角集合）。

这回答“系统到底提前了多少”。

#### B. 到场以后有没有留住

需要区分：

- 提前进入 + 留到关键动作
- 提前进入 + 过早离开
- 事件开始后才进入
- 全程错过

这回答“抓到了”和“看过一下”的差别。

#### C. 事件开始时间与击杀时间分离

高价值镜头的 anchor 不应永远等于 death tick。

例如一次 duel 可以有：

- pre-contact
- first visibility
- first shot
- first damage
- kill

后续评测要明确到底是在预测哪个 anchor。

#### D. 高价值事件权重

暂时不要把所有 kill 都当成相同价值。

第一版可以先只做几类相对清晰的事件：

- Opening duel / first meaningful contact
- Entry / site breakthrough
- Multi-kill / trade cluster
- Clutch key kill

事件价值暂时允许由简单规则 / oracle label 定义，不需要一开始就追求完美。

---

## 3. 当前评测实现有几个需要先清掉的语义问题

这些属于研发前置条件，不需要扩大成新研究方向。

### 3.1 `per_kill_audit.py`

当前 `cover_pre` 只要求前窗口里“曾经看过参与者”。

下一版至少额外输出：

- first_enter_tick
- lead_time
- leave_before_event
- stayed_through_event
- event_started_before_enter

这样才能区分真正预判、短暂路过和事件后反应。

### 3.2 `lead_time_attribution.py`

需要重新核对窗口边界，保证：

- “提前量”严格使用 `< event_start` 的时间。
- T0 当刻切过去不能被算成“提前到场”。
- 超出决策日志覆盖范围的事件必须 fail closed，不能沿用最后 POV。
- 评测脚本与归因脚本对同一条事件的窗口定义必须逐字一致。

### 3.3 统计复现

现有文档里的配对差、cluster robust SE（按场次聚类稳健标准误）、t 值和多重比较阈值，应该能由正式工具一次性复现。

不要继续保留“主脚本导出 CSV，再在临时 notebook / 手算里得到结论”的链路。

### 3.4 多重比较

Bonferroni 等多重比较阈值需要由明确的 family size（比较族规模）和显著性水平自动计算，不要手写固定阈值。

---

## 4. 下一阶段核心研究问题：Future Shot Value

建议把 AgentOB 当前研究问题收敛成：

> **在时刻 T，只使用 ≤T 的信息，对场上每个 POV 估计未来 H 秒的高价值画面概率与价值。**

定义：

**Future Shot Value（未来镜头价值）**：现在选择某个 POV 后，未来几秒内预计能够捕获多少高价值画面。

最简形式可以是：

```
ShotValue(player, T)
  = P(high-value event within H | state<=T, player)
  × EventValue
  × POVExpression
```

第一阶段先研究 ranking（排序），暂时无需把完整 KEEP / SWITCH policy 一起解决。

也就是说，每个时刻只回答：

> **场上 10 个人，谁的 Future Shot Value 最高？**

评估：

- Top-1
- Top-2
- 在 1s / 2s / 3s / 5s horizon 下的命中
- 与 current Rule、distance baseline 的差距

---

## 5. 必须先做 Oracle，确定理论上限

建议新增一个完全离线的 **Oracle（上帝视角评估器）**。

Oracle 可以合法读取未来，因为它绝不进入生产决策，只用于：

- 生成训练标签
- 测 theoretical ceiling（理论上限）
- 分析 failure bucket
- 判断当前问题有没有足够优化空间

对每个因果时点 T、每个存活玩家 p，读取未来 1 / 2 / 3 / 5 秒，得到：

```
OracleValue(T, p)
```

它可以由以下事件构成：

- 是否进入关键交火
- 是否造成 / 承受有效伤害
- 是否产生击杀 / 首杀 / breakthrough
- 是否属于 multi-kill / trade cluster
- 是否进入 clutch turning point
- POV 是否真的表达了事件

然后比较：

```
Oracle Top1
Current Rule
Distance baseline
Random alive
```

这个实验必须先回答：

> **当前 Rule 离“理论可实现上限”到底还有多少空间？**

如果 Oracle 与 Rule 差距很小，继续堆模型价值有限。

如果差距很大，再继续建预测器。

---

## 6. 用最便宜的模型先证明“预测未来镜头价值”是一个可学问题

第一版不要上复杂模型，也不要先做 LLM / Jev routing。

建议先跑：

- Logistic Regression
- GBDT / LightGBM / XGBoost
- 必要时再上小 MLP

输入全部限制为 `≤T` 可用事实。

可以包含：

- player position / velocity
- 与敌人的空间关系
- closing speed
- facing / aim direction
- local numerical pressure
- recent weapon fire / hurt
- weapon / hp / flash
- bomb state
- utility state
- map / zone
- Tree A 现有 candidate facts

输出：

- 未来 1s 高价值事件概率
- 未来 2s
- 未来 3s
- 未来 5s
- expected shot value

这一步只回答一个问题：

> **过去信息里到底有没有足够 predictive signal（预测信号），可以提前预测高价值镜头？**

成功标准先看 ranking 指标，不急着接入真实导播。

---

## 7. Tree A 的下一阶段角色：Feature Factory

当前 Tree A / Candidate Event 里大量工作都有价值：

- approaching_contact
- local_anchor
- global_clutch
- execute_handoff
- initiative
- closing_speed
- local pressure
- recent fire / hurt
- POV readability

这些能力先保留。

下一阶段建议把 Tree A 更多地当成 **Feature Factory（特征工厂）**：

> 描述比赛当前发生了什么、每个玩家处于什么局面，给 Future Shot Value 预测器提供事实。

暂时减少 Tree A 自己直接决定最终 POV 的责任。

当前 heuristic 可以继续作为 baseline 与 feature source。

---

## 8. 模型输入纪律：事实可以看，规则答案不能看

此前已经发现的 prompt contamination（题面污染）必须升级成正式实验约束。

Learned policy / value model 可以看到：

- raw state
- derived factual features
- causal history

默认不能看到：

- Rule 的最终选择
- Rule score
- P0 rank
- priority 标签
- baseline target
- 任何直接编码“我们认为谁该赢”的字段

这些字段只有在专门研究“rule + model hybrid”时才能作为实验臂显式加入。

目标是保证：

> 模型学习“未来哪里有价值”，不是学习复述 Rule 的答案。

另外需要补一个重复推理稳定性检查，避免把单次模型采样波动误认为“独立判断”。

---

## 9. 当前先别急着做完整 KEEP / SWITCH policy

未来完整系统可以是：

```
GameState
  ↓
Feature Factory
  ↓
Future Event / Shot Value Predictor
  ↓
POV ranking
  ↓
Policy
  ↓
Switch Guard
```

当前阶段先停在 POV ranking 即可。

KEEP / SWITCH、故事连续性、镜头节奏会引入额外变量，容易把“预测谁值得看”的核心问题重新搅混。

等 ranking 本身已经明显优于 baseline，再把：

- switch cost
- min dwell
- ping-pong
- current POV opportunity cost

逐步放回 policy。

---

## 10. 高价值镜头要和“所有击杀”分开

当前逐击杀数据非常适合做统计审计，但下一阶段不要让它继续承担全部产品目标。

建议建立一层 High-value Event Set：

### 第一版事件类型

1. Opening / first meaningful contact
2. Entry / site breakthrough
3. Multi-kill / trade cluster
4. Clutch turning point

每个事件记录：

```json
{
  "event_id": "...",
  "event_type": "opening_duel",
  "event_start_tick": 10000,
  "peak_tick": 10120,
  "event_value": 0.85,
  "best_pov": "player_A",
  "acceptable_povs": ["player_A", "player_B"]
}
```

第一版事件价值可以是规则化标签。

后续再通过真实 OB / 分析师审片修正。

---

## 11. 加一套 Visual Eval Set，开始把数字和画面接起来

当前项目最大未确认项仍然是“观感”。

下一阶段不用立刻做大规模视频模型。

先建立一个小而稳定的 **Visual Eval Set（画面评测集）**：

建议 100–200 个高价值事件片段，至少覆盖：

- Rule 抓对
- Rule 抓错
- 新方案改善
- 新方案退化
- 提前到了但空等
- 提前到了又离开
- killer POV 好 / victim POV 好 / 两边都可接受
- 参与者命中但画面表达差

标注至少三档：

- good
- acceptable
- bad

以及原因：

- event missed
- wrong side
- no visibility
- too early / empty
- left too early
- low-value event
- better simultaneous event elsewhere

这个集合暂时服务诊断和指标校准，不要反复拿它调参数后又当 holdout。

---

## 12. “选择层优先”怎么落到实验上

当前代码的跨事件选择仍然受到固定 P0 ladder 很强的限制。

这意味着：

> 单纯新增一个“未来价值分数”，如果它排在硬编码 event rank 后面，可能完全没有机会改变最终选择。

所以下一轮 Tree B 实验必须检查：

- Future Shot Value 是否真的进入跨事件比较
- 它是否有资格让“稍远但即将爆发的高价值事件”胜过“更近但低价值”的事件
- 仍然保留真正的 hard guard：dead / invalid / time travel

最小实验可以是：

```
current event rank
vs
future shot value rank
vs
hybrid
```

保持其他变量冻结。

---

## 13. 当前对 `both` 的处理

`both` 是现有实验里值得继续保存的一个参照。

但当前结论应限制为：

- 开发集 `cover_t0` 报告 +2.27pp，统计上站住。
- `cover_pre` +0.63pp，尚未证明解决提前量。
- 它更像提高“最终能不能落到相关参与者”，还没有证明提高“高价值事件发生前的预测能力”。

下一步：

1. 先修评测口径。
2. 按新旧两套指标重新看 `orig / both`。
3. 如果仍然稳定正向，再冻结参数进入新的独立验证集。

不要继续围绕 `both` 调很多相邻参数。

---

## 14. 数据策略：开发数据目前够用，未来仍需要新的 confirmation set

逐击杀拆细 + 配对后 SE 明显降低，这说明：

> **当前 30 场开发数据足以继续做大部分机制诊断。**

所以短期不需要为了“增加统计功效”再疯狂扩库。

但这不能解释成：

> 以后都不需要新比赛。

已经被反复用于：

- 发现问题
- 挑方案
- 调参数
- 看失败案例

的比赛，会逐渐成为 development data。

因此一旦出现一个真正准备上线 / 宣称有效的方案，仍然需要新的 **Confirmation Set（确认集）** 做一次冻结验收。

原则：

- 参数冻结
- 指标冻结
- 事件定义冻结
- 一次验收
- 验收失败后回开发集继续研究，不在确认集上继续挑方案

---

## 15. Error Bucket 要成为日常推进方式

下一阶段每一次失败都自动归类：

A. world/state 缺信息  
B. 高价值事件没有被识别  
C. 事件识别了，但 value ranking 错  
D. POV expression 选错  
E. ranking 对，但 policy / guard 拦住  
F. 提前到了，但过早离开  
G. 人选对了，真实画面不可见  
H. 抓了这个事件，却错过更高价值的同时事件  

每周只攻最大的 bucket。

研发方向应该越来越像：

> “当前 37% 的高价值漏拍来自 value prediction error”

而不是：

> “感觉可能还是 Tree B”。

---

## 16. 分析台的作用：先服务 AgentOB 审片，控制外围扩张

现有分析台已经足够承担：

- 快速定位关键回合
- 展示事件时间线
- 叠加 Rule / model POV
- 跳转失败案例
- 收集人工判断

下一阶段优先补与 AgentOB 直接相关的能力：

- 一键定位高价值事件
- 显示 T-3 / T-2 / T-1 / T0 时各方案 POV
- 标记 good / acceptable / bad
- 记录失败原因
- 导出 Visual Eval Set

对手情报、训练建议、完整语音事实链等外围功能暂时降级，除非真实教练使用反馈明确拉高优先级。

---

## 17. 当前阶段明确暂不做

暂时冻结：

- 完整连续性叙事
- 长线 story architecture
- 明星选手 bias
- 复杂镜头语言
- 新一轮 Jev threshold tuning
- LLM routing 优化
- 更多 P0 ladder 微调
- candidate K 微调
- 大规模 Tree A 重构
- 为了统计功效盲目扩语料
- 延迟 look-ahead 进入生产 policy
- 分析台外围功能继续铺开

Oracle 可以看未来，但只能用于离线 label / upper bound / eval。

在线 / 因果导播继续严格使用 `≤T` 信息。

---

## 18. 建议的下一阶段 Milestone

### Milestone：证明“高价值镜头可以提前预测”

完成以下四个交付：

### A. Evaluation Contract v1

- 统一 event start / kill / fixed lead-time 语义
- 修正评测 / 归因窗口边界
- 区分“提前进入 / 提前离开 / 事件后反应”
- 同一命令复现配对统计与置信信息

### B. Oracle Viewing Value v0

对每个 T × alive player 生成未来 1 / 2 / 3 / 5 秒的 OracleValue。

输出：

- Oracle ceiling
- Rule gap
- Distance baseline gap
- 各高价值事件类型上的 gap

### C. Learned Value Baseline v0

只使用 `≤T` 信息训练一个简单模型预测 Future Shot Value。

先证明 ranking 是否可学。

### D. Visual Eval Set v0

建立 100–200 个真实高价值片段，用人工画面判断校准指标。

---

## 19. 当前阶段的成功标准

这个阶段不要求“已经做出职业级自动导播”。

只要求证明：

> **在高价值事件发生前，系统能够比现有 Rule 更早、更稳定地找到一个可接受 POV，并且数字上的提升能够在真实画面案例里得到解释。**

理想结果应该同时满足：

1. Oracle 与现有 Rule 之间存在明确空间。
2. 只看过去信息的 learned baseline 能明显逼近 Oracle。
3. 高价值事件 Top-1 / Top-2 提前命中优于 Rule。
4. 提升没有靠大量空等 / 乱切换来换。
5. Visual Eval Set 上能看到与指标一致的真实改善。
6. 冻结后在新的 confirmation set 上保持方向。

做到这里，再进入下一阶段：

> **如何把一组高价值镜头串成一场好看的比赛。**

那一阶段才正式引入复杂连续性叙事、镜头节奏、故事线与观众认知。

---

## 20. 给执行 Agent 的一句话

> 暂停继续微调现有 P0 / K / guard / Jev 参数。先把 AgentOB 当前目标收敛为“高价值镜头捕获”：修正提前量评测语义，建立高价值事件集与 Oracle Future Shot Value，用最简单的模型验证只靠 ≤T 状态能否预测未来值得看的 POV，并用实际主视角片段校准数字。当前 Rule 保留为 baseline，Tree A 优先作为事实特征来源。所有新策略先离线验证，不进入默认生产行为。
