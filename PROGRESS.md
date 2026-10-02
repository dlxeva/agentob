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

---

*Created: 2026-10-03*
*Last Updated: 2026-10-03*
