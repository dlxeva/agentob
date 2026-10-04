# 五例锚点附近的加密采样复查

2026-10-03。用户已报告有能运行CS2的机器，但暂不愿打开使用。当前继续本机参考画面校准，原生多POV对照待机器启用与接线。没有发起远程连接、唤醒、下载或付费调用。

主代理查看5例各21帧：clip 4.0–6.0s，每0.1s采样一次，共105帧、10张接触表；另单独核看R5的4张1080p原帧。部分帧与第一轮重叠，不是新增独立样本。非盲评，没有连续播放、声音判断或真人验收。小于0.1s的切镜仍不能排除。

| 案例 | 原意见 → 当前暂定 | 新增观察 |
|---|---|---|
| FB_R1_3628_nitr0 | bad → bad | 21帧均为jeorge的另一处画面；NAF死亡HUD变化附近也未切回目标 |
| CL2_t4172 | bad → bad | 仍为Jorko走廊；nitr0/Sonic死亡只能从HUD得知，核心对枪不清楚 |
| FB_R4_21977_EliGE | bad → bad | 4.0–5.4s采样主要俯视烟火，5.5s出现Grim视角时已0HP |
| FB_R5_25668_malbsMd | unclear → bad | hallzerk仍21HP时已切到Sonic；击杀提示出现时仍是Sonic |
| FB_R6_35930_EliGE | bad → bad | 21帧跟随JT的连接方向及自身死亡，未清楚表达EliGE→jeorge首杀 |

R5的原帧证据：

- 4.503817s：hallzerk视角，21HP，画面被烟雾遮挡。
- 4.603917s：HUD视角身份已是Sonic，hallzerk仍21HP。
- 5.104417s：Sonic画面，hallzerk仍21HP。
- 5.204517s：Sonic画面，出现malbsMd→hallzerk击杀提示，hallzerk在HUD变为死亡。

这只能给出**采样HUD状态变化区间**，不能给精确物理死亡帧或demo切镜提前量。VOD与demo同步仍有±0.4s误差。烟中准备过程的战术价值也没有因此被否定。

当前12案例暂定意见变为2 good / 5 acceptable / 5 bad；只替换R5的当前AI意见。v0 JSON/MD、真人评分CSV和原视频manifest保持不变，审片页保留前轮记录。

- [逐条证据JSON](/Volumes/ORICO/Projects/agentob/docs/visual-eval-v0/dense-review-v1.json)
- [加密抽帧清单](/Volumes/ORICO/Media/agentob-vod/visual-eval-reference-v0/dense-frames-v1/manifest.json)
- [原生双POV试录请求](/Volumes/ORICO/Projects/agentob/docs/visual-eval-v0/native-probe-v0.md)

复查缩小了“只是抽帧漏看”的不确定性，尚未完成连续审片、真人验收或算法替代视角对照；D未完成。
