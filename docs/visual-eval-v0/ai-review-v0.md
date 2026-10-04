# D 参考画面第一轮初审

2026-10-03。主代理 Codex 已查看全部 12 张接触表（共 144 张采样帧），另外单独核看 6 张 1080p 原帧。意见只评价官方转播对选定锚点的表达，属于 **AI 采样帧初审**，没有完成连续播放、音频判断或真人验收。本轮已知事件和历史 POV 信息，属于非盲评校准。

画面来自同一场 Liquid–NRG Mirage 的官方转播，与本地 `liquid-vs-nrg-m2-mirage.dem` 事件相对应。原 demo SHA256 为 `d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`。Rule / learned 替代 POV 尚未原生渲染；此处没有算法观感提升结论。

## 这轮看到了什么

| 案例 | 暂定意见 | 画面与事件的关系 |
|---|---|---|
| FB_R1_3628_nitr0 | bad | NAF走廊切到jeorge另一处交火，首杀锚点在采样中没有清楚表达；更早伤害位于片外 |
| CL2_t4172 | bad | Jorko走廊有动作，但采样主体没有清楚呈现选定两杀簇 |
| FB_R2_9841_Grim | acceptable | Grim中路对枪、敌人及掉血可辨，闪光影响清晰度 |
| CL3_t11051 | acceptable | Sonic这条A点交火可读，但不能视为整个三杀簇已捕获；更早接触在片外 |
| FB_R3_17615_EliGE | good | nitr0迎敌的受害者视角可读，后接jeorge反击；精确切镜仍待回放 |
| CL6_t17936 | acceptable | malbs反击可读，JT击杀未完整表达；邻事件前情截断 |
| R4_EMPTYWAIT_21080 | acceptable | 无伤害/击杀，但有投掷物、架枪与队伍推进，不能直接判为废镜头 |
| FB_R4_21977_EliGE | bad | 锚点附近主要俯视烟火，出现Grim视角时已0HP；后续交火不能补算首杀 |
| CL8_t22189 | good | Sonic门口交火、敌人及两杀结果在采样中清楚 |
| FB_R5_25668_malbsMd | unclear | 烟中hallzerk视角后切走，稀疏帧难判断核心动作与离开时机 |
| CL10_t25837 | acceptable | Sonic受害者视角讲清首个对枪，后续反杀衔接待复查 |
| FB_R6_35930_EliGE | bad | 采样跟随JT的另一条线，未清楚表达EliGE→jeorge首杀 |

2 good、5 acceptable、4 bad、1 unclear 是初审意见的案例计数，不是成功率。bad 也只定位锚点附近的表达缺口，不能由稀疏帧断言整段没有短暂切到目标，更不能评价整场官方导播水平。逐条观察、置信度、原帧时间与指纹保存在 [AI 初审 JSON](/Volumes/ORICO/Projects/agentob/docs/visual-eval-v0/ai-review-v0.json)。

## 从案例得到的评价规则草案

1. **选中参与者与画面表达分别记。** 还要看敌人实体、开火、受伤或结果是否能读懂。穿墙轮廓与烟中 X-ray 不能充当真实可见性证据。
2. **受害者视角可以是好镜头。** R3 首杀的迎敌与随后反击提供了这样的参考；不能因选到 victim 直接判失败。
3. **无击杀不等于低价值。** R4 等待段能交代投掷物、队伍推进与站位；等待是否过长需连续播放及声音判断。
4. **多杀簇必须逐条记覆盖。** 拍到一条线不能自动将同时或相邻其他击杀算成功。
5. **到场、离开和切镜代价需要连续证据。** 当前校准误差约 ±0.4s，采样也有间隔，本轮不给精确首次可见、首次开火或提前量分数。

这些规则仍是校准草案，不是冻结标准或正式产品决策，也不回灌模型的因果特征。

## 采集包的已知限制

事件审计发现 4 对重叠片段：R1首杀/CL2重叠4.500s，R3首杀/CL6重叠7.984s，R4首杀/CL8重叠9.688s，R5首杀/CL10重叠10.359s。全部来自一场 R1–R6，12段不是12个独立样本。

R1首杀双方更早伤害在事件前7.016s；CL3的Grim/JT更早伤害在事件前7.891s，均在当前前5s窗口外。CL6本地demo窗口起点17616比前一首杀17615晚1tick；VOD同步另有误差，不能作像素级截断断言。五个目标多杀簇本体均包含在对应窗口内。

详见 [demo事件审计](/Volumes/ORICO/Projects/agentob/docs/visual-eval-v0/demo-event-audit.md)。后续采样应同时保留目标事件窗口与更早交火上下文，按事件及重叠窗分组；当前原视频和采集清单保留。

## 产物与下一步

- [可播放审片页](/Volumes/ORICO/Media/agentob-vod/visual-eval-reference-v0/review.html)：原13秒视频、AI意见和采样证据。
- [原帧清单](/Volumes/ORICO/Media/agentob-vod/visual-eval-reference-v0/frames/manifest.json)：144原帧和12接触表的时间、路径、SHA256。
- 原 `annotations.csv` 的真人评分与 `manifest.visual_rating` 仍为空。

先连续复核 unclear、烟雾遮挡和中途离开案例，再用 CS2 原生回放采集同一 demo 的 Rule/learned POV，做匿名对照。未渲染的替代视角保持 unknown。D 仍需要更大样本及真人画面验收，本轮没有完成 D。
