# Project Materials Index

- [cs2-integration-plan-v1.md](cs2-integration-plan-v1.md) · **2026-10-07后续路线：2D、游戏内demo实时决策、直播观战。** 用户确认第二阶段须随播放因果决策；接口探测、游戏状态供给、切镜回传、直播缺项／延迟处理与验收分别登记，目前仅为计划。

- [research/cs2-observer-toolkit-reference-v0.md](research/cs2-observer-toolkit-reference-v0.md) · 2026-12-19外部参考：cs2-observer-toolkit（MIT）可借鉴的netconsole切人通道、GSI段合并、切换迟滞与实时特征；仅记录，未实现。

- [phase-checkpoint-20261006.md](phase-checkpoint-20261006.md) · **当前恢复入口：阶段收口，默认Rule，Jev暂停。** 归档本阶段源码、测试、协议与结论；保留未解决问题、实验边界和本地材料范围。[检查点证据](checkpoints/20261006/evidence-index.json)。

> 本目录存放项目素材：调研报告、实验报告、背景资料等过程性文档。
> FLG 不扫描也不审计 docs/，这里不是正式账本，是参考区。
> 当素材与正式账本冲突时，以账本为准。
> 用这个文件作为索引，让接手的 agent 一眼看到 docs/ 里有什么。

## 本阶段目标与契约（最高优先级 · 2026-10-03 起）

