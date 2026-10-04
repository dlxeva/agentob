# 冻结 GBDT 的跨比赛连续导播确认

2026-10-04。10场验证与21场历史holdout-v2确认全部完成，31场均通过主代理独立验收。**当前冻结GBDT不作为默认，保留实验身份，停止围绕这版继续调参。** 模型在31场每场都增加切镜；21场确认合计多477次切镜，predict少4次、全程留镜少2个事件，覆盖／留镜差异区间均跨过零。没有稳定收益支撑替换Rule，也没有原生画面／真人质量结论。

## 同一模型、同一流水线

既有20场训练／149,534行的16特征模型，SHA `b57ef56ddfd37bf00b5d8d40cefcfee23264c3bd7097000faa08bbb3570e4064`，所有新场仅load／predict，未fit。保留Rule事件保护、engine菜单、目标绑定及192tick停留／128tick乒乓／0.15规则分差守卫。两臂各维护相机历史，使用同一<=T死亡修正，比较测量整个策略及其下游守卫效应。

正式样本为[清单](continuous-validation-cohort-v1.md)中的全10场validation和全21场旧holdout-v2，不按结果选场。比赛ID／原件SHA与20场训练无重复，队伍有重叠，全部Mirage。旧holdout曾用于规则实验，不能称新盲测；不存在素材的holdout-v3不纳入。

原件重新解析stride8，与本地demo库一致；每场用实际game_time增量确认64tick/s，32tick决策网格另含事件触发。曾对前三场做旧stride32机制预验，发现其MOUZ网格／结果与库不同；在进入确认集前改用stride8新命名空间。原件、旧结果、原runner快照保留在 `data/derived/continuous-validation-v1/`，不与正式结果混算。

源、配置、指标、零退化容限在 `data/derived/continuous-validation-v2/validation/registration.json` 冻结。主指标为死亡前1tick参与者覆盖与动作窗全程留镜；补充predict／miss；代价为切镜与乒乓每100事件。无主覆盖改善且稳定性退化时不升为默认，出现取舍明确报告，不事后改权重。统计用比赛等权配对bootstrap，10,000次、seed20261004；同场事件不视为独立样本，队伍／阵容相关性尚未额外调整。

## 验证10场

共同事件1,405／源死亡事件1,407，覆盖外2笔明确列在原结果，不计miss。主代理回读原始事件：MOUZ最后一回合178322拆包结束、178996为Brollan本人world死亡；NAVI–Aurora最后回合197598结束、198100为XANTARES本人world死亡。两笔都在比赛结束之后，不能将1,407称为全部对枪击杀。详细边界在[回执](../../data/derived/plan-implementation-audit-v1/excluded-event-boundaries.json)。以下原始计数只能描述总量；区间使用比赛等权差值，分母不同，不能把总量差直接当该区间的点估计。

| 原始合计 | Rule | 模型 | 模型减Rule |
|---|---:|---:|---:|
| predict | 466 | 466 | 0 |
| miss | 281 | 280 | −1 |
| 死亡前1tick参与者覆盖 | 935 | 940 | +5 |
| 动作窗全程留镜 | 701 | 703 | +2 |
| 切镜 | 4,732 | 4,967 | +235 |
| 乒乓 | 222 | 221 | −1 |

| 比赛等权配对指标 | 模型减Rule | 95%重采样区间 |
|---|---:|---:|
| predict率，百分点 | −0.044 | [−0.381, +0.289] |
| miss率，百分点 | −0.067 | [−0.592, +0.500] |
| 死亡前1tick覆盖率，百分点 | +0.392 | [−0.131, +0.869] |
| 全程留镜率，百分点 | +0.175 | [−0.240, +0.531] |
| 每100事件切镜数 | +17.351 | [+12.420, +22.565] |
| 每100事件乒乓数 | −0.075 | [−0.650, +0.474] |

| 场次 | 共同事件 | predict Rule／模型 | miss Rule／模型 | 全程留镜 Rule／模型 | 切镜 Rule／模型 |
|---|---:|---:|---:|---:|---:|
| hltv107140 | 127 | 37／37 | 23／25 | 62／63 | 430／461 |
| hltv107149 | 151 | 56／57 | 33／32 | 79／79 | 546／562 |
| hltv107153 | 141 | 44／43 | 28／30 | 65／66 | 474／485 |
| hltv107157 | 139 | 45／45 | 24／24 | 71／71 | 472／486 |
| hltv107158 | 157 | 42／43 | 32／32 | 73／71 | 502／516 |
| hltv107159 | 105 | 34／34 | 21／20 | 54／55 | 427／454 |
| hltv107160 | 163 | 55／56 | 31／31 | 80／80 | 486／519 |
| hltv107175 | 137 | 52／51 | 29／29 | 72／72 | 440／485 |
| hltv107195 | 110 | 37／36 | 24／23 | 57／57 | 428／451 |
| hltv107215 | 175 | 64／64 | 36／34 | 88／89 | 527／548 |

覆盖区间含零表示不确定，不能自动判两策略等价或模型无效；切镜代价在这批数据上方向一致。当前模型未满足本轮默认采纳条件，也未证明画面变好。

