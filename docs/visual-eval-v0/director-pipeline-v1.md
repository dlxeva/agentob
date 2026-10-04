# 本地 demo 自动接入交付记录 v1

2026-10-04。对应[后续计划线B](../next-stage-directing-plan-v1.md)。本记录确认两场真实完整预计算与局部测试；浏览器整场运行时验收由主代理单独记录。模型效果、第一人称动作可见性与真人评分保持各自证据边界。

## 入口与运行链

```bash
.venv/bin/python player/director_server.py --port 8798
```

打开 `http://127.0.0.1:8798/`，搜索已有 demo，点“自动处理”，查看阶段进度，完成后打开导播页。默认列表来源为项目 `data/demos/` 和相邻 `agentob-corpus/hf/`，本次共发现52个本地文件。页面明确预计算，默认使用规则导播，模型为可选实验轨。

底层 `player/director_pipeline.py` 顺序执行六阶段：

1. 校验 Mirage；按 `game_time` 抽样差值测得64 tick/s，解析 stride8 世界轨迹与事件。
2. `infer_frozen_model.py` 使用既有冻结 `model.joblib` 推理，生成本场规则日志、真实CLI回执、特征与预测。决策网格为逐回合 every32 tick加真实事件触发点。
3. 在相同死亡状态下独立回放 Rule 与 `event_preserving` 完整菜单模型，各臂保持独立镜头历史。
4. 读取事件日志计算参与者代理结果，记录共同覆盖分母与排除事件。
5. 生成本场身份、10名玩家映射、回合、采样轨迹、切镜导航和结果输入。
6. 构建单画面2D导播页及构建回执。

推理和选镜过程未调用目标场未来标签训练；结果侧栏在对应死亡之后累计，不反馈给选镜。页面不附用其他比赛的人类参照。新场只显示已解析的世界信息，装备、投掷物与C4额外字段未接入并有可见提示。

## 两场真实处理

第二场在查看结果前按验证名单稳定ID选定：`hltv107140`，MOUZ–Aurora Mirage。它属于验证集，不属于训练20场；本轮使用后已成为开发／验证案例。

| 项目 | MOUZ–Aurora | Liquid–NRG 回归 |
|---|---:|---:|
| 原始 demo 字节数 | 489,370,641 | 316,605,633 |
| 抽样 `game_time` 测得 tick/s | 64.0、64.0 | 64.0、64.0 |
| 独立决策时点 | 3,958 | 3,902 |
| 回合数 | 21 | 23 |
| 世界采样帧 | 11,191 | 10,889 |
| 原始死亡事件 | 128 | 146 |
| 共同决策覆盖事件 | 127 | 146 |

MOUZ保留第128条原始死亡事件 `mouz-vs-aurora-m2-mirage:178996:Brollan`，但它在两臂共同决策覆盖范围外；评测明确记录排除原因，不补算为miss。源事件、共同分母和未计入事件身份保存在 `comparison.json` 与 evaluator `summary.json`。

| 比赛／臂 | predict | pass_by | react | miss | SWITCH | 2秒重复目标 |
|---|---:|---:|---:|---:|---:|---:|
| MOUZ 同存活Rule | 37 | 57 | 10 | 23 | 430 | 25 |
| MOUZ 完整菜单模型 | 37 | 56 | 9 | 25 | 461 | 24 |
| Liquid 同存活Rule | 44 | 59 | 6 | 37 | 434 | 24 |
| Liquid 完整菜单模型 | 46 | 58 | 5 | 37 | 465 | 24 |

以上为参与者身份代理的描述性结果。MOUZ模型miss多2、切镜多31，不能据此宣布画面胜负或泛化结论。Liquid两臂各3,902条新日志与既有 `continuous-frozen-policy-v3-p0-engine` 日志逐JSON对象完全相等，四态结果也一致；旧专用播放器与证据未覆盖。

原件SHA：

