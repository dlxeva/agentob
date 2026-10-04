# 12 个算法诊断例：现成 VOD 的 AI 采样初审

2026-10-04。**本轮现成画面初审完成，D 仍未完成。** 这轮核对的是新冻结的 12 个算法诊断例，不是上一轮 12 个首杀／多杀参考片段。

4 例（05／09／10／11）的指定目标动作在已审采样中主要只有 HUD 提示，主镜头正在另一处或呈现另一部分交战。另有受害者视角能清楚表达受击／死亡，以及第三人称下包后切交火的例子。选中未来参与者与画面能否表达目标动作需要分开验证；这些观察不能推出模型比 Rule 好看。

## 读取与素材验收

- 已查看全部 24 张接触表（192 个采样帧），另单独查看其中 18 张原生 1080p 帧。18 张是重复核看，不是额外样本。
- 未连续播放、未评音频、非盲评；已知事件与算法选择。真人评价空白，未播出的固定 Rule／learned POV 仍 unknown。
- 原 VOD 与本地 demo 的对应来自已验证时间映射，误差 ±0.4 秒。名义 T 抽帧所见身份不是精确 demo T 的相机身份。
- 02／04／06／09／10 的 T→事件仅 0.17–0.34 秒，小于标定误差，无法可靠量出到场提前量。其他案例也未据此评分提前收益。
- Hermes eni（实际 deepseek-flash，会话 20261004_023336_927253）达到 30 工具调用上限时仅留下初始脚本与探针，尚无媒体；Codex 经 ZCode 修正并执行导出，随后独立验收。原失败日志保留。
- 12 段观看短片／192 PNG／24 接触表来源与关联通过独立验收；192 PNG 与原视频重新解码像素相同。观看短片转码，AI 审片帧取自原视频。
- 单场 R1–R3、多个重叠窗口，且一次源帧 PTS 跨例复用；不当作 12 个独立统计样本，不计算观感胜率。

[逐例 JSON](existing-vod-ai-review-v1.json) · [素材生成回执](existing-vod-media-producer-receipt.json) · [Codex 独立素材验收](existing-vod-media-primary-acceptance.json) · [原时间映射](existing-vod-case-map.md)

## 逐例结果

表中选择依次为 Rule／同菜单 learned／引擎扩菜单 learned；选择在 T 固定，官方随后可能换镜。

