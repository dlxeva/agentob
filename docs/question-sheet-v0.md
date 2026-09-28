# AgentOB 问题单 v0

**状态：** 锁定为当前实现契约（可改版本号，不随便改语义）  
**范围：** CS2 Mirage 手枪局第一回合可先跑通；结构通用于整场  
**目标：** 尽可能提前把交火/高光放进镜头，让观众看懂技术与张力（不靠画面模型）

---

## 0. 一句话架构

```
树 A（选手/队伍世界）回答：接下来世界会怎样？
        ↓ 把预测结果写成「证据包」
树 B（导播）回答：现在该给谁看、值不值得看、要不要切？
        ↓ Choice / Score / Noul
KEEP 或 SWITCH → 决策时间轴
```

- **树 A 错** → 跟错战场（预测问题）  
- **树 B 错** → 战场对了但镜头丑（编辑问题）  
两棵树分开问、分开记，才能排错。

---

## 1. 总目标 → 三道永远在问的题（树 B 核心）

| ID | 内心 OS | Jev 形态 | 输出怎么用 |
|----|---------|----------|------------|
| **B1** | 当前主事件里，哪个 POV 最能把这件事讲清楚？ | **Choice**（候选人 = 该事件绑定的 POV，并标 P0/P1） | 事件定了之后的目标 POV |
| **B2** | 未来 H 秒跟住 X，观众的预期观看价值是多少？ | **Score(X)**（含击杀可能、事件分量、因果能不能看懂、POV 是否在表达该事件） | 低分抑制乱切；高分允许抢戏。不是击杀密度单变量 |
| **B3** | 从当前 POV 切到 X，收益够不够付打断当前故事的成本？ | **Noul(Current→X)**，每条候选单独问 | 和 Hard/Soft Guard 一起决定 KEEP/SWITCH |

先选事件，再选表达该事件的 POV，最后才 KEEP/SWITCH。不要退回「十个玩家打分、谁高跟谁」。

规则层：

- **Hard Guard**（不可破）：POV 已死、目标无效、决策过期或时间倒退  
- **P0 Engagement Lock**：当前 POV 自己的开枪/补枪窗，把这场交战讲完。这是故事完整性，不是 Soft Guard  
- **Soft Guard**（明确 P0 可以覆盖）：最短停留、乒乓、普通故事延续。Soft 拦住一次本可执行的 P0 切换时要打日志  
- **Global Clutch（P0-1）** 跟全局少人方；局部 1 守多攻是 **Local Anchor（P0-2）**，两者不是同一件事  

Jev 负责事件绑定后的 Choice / Score / Noul；规则负责同一套事件顺序，避免对照时各讲各的。

---

## 2. 树 A：选手 / 队伍视角问题单（预测层）

树 A **不直接选镜头**。它只产出概率与标签，供树 B 当上下文。

### 2.1 每个存活玩家（个人）

| ID | 问题 | 输入字段（Demo 可得优先） | 产出 |
|----|------|---------------------------|------|
| **A1** | 我接下来 3～5s 更可能在干什么？ | 位置、朝向、速度、最近道具、是否持 C4 | `intent`: peek / hold / rotate / plant / defuse / lurk / unknown |
| **A2** | 我和最近敌人的「接触时钟」还有多久？ | 双方位置、掩体粗分、视线启发式（可先用距离+同区域） | `distance_time_proxy`（别名 `t_contact_s`，距离/250，不是校准后的交火时间）或分档 early/mid/late |
| **A3** | 我是不是本回合的信息源 / 尖刀 / 包点核心？ | 相对队友的位置簇、是否 entry 前方、是否 carrier | `role_hint`: entry / mid_info / lurker / anchor / carrier |

### 2.2 每条进攻–防守「线」（队伍）

| ID | 问题 | 输入 | 产出 |
|----|------|------|------|
| **A4** | 这条线（如 B-short / mid / A-ramp）接下来会不会先打响？ | 该区域 T/CT 人数、道具刚投放、距离 | `P(first_contact_on_line)` |
| **A5** | 主攻意图更像哪边？ | 出生簇、前 5～15s 路径、烟闪落点、C4 移动 | `P(site)` 或 `split`（分路） |
| **A6** | 经济/枪型会不会改变节奏？ | 手枪/强起/全起、甲、道具数 | `pace`: rushish / defaultish / late_execute |

### 2.3 v0 刻意不做（避免过早噪声）

