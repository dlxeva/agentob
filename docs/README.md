# Project Materials Index

> 本目录存放项目素材：调研报告、实验报告、背景资料等过程性文档。
> FLG 不扫描也不审计 docs/，这里不是正式账本，是参考区。
> 当素材与正式账本冲突时，以账本为准。
> 用这个文件作为索引，让接手的 agent 一眼看到 docs/ 里有什么。

## 当前结论（先看这两个）

- [holdout-verdict-v0.md](holdout-verdict-v0.md) — **留出集验收判决书**：四个候选改动全部"尚未证实"，零改动（`orig`）胜出。含冻结指纹、McNemar 检验、复跑命令。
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

- [fb-attribution-v1.md](fb-attribution-v1.md) — 首杀预滚命中的归因（hit / A_miss / story_miss 拆解；A_miss 里 59.4% 是"半径内没进 Top-K"）。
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
