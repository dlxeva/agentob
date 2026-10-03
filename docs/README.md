# Project Materials Index

> 本目录存放项目素材：调研报告、实验报告、背景资料等过程性文档。
> FLG 不扫描也不审计 docs/，这里不是正式账本，是参考区。
> 当素材与正式账本冲突时，以账本为准。
> 用这个文件作为索引，让接手的 agent 一眼看到 docs/ 里有什么。

## 本阶段目标与契约（最高优先级 · 2026-10-03 起）

- [project-completion-v0.md](project-completion-v0.md) — **项目完成度评估（判断，非测量）**：整体**约 60%**（建东西 ~75% / 回答问题 ~40%）。三块交付：播放器 ~90% · 引擎 ~45% · 评测 ~75%；本阶段 A/B/C 完成、D 未开始。含两次"拆墙"记档（题面污染 / 口径 bug）与**剩余三个真问题**（能不能预测 / 好不好看 / 菜单缺口 5.4%）。**每完成一个字母交付或推翻一次结论就更新。**
- [engine-reach-v0.md](engine-reach-v0.md) — **引擎真可达集合（三层菜单）**：`默认绑定 66.6% → 接触集 85.9% → 引擎可达 97.4%`（oracle 上限）。四段阶梯：绑定档漏 **23.5%** / 接触集档漏 **18.8%** / 真召回缺口 **5.4%**。**更正 `menu-recall-attribution-v0.md` 的 19.9%（高估 3.7 倍）与上限 80.5%。结论：菜单不是主要瓶颈，选择质量才是（GBDT 60.6% vs 上限 97.4%）。**
- [menu-recall-attribution-v0.md](menu-recall-attribution-v0.md) — **用新口径重做「菜单为什么漏人」**：**47.4%** 在菜单里、**8.0%** 规则本不该看、**24.7% 提到了却没绑给他**（便宜档）、**19.9% 压根没提**（真召回缺口）。**把菜单从绑定玩家扩到参与者，上限从 44% 抬到 71%（+27pp）；但光扩不重训模型是负收益（34.4%→30.9%）→ 两步必须同做。**
- [menu-cost-v0.md](menu-cost-v0.md) — **菜单的代价（回应「Jev 什么水平」）**：把模型也关进同一份候选名单。**菜单吃掉约 53–56pp 的可达空间**（连上帝视角都从 100% 掉到 44–47%）；但 **GBDT 在菜单内仍赢 rule +13~18pp** → C 的结论站住，且**候选名单（L1）升为本阶段最大杠杆**。

- [learned-value-v0.md](learned-value-v0.md) — **C 交付（learned baseline，本阶段第一个"真赢了"的结果）**：一个 16 特征的 GBDT **只用 ≤T 信息**，在"未来 1 秒谁会卷进事"上拿到 **67.1%** 可达空间，现有 Rule 45.8%、距离基线 39.9%。配对 t=16.28（vs rule）/ 12.36（vs distance），远超校正阈值。**这活儿是可学的。** 工具 `tools/oracle/learned_value.py`。

- [oracle-viewing-value-v0.md](oracle-viewing-value-v0.md) — **B 交付（Oracle 上限）**：每时点 × 每存活玩家的未来价值。**答案：Rule 只抓住约 41–45% 的可达空间，还有六成没拿到 → 继续建预测器有意义。** 但**距离基线已抓 37–38%，Rule 相对朴素基线净增只有 5–7pp**。工具 `tools/oracle/viewing_value.py`。

- [evaluation-contract-v1.md](evaluation-contract-v1.md) — **评测契约 v1（**v1 已实现**）**：三个时间锚点、到场四态（predict/pass_by/react/miss）、固定提前时点命中、fail-closed 边界纪律、**可复现性硬要求**、事件价值分层。**产出任何"提前量"数字前先读这份。**

- [next-stage-high-value-shot-capture-v0.md](next-stage-high-value-shot-capture-v0.md) — **本阶段目标与计划（PR #18，已合并 `51c5079`）**：目标收敛为「高价值镜头捕获」；四个交付 A(Evaluation Contract v1) / B(Oracle Viewing Value v0) / C(Learned Value Baseline v0) / D(Visual Eval Set v0)；**含对本项目此前四处结论的纠偏**。**开工前先读这份。**

## 第二轮结论（2026-10-03，口径待修）