净数字掩盖了取舍：[逐事件变化](../../data/derived/continuous-validation-v2/validation/paired-event-deltas.json)显示miss补回7次、新增6次；predict新增8次、丢失8次；全程留镜新增7次、丢失5次；死亡前1tick覆盖新增11次、丢失6次。动作窗参与者tick合计由62,760变63,319，共99,785窗口tick。这些均为事后身份诊断，tick不是独立样本；没有把补充时长事后升级为新的采纳主指标。

三例定位说明为什么还要看窗口，按现成配对表列举，并非盲抽样或画面胜负：

| 事件 | Rule／模型标签 | 动作窗参与者tick，Rule／模型 | 解释范围 |
|---|---|---:|---|
| MOUZ–Aurora，150449:torzsi | react／predict | 0／13，共13 | 真有完整留镜的身份代理增加，但仅0.203秒；150448实际2D镜头woxic／XANTARES与源150424决策核对一致，原生动作可见性未知 |
| B8–Aurora，2656:npl | pass_by／pass_by | 0／91，共91 | 标签相同，动作窗覆盖不同；不能仅看类别是否改善 |
| B8–Aurora，2911:s1zzi | pass_by／miss | 72／0，共72 | 模型丢掉原有完整窗口；与相邻事件取舍分开保留，不被净增加掩盖 |

MOUZ定位DOM与截图保存在 `/Volumes/ORICO/Workspace/shared/agentob-director-library-ui-20261004/mouz-proxy-gain-t150448-dom.txt` 和同名前缀PNG。后两例仅为日志／CSV诊断，未渲染它们的算法第一人称画面。以参与者名能追溯选择，不等于“观众看到了击杀”。

## 21场当前版本确认

21／21全部完成，主代理验收通过。固定ID和相同源配置在 `data/derived/continuous-validation-v2/confirmation/registration.json`，10场验证回执门通过。主进程2026-10-04 12:02:53 UTC终止为terminal，原PID7207已退出；没有删掉失败场或缩减注册分母。

首次确认调用受到Hermes terminal单次420秒上限终止，3场完成、2场在途，尚无汇总。主代理核实原PID3378和子进程均已退出后，Hermes按同一argv以独立长进程恢复，启动回执 `hermes-confirmation-resume-launch.json`，新PID7207。完成阶段先验SHA后复用，中断阶段写新UUID尝试，保留旧目录；没有因“观察超时”重复运行或修改模型／配置。`run.lock`文件存在不表示锁仍占用，原进程退出后操作系统释放文件锁。

共同事件3,109／源死亡事件3,114。排除2笔比赛结束后的本人world死亡（hltv106559、hltv106613），另3笔死亡在hltv106791首个可播回合之前，tick14／150／162，首个freeze_end1856；原始attacker／victim／武器和round_start证据保存在[边界回执](../../data/derived/plan-implementation-audit-v1/confirmation-excluded-event-boundaries.json)。不把这些事件填成miss或声称覆盖全部原始死亡。

| 原始合计 | Rule | 模型 | 模型减Rule |
|---|---:|---:|---:|
| predict | 985 | 981 | −4 |
| miss | 657 | 652 | −5 |
| 死亡前1tick参与者覆盖 | 2,002 | 2,006 | +4 |
| 动作窗全程留镜 | 1,476 | 1,474 | −2 |
| 切镜 | 9,358 | 9,835 | +477 |
| 乒乓 | 471 | 476 | +5 |

| 比赛等权配对指标 | 模型减Rule | 95%重采样区间 |
|---|---:|---:|
| predict率，百分点 | −0.180 | [−0.592, +0.233] |
| miss率，百分点 | −0.144 | [−0.620, +0.302] |
| 死亡前1tick覆盖率，百分点 | +0.131 | [−0.378, +0.640] |
| 全程留镜率，百分点 | −0.088 | [−0.510, +0.332] |
| 每100事件切镜数 | +15.293 | [+12.960, +17.837] |
| 每100事件乒乓数 | +0.106 | [−0.304, +0.506] |

