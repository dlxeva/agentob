# 36故事上下文参考 v1

36个去重故事均已补充源事实、当刻上下文、问题和待审路径族。它是一份可复查的局部参考，尚未成为真人金标准：没有逐例画面质量判断，没有唯一正确镜头，没有新增人评。

入口：[逐例目录](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/index.md)；[完成矩阵](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/completion-matrix.json)；[源与产物回执](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/manifest.json)。

## 已完成什么

原36故事、六个种子卡身份（R2两卡合并为一个独立故事）保持不变。当前参考共1,997条事实单元，其中531条在各卡P时刻已知；598个带本例人物/时刻的问题。每卡均有P前情、P时存活人物及XY/武器/HP、原Rule相机时段、同源窗口枪击/杀伤/道具/C4事实，以及显式未知。

User原话保留为独立字段：R1两段、R2一段、R4一段、R5一段，共5段引用，并绑定原文SHA和行号。METRIC-R11是指标案例，没有虚构成User看过的意见。其余解释与问题均为Assistant机械提取，不能读成人评。

## 时间与许可边界

每卡P是原故事窗起点；前情从原卡context_start_tick读取。事实同时记录发生/起始tick与max_support_tick，以后者判断0/5/10/30秒可用信息；所有档位封顶同源roundBounds。开火后位移是复合事实，只有第二位置样本到达后才已知；“整窗无人伤害参与”必须等整窗搜索结束才已知。

这些许可字段只说明本卡已有事实在某档位是否可知，并不重建完整30秒未来输入，也不证明选择正确。事实抽取范围截至原故事窗末端，和研究cohort的有限决策边界、planner奖励及导播质量结果应分开阅读。所有路径族的acceptance均为null；H0路径不能使用P以后击杀结果作理由。

原始weapon_fire与投掷实体首样本分别保存。COOP-R4的Wicadia weapon_flashbang为tick27083，实体首样本为tick27089，击杀为tick27241并记录闪光助攻；没有把6tick差硬合并，也没有由助攻证明当刻已经知道配合意图。

## 四类原覆盖缺口

原候选卡BREAK/RESET/SPACE/SAVE的类别提示均为0。这次没有回填质量标注，而是另查可供审议的具体事实线索：

|题材|有线索的独立故事|提取事实|仍未证明|
|---|---:|---|---|
|BREAK|9|存活AWP/SSG持有者与最近敌人XY距离<700单位|视线、狙击优势失效、是否应该切镜|
|RESET|20|枪械开火后至少3秒的存活位移>320单位|打空、失误原因、恢复/重新组织意图|
|SPACE|32|窗口首末存活位移>500单位且整窗无该人伤害参与|控制空间、逼迫反应、行动有无价值|
|SAVE|2|已记录回合结果时败方仍有人存活|主动保枪、追击动机、未来经济收益|

700/320/500单位和3秒是机械检索阈值，没有作为质量权重或实际导播阈值。类成员资格actual_category_membership均为null。没有匹配线索的卡保留gap，不能计为该类负例。SAVE只有两个结果边界线索，尤其不足以认定已覆盖真实保枪/追缴过程。

## 逐例完成矩阵

所有卡均完成源绑定、时间许可、P时上下文、行动事实及具体问题；全部尚未完成路径接受、视觉质量判断或真人gold。下表的四类列表示线索，不表示通过。

