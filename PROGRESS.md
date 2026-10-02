# Progress Log

> 里程碑级事件时间线。只记转折点，不记每次讨论。

---

## 事件时间线

### 2026-10-02 · 正式实验协议下达

板子下达正式实验协议，确立本轮的四个纪律：因果边界（≤T 信息、新增行为默认关闭）、
先恢复评测条件（区分旧复现语料与新留出比赛，冻结代码/模型/配置/数据清单）、
四组对照（原基线 / P0 最短停留 / closing_speed / 两者组合）、
验收纪律（开发集选定方案后冻结，再用新留出比赛验收；不反复挑方案）。

### 2026-10-02 · 四组对照完成，全部「尚未证实」

`docs/ab-closure-v0.md`。开发集（validation 10 场 / 210 回合）：

| arm | FB −3s | 切换 | 提前离开 |
|---|---|---|---|
| baseline | 48.6% | 4619 | 11 |
| p0_hardened | 47.6% | 3700 (−20%) | 22 |
| closing_speed | 48.6% | 4724 | 11 |
| p0_cs | 49.0% | 3783 | 23 |

参考集（train 20 场 / 449 回合）上三个改动分别为 40.5% / 39.4% / 40.1%（baseline 41.2%）。
**判决：三个改动全部尚未证实，均不开启默认。** 副产物发现：开发集命中率（48.6%）
系统性高于参考集（41.2%）——这批 validation 本身更"可预测"。

### 2026-10-02 · 副产物：`rank28` 是唯一两 split 都正向的改动

配置扫描（`cfg_sweep.py`）：`contact_rank_override = 2.8`（把 `approaching_contact`
的 P0 优先级从 5 压到 2.8，越过 `local_anchor` 的 3）。
validation 106/210 vs orig 102/210；train 189/449 vs 185/449 —— **两处都 +4**。
`both`（叠加 dedup none）作废：dev +8 / train −2，过拟合证据。

### 2026-10-03 · 留出集 21/21 下载与解析完成

留出集 `hf-holdout-v2.json`：21 场 / 458 回合 / 9.9 GB / patch 14141，
与开发集**无队伍重叠**。此前受限于 HLTV test 5 张被 Cloudflare 拦截，
协议 §7 曾记录"没有新留出验收"——该限制在此时解除。

### 2026-10-03 · 留出集验收：`rank28` 未通过

`docs/holdout-verdict-v0.md`。21 场 / 463 回合（有首杀）：

| 档 | FB −3s | ：killer | ：victim | 切换 | 提前离开 |
|---|---|---|---|---|---|
| `orig` | 203/463 **43.8%** | 105 | 98 | 9027 | 48 |
| `rank28` | 205/463 **44.3%** | 104 | 101 | 8641 | 57 |

差 **+0.43pp**（1 SE ≈ 3.3pp）；**McNemar：+34 / −32，χ²=0.015，p=0.902**。
全部击杀 −3s 预滚 48.3% → 47.8%。
**判决：尚未证实，保持 OFF。至此四个候选改动全部未通过，零改动仍是最优解。**

### 2026-10-03 · 项目整体迁移至外置盘

内置盘 228 Gi 已用 181 Gi、**仅剩 15 Gi**。执行迁移（D-008）：

- 代码 → `/Volumes/ORICO/Projects/agentob/`（跨越盘拷贝 ~395 MiB，`.venv` 未随迁）
- 语料 → `/Volumes/ORICO/Projects/agentob-corpus/`（同卷移动，瞬时）
- `.venv` 在新位置用同一 Python 3.11.15 重建，依赖版本对齐
- 68 个文件的绝对路径引用改写
- 原内置盘副本移入隔离区（可回滚）
- **内置盘可用 15 Gi → 28 Gi**

顺带处理了内置盘的其他大块缓存（隔离到 `Transfer/quarantine-20261003/`）：
Xcode iOS DeviceSupport 5.7 G、CoreDevice 容器缓存 4.5 G、pnpm store 2.2 G、
pip 662 M、Homebrew 351 M、ms-playwright 539 M。

### 2026-10-03 · FLG 立项

在仓库内 `flg init`，建立四件套 + `项目进展.md` + `ANCHORS.md`（D-009：不走 Vault）。

---

## 文档演化

### 留出集裁决

