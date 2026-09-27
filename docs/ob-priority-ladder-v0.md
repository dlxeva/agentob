# AgentOB 镜头优先级梯子 v0

> Editorial policy（导播策略原则）。指导 Candidate Generator、树 B、Jev 与对照评价。  
> **先选 Event → 再选 POV → 最后 KEEP/SWITCH。** 不是给十个人打分再追 frag。

## 一句话

**P0** 决定「现在最值得发生什么」；**P1** 决定「观众现在正在理解什么」；**P2** 决定「摄像机怎样安全、稳定地表达它」。

## 当前优先：Candidate Event Set

English: the next cut is Tree A, not a wider Jev. Emit a **Candidate Event Set** (up to K=3 spatially distinct contacts) before anyone ranks a single global nearest pair into oblivion. The hard predictive metric is **First Blood Pre-roll** ([`first-blood-preroll-v0.md`](first-blood-preroll-v0.md)): at 3s/2s/1s before each round's first death, is Rule on the killer or the victim? R1–R6 baseline is **−3s 0/6, −2s 3/6, −1s 3/6**. `agree(Rule↔Jev)` is diagnostics only. This ladder still picks one primary event for the camera. Jev multi-event Choice is Tree B, later. Do not retune `CLEAR_P0` against R1–R6.

中文：下一步在树 A，不在加宽 Jev。先给出 **Candidate Event Set**（最多 K=3 个空间上分开的接触），不要在进树 B 之前只留全场最近的一对。硬指标是 **First Blood Pre-roll**。R1–R6 基线是 **−3s 0/6、−2s 3/6、−1s 3/6**。`agree(Rule↔Jev)` 只是诊断。本梯子的镜头仍只承诺一个主事件。Jev 的多事件 Choice 是下一步的树 B。不要对着 R1–R6 去拧 `CLEAR_P0`。

## 北极星

主镜最大化：**可感知的高价值回合变化**（含击杀/连杀/决胜，但不限于击杀）与 **观众能听懂的因果故事**。

不是「每个击杀都入镜」，也不是「谁杀率最高跟谁」。职业 OB（sapphiRe）找的是最激动人心、能改变局势的部分；Stage-0 没有 delay/replay 第二路，主镜要更偏「即将兑现的高价值事件」，但仍必须能讲清为什么在看这里。

对齐但不锁死实现：击杀密度是 P0 的**核心信号之一**，不是 P0 本身。

## 决策流水（强制顺序）

```
Candidate Events
        ↓
P0：哪个事件价值最高？（决胜权 / 高光权）
        ↓
P1：当前故事是否应继续 / 是否要短交代主动方？
        ↓
Which POV best expresses that event?
        ↓
P2：Hard Guard 过滤 → Soft Guard（可被 P0 覆盖）→ Noul
        ↓
KEEP / SWITCH
```

禁止退化为：十个玩家 → 分最高 → 看谁。

---

## P0 — 高价值事件 / 决胜权

优先覆盖**未来短窗口**内，最可能：

- 显著改变回合状态，或
- 产生连续高光，或
- 决定回合结果

的**事件**（再为该事件选 POV）。

击杀密度 / 刷屏潜力 = P0 的核心变量之一，不是唯一目标。  
下列也常是高价值、却未必对应「当前最高击杀概率」：lurker 截断 rotation、关键烟/闪让 execute 成立、CT 前压拿决定性信息、残局制造 timing、一个 POV 能讲完整 trade chain、低概率但一旦发生就定胜负的事件。

### P0-1 Global Clutch Priority

**全局**存活不对称：如 T alive=1 且 CT alive≥2（或对称）。  
整个回合故事就是少数人；默认压在「1」那一方。  
含：下包后全局 1v多、拆包 1v多。  
**不要**用本条处理「全局仍 5v5、仅局部 1 守对多攻」。

### P0-2 Local Multi-contact / Anchor Priority

**局部**接触结构：全局人数可能仍均衡，但某一 choke/site 上即将出现 1 守对多攻（或对称）。  
该 Anchor 拥有高「局部刷屏/表达权」，因为**局部 multi-kill opportunity + POV readability**，不是因为「全局 clutch」。

选 POV 时预测的是：

> 哪个视角最可能**完整呈现**下一次高价值接触？

`nearest facing defender` 只是 v0 **feature**，不是方法论。至少还应考虑：`t_contact`、LOS/facing、预计进入视野的敌人数、weapon、是否被 flash、smoke/molotov 隔断、crossfire、易被 trade、HP、附近队友。  
例：全白最近的 A vs 稍远但 choke 上架着三人准星的 B → 真 OB 选 B。

