# 导播试看版本与回退

2026-10-05执行续记：新增独立`verified-{比赛}-{menu,live}-v1`有限未来V1与`safe-entry-{比赛}-{menu,live}-v1`防已知死亡快闪候选，均在`data/derived/delayed-directing-study-20261005/`下，未覆盖本表原版。每组有同源0／5／10／30轨、原版／2秒参考、输入与源码指纹回执；新候选H0实际动作与V1一致。冻结配方及V1源码未修改。跨场确认和异常排除另存`confirmation-v1/`／`confirmation-v2/`，旧helper源码有哈希匹配的只读快照。研究入口与状态见[实测报告](../research/delayed-directing-results-v1.md)；默认服务未替换。

2026-10-05，用户要求：肉眼观看感受可能被后续推翻，需要版本管理并方便回退。

规则：原话不覆盖，主观意见、源事件事实、策略假设分开；新试验独立目录、独立ID和指纹，不覆盖原页面或旧结果。只在试看片确认后决定是否采纳。修订意见追加日期和替代关系，不删除旧意见。

| 版本 | 内容与状态 | 回退/比较 |
|---|---|---|
| `20261005/v0-original` | 用户正在观看的MOUZ–Aurora原版，完整HTML/播放器及构建回执已保存 | [打开冻结原版](http://127.0.0.1:8796/data/derived/directing-review-versions/20261005/v0-original/director.html)；无需Git重置 |
| `20261005/v1-hard-min-2s` | 两场2秒硬下限离线候选，源码、测试、结果、日志已保存；没有新版播放页，未替换默认 | 原版仍可用；试验context退出/异常恢复原guard；128tick与紧急例外尚待看片确认 |
| `20261005/furia-v1-hard-min-2s` | FURIA–Passion UA独立可播放试看版；菜单切换原版规则／2秒硬停留，侧栏显示镜头停留时长与阻断提示，GBDT未参与 | [打开试看版](http://127.0.0.1:8796/data/derived/directing-review-versions/20261005/furia-v1-hard-min-2s/director.html)；同页选“原版规则（回退）”。未替换8798默认 |
| `r4-flash-handoff-v1` | 第4回合投闪配合的候选镜头需求及原图/源事件；未实现选镜 | 回看原版；后续交接试验使用新ID，不覆盖本条证据 |
| `r5-spinx-long-hold-v1` | 第5回合500多秒Spinx长镜头疑问，规则38.5秒/模型41秒，已保存源日志锚点；未修改策略 | 原意见与证据保留；与防快闪分项检查持续等待时的叙事选择 |

归档根为本机ORICO的 `data/derived/directing-review-versions/20261005/`。每个版本的`manifest.json`记录文件SHA256/bytes、来源、状态和回退入口。这些是本地生成产物，不进入Git。Git审阅基点为`b31a2535d3cb857515c21d8eea756d7812e74c10`；它不是旧缓存全部生成输入的证明，旧构建回执及输出字节另存。源码快照用于版本核对，快照中的一次性重跑脚本保留其原路径假设，不宣称可直接移到任意目录执行。

## R4配合：已核对与待验证

用户截图显示R4/419.5秒、当前镜头Wicadia，标注原样保留。截图的一位小数时钟只是近似锚点。

源事件与两条旧播放轨迹一致支持：

- 418.25秒切Wicadia，421.25秒切Brollan。
- 423.171875秒Wicadia的`weapon_fire`为`weapon_flashbang`。
- 425.640625秒XANTARES击杀Brollan；`assistedflash=true`，`assister_name=Wicadia`。
- 投闪至死亡期间旧镜头仍是Brollan；死亡时换Spinx。没有在这段给XANTARES接棒。不能用后来的击杀证明419秒就必然可预测成功。

用户候选镜头：Wicadia准备/瞄闪→投闪→XANTARES拉出接敌，让观众看懂合作的因果。此处有闪光助攻的事实支持，但截图不能单独证明持闪、轨迹、致盲时长或第一人称可见性，用户叙事意见仍需试看确认。

后续策略只能依据当刻可用的持有武器、实际投闪事件、队友位置/朝向与接敌状态选择交接，不能读取未来击杀者。保留Wicadia从418.25秒直到本次投闪已有约4.92秒，随后交接在这个例子里与2秒最低停留兼容；不能为配合重新开放随意快闪。

原件、事件锚点与截图SHA见 `data/derived/user-playback-review-20261005/r4-image-source.json`、`r4-419p5-user.png`、`r4-flash-handoff-anchors.json`。原话保存在 `docs/visual-eval-v0/user-playback-review-20261005.md`。本轮未修改镜头算法、原日志或用户当前页面。

## FURIA可播放候选验收补充

2026-10-05，用户问“你要不要修一些东西？”，当前页面实际为FURIA–Passion UA，且选中模型实验。新候选独立页面比较原版Rule与加硬下限的Rule，原模型页及观看位置不覆盖，不把模型实验与本次单因素结果混读。

`player/build_dwell_review.py`先校验缓存源文件和原版Rule完全复现，再用同一决策tick和≤T死亡修正重跑候选，复用同源世界轨迹。事件身份与分母132一致；评测只在决策完成后读取事后事件，不参与选人。2秒、死亡/失效例外仍属试看参数，未经用户接受。

| 指标 | 原版Rule | 2秒候选 |
|---|---:|---:|
| 切镜 | 393 | 321 |
| 2秒内回跳代理 | 19 | 0 |
| 未跟到交战代理 | 36 | 39 |
| 普通同回合短镜头 | 99 | 0 |
| 死亡触发的短镜头 | 14 | 10 |

363次硬下限阻断确实执行。14个原缓存源文件完成前后SHA/bytes核对一致。浏览器检查：默认策略选项与实际轨道一致；同tick两版本相机和统计同步；连续播放、R20开头等待选人、末回合结束及异常定位均检查。117项相关测试通过。完整源指纹、候选日志、事后事件及输出哈希见版本目录`review-receipt.json`。长时间架枪和投闪交接仍为证据案例，未修改策略；本轮没有提交、推送或默认替换。

## 2026-10-05：过程目标及通用研究版本

- `terminal_safe_known_death_v1`：新adapter独立修终场空存活续程，旧源码／旧2项xfail保留。三场控制实际选择与旧readability相同。
- `process-handoff-v1`：18组研究中的接棒配方；R4 live Wicadia→XANTARES已实现指定路径，普通／死亡短镜0；3条助攻代理不符，不默认采纳。
- `process-evidence-prior-v1`：单独竞争偏好配方，R5交代更多竞争行动，也存在多切／少完整镜头的取舍，不与接棒叠加。
- `offline_terminal_safe_delayed_pipeline_v1`：demo/cache两入口真实跑通，MOUZ五秒整场24,849同步检查。研究目录为`data/derived/delayed-process-study-20261005/`，原Rule仍默认，各页可切回原版。

源码／参数／输入／输出回执独立，旧表“未实现”的内容指旧版本，原证据不删。新版本解释与入口见[过程报告](../research/delayed-process-results-v1.md)及[通用入口](../research/delayed-pipeline-v1.md)。隐藏attempt与原cache须随源链保留，不将输出目录冒充独立包。

## 2026-10-05：严格闪助攻修正与诊断

- `raw_assistedflash_v2`／`verified_flash_handoff_v1`：新增typed投影与严格额外接棒profile。修3条已知错误关联，六组24轨／两历史场16轨真实运行；原基础奖励、守卫、旧源码和实验保持。R4指定路径和7／12／12保留，严格MOUZ H5自然整场24,847同步检查。
- `generic-mouz-verified-handoff-v2`：真实原demo通用六阶段输出经独立适配器接严格profile；83源／产物及15,832行主验、R4浏览器相机对齐。两步用法见[入口文档](../research/delayed-pipeline-v1.md)。
- 多线／悬念／耗时诊断：旧18组72轨与严格6组24轨分开，23个唯一多线片段与4个明确1v1，不将相关故事对或重复配方算独立新样本。详见[诊断报告](../research/delayed-tradeoff-diagnostics-v1.md)。

新增版本仍默认原Rule，可切旧轨；精确2秒、死亡例外、等待与竞争过程取舍未被写成User批准。

- `seed-reference-v2`：六卡8节acceptability与六维判断／未知已填齐，原窗和source hash绑定，READ-R2独立窗11840–12192；协议完整、整体质量未完成。旧seed-review-v1及首次错误URL输出保留。
- `delayed_tradeoff_diagnostics_window_v2`：合法空事件仍校验所有核心边界，125,784行误记unknown修为已知空窗，96轨363,200行全检查；策略、耗时分位与多线／悬念结果不变。旧诊断回执保留。

- `viewing_only_blind_v2`：独立匿名UI wrapper，blind=1隐藏所有评价反馈／异常／变化列表／理由；三场原baseline+dwell独立页、62文件版本主验。匿名化不等于真人盲评；原renderer／原页不变。