- **File:** `docs/holdout-verdict-v0.md`
- **Role:** 留出集验收的判决书（含冻结指纹、结果、统计检验、复跑命令、局限）
- **Provenance:** internal
- **Created:** 2026-10-03
- **Supersedes:** `docs/ab-closure-v0.md` §7 的"没有新留出验收"结论
- **Why:** 协议 §3 的最后一步：开发集选定方案后，用新留出比赛验收。此前因 test 5 张
  被 Cloudflare 拦截而无法执行；留出集 21 场到位后补做。
- **Status:** active

### 四组对照闭环

- **File:** `docs/ab-closure-v0.md`
- **Role:** 四组独立时序对照的可复跑报告（含具体回合差集、口径缺陷记录）
- **Provenance:** internal
- **Created:** 2026-10-02
- **Supersedes:** 无
- **Why:** 协议要求的"可复跑报告"；同时记录了主指标口径的缺陷（§5.6）
- **Status:** active

### 接手说明（真实 Mirage 语料 v5）

- **File:** `docs/HANDOFF-real-mirage-v5.md`
- **Role:** 语料/实验资产的总接手说明；记录 `los`/`nav_distance` 为 null 的缺口（§5/§6）
- **Provenance:** internal
- **Created:** 2026-10-02（v0–v5 迭代）
- **Supersedes:** 早期 HANDOFF 版本（v0–v4）
- **Why:** 让接手的 Agent/人知道资产在哪、哪些结论不能过度解读
- **Status:** active

### VOD 多模态评测（转播画面侧）

- **File:** `docs/vod-eval-r1r6/`
- **Role:** tick↔VOD 标定、事件级数据表、Case Book、逐问汇总；官方导播同口径 −3s 仅 1/5 的证据来源
- **Provenance:** internal + external（含真人导播画面 OCR）
- **Created:** 2026-10-02
- **Supersedes:** 无
- **Why:** 提供"真人导播长什么样"的参照，暴露主指标口径的掺水
- **Status:** active

### 语音可行性研究

- **File:** `docs/voice-in-demos-v0.md`
- **Role:** CS2 demo 是否含语音的实测结论（HLTV/Valve 匹配 demo **不录**；第三方平台有）
- **Provenance:** internal
- **Created:** 2026-10-02
- **Supersedes:** 无
- **Why:** 纠正"demo 里应该有语音"的假设；记录 BPSC 容器逆向结果
- **Status:** active

### 语音重转写交接需求

- **File:** `docs/voice-retranscribe-spec.md`
- **Role:** 换更大 ASR 模型重跑语音转写的交接需求（现成资产清单、命令、验收标准、已知坑）
- **Provenance:** internal
- **Created:** 2026-10-02
- **Supersedes:** 无
- **Why:** 当前 whisper 转写仍有幻觉残留（固定句在静音处循环），需换模型重跑
- **Status:** active

### 指标定义与归因口径

- **File:** `docs/metric-definitions-v0.md`
- **Role:** 指标定义与归因纪律（命中类≠覆盖类禁止相减；`pov_role` 必须拆分）
- **Provenance:** internal
- **Created:** 2026-10-02
- **Supersedes:** 无
- **Why:** 防止跨口径混算造成的假结论
- **Status:** active

### 外置盘工作区约定

- **File:** skill `devops/orico-workspace`
- **Role:** ORICO 外置盘的目录约定、迁移流程、隔离区（quarantine）规范
- **Provenance:** internal
- **Created:** 2026-09-22（建立）
- **Supersedes:** 无
- **Why:** 内置盘空间紧张，需要一套"体量产物一律外置"的稳定流程
- **Status:** active


### 2026-10-03 · 迁移后核对与更正

`171696f` / `a5bff43`。核对留出集判决 §2「模型」行，发现误导：`ab_runner.py`
**无 `--contact-ranker` 参数**，42 个产物目录无模型痕迹 → 原行保留 + 另立 §5.1 更正。
副产品：暴露 `scikit-learn` 只在 optional extras 而迁移后 venv 未装。
另修 `docs/voice-retranscribe-spec.md` 的操作型路径。

### 2026-10-03 · 可见性字段实测（C 实验）

`a2ce10d` / `27b171e`。`tools/field-inventory/los_vs_spotted.py` + `docs/los-vs-spotted-v0.md`。