| 案例 | 三种选择 | 指定事件 | 名义 T 采样所见 | 画面观察与解释 |
|---|---|---|---|---|
| 01 · R1 | Jorko/NAF/jeorge | nitr0→NAF，player_hurt @ 3179 | [EliGE](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-01-t3120-same_menu_gain/frame_05_event-T_161.7120s.png)，源 161.712s | 名义T为EliGE；锚点前后切到NAF，后续原帧可见NAF血量86（−14）及门口对手轮廓。 官方在局部事件窗口呈现了NAF受击；轮廓不能单独证明无遮挡可见，不能由此认定同菜单模型提前量或整体观感更好。 |
| 02 · R2 | NAF/malbsMd/malbsMd | nitr0→NAF，player_death @ 11269 | [nitr0](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-02-t11256-same_menu_loss/frame_07_event-T_288.8390s.png)，源 288.839s | 前情先有NAF视角，名义T为nitr0，随后出现nitr0击杀NAF的动作与击杀栏。 官方攻受两侧局部画面已呈现；模型选malbsMd的替代视角未呈现，提前量受±0.4秒限制。 |
| 03 · R1 | Grim/Grim/Grim | Grim→JT，player_hurt @ 4831 | [第三人称下包（Jorko为画面主体）](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-03-t4784-same_pick/frame_05_event-T_187.7040s.png)，源 187.704s | 名义T及锚点附近是Jorko第三人称下包；之后切Grim，可见开枪、JT受击后72血（−28）、Grim89血（−11）。 不能把下包镜头标为Jorko第一人称POV；交火稍后进入Grim画面，下包与交火的叙事取舍尚未比较。 |
| 04 · R1 | Sonic/Sonic/malbsMd | malbsMd→jeorge，player_hurt @ 3615 | [jeorge](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-04-t3600-menu_expansion_change/frame_06_event-T_169.2020s.png)，源 169.202s | 名义T为jeorge；随后的画面呈现jeorge遭malbsMd重伤，攻击者在前一采样主要为墙后黄色轮廓。 受害者视角可以表达受击；扩菜单选malbsMd的攻击者POV未渲染，轮廓不等于玩家真实可见。 |
| 05 · R1 | Sonic/nitr0/Jorko | EliGE→nitr0，player_death @ 4172 | [Jorko](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-05-t4112-same_menu_gain/frame_05_event-T_177.2100s.png)，源 177.210s | 名义T为Jorko，画面涉及他与nitr0的另一段交火；指定目标EliGE→nitr0死亡主要由击杀栏及死亡状态确认。 主镜头在已审采样中没有呈现指定致命动作。Jorko恰好与扩菜单选择相同不证明该选择捕获了EliGE的目标动作。 |
| 06 · R2 | malbsMd/Grim/Grim | malbsMd→nitr0，player_hurt @ 11658 | [malbsMd](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-06-t11640-same_menu_loss/frame_10_event-T_294.8280s.png)，源 294.828s | 名义T为malbsMd；锚点后原帧可见枪口火光、箱沿nitr0受击及其74血（−26）。 Rule选人与该官方采样画面相同，且动作可见；模型Grim画面未知，不能据此给出对照胜负。 |
| 07 · R1 | Grim/Grim/Grim | Grim→EliGE，player_hurt @ 7081 | [Grim](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-07-t7024-same_pick/frame_06_event-T_222.7060s.png)，源 222.706s | 名义T为Grim，随后EliGE从墙后进入开阔处；锚点后原帧可见Grim开火、EliGE身体及血迹，之后击杀栏出现Grim→EliGE。 可作为选人一致且交火可见的局部参照；后续击杀不等于精确孤立16伤害锚点，也不证明模型收益。 |
| 08 · R1 | Sonic/JT/jeorge | malbsMd→jeorge，player_death @ 3693 | [jeorge](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-08-t3632-menu_expansion_change/frame_05_event-T_169.7030s.png)，源 169.703s | 名义T为jeorge，刚受前序84伤害后只剩16血；随后显示其死亡视角、血迹与malbsMd→jeorge击杀栏。 扩菜单选jeorge与名义T采样相同，受害者视角能表达死亡；其他选择的固定POV未渲染。 |
| 09 · R1 | JT/Sonic/Sonic | malbsMd→Sonic，player_death @ 4219 | [Jorko](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-09-t4208-same_menu_gain/frame_07_event-T_178.7120s.png)，源 178.712s | 名义T为Jorko看守走廊，画面还含前序EliGE→nitr0击杀栏；目标malbsMd→Sonic死亡没有在已审主镜头采样中呈现动作。 目标事件主要通过HUD确认；模型Sonic的替代POV仍未知，紧邻死亡与重叠窗口不能算独立证据。 |
| 10 · R3 | JT/jeorge/jeorge | JT→Grim，player_hurt @ 17854 | [malbsMd](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-10-t17832-same_menu_loss/frame_06_event-T_391.5910s.png)，源 391.591s | 名义T为malbsMd在B点车旁观察或参与另一处战斗；JT→Grim的26伤害由后续Grim38血（−26）HUD呈现。 锚点附近主镜头未在已审采样中呈现JT→Grim交换；前情曾有其他视角但不等于固定替代POV。 |
| 11 · R2 | Jorko/Jorko/Jorko | Jorko→hallzerk，player_hurt @ 9746 | [EliGE](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-11-t9688-same_pick/frame_05_event-T_264.3310s.png)，源 264.331s | 名义T为EliGE烟雾楼梯；锚点后转Grim对墙后Jorko射击，HUD出现hallzerk96血（−4）及Jorko51血（−49）。 画面显示另一部分交战；指定Jorko→hallzerk的4伤害动作未在主镜头采样中可见。不能把Grim射击当成Jorko的目标射击。 |
| 12 · R1 | Grim/EliGE/Jorko | EliGE→hallzerk，player_death @ 4486 | [hallzerk](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-12-t4432-menu_expansion_change/frame_05_event-T_182.2150s.png)，源 182.215s | 名义T为hallzerk在市场墙后，EliGE/Jorko主要为墙后轮廓；随后hallzerk探头及其死亡镜头、击杀栏出现。 受害者死亡表达可见；攻击者的物理视线仍不明，EliGE/Jorko固定替代视角未渲染。 |

## 证据入口

