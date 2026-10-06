# 镜头任务的事实案例与反例 v1

2026-10-05。用户授权执行下一轮计划后的事实准备。7张卡来自既有素材：6张取自36窗中的5个独立故事，另1张复用冻结的Liquid R3多线诊断。CAND-009用于两个维度，不重复计为独立样本。没有新增录制、真人评分、模型训练或默认策略变更。

入口：[案例目录](/Volumes/ORICO/Projects/agentob/data/derived/camera-task-study-20261005/cases/index.md)；[来源与产物回执](/Volumes/ORICO/Projects/agentob/data/derived/camera-task-study-20261005/cases/manifest.json)。脚本：[build_camera_task_cases_v1.py](/Volumes/ORICO/Projects/agentob/tools/visual-eval/build_camera_task_cases_v1.py)。

## 可复查的支持与反例

|主题|事实卡|支持的检验|尚未成立的判断|
|---|---|---|---|
|等待退出|WAIT-SPINX-R5|真实Rule日志32088–34552连续Spinx，38.5秒；其间其他人有13次weapon_fire记录|没有证明这些动作比Spinx镜头更有价值；未证明Spinx等待目的|
|继续持镜|WAIT-CONTINUE-R3|soulfly在17677–18445连续12秒，窗口内7次伤害参与；可阻止“长镜头自动错”的规则|未给该片段真人好看评分，也未证明必须全程留该人|
|安静窗口|WAIT-QUIET-R3|JT在21738–22506连续12秒，源参考没有窗口交火记录|安静不能独立证明无价值；继续与退出均待判|
|防守背景|DEF-R2|Brollan11408–11792连续6秒；11200–12192窗内CT仅soulfly12016–12048，0.5秒|没有已认证相关防区、可见空间或唯一正确CT|
|已展示CT|DEF-ALREADY-R4|Wicadia26768–26960有3秒CT镜头，位置／阵营事实有源|出现在相机不证明防守信息交代充分，也不支持固定阵营轮换|
|多线取舍|MULTI-LIQUID-R3|17460–17616两条参与者互不相交的动作窗；NAF／Grim覆盖Rule与H0为156 tick，control H5／H10为20，严格接棒H10为0|没有唯一正确主线；posthoc关联不能写成H0已知意图|
|事件合并|MULTI-SHARED-R3|CAND-009同一参与者多个动作，保留事件关联检验|多个事件不自动成为独立竞争故事；共享人物也不证明语义上同一故事|

每张JSON保留逐条源事实及SHA、事实发生tick和最后支持tick、原Rule及相同demo控制H0／H5／H10相机区间、同源回放链接、Assistant进入／继续／退出假设和明确未知。Liquid额外绑定严格接棒H10日志，直接按半开区间重算实际覆盖。

## 能直接机械验收的部分

- 相机区间及人物身份、持镜时长、阵营、源动作参与者、逐tick覆盖、同源demo身份。
- 事实许可按`max_support_tick <= min(P + H * 64, round_end)`，复合事实用最终支持tick；窗口总结须等搜索结束。
- 原参考卡必须出现在旧参考manifest，卡SHA及事实／相机源SHA一致；控制轨demo SHA及recipe必须匹配；发布前全部源重新核验。
- 相机区间用半开`[start,end)`，只截取实际日志，不把裁剪出的尾段计为快闪，不超出回合，末端须有实际决策锚点。

## 仍需要体验判断的部分

观众是否理解等待或配合、哪段背景必需、转镜新增的信息是否值得、主线取舍是否合理，没有自动填写。每卡`hypothesis.acceptance`和`human_quality_annotation`均为null，`is_gold_standard=false`。提供原User观察的卡保留原话及原文SHA和行号；Assistant条件不升级为User判断。

射线可见性、真实架枪空间和战术意图仍未知，不用人物距离补写。这里只建立可复查条件和反例，不改变策略，也不宣称7张卡是统计功效充分的人评集。

## 运行与验证

```sh
.venv/bin/python tools/visual-eval/build_camera_task_cases_v1.py
.venv/bin/python -m pytest -q tests/test_camera_task_cases_v1.py
```

工具要求新的或空的输出目录，拒绝覆盖已发布案例，可用`--output`指定新版本。实际构建产出7张JSON、7张Markdown、目录及manifest；10项测试通过，包含复合支持截止、回合封顶、区间裁剪／合并、缺失锚点、重复tick、半开覆盖、SHA漂移、覆盖保护及产物契约。本任务使用继承主模型的子代理，当前未提供Spark模型。