- 敌方对样本 131,223；`los_proxy=1` 中**仅 3.0%** 被引擎标记发现
- **mask 92%（3,810/4,142）非空行挂在已死亡玩家身上** → 不能当"当前可见性真值"
- 分层（同/不同区域）差 +7.7pp，**样本高度相关，不足以单独定案**
- `los_proxy` 实为 `mutual_facing_30` 的子集（无遮挡项）→ 头号待办改为"**引入遮挡这个概念本身**"
- 过程中修脚本 bug：解析产物用裸名 `yaw`/`pitch`，脚本却去要 `m_angEyeAngles`，导致 `los=1` 恒为 0（假空结果）

### 2026-10-03 · 分析台：能力梳理 + 回合摘要接进播放器

`9b5cb99` / `80b9aed` / `63d4e13`。

- 关键回合识别（多杀/残局/弱装备取胜/翻盘/接近），`build_summary.py` **直接 import 识别脚本，一行不复制**
- 播放器新增右栏「回合摘要 · 这场发生了什么」，点击摘要行**真跳回合**
- 新增深链 `#<demoId>?r=<回合号>`（5 用例全过：正常/无参/越界/合法/非法）
- 顺带修既有 bug：回合时长把绝对结束时刻当长度（R12 显示 1405s）→ 改 `(t1−t0)/TICK_RATE`
- 撤回一个假警报：曾疑 `tickRate=64` 写错，用冻结时长反推 1280 tick / CS2 冻结 20 秒 = 64.0 Hz ⇒ 正确

**此线后来按板子 2026-10-03 指示降级**（"先就先这样吧"），回到导播主线。

### 2026-10-03 · 三臂对照实验（rule / jev / deepseek）

`b52b021`。`tools/arm-compare/{run_arms.py, deepseek_client.py}` +
`tools/causal/future_tail_invariance.py` + 测试套件版。

- `JevEditorialEngine` 本就支持注入 client → **jev 与 deepseek 用同一个引擎类，唯一变量是"回答那三个问题的脑子"**
- 防作弊三机制：`CapturingClient` 抓真正发给模型的 payload/questions、逐条哈希落日志、
  `future_leaks` 扫描 payload 里任何 `tick > T` 的内容
- 干跑审计全绿：`world_mismatch` 全 0、`payload_identical` 2/2、`future_leaks` 全空
- 首轮结果：DeepSeek 与 rule 建议一致 **96.9%**，jev 与 rule **87.3%**
- 成本：jev 305 ms/次（1 秒预算下余量 70%）、**deepseek 932 ms/次（余量仅 7%）**

**该轮"模型没用"的结论后来被证伪 —— 见下条。**

### 2026-10-03 · D-012：明确排除「延迟缓冲 + 短未来 look-ahead」

`3dc118b`。板子指出真实直转播**本身允许延迟**，所以 AI 理论上可合法看见很短的未来。
**记录为「已知可行、主动排除」**，理由不是违规：延迟模式把问题从**预测**换成**选取/剪辑**
（难度低一个量级，且我们已有 oracle 工具），而**延迟模式下的成功不能证明预测模式下的能力**。
同时记下：若将来做它，现有 `future_tail_invariance` 恰恰是禁止 look-ahead 的，须换成独立检验。

### 2026-10-03 · 题面污染：模型侧对比全部作废

`72a5eee` / `8f167df`。板子质疑"DeepSeek 会不会因为包含了我们项目上下文才和规则几乎一样"。

dump 真实 payload（22,067 字符）后确认**三处把答案摆在模型面前**：
`generated_candidates[].score`（我们算好的排序分）、候选与 `primary_event.priority`（`P0-2` 标签）、
以及 `questions[choice].criteria` 里被拼进去的 `event=local_anchor P0-2 expression=0.62`。
**第三处最严重：criteria 直接写在题目里。**

新增 `--strip-model-cues`（默认关闭）。实测同一模型脏/净对照：

| | 结果 |
|---|---|
| 意图改变的决策点 | **49/482 = 10.2%** |
| 与规则一致率 | 97.1% → **90.7%** |
| 净化后脱离规则 | **40 次** |
| 净化后跟随规则 | 9 次 |
| 画面实际变化 | 36/482 = 7.5% |

**逐条看那 49 个点：每一行"脏"那一列都正好等于规则那一列。**
→ **题面里摆着我们的分数时，模型就选我们的答案；拿掉分数它才开始自己判断。**

**作废范围精确**：`ab_runner.py` 用纯 `RuleBaselineEngine`、零模型调用
→ 四组对照与留出集判决**不受影响**；受影响的只有"模型臂"的结论。

### 2026-10-03 · 修一个让审计形同虚设的 bug

`18c4ead`。发现于净化跑批（rule+jev）：`audit.json` 里**根本没有 `future_leaks`**。