| 场次 | 共同事件 | predict Rule／模型 | miss Rule／模型 | 全程留镜 Rule／模型 | 切镜 Rule／模型 |
|---|---:|---:|---:|---:|---:|
| hltv106176 | 241 | 64／65 | 48／48 | 117／116 | 783／815 |
| hltv106422 | 193 | 71／70 | 29／27 | 115／112 | 520／565 |
| hltv106440 | 141 | 47／45 | 25／25 | 68／67 | 472／498 |
| hltv106441 | 150 | 45／44 | 34／34 | 67／66 | 567／589 |
| hltv106521 | 137 | 44／46 | 24／20 | 67／68 | 449／469 |
| hltv106559 | 94 | 28／27 | 21／22 | 44／42 | 266／272 |
| hltv106585 | 166 | 43／44 | 49／50 | 67／70 | 404／441 |
| hltv106613 | 124 | 35／33 | 28／29 | 46／45 | 370／384 |
| hltv106620 | 159 | 53／53 | 28／29 | 72／72 | 476／507 |
| hltv106646 | 164 | 46／45 | 33／34 | 80／80 | 449／464 |
| hltv106649 | 134 | 41／39 | 30／31 | 61／60 | 386／402 |
| hltv106674 | 123 | 58／60 | 16／15 | 74／74 | 397／406 |
| hltv106694 | 166 | 56／58 | 38／39 | 83／84 | 586／609 |
| hltv106724 | 115 | 40／38 | 24／23 | 50／52 | 280／299 |
| hltv106741 | 149 | 48／48 | 38／38 | 70／71 | 346／370 |
| hltv106791 | 109 | 28／28 | 30／28 | 43／43 | 395／424 |
| hltv106808 | 163 | 56／57 | 36／34 | 86／87 | 433／454 |
| hltv106812 | 122 | 37／36 | 20／22 | 64／62 | 351／384 |
| hltv106819 | 138 | 43／44 | 26／24 | 62／61 | 442／454 |
| hltv106844 | 111 | 42／42 | 27／28 | 50／51 | 374／390 |
| hltv106856 | 210 | 60／59 | 53／52 | 90／91 | 612／639 |

[逐事件差集](../../data/derived/continuous-validation-v2/confirmation/paired-event-deltas.json)：miss补回25、新增20；predict新增20、丢失24；全程留镜新增14、丢失16；死亡前1tick覆盖新增19、丢失15。动作窗参与者tick为143,514／143,577，共233,898窗口tick，净多63tick不构成画面收益。

可定位的取舍：FaZe–AIMCLUB的153532:frozen，两臂均predict，但动作窗参与者覆盖52／121tick（窗口121）；Liquid–Inner Circle的169744:ultimate，两臂均pass_by，却由163／163完整覆盖变成0／163。G2–SINNERS在同一150008tick，模型补回huNter-的miss同时新增NertZ的miss，两例动作窗参与者均0tick。身份差集保留这些关联，不把同一时刻不同死亡当独立镜头收益。原生替代POV未渲染，这些均为日志例。

**最终判断：保持Rule默认，当前GBDT继续作为实验选项，不再围绕这版追加调参。** 两个阶段的全部比赛均多切镜，未满足预先冻结的“稳定性不退化”条件；覆盖／全程留镜也没有稳定同向优势。区间含零不能证明模型无效或等价，历史留出使用、队伍重叠与单地图限制继续保留。未来新候选须有具体失分原因和独立评测设计，不在这21场结果上反复挑参数。

## 主代理验收与复跑

Hermes负责实际批量运行，Codex对全31场独立验全部阶段产物SHA、原件、实测时钟、现存模型精确分数复现、原baseline精确日志、存活合法性、模型不替换受保护目标、CSV共同事件身份与独立bootstrap复算，全部通过。两臂合法性统计中的已死亡／无效目标为0；这验证执行边界，不证明被保护故事视觉合理。31场实际守卫配置相同；MOUZ库与正式批次两臂各3,958条决策的10个语义字段完全相等，见[配置／执行对齐](../../data/derived/plan-implementation-audit-v1/library-cohort-config-equivalence.json)。

- 原始验证：[comparison.json](../../data/derived/continuous-validation-v2/validation/comparison.json)、[主验回执](../../data/derived/continuous-validation-v2/validation/primary-acceptance.json)。逐场status记录解析／推理／回放／评测路径及SHA。
- 原始确认：[comparison.json](../../data/derived/continuous-validation-v2/confirmation/comparison.json)、[主验回执](../../data/derived/continuous-validation-v2/confirmation/primary-acceptance.json)。全部21场及失败恢复证据保留。
- 批量工具：[run_continuous_cohort.py](../../tools/visual-eval/run_continuous_cohort.py)；只推理工具：[infer_frozen_model.py](../../tools/visual-eval/infer_frozen_model.py)。使用相同输出目录自动校验并复用，不覆盖旧版本。
- Hermes任务、日志与主验脚本在 `/Volumes/ORICO/Workspace/shared/agentob-continuous-validation-20261004/`。批量不得因观察超时重复启动。

```sh
.venv/bin/python tools/visual-eval/run_continuous_cohort.py --group validation --out data/derived/continuous-validation-v2/validation --workers 2
.venv/bin/python tools/visual-eval/run_continuous_cohort.py --group historical_holdout_v2 --out data/derived/continuous-validation-v2/confirmation --validation-report data/derived/continuous-validation-v2/validation/comparison.json --workers 2
```

## 尚不能回答的事

这些均为参与者身份代理，未含墙体遮挡或第一人称动作可读性。`predict`允许中途离开，另报动作窗完整性；死亡当刻与前1tick分开。现成VOD六首杀参照与两原帧仅作[有限校准](existing-material-calibration-v2.md)，没有真人评分或完整官方切镜基线。单地图、历史留出使用及队伍相关性限制结论，不扩写为职业胜负或跨地图泛化。

接入修正、采样变化和模型价值分别记录。旧P0错配修复的切镜下降不是模型收益；本轮未重训、调参、改变默认策略、打开CS2或新增录制。
