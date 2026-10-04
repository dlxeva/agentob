# D · 画面评测集 v0 实施方案

日期：2026-10-03。状态：12个官方参考片段及AI采样帧初审已完成；模型、Rule日志与12个同demo诊断例／35请求已冻结并由Hermes打包、Codex验收（[采集输入记录](visual-eval-v0/algorithm-inputs-v0.md)）。连续播放、真人判断与真实多POV对照未验收，D未完成。

## 采集责任与当前可执行路线

2026-10-04 User：“我不可能额外去录制”（D-023）。后续不安排用户额外录制。Codex负责方法、画面读取与验收，Hermes承担必要批处理；原生回放／录屏归Agent自动化能力，当前接线未验证。

本机已有官方VOD覆盖全部12个新算法诊断例，[时间码对应表](visual-eval-v0/existing-vod-case-map.md)已核对。[这12例现成画面的AI初审](visual-eval-v0/existing-vod-ai-review-v1.md)已完成：24接触表／192采样帧，另核看其中18张原帧；12短片与素材关联独立验收通过。4例目标动作主要只见HUD，1例名义T为第三人称下包；受害者画面也能表达战斗。未连续播放／非盲评，未播出的固定Rule／learned视角继续unknown，D未完成。

2026-10-04新增：[受控连续回放与扩展输入](visual-eval-v0/continuous-policy-v0.md)已验收，4臂各3,902T／146事件、114诊断例／319待采集任务；测试433 passed／2 skipped。P0语义继承与死亡当刻边界待真实画面验证。实际入口核查：本机无CS2，SSH配置缺失、Tailscale未登录；UU远程只列本机Mac/iPhone并报2003。机器系统与现成入口信息待补，未原生录制，D未完成。

## 要回答的问题

数字上选对参与者以后，这只镜头是否看得见关键动作，是否及时，是否值得看。
当前阶段先校准 ranking 的画面表达；完整连续策略另行验收。

## 三种证据分别能证明什么

| 材料 | 可核对 | 尚不能核对 |
|---|---|---|
| 2D 雷达与日志 | 选谁、候选是否包含他、到场与离开时点 | 第一人称遮挡、准星画面、观看质量 |
| 同场官方转播 VOD | 被播出那只镜头的真实表达与接触时间 | 没播出的 Rule / learned POV |
| 从同一 demo 原生回放各 POV | 同事件下不同 POV 的真实表达 | 单个固定 POV 片段不能验连续切镜策略 |

官方转播不是标准答案。官方 POV 与模型选手相同，也必须核对完整时间段及中途切镜。
现有 VOD 标定误差约 ±0.4 秒，不能据此声称 0.5 秒提前量改进。

## 先做 12 案例试标

### 本机现在能做的参考包

已有 Liquid–NRG Mirage R1–R6 的本地 1080p VOD。选 6 首杀、5 个其他多杀簇、1 个既知空等案例，
各取事件前 5 秒到后 8 秒，保留 1080p HUD。输出视频、采集清单、空白标注表和本地审片页。

这 12 个片段只校准评价规则；没有学习模型的替代画面，也不代表新模型改善样本。
现有历史 Jev 比较受题面污染，本包不继承其效果判断。

原料与产物：

- 原料：/Volumes/ORICO/Media/agentob-vod/map2_r1r6_1080.mp4
- 产物：/Volumes/ORICO/Media/agentob-vod/visual-eval-reference-v0/
- 事件源：docs/vod-eval-r1r6/deliverable_A_events.jsonl

重建命令：

```bash
.venv/bin/python tools/visual-eval/prepare_reference.py \
  --events docs/vod-eval-r1r6/deliverable_A_events.jsonl \
  --source /Volumes/ORICO/Media/agentob-vod/map2_r1r6_1080.mp4 \
  --out /Volumes/ORICO/Media/agentob-vod/visual-eval-reference-v0 \
  --render
```

### 第一轮 AI 采样帧初审（已完成）

主代理查看 12 张接触表中的 144 张采样帧，另单独核看 6 张原生 1080p 帧。
记录在 [ai-review-v0.md](visual-eval-v0/ai-review-v0.md) 与对应 JSON；
原视频旁新增 `review.html`，可播放视频并查看初审意见与帧证据。
本轮是已知事件的非盲评校准，没有连续播放或音频判断，没有真人验收。
真人 `annotations.csv` 与 `manifest.visual_rating` 保持空白。

初审意见为 2 good / 5 acceptable / 4 bad / 1 unclear，只评价选定锚点的画面表达。
事件审计发现四对重叠、两条更早伤害在片外、一个邻事件前情被截断；
12段不能视为12个独立统计样本。详见 [demo-event-audit.md](visual-eval-v0/demo-event-audit.md)。

评价规则草案：参与者命中与可读动作分别记；victim POV 和无击杀的战术准备可以有价值；
多杀簇逐事件记录；墙后/烟中 X-ray 不作实际可见性证据。
首次可见、精确到场/离开与切镜代价仍待连续画面验证。

### 五例加密采样复查（已完成）