根因：`future_leaks` 被写在 `if len(model_arms) == 2:` 分支里 ——
`payload_identical` 确实需要两个模型臂，但 `future_leaks` 只是**每个模型臂各自**的因果检查。
**后果：净化那次跑批（本次实验最关键的一次）防作弊检查实际上没执行，而报告会看起来"审计通过"。**

已修 + 从日志逐条 `model_call.future_leaks` 补算（未重跑）：
三臂 `{jev: [], deepseek: []}`、净化 `{jev: []}` —— 均为空。

### 2026-10-03 · 评估单元从「回合」拆细到「击杀」

`4d1b1f4`。板子判断："我们很多样本了，只是没有把样本拆细。"**核对后完全正确。**

旧口径只取每回合首杀（30 场 648 单元），而同一批日志有 **4,333 次击杀**。
新增 `tools/judge/per_kill_audit.py`：`cover_t0` / `cover_pre` / `any_in_win` / `arrive`，
**只统计决策覆盖范围内的击杀**（第一版 bug：全场 146 击杀全算进，而决策只覆盖 R1–R6），
按场次聚类的稳健 SE + 同场同 tick 配对。

**结果：四个候选改动的命运被重写。**

| 改动 | 旧判决（每回合·首杀） | 新判决（逐击杀 · 30 场 / 4,333 击杀） |
|---|---|---|
| `p0_hardened` | 尚未证实 | **−3.34pp（t=−8.13）→ 明确更差** |
| `p0_cs` | 尚未证实 | **−3.60pp（t=−8.46）→ 明确更差** |
| `closing_speed` | 中性 | **中性（−0.30pp）→ 一致** |
| `rank28` | +0.43pp，p=0.902（略好） | **留出集 −1.20pp（t=−2.09）· 开发集三指标全负** |

**`both`（去重 none + rank28）是唯一统计站住的正向改动**：`cover_t0` **+2.27pp（t=4.44）**，
且 `both > 各自单独` → 印证"两道闸串联"。**但它买的是"击杀当刻在场"，不是"提前到场"**
（`cover_pre` 只 +0.63pp，不显著）。

**"零改动最优"方向未变，但理由换掉**：不是"改动没效果"，是"改动有可测的负效果"。

### 2026-10-03 · 逐击杀归因：一个结论扛住、两个"双赢"没复现

`8f8a911`。`tools/tree-b-attribution/attribute_kills.py`（**复用老脚本 `classify`，一行不复制**）。

- **扛住**：`A_miss` 在四个配置里都是最大损耗层（36.7 / 39.7 / 48.2 / 41.5%）
- **没复现**：旧报告称 `rank28`"命中 +4、切换降 5%、第一次双赢"
  —— 逐击杀口径下三指标全负且全不显著
- **方法论副产品**：粗单元在放大 split 间噪声（首杀口径 validation 36.7% vs train 48.2%，
  差 11.5pp；全击杀口径 39.7% vs 41.5%，差 1.8pp）
- 更正一处长期口误：**"六成漏拍"是错的** —— 59.4% 是 **A_miss 内部**"半径内没进 Top-K"的比例，
  A_miss 本身是 36.7% / 48.2%

### 2026-10-03 · 提前量归因：守卫与召回双双被否证

`5503866`。`tools/judge/lead_time_attribution.py`。

| 假设 | 实测 | 判决 |
|---|---|---|
| 守卫 `MIN_DWELL = 192 tick = 3.0 秒` 恰等于提前量窗口，两者物理冲突 | 未到场 1,150 里"想切被拦"仅 **67 = 5.8%** | **否证** |
| 召回层太窄 | 松开去重后"只认出一人" 14.4%→11.7%，但**提前到场率不动**（73.1%→73.3%），"两人都在候选"反而 9.2%→12.6% | **否证** |

**→ 瓶颈在选择层**（Tree B 决定"此刻该不该切"）。且现有两个杠杆都推不动提前量：
唯一的选择层开关 `rank28` 单用三指标全负；`both` 只提"击杀当刻在场"。

**指向的下一步**：现状评分函数奖励"此刻该看谁"，**没有任何一项奖励"再过两秒会有事"**
→ 把提前量变成评分函数里的**显式目标**。

---

## 文档演化（本轮新增）

### 逐击杀判决口径