- [research/camera-task-results-v1.md](research/camera-task-results-v1.md) — 镜头任务已实现、三场对照和两历史确认完成；多线有具体增损，等待／防守未稳定胜出，Spinx与R2未修，研究页面可对照回退，保持Rule默认。
- [playback-context-v1/camera-task-case-reference-v1.md](playback-context-v1/camera-task-case-reference-v1.md) — 7张等待／防守／多线事实和反例卡，来源绑定，接受判断空，不冒充人类金标。
- [research/camera-task-prereg-v1.md](research/camera-task-prereg-v1.md) / [H10补充诊断登记](research/camera-task-h10-diagnostic-prereg-v1.md) — 固定条件、配方、源名册和停止条件；H10仅已暴露MOUZ探索，未改H5采用结论。
- [playback-context-v1/directing-next-work-plan-v2.md](playback-context-v1/directing-next-work-plan-v2.md) — 本轮执行计划：镜头任务实现、固定对照和研究入口已交付；等待／防守仍未解决，默认采用条件未触发，实证见camera-task-results-v1。
- [research/delayed-directing-lookahead-study-v1.md](research/delayed-directing-lookahead-study-v1.md) — 延迟导播设计与假设：0／5／10／30秒有限未来窗、过程覆盖／配合／等待等维度，独立信息契约；已完成首轮运行，实证另见结果报告。
- [playback-context-v1/directing-next-work-plan-v1.md](playback-context-v1/directing-next-work-plan-v1.md) — 标准落地后续计划：六卡校准、36窗覆盖候选、原版／2秒比较；证据明确后单因素修正、跨场确认及服务接入，附阶段产物和完成条件。
- [research/directing-standard-research-v1.md](research/directing-standard-research-v1.md) — 导播标准深度调研与2D标注协议：核查职业访谈、自动导播和人评方法，定义可接受路径、六维判据、分歧／未知处理与冻结流程；附空白案例模板，金标集尚未标完。
- [playback-context-v1/review-version-register.md](playback-context-v1/review-version-register.md) — 用户试看原版/2秒离线候选已分版本保存；R4闪光助攻配合镜头建议与事实分开，可回退原版。
- [playback-context-v1/directing-acceptance-rubric-v0.md](playback-context-v1/directing-acceptance-rubric-v0.md) — 2D导播验收尺子草案：区分已确认用户约束、六张案例卡与统计代理；梳理素材到质量判据的缺口，尚非完成的金标集。
- [playback-context-v1/directing-coverage-matrix-v1.md](playback-context-v1/directing-coverage-matrix-v1.md) — 从武器研究扩展到12类导播验收情境，含弱装备夺枪、条件破局、失败重置、空间变化与保枪追击；候选覆盖清单，真实片段标注待做。
- [playback-context-v1/analysis-desk-audit.md](playback-context-v1/analysis-desk-audit.md) — 分析台五类修正已验收：伤害、冻结装备、战绩边界、比分与来源、击杀跳转及导出；703 passed/2 skipped，默认导播不变。
- [playback-context-v1/rule-case-review.md](playback-context-v1/rule-case-review.md) — 五个真实2D案例已审查；投掷算枪击的语义修正隔离试验后更频繁切镜、完整跟随下降，未采纳默认。下一候选聚焦同一故事内的反复换边。
- [next-stage-directing-plan-v1.md](next-stage-directing-plan-v1.md) — **后续计划实施完成**：37例诊断／保护影子检查、两场demo接入、有限画面校准及10／21场冻结确认已验收；默认Rule，当前模型停止继续调参。
- [visual-eval-v0/policy-loss-diagnosis-v1.md](visual-eval-v0/policy-loss-diagnosis-v1.md) / [保护影子审计](visual-eval-v0/protected-story-audit-v1.md) — 37次漏镜按实际动作窗诊断，40唯一保护时点均有效；没有用未来事件直接判保护错误。
- [visual-eval-v0/director-library-primary-acceptance-v1.md](visual-eval-v0/director-library-primary-acceptance-v1.md) / [流水线](visual-eval-v0/director-pipeline-v1.md) — 本地demo库及可恢复六阶段处理；Liquid回归、MOUZ完整21回合浏览器播放，默认Rule，冻结模型只推理。
- [visual-eval-v0/existing-material-calibration-v2.md](visual-eval-v0/existing-material-calibration-v2.md) / [语料清单](visual-eval-v0/continuous-validation-cohort-v1.md) — 六首杀局部官方参照与两张原帧复核；现存20／10／21场来源及队伍重叠边界，真人／原生替代POV未知。
- [visual-eval-v0/continuous-cohort-v2.md](visual-eval-v0/continuous-cohort-v2.md) — 正式stride8全31场主验完成；21场模型多477切镜、predict少4、全程留镜少2，未满足默认采纳条件；报告身份增失和区间，不宣称画面收益。
- [visual-eval-v0/plan-implementation-acceptance-v1.md](visual-eval-v0/plan-implementation-acceptance-v1.md) — 后续计划逐项验收全部闭合，来源／实际运行／主验回执可追溯，原生／真人等后置项目单独未知。
- [visual-eval-v0/independent-ai-review-package-v0.md](visual-eval-v0/independent-ai-review-package-v0.md) — **独立 AI 评审包已生成**：22 MB便携包与单文件总览，背景／任务／代码／冻结输入／原结果／5案例／2D页面，包内链接与文件SHA验收通过。
- [gbdt-directing-guide-v0.md](gbdt-directing-guide-v0.md) — **当前 GBDT 与导播给镜头的中文说明**：训练、16 特征与标签权重，事件优先级、候选绑定与切镜守卫，真实决策例、当前成绩和预计算／在线边界。
- [project-completion-v0.md](project-completion-v0.md) — **项目完成度评估（判断，非测量）**：整体**约 60%**（建东西 ~75% / 回答问题 ~40%）。三块交付：播放器 ~90% · 引擎 ~45% · 评测 ~75%；本阶段 A/B/C 离线交付完成、D 准备中，真实 POV 未验收。含两次"拆墙"记档（题面污染 / 口径 bug）与**剩余三个真问题**（能不能预测 / 好不好看 / 菜单缺口 5.4%）。**每完成一个字母交付或推翻一次结论就更新。**
- [engine-reach-v0.md](engine-reach-v0.md) — **引擎真可达集合（三层菜单）**：`默认绑定 66.6% → 接触集 85.9% → 引擎可达 97.4%`（oracle 上限）。四段阶梯：绑定档漏 **23.5%** / 接触集档漏 **18.8%** / 真召回缺口 **5.4%**。**更正旧菜单定义、19.9% 缺口与上限 80.5%。** GBDT 60.6%、Rule 37.9% 是 validation 排名价值空间捕获比例，97.4% 是完美选择器上限；连续导播与真实 POV 尚未验证。
- [menu-recall-attribution-v0.md](menu-recall-attribution-v0.md) — **历史归因，菜单定义与优先级已由 D-022 / engine-reach-v0.md 更正**：**47.4%** 在菜单里、**8.0%** 规则本不该看、**24.7% 提到了却没绑给他**（便宜档）、**19.9% 压根没提**（真召回缺口）。**把菜单从绑定玩家扩到参与者，上限从 44% 抬到 71%（+27pp）；但光扩不重训模型是负收益（34.4%→30.9%）→ 两步必须同做。**
- [menu-cost-v0.md](menu-cost-v0.md) — **历史菜单对照，不能代表引擎全量可达集合**：把模型也关进同一份候选名单。**菜单吃掉约 53–56pp 的可达空间**（连上帝视角都从 100% 掉到 44–47%）；但 **GBDT 在菜单内仍赢 rule +13~18pp**。其“L1 最大杠杆”判断已由 D-022 更正；Jev 打平原因仍未独立验证。