- [per-kill-verdict-v0.md](per-kill-verdict-v0.md) — ⚠️ **口径待修**（`cover_pre` 混合语义，见上）—— **候选改动判决**：评估单元从「每回合」拆细到「每次击杀」，配对 SE 3.4pp → **0.41pp**。`p0_hardened` / `p0_cs` 由"尚未证实"转为**明确更差**（t≈−8）；`ranking28` 未复现；**`both` 是唯一统计站住的正向改动**（cover_t0 +2.27pp, t=4.44）。
- [lead-time-attribution-v0.md](lead-time-attribution-v0.md) — ⚠️ **口径待修** —— **提前量归因**：守卫假设（`MIN_DWELL`=3.0 秒=提前量窗口）只解释 **5.8%，否证**；召回层松开后提前到场率不动，**也否证** → **瓶颈在选择层**。**决定下一步往哪改时读这份。**
- [prompt-contamination-v0.md](prompt-contamination-v0.md) — **题面污染（模型对比的准入门槛）**：payload 里带着我们自己算好的分数与 `P0-x` 标签 → "模型 vs 规则"对比整体失效。净化后同一模型决策变 10.2%、与规则一致率 97.1%→90.7%。**做模型对比前必读。**
- [per-kill-attribution-v0.md](per-kill-attribution-v0.md) — **归因阶梯（逐击杀口径）**：`A_miss` 仍是最大损耗层（四个配置全部）；`rank28` 旧报告的双赢**未复现**；粗单元会放大 split 间噪声（11.5pp → 1.8pp）。

### 第一轮结论（历史，口径已被取代）

- [holdout-verdict-v0.md](holdout-verdict-v0.md) — 留出集验收判决书（**逐回合口径**）：四个候选改动"尚未证实"，零改动胜出。含冻结指纹、McNemar 检验、复跑命令。**其"尚未证实"的读法由粗单元造成，当前口径见上。**
- [ab-closure-v0.md](ab-closure-v0.md) — 四组独立时序对照的可复跑报告（开发集 + 参考集，含具体回合差集）。§5.6 记录了主指标口径的缺陷。

## 语料与资产

- [HANDOFF-real-mirage-v5.md](HANDOFF-real-mirage-v5.md) — 真实 Mirage 语料 v0–v5 的总接手说明；§5/§6 记录 `los`/`nav_distance` 为 `null` 的缺口。
- [real-mirage-corpus/](real-mirage-corpus/) — 语料报告、预注册（`prereg/`）、数据与复现脚本说明。
- [analysis-toolkit-v0.md](analysis-toolkit-v0.md) — 从解析到 Rule/Jev 对照、评测与双视角审片的命令汇总。

## 引擎契约与指标

- [question-sheet-v0.md](question-sheet-v0.md) — **Tree A / Tree B 的决策契约**：信息可见性、守卫分类、字段语义。
- [metric-definitions-v0.md](metric-definitions-v0.md) — 指标定义与归因纪律（命中类≠覆盖类禁止相减；`pov_role` 必须拆分）。
- [eval-metrics-v0.md](eval-metrics-v0.md) — 评测指标说明；post-plant clutch 只认独立全局 1vX 事实。
- [ob-priority-ladder-v0.md](ob-priority-ladder-v0.md) — 导播优先级梯（P0 单元与排序）。
- [compare-input-integrity.md](compare-input-integrity.md) — Rule vs Jev 对照的输入完整性要求。

## 归因与诊断

- [fb-attribution-v1.md](fb-attribution-v1.md) — 首杀预滚命中的归因（逐回合·首杀口径；hit / A_miss / story_miss 拆解）。**注：A_miss 里 59.4% 是"半径内没进 Top-K"——这 59.4% 是 A_miss 内部比例，不是总漏拍比例；A_miss 本身是 36.7%/48.2%。**
- 工具 `tools/judge/event_window.py` — **评测契约 v1 的唯一实现**（事件锚点 / 窗口 / 四态判定）。
- 工具 `tools/judge/eval_v1.py` — 契约版长表导出（四态 + 固定时点 + 旧口径并排）。
- 工具 `tools/judge/paired_stats.py` — **可复现配对统计**（聚类 SE + DEFF + 配对 t + McNemar + 自动多重比较阈值）。
- 工具 `tools/judge/per_kill_audit.py` — **旧口径**逐击杀判决（保留用于跨轮对比，口径已被契约取代）。
- 工具 `tools/judge/lead_time_attribution.py` — **提前量归因**（守卫 / 选择 / 配对 / 世界四层拆分，支持 `--compare` 并排）。
- 工具 `tools/tree-b-attribution/attribute_kills.py` — **逐击杀归因**（复用 `attribute_fb_all.py` 的阶梯定义，一行不复制）。
- [tree-b-attribution-v0.md](tree-b-attribution-v0.md) — Tree B 决策归因口径。
- [tree-b-jitter-findings-v0.md](tree-b-jitter-findings-v0.md) — Tree B 镜头抖动（乒乓）的现象与发现。
- [contact-ranker-v0.md](contact-ranker-v0.md) — contact ranker（`pair_gbdt_v3a`）的设计与默认关闭状态。
- [map-event-prior-v0.md](map-event-prior-v0.md) / [map-event-prior-adapter-v0.md](map-event-prior-adapter-v0.md) — 地图事件先验及其适配器（默认 OFF）。
- [preplant-local-wip.md](preplant-local-wip.md) — 下包前的局部锚点（WIP，未纳入默认）。
- [tree-a-visualization.html](tree-a-visualization.html) — Tree A 世界树的可视化。