- **File:** `docs/per-kill-verdict-v0.md`
- **Role:** 评估单元从回合拆细到击杀的定义、四个候选改动的新判决、边界说明
- **Provenance:** internal
- **Created:** 2026-10-03
- **Supersedes:** `docs/holdout-verdict-v0.md` 的逐回合判决口径（**不是推翻其数据，是换更细的单元**
  并说明两个口径可以指向相反方向）
- **Why:** 旧口径只取每回合首杀，扔掉 99% 信息；换单元后 p0_hardened/p0_cs 由"尚未证实"转为"明确更差"
- **Status:** active

### 逐击杀归因

- **File:** `docs/per-kill-attribution-v0.md`
- **Role:** 归因阶梯在新单元下的重跑；A_miss 仍在、rank28"双赢"未复现、`both` 是首个站住的正向改动
- **Provenance:** internal
- **Created:** 2026-10-03
- **Supersedes:** `docs/fb-attribution-v1.md` 的份额数字（阶梯定义不变，单元变）
- **Why:** 已证明换单元会翻转判决，旧归因的份额在当依据前必须重跑
- **Status:** active

### 提前量归因

- **File:** `docs/lead-time-attribution-v0.md`
- **Role:** 为什么镜头不在击杀前到场 —— 守卫（5.8%）与召回（松开后不动）双双否证，瓶颈在选择层
- **Provenance:** internal
- **Created:** 2026-10-03
- **Supersedes:** 无（新问题）
- **Why:** `both` 已把召回与选择两道闸都开了却推不动提前量，需要定位它到底卡在哪一层
- **Status:** active

### 题面污染

- **File:** `docs/prompt-contamination-v0.md`
- **Role:** payload 里带着我们自己算好的分数与优先级标签，导致"模型 vs 规则"对比整体失效；
  含净化方法、量化后果、作废范围、污染分层（L1 候选名单 / L2 排序 / L3 原始状态）
- **Provenance:** internal
- **Created:** 2026-10-03
- **Supersedes:** 三臂对照实验首轮的头条结论（"DeepSeek 没用"、"Jev 在 Tree B 上无独立判断"）
- **Why:** 一个会反复咬人的坑：任何"模型 vs 规则"对比，若题面带着规则算出的排序，该对比无效
- **Status:** active


### 2026-10-03 · 采纳 PR #18：目标收敛为「高价值镜头捕获」

板子提交 PR #18（纯文档，+672/−0，`docs/next-stage-high-value-shot-capture-v0.md`），
并指示"**目标按照这个 PR 做**"。已合并（merge commit `51c5079`）。

**目标收敛**：从泛化的"继续优化自动导播"改为

> **AI 能否用 ≤T 的信息，在高价值事件发生前预测"哪里要出事、值不值得看、哪个 POV 最能表达"。**

**该 PR 同时纠正本项目此前四处结论**（均已核实并接受）：

| # | 纠正 | 核实结果 |
|---|---|---|
| 1 | **`cover_pre` 语义混合** —— 把"真提前预判 / 短暂路过 / 交火后反应"混成一个布尔值 | ✅ 核实：定义是"窗口内任意时刻（严格早于击杀）覆盖过"，确实会把"交火开始后系统才反应"记成提前 |
| 2 | **结论无法一条命令复现** —— 配对 t 值与多重比较阈值靠手算 | ✅ 核实：`per_kill_audit.py` 里 `paired`/`McNemar` 匹配数 = **0** |
| 3 | **"召回 / guard 已永久证伪"写过硬** | ✅ 接受：该否证的判据正是 #1 的混合指标，**逻辑上有洞**。已收窄为"预期收益有限，选择层优先" |
| 4 | `both` 只证明开发集 `cover_t0` 正向；开发集已成 development data，确认性结论仍需新 confirmation set | ✅ 接受 |

**由此产生的动作**：
- **D-015 加更正**（"不再投入"作废，"选择层优先"保留为排序）
- **D-016 立项**：采纳该目标
- **FRAMING 重写目标 / 边界 / 评审对象 / 成功标准 / 约束 / 开放问题**
- **SNAPSHOT 换阶段**，Next Actions 改为 A/B/C/D 四个交付

**本阶段第一优先级：A（Evaluation Contract v1）** ——
**评测语义不修，后面所有数字都不牢。**


### 2026-10-03 · A 交付完成：Evaluation Contract v1

PR #18 §18 的第一个交付。**解决了它指出的两个已证实缺陷。**

**① 评测语义重写为四态口径**（`tools/judge/event_window.py` 为唯一实现）：
`predict` / `pass_by` / `react` / `miss`，四条不变式 + 9 条测试。

