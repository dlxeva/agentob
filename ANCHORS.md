# Authoritative Anchors

> 定义当前项目的权威锚点文件。
> 同一主题下只有一份文件是"当前真相"，其他版本只能当参考或汇报壳。
> Agent 接手时应优先读取锚点文件，冲突时以锚点为准。

## Anchors

### 当前状态

- **File:** `SNAPSHOT.md`
- **Role:** 当前状态快照（阶段 / 判断 / 已确认 / 未确认 / 风险 / 下一步 / 不做什么）
- **Authority:** authoritative
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-03
- **Notes:** **接手时第一个读的文件。** 与任何其它文件的"当前状态"描述冲突时以此为准。

### 目标与边界

- **File:** `FRAMING.md`
- **Role:** 问题定义、证据基础、目标、非目标、用户对象、评审对象、成功标准、约束、未决问题
- **Authority:** authoritative
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-03
- **Notes:** 定位变更时才更新。日常推进不改这个文件。

### 决策链

- **File:** `DECISIONS.md`
- **Role:** 关键决策链（每条含背景/备选/理由/放弃理由/风险/验证方式/复盘入口）
- **Authority:** authoritative
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-03
- **Notes:** 只收录"选 A 不选 B"的方向选择，不收录状态描述。

### 导播决策的因果契约

- **File:** `docs/question-sheet-v0.md`
- **Role:** 导播引擎（Tree A / Tree B）的决策契约 —— 信息可见性、守卫分类、字段语义
- **Authority:** authoritative
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-02
- **Notes:** 涉及"引擎能看到什么信息"的判断，以这份为准。

### 指标口径

- **File:** `docs/metric-definitions-v0.md`
- **Role:** 指标定义与归因纪律（命中类 ≠ 覆盖类禁止相减；`pov_role` 必须拆分）
- **Authority:** authoritative
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-02
- **Notes:** 任何跨口径计算前先读这份。FB −3s 口径的缺陷记录在 `ab-closure-v0.md` §5.6。

### 当前阶段目标与计划（最高优先级）

- **File:** `docs/next-stage-high-value-shot-capture-v0.md`
- **Role:** **本阶段的目标定义 + 四个交付的研发计划**（PR #18，已合并 `51c5079`）——
  高价值镜头捕获、评测语义重修（A）、Oracle 上限（B）、learned baseline（C）、画面评测集（D）
- **Authority:** authoritative
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-03
- **Notes:** **开工前先读这份。** 它同时包含对本项目此前结论的**四处纠偏**（见下）。
  与任何"下一步做什么"的描述冲突时以本条为准。

### 评测语义（待修，第一优先级）

- **File:** `docs/next-stage-high-value-shot-capture-v0.md` §2 / §3
- **Role:** `cover_pre` 的混合语义问题（"真提前预判 / 短暂路过 / 交火后反应"混成一个布尔值）
  与 `per_kill_audit.py` / `lead_time_attribution.py` 需要补的字段
- **Authority:** authoritative（**作为"已知缺陷"的声明**）
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-03
- **Notes:** **现有 `docs/per-kill-verdict-v0.md` 与 `docs/lead-time-attribution-v0.md`
  的结论建立在这个待修口径上 —— 引用它们的数字时必须同时说明这一点。**

### 候选改动判决（当前结论）

- **File:** `docs/per-kill-verdict-v0.md`
- **Role:** 四个候选改动在**逐击杀口径**下的判决 —— `p0_hardened` / `p0_cs` 由"尚未证实"转为**明确更差**（t≈−8）；`closing_speed` 仍中性；`rank28` 未复现（三指标全负）
- **Authority:** authoritative
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-03
- **Notes:** ⚠️ **其口径（`cover_pre`）已被 PR #18 §2 指出混语义，结论的适用性受限。** 它**替换**（不推翻）`docs/holdout-verdict-v0.md` 的**逐回合口径判决** —— 后者的数据仍有效，但其"尚未证实"的读法由粗单元造成。冲突时以本条为准。

### 第一轮判决（逐回合口径，历史）

- **File:** `docs/holdout-verdict-v0.md`
- **Role:** 留出集验收判决书（逐回合口径）——四个候选改动"尚未证实"，零改动胜出
- **Authority:** reference_only（口径已被 `per-kill-verdict-v0.md` 取代；数据仍有效）
- **Provenance:** internal
- **Lifecycle:** superseded
- **Updated:** 2026-10-03（§5.1 更正）
- **Notes:** 保留作为口径对照与统计方法记录（McNemar、冻结指纹、复跑命令）。**不要再从它引用"尚未证实"作为当前状态。**

### 归因阶梯（当前结论）