## 首杀预滚（硬预测）

- [first-blood-preroll-v0.md](first-blood-preroll-v0.md) — 硬预测指标与审计语料（R1–R6：−3s 0/6，−2s 3/6，−1s 3/6）。无需 `.dem` 即可跑 `python -m agentob.eval_preroll --check-golden`。
- [oracle-raw-demo-r1-r6/](oracle-raw-demo-r1-r6/) — R1–R6 的 oracle 审片（含 CSV 数据表）。

## 真人导播参照

- [vod-eval-r1r6/](vod-eval-r1r6/) — 转播画面侧多模态评测：tick↔VOD 标定、事件级数据表、Case Book、逐问汇总。**官方导播同口径 −3s 仅 1/5 的证据来源。**
- [r1-compare.md](r1-compare.md) — R1 的 Rule vs Jev 对照口径。
- [watchable-dual-pov-v0.md](watchable-dual-pov-v0.md) — 并排审 Rule 与 Jev 镜头的步骤。
- [research/ob-editorial-decision-interview-synthesis-v0.md](research/ob-editorial-decision-interview-synthesis-v0.md) — 导播决策访谈资料的综合。

## 语音

- [voice-in-demos-v0.md](voice-in-demos-v0.md) — CS2 demo 是否含语音的实测结论（HLTV/Valve 匹配 demo **不录**；第三方平台有）+ BPSC 容器逆向。
- [voice-retranscribe-spec.md](voice-retranscribe-spec.md) — 换更大 ASR 模型重跑转写的交接需求。

## 待办与提案

- [proposals/](proposals/) — 吸收与规划类提案（架构评审吸收、导播访谈吸收、回合计划识别、武器经济上下文）。

## 数据底座（字段清查）

- [demo-field-inventory-v0.md](demo-field-inventory-v0.md) — **.dem 字段清查**：973 架构字段 → 743 真实存在 → 376 带信息；按「认知层」分层（感知/执行/输入/经济/世界/物理/身份/渲染）。含可复跑的扫描与报告生成工具。
- [visibility-field-findings-v0.md](visibility-field-findings-v0.md) — **可见性字段实测**：`m_bSpottedByMask` 语义已定死（100% 只含敌方 = 「谁看到了我」），但**不等于当前可见性**（击杀命中率仅 43%）；置位条件未确认。

- [signal-combinations-v0.md](signal-combinations-v0.md) — **数据组合 → 主目标**：按「导演每 tick 必须回答的问题」组织（Q1 值不值得留 / Q2 谁即将接触 / Q3 是不是交火 / Q4 信息不对称 / Q5 回合语境 / Q6 主角），每条给字段组合、现状缺口与 ≤T 风险。

- [process-record-addendum-20261003.md](process-record-addendum-20261003.md) — **过程记录续记**：承接外部过程档案（截止 10-02 11:23 UTC / 2502dbb），覆盖之后 37 个提交（11:47–17:07 UTC）——四组对照判决、留出集判决、语音链路、播放器建设、迁移与 FLG 立项、字段清查。

- [los-vs-spotted-v0.md](los-vs-spotted-v0.md) — **los_proxy vs m_bSpottedByMask 实测**：证实 los_proxy 不含遮挡项；发现 mask 92% 挂在尸体上；四格加区域分层。

- 工具 `tools/analysis-desk/pick_key_rounds.py` — **关键回合识别**（分析台第一个功能）：从已解析比赛里挑出值得复盘的回合，带理由标签（多杀/残局/弱装备取胜/翻盘/接近）与排序分。

- [analysis-desk-capability-v0.md](analysis-desk-capability-v0.md) — **分析台能力需求梳理**：已有的家底 / 缺口清单（阻断项、价值项、锦上添花）/ 四阶段开发计划 / 两个风险。

## 约定

- 每次新增素材文件，在对应小节登记一行：`- [文件名](文件名) — 一句话说明`
- FLG 的正式账本在仓库根目录（`SNAPSHOT.md` / `FRAMING.md` / `DECISIONS.md` / `PROGRESS.md` / `ANCHORS.md`），**不是这里**。