- [learned-value-v0.md](learned-value-v0.md) — **C 交付（learned baseline，validation 排名价值优于基线）**：一个 16 特征的 GBDT **只用 ≤T 信息**，在"未来 1 秒谁会卷进事"上拿到 **67.1%** 可达空间，现有 Rule 45.8%、距离基线 39.9%。配对 t=16.28（vs rule）/ 12.36（vs distance），远超校正阈值。**这活儿是可学的。** 工具 `tools/oracle/learned_value.py`。

- [oracle-viewing-value-v0.md](oracle-viewing-value-v0.md) — **B 交付（Oracle 上限）**：每时点 × 每存活玩家的未来价值。**答案：Rule 只抓住约 41–45% 的可达空间，还有六成没拿到 → 继续建预测器有意义。** 但**距离基线已抓 37–38%，Rule 相对朴素基线净增只有 5–7pp**。工具 `tools/oracle/viewing_value.py`。

- [evaluation-contract-v1.md](evaluation-contract-v1.md) — **评测契约 v1（**v1 已实现**）**：三个时间锚点、到场四态（predict/pass_by/react/miss）、固定提前时点命中、fail-closed 边界纪律、**可复现性硬要求**、事件价值分层。**产出任何"提前量"数字前先读这份。**

- [next-stage-high-value-shot-capture-v0.md](next-stage-high-value-shot-capture-v0.md) — **本阶段目标与计划（PR #18，已合并 `51c5079`）**：目标收敛为「高价值镜头捕获」；四个交付 A(Evaluation Contract v1) / B(Oracle Viewing Value v0) / C(Learned Value Baseline v0) / D(Visual Eval Set v0)；**含对本项目此前四处结论的纠偏**。**开工前先读这份。**

- [visual-eval-v0.md](visual-eval-v0.md) - **D 交付实施方案，准备中**：12 个官方 VOD 参考片段与原生多 POV 采集队列；真人与替代 POV 尚未验收。
- [visual-eval-v0/ai-review-v0.md](visual-eval-v0/ai-review-v0.md) - **第一轮 AI 采样帧初审**：144张采样帧、6张单独原帧的锚点表达意见，非盲评、非连续播放、无算法效果结论；真人评分仍空。
- [visual-eval-v0/demo-event-audit.md](visual-eval-v0/demo-event-audit.md) - **12案例本地demo事件审计**：五个目标簇完整、四对片段重叠及三条上下文截断；首伤不等于首次可见。
- [visual-eval-v0/dense-review-v1.md](visual-eval-v0/dense-review-v1.md) - **五例加密采样复查**：0.1秒采样105帧，R5从unclear改为暂定bad；旧意见保留，仍非连续播放或真人验收。
- [visual-eval-v0/native-probe-v0.md](visual-eval-v0/native-probe-v0.md) - **同demo双POV试录输入**：Grim/Jorko身份、9521～10353窗口及同步锚点已核对；机器已报告存在、暂不启用，尚未执行原生录制。
- [visual-eval-v0/hermes-context-batch.md](visual-eval-v0/hermes-context-batch.md) - **Hermes 上下文素材批次**：12 case 合并为8组、200原帧/21接触表；Codex补收尾并逐像素验收素材关联，原生算法POV与真人评价仍待验。
- [visual-eval-v0/algorithm-inputs-v0.md](visual-eval-v0/algorithm-inputs-v0.md) - **算法采集输入已冻结／打包验收**：20场train新冻结模型、3,902个T、12个同demo诊断例／35请求；Hermes52文件包与主编排独立SHA／身份／时间验收通过。原生与真人未执行，D未完成。
- [visual-eval-v0/existing-vod-case-map.md](visual-eval-v0/existing-vod-case-map.md) - **现成素材来源／时间映射**：12个新算法案例全部落在本地官方VOD，名义02:37.62–06:39.92／误差±0.4s；映射原件保留，本轮画面观察单列下方报告。
- [visual-eval-v0/existing-vod-ai-review-v1.md](visual-eval-v0/existing-vod-ai-review-v1.md) - **12个新算法例现成画面AI初审已完成**：24接触表／192采样帧及18原帧核看；4例目标动作主要只有HUD、1例名义T为第三人称下包；素材独立验收通过。非连续／非盲评，替代POV与真人仍未知，D未完成。

- [visual-eval-v0/continuous-policy-v0.md](visual-eval-v0/continuous-policy-v0.md) - **全量受控连续回放及114例输入已验收**：4臂各3,902T／146事件；同死亡状态Rule对照、P0偏离与死亡峰值敏感性分开报告；114例／319请求通过独立核对，433 passed／2 skipped。原生机器入口缺失、真人空白，D未完成。