|故事|比赛/回合|事实/P已知|问题|四类线索|逐例参考|
|---|---|---:|---:|---|---|
|READ-R1|mouz-vs-aurora-m2-mirage R1|20/12|9|gap|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/READ-R1.md)|
|READ-R2|mouz-vs-aurora-m2-mirage R2|53/6|16|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/READ-R2.md)|
|COOP-R4|mouz-vs-aurora-m2-mirage R4|23/4|10|SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/COOP-R4.md)|
|WAIT-R5|mouz-vs-aurora-m2-mirage R5|50/18|11|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/WAIT-R5.md)|
|METRIC-R11|liquid-vs-nrg-m2-mirage R11|156/45|35|BREAK,RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/METRIC-R11.md)|
|CAND-006|liquid-vs-nrg-m2-mirage R15|22/16|15|SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-006.md)|
|CAND-007|liquid-vs-nrg-m2-mirage R17|74/35|19|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-007.md)|
|CAND-008|mouz-vs-aurora-m2-mirage R20|64/11|10|SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-008.md)|
|CAND-009|mouz-vs-aurora-m2-mirage R3|37/9|15|SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-009.md)|
|CAND-010|mouz-vs-aurora-m2-mirage R15|149/20|39|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-010.md)|
|CAND-011|liquid-vs-nrg-m2-mirage R16|108/11|27|gap|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-011.md)|
|CAND-012|furia-vs-passion-ua-m2-mirage R13|82/12|23|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-012.md)|
|CAND-013|furia-vs-passion-ua-m2-mirage R5|15/6|8|SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-013.md)|
|CAND-014|mouz-vs-aurora-m2-mirage R2|5/4|6|SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-014.md)|
|CAND-015|furia-vs-passion-ua-m2-mirage R3|4/4|5|gap|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-015.md)|
|CAND-016|furia-vs-passion-ua-m2-mirage R4|16/8|9|BREAK,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-016.md)|
|CAND-017|liquid-vs-nrg-m2-mirage R17|46/8|9|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-017.md)|
|CAND-018|mouz-vs-aurora-m2-mirage R7|64/27|19|BREAK,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-018.md)|
|CAND-019|mouz-vs-aurora-m2-mirage R21|85/9|26|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-019.md)|
|CAND-020|liquid-vs-nrg-m2-mirage R19|36/6|17|RESET,SPACE,SAVE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-020.md)|
|CAND-021|liquid-vs-nrg-m2-mirage R9|43/11|10|BREAK,RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-021.md)|
|CAND-022|furia-vs-passion-ua-m2-mirage R19|45/13|18|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-022.md)|
|CAND-023|furia-vs-passion-ua-m2-mirage R15|67/18|22|BREAK,RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-023.md)|
|CAND-024|liquid-vs-nrg-m2-mirage R12|43/6|8|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-024.md)|
|CAND-025|mouz-vs-aurora-m2-mirage R2|14/7|6|SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-025.md)|
|CAND-026|liquid-vs-nrg-m2-mirage R9|75/7|28|BREAK,RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-026.md)|
|CAND-027|liquid-vs-nrg-m2-mirage R22|9/4|6|SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-027.md)|
|CAND-028|mouz-vs-aurora-m2-mirage R19|69/48|22|BREAK,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-028.md)|
|CAND-029|liquid-vs-nrg-m2-mirage R5|82/31|30|RESET,SAVE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-029.md)|
|CAND-030|liquid-vs-nrg-m2-mirage R1|50/20|20|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-030.md)|
|CAND-031|liquid-vs-nrg-m2-mirage R21|126/33|33|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-031.md)|
|CAND-032|mouz-vs-aurora-m2-mirage R17|33/6|9|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-032.md)|
|CAND-033|liquid-vs-nrg-m2-mirage R11|26/3|7|RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-033.md)|
|CAND-034|mouz-vs-aurora-m2-mirage R16|105/14|24|SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-034.md)|
|CAND-035|furia-vs-passion-ua-m2-mirage R6|74/32|17|BREAK,RESET,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-035.md)|
|CAND-036|mouz-vs-aurora-m2-mirage R8|27/7|10|BREAK,SPACE|[参考](/Volumes/ORICO/Projects/agentob/data/derived/directing-standard-v1/context-reference-v1/cases/CAND-036.md)|

## 复查与限制

来源是原casebook及36个cases真实payload、三场固定旧cache的comparison/world/context、parse阶段events.parquet及User原话文档。按原stage.files核对原始事件SHA；导出与demo身份互相核对；写入前后验证65个源/代码绑定。输出manifest绑定全部74个参考产物（36 JSON、36 Markdown、目录与矩阵），不改原casebook/旧manifest、缓存、默认策略或冻结研究核心。

工具：[annotate_case_context.py](/Volumes/ORICO/Projects/agentob/tools/visual-eval/annotate_case_context.py)，SHA256 `47e20ab54efdbe2ef661d1f3a154d4d66e031e5e5093804bca7a4c0f6aae55a2`。测试：[test_annotate_case_context.py](/Volumes/ORICO/Projects/agentob/tests/test_annotate_case_context.py)，10项通过，覆盖复合事实许可、nullable round、未来结果隔离、投闪双锚点、缺口/未知、User来源、路径保护和SHA漂移。

本轮没有逐例截图/视线判定。墙体遮挡、真实架枪画面、弹药/换弹、狙击镜状态、战术意图、当前完整库存和未来装备价值仍未知。开局装备快照不等于当刻库存；相机停留时长不自动证明好坏；多个事件也未认证为独立竞争故事。后续产品判断可引用这些事实，但需要另写provisional判读和接受/失败边界，不能把本文件称已完成质量标注。
