# 算法 POV 采集输入冻结与打包

日期：2026-10-03–04（北京时间10月4日00:01完成验收）。状态：Rule／模型输入与12个诊断案例已冻结；Hermes打包完成，主编排独立验收通过。原生录屏未运行，真人判断为空，D未完成。

## 当前产物

| 项目 | 实际结果 |
|---|---|
| 当前 Rule baseline | 3,902个唯一决策T；每32tick与事件触发点，实际KEEP／SWITCH日志 |
| 冻结模型 | 既定H1 GBDT recipe重新运行；20场明确train，149,534行、18,872组 |
| 目标预测 | 同一份Liquid–NRG Mirage demo，3,902个T完整保留，30,500个特征／分数行 |
| 特征边界 | 16项≤T特征；3,338个零未来信号T保留；48个无特征T明确记状态 |
| 诊断案例 | 四类各3，共12例；事后标签分类、固定类别轮询及时间顺序，不按收益幅度挑例 |
| 原生采集请求 | 35个；同窗同玩家的固定镜头合并、保留案例角色映射；Rule真实序列另列 |
| 实际验收 | 保存的模型＋特征独立复算全部分数完全一致，最大绝对误差0；菜单、排名、Top1与来源链核对通过 |

权威输入根：`/Volumes/ORICO/Projects/agentob/data/derived/algorithm-inputs-v0/`。

- `rule/`：当前日志、实际参数／argv／源码指纹及完成回执。
- `frozen-ranking/`：model.joblib、训练行、纯特征、预测、隔离的事后标签、完整manifest。
- **`diagnostic-cases-v1/`**：当前cases.json、全部候选取舍、capture-queue.json与中文说明。
- `diagnostic-cases/`是保留的首稿。采样间隙死亡口径修复后已被v1取代，不用于采集。

本次保存的是相同既定recipe的**新一次冻结运行**，没有恢复历史60.6%汇总对应的模型二进制，也没有在validation／confirmation重新评测。训练原料patch14141，目标demo patch14185；跨版本画面效果与客户端兼容性均待验。

## 来源与可复现性

目标demo SHA256：

`d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`

模型 SHA256：

`b57ef56ddfd37bf00b5d8d40cefcfee23264c3bd7097000faa08bbb3570e4064`

冻结manifest SHA256：

`df4c6c4148e4c907e88317f19fea979f29ec4e0dceb4f31512d17c3732b8c41c`

训练只允许hf-selection-v2.json明确的20个train ID。20份原始demo共10,158,409,745字节已逐一复核SHA，与目标demo内容不同；同内容改名也会拒绝。10场validation及独立confirmation payload未读。

原有train的ab-povopt日志没有完整原生成源码／配置回执。本次记录它们的字节及指纹，不补写历史来源。当前目标Rule是重新执行的baseline，运行回执绑定实际产品源码、生成器、参数、输入与输出。

模型推理先保存全部目标T的排名，随后才写posthoc_labels.parquet。features.parquet只有match／tick／player键与16个特征；模型不读Rule答案、排名或未来标签。未来标签用于监督训练和这批案例的事后分类，不能作为视觉好坏或提前预测的证明。

模型环境、全部get_params、特征顺序、训练行顺序、tie-break、Git HEAD及实际代码SHA均在frozen-ranking/manifest.json。固定recipe为HistGradientBoostingRegressor(max_iter=300, learning_rate=0.06, max_depth=4, random_state=0)，H=1、每4个训练决策点取样，零信号训练组保留。

当前独立回读回执：`/Volumes/ORICO/Workspace/shared/agentob-algorithm-inputs-20261003/frozen-verification.json`，6项检查通过。旧草稿source SHA不符的检查历史保留；当前通过状态针对v1。

重建需原有20场训练原料与已完成的当前Rule回执，输出目录必须全新：