### P0-3 Engagement Lock（交战锁定）

已建立的交战 / 补枪窗属于 **P0**，不是观感护栏。

当前 POV 开枪 → 击杀 → 第二敌人即将 trade → **继续 HOLD**，直到窗口结束。  
目的是把高价值事件**讲完整**；即时事件价值通常高于另一个尚未兑现的潜在事件。

### P0-4 下包与其他决胜事件

下包瞬间：若包手仍是 **Global Clutch** 里的「1」，继续跟；否则回到 P0 事件排序（人数已均衡、包手已死等）。  
道具波使 execute 成立、关键信息位等，同样先成 Candidate Event，再进 P0 排序。

**状态信号（喂树 A / candidates）**：alive by side（全局）、局部 site/choke 人数与朝向、bomb planted、t_contact、LOS/facing/weapon/HP/util、FIRE/util wave、death just happened、trade window。

---

## P1 — 回合主故事（理解权）

在不牺牲明确 P0 事件的前提下，让观众知道「现在在干嘛」。

- 跟 **initiative holder**（当前主动制造状态变化的一方/一条线）。多数时候是 T 推进线；**T bias 是 prior，initiative 才是原则**。CT AWP 前压、双人抢中、反清等时，主动权在 CT。
- execute 前：短交代「他们在组道具波」，再翻到表达该事件的最佳 POV（常落到 P0-2）。
- 双故事：primary + watchlist；一台相机，不乒乓。

P1 回答：当前故事是否应该继续？是否需要一次短交代再交回 P0？

---

## P2 — 摄像机安全与稳定（表达约束）

P2 **不管**「这个故事值不值得继续」——那是 P0/P1。P2 只防止系统做傻事。

### Hard Guard（任何情况不可违反）

- POV 已死亡 / 目标无效  
- decision 已过期、状态时间戳倒退  
- 非法目标等

### Soft Guard（可被明确 P0 覆盖）

- min dwell、ping-pong penalty  
- 普通 story continuity（非 Engagement Lock）  
- latency / stale 的软惩罚  

规则：**P0 可以突破 Soft Guard；Hard Guard 永远执行。**  
Soft Guard 拦住一次本可执行的 P0 切换时，必须打日志（对照「hold 是否害了高价值事件」）。

---

## POV 选择（在 Event 之后）

对每个 Candidate Event 维护：

- `P`（发生概率）、`Impact`（回合影响）  
- 该事件下各候选 POV 的 **表达分**（可读性 / 能否看清因果 / multi-kill opportunity）

导演先定主事件，再在该事件的 POV 列表里选表达最好的；禁止跨事件直接比「谁更像要杀人」。

---

## Jev 三问（绑定候选，不锁死击杀密度）

| 问 | 含义 |
| --- | --- |
| **Choice** | 候选 POV A/B/C 哪个最值得跟（选项带来自当前主事件的表达候选，并标 P0/P1） |
| **Score(X)** | 若未来 H 秒跟随候选 POV X，观众获得的**预期观看价值**（可含：看到击杀/multi-kill 的可能、事件重要程度、能否理解因果、POV 是否表达该事件）。**不是**「击杀密度期望」单变量 |
| **Noul(Current→X)** | 从当前 POV 切到候选 X，收益是否足够覆盖打断当前故事的损失 |

可对多个候选分别 Score / Noul，再与 Choice 一起决策。

---

## R1 对照映射（仅作 debug 假说）

接触段更好 / 下包都差 / hold 层偏多 —— 可用来**追查**失败层，**不是**评价标准。

真正评价：先问「这个镜头好不好」，再问「为什么」；禁止「符合 P0 所以算好镜头」（避免理论自我证明）。

---

## 新经验如何进代码

新经验必须说明它如何提升北极星，并进入现有 taxonomy（P0/P1/P2、Event→POV、Hard/Soft Guard、Decision Unit）。

无法归类但有明确证据的新模式：先新增 Decision Unit / 修订梯子，再进代码。  
不为保护 taxonomy 丢掉真实 OB 知识；也不允许无归属的随口 if 直接进实现。

## 非目标（Stage-0）

- 每个击杀 100% 入镜（职业也做不到；无 delay 路）  
- 第三人称 / 道具特写花活（更后阶段）  
- Player Ranking 式自动追 frag（本梯子明确禁止）