主代理补看5例各4–6s的105张帧，每0.1s采样一次；另外核看R5的4张原帧。
[复查记录](visual-eval-v0/dense-review-v1.md) 保留第一轮意见，
只将R5首杀由unclear改为暂定bad：画面在受害者仍21HP时已转Sonic，击杀提示出现时仍是Sonic。
当前12案例意见为2 good / 5 acceptable / 5 bad；真人评分、精确物理事件时间仍空。
加密采样不能排除更短切镜，仍不等于连续播放或真人验收。

### 同事件多 POV 的下一步

当前已完成：只用明确20场train重新冻结既定recipe，在内容不重叠的本地Liquid–NRG demo保留每个T的纯特征、预测排名和实际Rule日志；选12个诊断例，同名单标签收益／退化、相同选择、扩名单改变选择各3例。
标签只用于事后分类与选取诊断例，画面结论留空；按事件／同双方近邻交火去重，全部候选与跳过原因保留。48个无特征T及3,338个零信号T仍在完整预测日志，未用未来信号过滤推理时间。

每个案例的同一时间窗原生采集：

1. Rule在T的固定POV，作为排名对照。
2. learned在同一名单内的Top-1固定POV。
3. Rule真实KEEP／SWITCH序列，单列保存与采集。
4. 扩名单案例增加更宽名单learned固定POV；可另加killer/victim表达参照。

固定对照从T生效，T以前仅作上下文；原始死亡事件校验补足8tick快照间隙，死后实际镜头由采集回执核实。相同窗口与玩家的固定镜头合并，当前共35请求。

ranking 的固定 POV 对照与 Rule 的实际切镜序列单列展示，不把它们当同等完整 policy。
采集保存 demo SHA256、客户端/地图版本、tick rate、起止 tick、玩家、帧率、音轨、预测来源和同步锚点。
本机当前没有从 .dem 任意渲染第一人称的接线。需要能运行 CS2 且能回放对应 demo 的机器；
先用一例验证版本兼容和 tick 同步，再批量录制。不得用雷达合成假第一人称画面替代。

## 怎么标

先隐藏 Rule/model 标签，用 A/B 随机次序看画面；保存随机种子与盲评映射。看完再展开日志。
只在有相应真实画面的 POV 上填写 good / acceptable / bad / unclear。未渲染和未读不能填 bad。

至少记录：

- first visibility / first shot / first damage / kill 的实际时间，分别保留。
- 核心动作看见了没有；killer/victim/other 哪些 POV 可接受。
- 提前到场后是否空等，是否在事件结束前离开。
- failure_reason：event missed / wrong side / no visibility / too early-empty /
  left too early / low-value event / better simultaneous event elsewhere。
- reviewer、证据类型、置信度与备注。

“好看”不等于“击杀参与者命中”。死亡视角可能讲清进攻过程；高覆盖也可能全程隔墙。
人工标注只校准画面价值，不向模型特征回灌未来信息。

## 扩到 100–200 片段

试标后先冻结标注规则与事件去重方式，再分层扩样本，保留明确的抽样配额和所有候选清单。
覆盖 opening、entry、多杀、残局、空等、早退、参与者命中但画面差等类型。
按事件统计改善/退化/不清楚，报告实际渲染数和已审片数，不能只展示模型赢的案例。
这个集合服务诊断；用于挑方案后不能再当 confirmation set。

## 完成标准与边界

D 的完成需要 100–200 个真实高价值片段、人工画面判断和数字/画面差异案例。
本次参考包及 AI 采样帧意见属于校准产物；真人评分、连续画面与替代 POV 仍待审，没有完成 D，也没有算法观感提升结论。

User（2026-10-03）：“我有，但是我懒得去打开。”
机器已由用户报告存在，当前不启用；OS、连接、客户端与demo兼容性未验证。
先继续本机官方VOD与日志校准，不要求用户逐镜头操作。

[原生双POV最小试录请求](visual-eval-v0/native-probe-v0.md) 已核对同demo的Grim/Jorko身份、时间窗、首伤与击杀锚点，
但没有自动唤醒、CS2控制或录屏入口的验证证据。原生试录通过后再批量，替代POV可见性继续unknown。


### P0接入修正与同条件连续回放（2026-10-04，步骤1／2完成）

[P0修正报告](visual-eval-v0/p0-event-binding-v1.md) 记录当前研究引擎的事件绑定策略。模型不替换受保护事件；普通替换只绑定本臂有效P1候选及目标自身分数。同pid菜单切镜697／650降至434，自身pid与Rule完全一致；完整菜单执行69次普通绑定切镜，尚无连续观感优势证据。476 passed／2 skipped。真实原生录屏、盲评和D仍待可用CS2入口。


### 复用播放底座的2D同步对照（2026-10-04，本机验证完成）

用户确认先用现有播放底座验证。[双栏对照与AI观察](visual-eval-v0/player-comparison-v1.md) 已完成同demo四轨、23回合、共享时钟和定位工具；四窗口完整播放，AI查看35张采样截图与暂停锚点。视觉观察与代理统计独立记录，R11揭示predict标签变化未增加动作覆盖。当前无需原生入口即可验证选人／停留轨迹；原生构图、遮挡与动作表达及真人盲评仍属于D的后续工作。默认策略与冻结模型保留，505 passed／2 skipped。