- 长期选手人设标签、队伍剧本库、半场历史习惯  
- 需要「读心」的复杂假动作识别  

第一阶段只靠：**经济粗类 + 出生/路径 + 道具 + 距离/人数**。

---

## 3. A → B 对接（对应关系）

| 树 A 结论 | 树 B 怎么用 |
|-----------|-------------|
| 某线 `P(first_contact)` 最高 | B1 候选人权重偏向该线玩家 |
| 某人 `t_contact` 最短且是 entry | B1 倾向尖刀；B2 可偏高 |
| 中路多人 + 刚丢烟 | B1 可偏向「信息源」而非 lone lurker；双故事时降低 B1 置信度 |
| 当前 POV 所在线接触概率低 | B3（Noul）升高 → 倾向切 |
| 当前 POV 正在自己的交战/补枪窗里 | P0 Engagement Lock：继续 HOLD，把这场讲完；无关击杀不锁镜头 |
| Score 低且无更高接触线 | KEEP，不要为了动而动 |

**双故事规则（冒烟已验证）：**  
若 B1 前两名概率接近（如 0.56 vs 0.43），**禁止**只信第一名：  
记录 `dual_story=true`，默认「跟接触时钟更短的一条」，另一条进 watchlist；只有第二条 `P(contact)` 明显反超或枪已响才切。

---

## 4. 一回合时间轴：必问时刻（触发器）

不必每 tick 问 Jev。v0 在这些时刻触发树 A 更新；树 B 仅在「候选 POV 变化或 Score/Noul 可能翻转」时调用。

| 时刻 | 树 A 必问 | 树 B 必问 |
|------|-----------|-----------|
| **T0 冻结结束** | A5/A6 出生+经济先验 | B1 初始 POV（通常 T 推进核心，DU-03） |
| **T0+5s** | A1/A4 路径初现 | B1 若分路出现则重选；标 dual_story |
| **T0+10～15s** | A2/A4 接触时钟刷新 | B1+B3（冒烟点：中路簇 vs B-JT） |
| **道具落地 / 枪声 / 受伤** | A2 立即刷新 | B1+B2；交火则 B3 谨慎 |
| **击杀** | 存活与线权重更新 | 规则：trade 窗 KEEP；再 B1 |
| **下包 / 拆包开始** | A1 intent=plant/defuse | B1 跟包点核心；B2 通常升高 |
| **残局人数≤3** | 简化线 | B1 跟少人方/clutch（DU-01） |
| **回合结束前 ~3s** | — | 可选签字镜头（低优先） |

---

## 5. Liquid–NRG Mirage R1 样例（约 +10s）

**模型可见的树 A** 是手填快照，只作问题设计参考：`data/fixtures/liquid-nrg-mirage-r1/tree_a_t10.json`。

- 手枪局；混合甲；NAF/JT/Grim 有烟；NAF ~+0.4s 丢烟
- JT 在 B-apps，接触时钟 5s；malbsMd/Jorko/NAF 在中路
- `split`；两条线的 `P(contact)` 都不可忽视
- 时钟：demo 不在仓库里，不知道 `round_freeze_end` 的绝对 tick。模型字段用 freeze_end = 0，`tick = 0 + 10 * 64 = 640`。绝对 tick 的 null 只写在分析备注里

**不进模型的事后备注：** `tree_a_t10_analyst.json`（后来的 A 点下包、+15s 走位、以及「出生点推不出后来的下包」）。这些句子不能出现在发给 Jev 的 notes、evidence、summary 或带 tick 的事件里。

**树 B 题干（摘要）：**  
候选人 Grim / JT / malbsMd / NAF；问 B1/B2/B3。

**历史冒烟不能当无前瞻证据。** 早先一次实况把泄漏版夹具发给了模型，数字大约是 Choice malbsMd 0.56 vs JT 0.43、Score ~1.56、Noul 0.66。单元测试仍用这些数字做 mock。`data/derived/liquid-vs-nrg-m2-mirage/jev_smoke_r1.json` 若还在，也是那次泄漏调用的输出，不能引用成因果结果。要用模型可见夹具重跑之后，才能再谈无前瞻。

**v0 策略解释：**  
两条线都可能先打响时，镜头承诺一条，另一条留在 watchlist；B 先响枪而中路未响，才按升级条件离开主线。

---

## 6. 实现顺序（目标导向，已选定）