- **File:** `docs/per-kill-attribution-v0.md`
- **Role:** 归因阶梯在逐击杀单元下的重跑；`A_miss` 仍是最大损耗层（四个配置全部），`rank28` 旧"双赢"**未复现**
- **Authority:** authoritative
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-03
- **Notes:** 与 `docs/fb-attribution-v1.md`（逐回合·首杀口径）冲突时以本条为准。**阶梯定义本身不变**（`attribute_kills.py` 复用老脚本的 `classify`），变的是单元。

### 提前量瓶颈定位（当前结论）

- **File:** `docs/lead-time-attribution-v0.md`
- **Role:** 镜头为何不提前到 —— 守卫（仅 5.8%）与召回层（松开后提前量不动）**双双否证**，瓶颈锁定在**选择层**
- **Authority:** authoritative
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-03
- **Notes:** **决定"下一步往哪改"时以本条为准。** 它明确排除两个方向（召回层 / 守卫层）——重提这两个方向前先读这份。

### 题面污染（模型侧对比的准入条件）

- **File:** `docs/prompt-contamination-v0.md`
- **Role:** payload 里的分数/优先级标签如何让"模型 vs 规则"对比整体失效；净化方法、量化后果、作废范围、污染分层（L1/L2/L3）
- **Authority:** authoritative（**准入门槛**，不是参考）
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-03
- **Notes:** **任何"模型 vs 规则"的对比，动手前先读这份。** 题面带着规则算出的排序 → 该对比无效。**净化开关 `--strip-model-cues` 默认关闭，做模型对比时应显式开启。**

### 语料与资产清单

- **File:** `docs/HANDOFF-real-mirage-v5.md`
- **Role:** 语料/实验资产总接手说明；记录 `los`/`nav_distance` 为 null 等已知缺口
- **Authority:** authoritative
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-02
- **Notes:** 涉及"资产在哪 / 哪些结论不能过度解读"时以此为准。

### 真人导播参照

- **File:** `docs/vod-eval-r1r6/`
- **Role:** 逐帧审计真人导播镜头；官方导播同口径 −3s 仅 1/5 的证据
- **Authority:** reference_only（参照，不是目标函数）
- **Provenance:** internal + external
- **Lifecycle:** active
- **Updated:** 2026-10-02
- **Notes:** 用于校准"人类到底怎么做"，**不作为要拟合的 ground truth**。

### 外置盘存储约定

- **File:** skill `devops/orico-workspace`
- **Role:** ORICO 目录约定、迁移流程、隔离区（quarantine）规范
- **Authority:** authoritative（针对存储）
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-09-22
- **Notes:** 任何"大产物写哪里"的判断以此为准。**写前先确认卷已挂载。**

### 项目入口说明

- **File:** `README.md`
- **Role:** 仓库入口（安装、跑测试、harness、JevEditorial、Rule vs Jev、demo 下载）
- **Authority:** authoritative（项目入口）；`tools/`、`viz/`、`player/` 下的子 README 为**局部模块说明**
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-03
- **Notes:** **子 README 不是竞争版本**，各自只描述自己那层；冲突时以本 README 与 FLG 账本为准。

### Rule vs Jev 对照口径

- **File:** `docs/r1-compare.md`
- **Role:** Rule 与 Jev 两个引擎在同一世界输入下的对照口径
- **Authority:** authoritative（口径）；`data/derived/liquid-vs-nrg-m2-mirage/*-compare*/*.md` 为**按回合生成的产物**，不是竞争版本
- **Provenance:** internal
- **Lifecycle:** active
- **Updated:** 2026-10-02
- **Notes:** `data/derived/` 整体是可重建目录（`.gitignore` 已排除）。**不同回合的 compare.md 之间不存在"哪个才是真相"的问题**——它们各自描述一个回合。

### Rule vs Jev 对照产出（compare.md）

- **File:** `data/derived/liquid-vs-nrg-m2-mirage/r1-compare-vod/compare.md`
- **Role:** Rule vs Jev 对照的**产物样例**（每回合一份）
- **Authority:** reference_only —— 与它并列的 7 份 `compare.md` 是**其它回合各自的产出**，不存在"哪个才是真相"
- **Provenance:** internal
- **Lifecycle:** regenerable（`data/derived/` 整体可重建，`.gitignore` 已排除）
- **Updated:** 2026-10-02
- **Notes:** 对照的**口径**锚点在 `docs/r1-compare.md`（见上一条）。本条仅用于消除 audit 的"多版本无锚点"误报——同目录下 8 份 `compare.md` 是逐回合产物，不是竞争版本。

---

## 冲突处理

同一主题出现多份文件时，优先级：

1. `SNAPSHOT.md`（当前状态）
2. 本文件列出的 `authoritative` 锚点
3. `项目进展.md`（完整历史账本，日常不读）
4. `docs/` 下的其它素材（参考区，FLG 不审计）

**`docs/` 不是正式账本**，是参考区。素材与账本冲突时以账本为准。

---

*Created: 2026-10-03*
*Last Updated: 2026-10-03（采纳 PR #18）*