```bash
.venv/bin/python tools/visual-eval/export_algorithm_inputs.py \
  --corpus-root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
  --split /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json \
  --train-subdir ab-povopt --horizon 1 --training-stride 4 \
  --target-derived data/derived/liquid-vs-nrg-m2-mirage \
  --target-decisions data/derived/algorithm-inputs-v0/rule/decisions_baseline.jsonl \
  --target-rule-receipt data/derived/algorithm-inputs-v0/rule/manifest.json \
  --target-demo data/demos/liquid-vs-nrg-m2-mirage.dem \
  --out <全新冻结目录>

.venv/bin/python tools/visual-eval/build_algorithm_cases.py \
  --frozen <冻结目录> \
  --rule-decisions data/derived/algorithm-inputs-v0/rule/decisions_baseline.jsonl \
  --target-derived data/derived/liquid-vs-nrg-m2-mirage \
  --demo data/demos/liquid-vs-nrg-m2-mirage.dem \
  --out <全新案例目录>
```

## 采集与判断边界

同菜单标签收益、同菜单标签退化、相同选择、扩菜单改变选择，各3例。扩大菜单案例保留了2个标签收益和1个标签退化。逐事件／同双方近邻交火去重，重叠片段另分组；同demo的诊断例仍不是独立确认样本。全部候选及跳过理由保留。

固定Rule与同菜单learned POV只从T起作排名对照；T以前是上下文，不计为模型提前选镜。扩菜单的固定POV单独映射。Rule真实KEEP／SWITCH序列按原日志保存，不能把固定learned快照当完整连续导播策略。

ticks每8tick采样。采集输入已加入原始player_death校验（包括世界伤害／自杀）：死亡在T或窗口起点及之前的固定目标拒绝；死亡在T之后保留，并以death_tick为排他的有效终点。Rule真实日志不改，序列生存元数据保留快照与已知死亡两个字段。旧首稿6条／4个源死亡事件的过期alive标记已修正。

请求窗口为事件前5秒到后8秒，受实际freeze_end／round_end截窗，并保存实际时长。目标玩家在T与起点存活、SteamID唯一对应；死后实际镜头行为须靠原生采集回执。1080p、60fps及游戏音频仍是请求值。

先完成[现有双POV试录探针](native-probe-v0.md)，验证demo回放、身份与tick同步；通过后再执行35请求。OS、连接、客户端／地图build、observer选择器与录屏backend均未接线验证，当前没有已验证的CS2控制命令。

## Hermes批次与最终验收

Hermes eni工作目录：`/Volumes/ORICO/Workspace/eni/agentob-algorithm-inputs-20261003/`。
派发与回执：`/Volumes/ORICO/Workspace/shared/agentob-algorithm-inputs-20261003/`。

固定job清单52份文件、340,803,694字节。只复制一个目标demo与当前日志／模型／案例／试录探针／recipe源码，训练原始demo仅保留指纹引用；本包不是自包含训练语料。原manifest的来源绝对路径不改，package-manifest另提供包内路径映射。

Hermes eni实际运行deepseek-flash（会话20261003_234725_e9a0ad，exit 0），15项机械检查通过。主编排随后独立回读52份原件与包文件，SHA／字节全部相等，无缺漏／额外复制；6项验收核对模型来源、身份、时间窗、死亡边界、Rule原始序列和39个角色映射，全部通过。最终回执为[algorithm-inputs-receipt.json](algorithm-inputs-receipt.json)，证据为[主编排验收](algorithm-inputs-primary-review.json)与[冻结模型复核](algorithm-inputs-frozen-verification.json)。Hermes生产回执中的primary_acceptance=pending保留原样，最终通过状态以上述后续回执为准。包根新增PRIMARY_ACCEPTANCE.json，bundle内容不改。实际原生视频、真人评分、连续策略验证不在本批次完成项中。

修复后产品测试386 passed／2 skipped；新增39项覆盖严格split、raw demo查重、Rule回执、纯特征／未来标签分离、事件去重、死亡间隙、Rule起点继承与采集角色映射。默认导播策略未改。