实测（30 场 / 4,354 事件·臂）：

| 契约口径（orig）| 占比 |
|---|---|
| `predict`（真提前预判）| **57.5%** |
| `pass_by`（路过就离开）| **15.0%** |
| `react`（交火后才反应）| 6.9% |
| `miss` | 20.5% |

**旧 `cover_pre` 73.3% ≈ predict 57.5% + pass_by 15.0%（72.6%）**
→ **那 15pp 根本不是提前量，是"路过"。这正是 PR #18 §2 指出的问题，现已量化。**

**② 统计可复现**（`tools/judge/paired_stats.py`）：聚类稳健 SE + DEFF + 配对 t +
McNemar 翻转计数 + **自动多重比较阈值**，一条命令输出。

**验收：旧文档数字已能重算并对上** —— `both` cover_t0 **+2.25pp/t=4.45**（旧 +2.27/4.44）、
`none` **+0.64pp/t=2.99**（旧 +0.65/2.98）、`rank28` **−0.32pp/t=−0.59**（旧同）。

**同时更正一处旧错误**：`per-kill-verdict-v0.md` 的 "Bonferroni 阈值 t≈2.39（family=9）" ——
**2.39 对应 family=3**；family=9 应为 **2.773**。已改为工具自动计算。

**实现中发现并修掉两个真 bug**：
1. `classify_state` 漏采窗口起点的 POV —— POV 是阶跃函数，相机若在窗口前就设好、
   窗口内无新决策，会被误判成 `miss`。
2. 事件主键撞键 —— 同一 tick 可能多人同时死（多杀簇），`(match,event_tick)` 不唯一。

**另一条发现**：**40.5% 的事件 `lead_time` 撞到 6 秒窗口上限**（`lead_time_capped`）
→ 引用 `lead_time` 时必须同时报这个比例，否则会把"窗口不够长"当成"提前量很大"。

**→ 下一步：B（Oracle Viewing Value v0）。**


### 2026-10-03 · B 交付完成：Oracle Viewing Value v0

PR #18 §18 的第二个交付，回答它 §5 的核心问题：
**"当前 Rule 离理论可实现上限到底还有多少空间？"**

新增 `tools/oracle/viewing_value.py` —— 完全离线的上帝视角评估器（合法读未来，
绝不进入生产决策）。粒度 = **每时点 T × 每个存活玩家**，与已有的 `oracle_fb.py`
（每事件、旧口径分层上限）不是同一个东西。

**结果（30 场 / 115,548 个决策时点）：**

| H | Oracle 上限 | Rule | 距离基线 | 随机 | **Rule 已抓** |
|---|---|---|---|---|---|
| 1s | 0.129 | 0.081 | 0.075 | 0.043 | **44.6%** |
| 2s | 0.236 | 0.149 | 0.140 | 0.082 | **43.9%** |
| 3s | 0.330 | 0.209 | 0.199 | 0.118 | **42.9%** |
| 5s | 0.496 | 0.314 | 0.302 | 0.188 | **41.1%** |

**核心答案**：Rule 只抓住约 **41–45%** 的可达空间，**还有约六成没拿到**
→ **继续建预测器有意义。**（PR 设想的"差距很小则堆模型无意义"不成立。）
regret 的聚类 SE 0.001–0.004，`regret/SE ≈ 45×`，不是噪声。

**但要警惕的一条**：**距离基线（只看谁离敌人最近）已抓 37–38%**，
几乎是完整 Rule 的 85% → **Rule 相对朴素基线的净增只有 5–7pp。**
这与此前"排序类改动无效，因为都在重算距离已给过的信息"的发现一致，
**这次是它的量化形式。**

**Rule 的强项与弱项**：几乎总在前三名（87–94%），但只有约一半时候是第一名（52–56%）；
随 H 变长而变差（56.4% → 52.2%）→ **更擅长"此刻"而不是"接下来"**。

**修掉一个自己的 bug**：`rule_is_top1` 报 93.3% 而 `∈T3` 只报 47.4% —— 不可能同时成立。
根因：86.6% 的时点 Oracle 上限为 0，此时任何玩家并列第一，`>=` 让 top1 平凡为真。
改为 tie-aware 并把"有信号/无信号"分开报。

**→ 下一步：C（Learned Value Baseline v0）。**

---

*Created: 2026-10-03*
*Last Updated: 2026-10-03*