- [visual-eval-v0/p0-event-binding-v1.md](visual-eval-v0/p0-event-binding-v1.md) - **P0事件／目标错配修正与同条件回放完成**：同pid菜单两研究臂切镜降至434，模型P0替换为0；自身pid与Rule一致。完整候选菜单有69次绑定选择执行切镜，predict46对44，未证明观感优势。476 passed／2 skipped；默认策略不变，原生／真人／D仍未完成。

- [visual-eval-v0/player-comparison-v1.md](visual-eval-v0/player-comparison-v1.md) - **本地2D双栏同步对照与四段AI采样初审完成**：同demo四轨／23回合、共享时钟和统计定位；四窗口1倍速播放、35截图采样及暂停锚点。R3切镜14→1；R11代理提前收益但动作覆盖相同。505 passed／2 skipped，真人／原生／D仍未完成。

- [visual-eval-v0/director-player-v0.md](visual-eval-v0/director-player-v0.md) - **单画面2D自动导播完成**：当前本地demo自动选人并跟随、23回合接续、暂停／拖动／倍速；规则策略16倍速完整跑完，17项暂停UI核对，530 passed／2 skipped。任意demo网页导入及第一人称渲染尚未接入。

- [visual-eval-v0/director-results-v0.md](visual-eval-v0/director-results-v0.md) - **播放器侧栏结果与异常定位完成**：播放累计／整场切换，漏交战、乒乓、提前离开等按原日志显示，15项UI独立核算、559 passed／2 skipped。同场职业导播只有局部6首杀参照，全场官方成绩与真人质量分未知。

## 第二轮结论（2026-10-03，保留历史口径）

- [per-kill-verdict-v0.md](per-kill-verdict-v0.md) — ⚠️ **口径待修**（`cover_pre` 混合语义，见上）—— **候选改动判决**：评估单元从「每回合」拆细到「每次击杀」，配对 SE 3.4pp → **0.41pp**。`p0_hardened` / `p0_cs` 由"尚未证实"转为**明确更差**（t≈−8）；`ranking28` 未复现；**`both` 是唯一统计站住的正向改动**（cover_t0 +2.27pp, t=4.44）。
- [lead-time-attribution-v0.md](lead-time-attribution-v0.md) — ⚠️ **口径待修** —— **提前量归因**：守卫假设（`MIN_DWELL`=3.0 秒=提前量窗口）只解释 **5.8%，否证**；召回层松开后混合指标不动；该归因仅适用于当时守卫与混合口径，不能排除其他召回机制。当前读评测契约 v1 与 D-022。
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

- [research/delayed-process-results-v1.md](research/delayed-process-results-v1.md) — 投闪准备与执行接棒、竞争偏好与长等待的独立候选：R4指定路径匹配、覆盖代价、raw关系限制及可播放版本。
- [playback-context-v1/directing-context-reference-v1.md](playback-context-v1/directing-context-reference-v1.md) — 36故事逐例上下文参考与时间许可；机械事实、问题、四类别线索与未知分开，非真人金标。

- [research/delayed-directing-results-v1.md](research/delayed-directing-results-v1.md) — 0／5／10／30秒两权限实测、防已知死亡快闪候选、跨場异常排除与可播放入口；离线研究非默认部署。

- 每次新增素材文件，在对应小节登记一行：`- [文件名](文件名) — 一句话说明`
- FLG 的正式账本在仓库根目录（`SNAPSHOT.md` / `FRAMING.md` / `DECISIONS.md` / `PROGRESS.md` / `ANCHORS.md`），**不是这里**。

- [通用离线延迟研究入口](research/delayed-pipeline-v1.md)：demo/cache真实执行及保存／验收边界。

- [严格闪助攻修正结果](research/verified-flash-handoff-results-v2.md)：修3条关联反例，冻结四档及跨场确认；保留过程收益与覆盖代价。
- [多线、悬念与实际耗时](research/delayed-tradeoff-diagnostics-v1.md)：相关故事、具体牺牲过程及离线计算边界。

- [六种子对照及结构化参考](playback-context-v1/directing-case-review-v1.md)：六卡接受／失败范围、局部User判据与具体未知。

- [后续计划逐项执行验收](playback-context-v1/directing-plan-execution-audit-v1.md)：研究交付、明确未知与条件性不采用；不把研究可观看接入称为默认部署。


- [Jev镜头任务试验协议](research/jev-camera-task-prereg-v1.md)：H0三臂、公开比赛输入、固定窗口和停止边界。
- [Jev镜头任务局部结果](research/jev-camera-task-results-v1.md)：前三个完整片段未建立收益，第4段HTTP400后中断，整轮未完成。