每例列出原生单帧与完整短片入口；短片尚未作连续审片。
- case-01-t3120-same_menu_gain：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-01-t3120-same_menu_gain/frame_05_event-T_161.7120s.png) · [anchor+0.5 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-01-t3120-same_menu_gain/frame_09_anchorp0.5_163.1300s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-01-t3120-same_menu_gain.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-01-t3120-same_menu_gain_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-01-t3120-same_menu_gain_page-02.jpg)
- case-02-t11256-same_menu_loss：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-02-t11256-same_menu_loss/frame_07_event-T_288.8390s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-02-t11256-same_menu_loss.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-02-t11256-same_menu_loss_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-02-t11256-same_menu_loss_page-02.jpg)
- case-03-t4784-same_pick：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-03-t4784-same_pick/frame_05_event-T_187.7040s.png) · [anchor+0.5 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-03-t4784-same_pick/frame_09_anchorp0.5_188.9390s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-03-t4784-same_pick.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-03-t4784-same_pick_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-03-t4784-same_pick_page-02.jpg)
- case-04-t3600-menu_expansion_change：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-04-t3600-menu_expansion_change/frame_06_event-T_169.2020s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-04-t3600-menu_expansion_change.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-04-t3600-menu_expansion_change_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-04-t3600-menu_expansion_change_page-02.jpg)
- case-05-t4112-same_menu_gain：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-05-t4112-same_menu_gain/frame_05_event-T_177.2100s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-05-t4112-same_menu_gain.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-05-t4112-same_menu_gain_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-05-t4112-same_menu_gain_page-02.jpg)
- case-06-t11640-same_menu_loss：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-06-t11640-same_menu_loss/frame_10_event-T_294.8280s.png) · [anchor+0.5 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-06-t11640-same_menu_loss/frame_13_anchorp0.5_295.6120s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-06-t11640-same_menu_loss.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-06-t11640-same_menu_loss_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-06-t11640-same_menu_loss_page-02.jpg)
- case-07-t7024-same_pick：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-07-t7024-same_pick/frame_06_event-T_222.7060s.png) · [anchor+0.5 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-07-t7024-same_pick/frame_10_anchorp0.5_224.0910s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-07-t7024-same_pick.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-07-t7024-same_pick_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-07-t7024-same_pick_page-02.jpg)
- case-08-t3632-menu_expansion_change：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-08-t3632-menu_expansion_change/frame_05_event-T_169.7030s.png) · [anchor+0.5 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-08-t3632-menu_expansion_change/frame_09_anchorp0.5_171.1540s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-08-t3632-menu_expansion_change.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-08-t3632-menu_expansion_change_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-08-t3632-menu_expansion_change_page-02.jpg)
- case-09-t4208-same_menu_gain：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-09-t4208-same_menu_gain/frame_07_event-T_178.7120s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-09-t4208-same_menu_gain.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-09-t4208-same_menu_gain_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-09-t4208-same_menu_gain_page-02.jpg)
- case-10-t17832-same_menu_loss：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-10-t17832-same_menu_loss/frame_06_event-T_391.5910s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-10-t17832-same_menu_loss.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-10-t17832-same_menu_loss_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-10-t17832-same_menu_loss_page-02.jpg)
- case-11-t9688-same_pick：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-11-t9688-same_pick/frame_05_event-T_264.3310s.png) · [anchor+0.5 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-11-t9688-same_pick/frame_09_anchorp0.5_265.7320s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-11-t9688-same_pick.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-11-t9688-same_pick_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-11-t9688-same_pick_page-02.jpg)
- case-12-t4432-menu_expansion_change：[event-T 原帧](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/frames/case-12-t4432-menu_expansion_change/frame_05_event-T_182.2150s.png) · [观看短片](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/clips/case-12-t4432-menu_expansion_change.mp4) · [接触表 1](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-12-t4432-menu_expansion_change_page-01.jpg) · [接触表 2](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/contact_sheets/case-12-t4432-menu_expansion_change_page-02.jpg)

## 下一步候选与缺口

自动 POV 获取仍是缺口：没有已验证的 CS2 控制／回放／录屏入口。用户报告机器存在、暂不启用；这轮未连接机器，也不要求用户额外录制。

缺失视角优先核对 05／09／10／11；保留 07（选人一致且交火可见）、06（同菜单 loss）、08（菜单改变与受害者表达）作为比较参照。这只是审片形成的候选排查顺序，原 12 案例／35 请求全部保留，模型与默认策略未改，不能把事后案例挑选当成确认集收益。

下一步由 Agent 解决自动获取与连续表达验证，先验单例的身份、同步和录屏，再批量。当前不可声称自动录制已接线、替代画面优于官方、模型观感改善或 D 完成。

## 追溯

- 原媒体清单：[manifest.json](/Volumes/ORICO/Media/agentob-vod/algorithm-diagnostic-v1/manifest.json)；SHA256 8b846d159638c4deb801db488f64d6eeff1a5f3c03ebfd3436b223c374327266。
- 批次工作目录：[agentob-existing-vod-review-20261004](/Volumes/ORICO/Workspace/shared/agentob-existing-vod-review-20261004)。
- 原 case-map、冻结 cases、事件表与真人字段保持原件；AI 结果单独记录。
- 时间选择按未舍入请求取首个 PTS≥请求的源帧。6 位小数序列化会掩盖相等边界：case10 请求实际为 391.57500000000073s，选中 391.591s。验收按未舍入请求通过；不宣称帧级 demo 同步。