1. **本文档入库**（本文件）  
2. 把 R1 树 A 快照落成 JSON schema（`schemas/tree_a_snapshot.schema.json` + 一份 R1 fixture）  
3. Harness 增加 `JevEditorial` 引擎插件：只在触发器时刻调用；输出写入 `decisions.jsonl` 的 `engine=jev` 字段  
4. 同一 R1 时间轴做对照：RuleBaseline | Jev |（GOTV chase 以后再加）。口径见第 10 节。跑法见 `docs/r1-compare.md`  
5. 用对照结果改问题措辞与 dual_story 阈值，再扩到非手枪/非整图  

---

## 7. 效果标准（不是合并标准）

下面是这张问题单以后好不好用，**不是**合并门槛。Jev 比 Rule 差，也是有效结果，不能拿来挡合并。

- 第一枪发生前，目标 POV 已在正确「线」上的比例
- dual_story 时刻是否还把镜头锁死在第一名、错过另一线
- 乒乓切镜次数与 RuleBaseline 的对照
- 每个 SWITCH 能否回放当时的树 A 证据和 B1/B2/B3 数字

合并只看第 11 节。

---

## 8. 和旧 DU 种子的关系

`decision-unit-seeds.md` 里的 DU-01～10 继续当 **规则层回归测试**。  
本问题单是 **Jev/预测层的提问契约**。两者并存，各记一列。谁更好不是合并条件。

---

## 9. 实现注记（问题独立）

TypeSafe 在同一次请求里独立回答每道题，Score / Noul 看不到 Choice。因此：

- B2 按候选人各问一次「跟住此人的观赏价值」，至少覆盖当前 POV 与 Choice 前两名。
- B3 按切镜目标各问一次「离开当前 POV 去跟此人吗」。
- 双故事不每 tick 对切：主线承诺 + watchlist，只有写明的升级/失败条件才换故事。
- `Decision.confidence` 不是观赏分，也不是规则分。

---

## 10. 同输入对照（Rule 与 Jev）

验收句：**world inputs identical; initial conditions identical; decision histories diverge independently.**

两边共用「新底座」：

- 同一时刻 T 的世界状态（在写上任一臂的镜头之前）
- 同一份 `generate_candidates` 结果
- 同一套 switch-guard 版本和共用阈值（`SWITCH_GUARD_VERSION`、最短停留、乒乓窗口）

炸弹按回合截断、`is_defusing` 取消、死亡或无效 POV 必须离开，都在这层底座上，Rule 和 Jev 一起吃。对照的是「新底座 + Rule」和「新底座 + Jev」。

各臂自己演化、互不拷贝：`current_pov`、故事、watchlist。下一拍的镜头只能来自该臂自己的上一条决策。世界状态要先复制，再写入该臂的 `current_pov`。

单引擎的 parquet 路径仍在 `harness.py`，一次只跑一个引擎。R1 对照是另一条命令：`python -m agentob.r1_compare`。它在每个决策 tick 上先取 `StateBuilder.at(T)`，再用 `build_tree_a` 和 `generate_candidates` 做成共享世界，然后把复制品分别交给 Rule 和 Jev。树 A 只用这一份 ≤T 快照，不读 T 之后的 tick 或事件。

各臂的下一次 `current_pov` 只来自自己的最终动作。Jev 的 watchlist 留在 Jev 引擎里。

日志分开记建议动作（守卫之前）和最终动作（守卫之后）。Rule 和 Jev 都写。对照表 `compare.md` 把分歧标成 state / candidate / value / timing / hold / latency。

没有 `TYPESAFE_API_KEY` 时不要发实况请求。`--jev-mode auto` 会跳过 Jev，仍写出 Rule 日志，并在 `compare.md` 里给出本机实况命令。`--jev-mode mock` 或 `--jev-recorded` 用来在没有密钥时把链条跑通；mock 不是效果报告。

## 11. 合并门槛

语义（Score/Noul 绑到具体选手）、故事升级/失败、状态按回合重置、无效 POV 必须离开，这些测试在最终提交上是绿的，并且实验链条说得清、追得回，就可以合并。

不要求 Jev 打赢 Rule。Jev 更差是有效结果。

## 12. 镜头优先级梯子

镜头决策优先级见 [`ob-priority-ladder-v0.md`](ob-priority-ladder-v0.md)（Event→POV→KEEP/SWITCH；P0 高价值事件/决胜权，非纯击杀密度）。

新经验必须说明如何提升北极星，并进入现有 taxonomy。无法归类但有明确证据的新模式：先新增 Decision Unit / 修订梯子，再进代码。