- MOUZ：`ae3591f4c56d2f78d82d88aa4920409fc936277785097163029ea303354adfc6`
- Liquid：`d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`
- 冻结模型：`b57ef56ddfd37bf00b5d8d40cefcfee23264c3bd7097000faa08bbb3570e4064`

真实产物位于 ORICO，未加入Git：

- MOUZ缓存：`data/derived/director-library/2ba8e41beabf058013fc463f468262b28eb3e68af0299860f5037e6849525167/`
- MOUZ页面：上述目录 `build/f3269669cbe245f6aeb367bfd5f05521/product/director.html`
- Liquid缓存：`data/derived/director-library/5b485af2a67d2a94bc9484bd941028a431efc700182cb792fe9f6d788574b5da/`
- Liquid页面：上述目录 `build/37e328eb61d24751aa41cafb5a1234a0/product/director.html`

每场 `status.json` 包含原件／模型／代码／配置／依赖指纹、抽样时钟证据、每阶段路径和SHA。初次MOUZ处理末尾因库存纳入无关诊断脚本、该脚本被线A同时修改而拒绝complete；失败目录 `af7a88c0e352dab1a6ec37452d575d556868d2064cec6c86317af253d2b5d83e` 保留。随后库存收窄至实际执行依赖并加入对应测试，完整重跑成功。失败尝试未替换为成功记录。

## 缓存、恢复与本机接口

缓存键由原demo SHA、模型／来源清单SHA、实际源码、运行依赖版本及配置共同生成。产物写入新的UUID阶段目录，完整阶段复用前核对每份文件SHA与大小；缺失或损坏会重建该阶段及后续。错误记录失败阶段、类型和消息；重试保留先前attempt。处理结束再核对原demo、模型、源码和依赖，变化时拒绝完成状态。

服务仅绑定 `127.0.0.1`，限定Host与同源Origin；API不接受任意路径。demo目录白名单解析真实路径，排除目录外symlink，列表给不透明ID；提交时再次检查文件身份。异步队列单作业运行，重复活动提交复用job。静态产物接口仅开放该作业完成目录内 `director.html` 与 `director-player.html`，拒绝其他文件和路径穿越。

`player/director_pipeline.py` 可从CLI顺序处理多场；本次跨场批量脚本与Hermes任务属于主代理的后续线C工作，未列为本报告完成项。

## 已验证与待验

Focused回归：`tests/test_director_pipeline.py`、`test_director_server.py`、`test_generic_director.py`、`test_director_results.py`、三个既有comparison／clock模块，共 **131 passed**。测试覆盖缓存版本变化、产物损坏与失败恢复、执行中源变更拒绝、未知地图／128 tick／缺少时钟证据、SteamID身份错误、事件分母、导航来源、服务器白名单／越界symlink／路径穿越／Host与Origin，以及实际结果输入加载。

两场真实运行均六阶段完整成功。主代理正在进行库入口、缓存点击、21回合整场播放、暂停／跳转／倍速／策略切换及侧栏源结果的浏览器验收；其截图与运行时回执另行保存。本报告不以测试或生成HTML替代该验收。尚无第一人称渲染、真人质量分或跨地图适配，没有打开CS2或新增录制。

## PROGRESS待合入段落

线B完成本地demo库、异步处理状态、可恢复六阶段流水线和通用2D导播页。冻结模型仅推理，逐回合32tick加事件触发，原件与时钟实测、玩家身份、共同分母、实际日志和产物SHA有回执。预登记的MOUZ–Aurora新stride8完整处理为21回合、3,958T、127/128共同事件；Liquid回归为23回合、3,902T、146/146，两臂逐JSON对象完全复现旧v3-engine日志。Focused131项通过；浏览器整场主验另记。默认Rule、实验模型、无CS2和新增录制；新场装备／投掷物／C4未接入并明确显示，第一人称／真人质量／跨地图保持未验。
