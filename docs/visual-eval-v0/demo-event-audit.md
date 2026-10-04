# 官方参考片段的 demo 事件核对

范围：12 个官方 VOD 参考 case，仅核对本地 demo 派生事件。未做视觉评价、未调用模型、未重解析 demo。结构化明细见同目录 `demo-event-audit.json`。

时间口径：每个 case 的 `event_tick` 为 T，查询闭区间 [T−5s, T+8s]，64 tick/s。下表秒数均相对 T；开火区间只表示第一条和最后一条事件，不表示持续射击。

**首伤是本回合该双方第一次 `player_hurt`，不等于首次可见。** `weapon_fire` 也不能证明开火对象或玩家看到了谁。完整逐事件 tick、伤害量及武器原始字段保存在 JSON。

| case_id | 参与者开火范围/次数 | 双方首伤 tick（相对秒）与目标击杀 |
|---|---|---|
| FB_R1_3628_nitr0 | nitr0 usp_silencer: -4.578～+7.031s ×4 (gunfire)<br>NAF glock: -4.406～-0.156s ×2 (gunfire) | nitr0 / NAF: 3179 (-7.016s), nitr0→NAF hkp2000，首伤在片外；目标击杀 3628 (+0.000s) |
| CL2_t4172 | nitr0 usp_silencer: -4.453～-0.203s ×3 (gunfire)<br>EliGE p250: +0.000～+4.906s ×2 (gunfire)<br>Sonic usp_silencer: +0.672～+0.672s ×1 (gunfire)<br>malbsMd glock: +0.734～+0.891s ×2 (gunfire) | EliGE / nitr0: 4172 (+0.000s), EliGE→nitr0 p250；目标击杀 4172 (+0.000s)<br>malbsMd / Sonic: 4219 (+0.734s), malbsMd→Sonic glock；目标击杀 4219 (+0.734s) |
| FB_R2_9841_Grim | Jorko galilar: -2.016～-0.062s ×15 (gunfire)<br>Grim famas: -1.422～+2.031s ×18 (gunfire) | Grim / Jorko: 9755 (-1.344s), Grim→Jorko famas；目标击杀 9841 (+0.000s) |
| CL3_t11051 | malbsMd molotov: -4.578～-4.578s ×1 (utility)<br>EliGE ak47: -2.781～-2.375s ×5 (gunfire)<br>Sonic p250: -0.938～+1.094s ×8 (gunfire)<br>Grim famas: -0.188～+1.922s ×16 (gunfire)<br>malbsMd ak47: +0.562～+3.156s ×12 (gunfire)<br>EliGE flashbang: +0.766～+0.766s ×1 (utility)<br>无 weapon_fire: JT | Grim / JT: 10546 (-7.891s), Grim→JT famas，首伤在片外；目标击杀 11051 (+0.000s)<br>Sonic / EliGE: 11080 (+0.453s), Sonic→EliGE p250；目标击杀 11121 (+1.094s)<br>malbsMd / Sonic: 11100 (+0.766s), malbsMd→Sonic ak47；目标击杀 11125 (+1.156s) |
| FB_R3_17615_EliGE | nitr0 galilar: -3.234～-1.797s ×11 (gunfire)<br>EliGE deagle: +0.000～+0.000s ×1 (gunfire) | EliGE / nitr0: 17615 (+0.000s), EliGE→nitr0 deagle；目标击杀 17615 (+0.000s) |
| CL6_t17936 | Grim m4a1: -5.000～-4.641s ×5 (gunfire)<br>jeorge ak47: -4.984～-0.719s ×17 (gunfire)<br>JT tec9: -1.406～+0.297s ×12 (gunfire)<br>malbsMd deagle: +0.328～+6.625s ×3 (gunfire)<br>JT m4a1: +3.156～+7.766s ×6 (gunfire) | JT / Grim: 17854 (-1.281s), JT→Grim tec9；目标击杀 17936 (+0.000s)<br>malbsMd / jeorge: 17805 (-2.047s), jeorge→malbsMd ak47；目标击杀 17957 (+0.328s) |
| R4_EMPTYWAIT_21080 | 无 weapon_fire: Grim, NAF | NAF / Grim: 查询本回合范围无双方伤害 |
| FB_R4_21977_EliGE | Grim m4a1: -0.047～-0.047s ×1 (gunfire)<br>EliGE deagle: +0.000～+3.156s ×3 (gunfire) | EliGE / Grim: 21977 (+0.000s), EliGE→Grim deagle；目标击杀 21977 (+0.000s) |
| CL8_t22189 | EliGE deagle: -3.312～-0.156s ×3 (gunfire)<br>Sonic ak47: -2.859～+4.922s ×27 (gunfire)<br>malbsMd glock: +0.375～+0.375s ×1 (gunfire)<br>Sonic flashbang: +2.547～+2.547s ×1 (utility) | Sonic / EliGE: 22150 (-0.609s), Sonic→EliGE ak47；目标击杀 22189 (+0.000s)<br>Sonic / malbsMd: 22213 (+0.375s), malbsMd→Sonic glock；目标击杀 22221 (+0.500s) |
| FB_R5_25668_malbsMd | hallzerk m4a1: -2.750～-1.219s ×10 (gunfire)<br>malbsMd ak47: -1.812～+0.391s ×23 (gunfire) | malbsMd / hallzerk: 25572 (-1.500s), malbsMd→hallzerk ak47；目标击杀 25668 (+0.000s) |
| CL10_t25837 | Sonic hegrenade: -4.906～-4.906s ×1 (utility)<br>Sonic incgrenade: -3.656～-3.656s ×1 (utility)<br>EliGE ak47: -0.797～+0.406s ×13 (gunfire)<br>Sonic m4a1_silencer: -0.672～-0.062s ×7 (gunfire)<br>Grim m4a1_silencer: +1.047～+1.438s ×5 (gunfire) | EliGE / Sonic: 25801 (-0.562s), Sonic→EliGE m4a1；目标击杀 25837 (+0.000s)<br>Grim / EliGE: 25904 (+1.047s), Grim→EliGE m4a1；目标击杀 25904 (+1.047s) |
| FB_R6_35930_EliGE | EliGE flashbang: -4.547～-2.797s ×2 (utility)<br>jeorge m4a1: -1.609～-1.516s ×2 (gunfire)<br>EliGE deagle: +0.000～+0.000s ×1 (gunfire) | EliGE / jeorge: 35930 (+0.000s), EliGE→jeorge deagle；目标击杀 35930 (+0.000s) |

## 目标簇与片段上下文

| case_id | 目标簇 tick 范围 / 精确跨度 | 截断情况 |
|---|---|---|
| CL2_t4172 | 4172～4219 / 0.734375s / 2 kills | 目标簇本体完整 |
| CL3_t11051 | 11051～11125 / 1.156250s / 3 kills | 目标簇本体完整；Grim/JT 更早伤害在片外 |
| CL6_t17936 | 17936～17957 / 0.328125s / 2 kills | 目标簇本体完整；前序 R3 首杀位于名义窗口起点前 1 tick，见下文限制 |
| CL8_t22189 | 22189～22221 / 0.500000s / 2 kills | 目标簇本体完整 |
| CL10_t25837 | 25837～25904 / 1.046875s / 2 kills | 目标簇本体完整 |

- `FB_R1_3628_nitr0`：nitr0→NAF 首伤 tick 3179（T−7.015625s），再伤 tick 3210（T−6.531250s），均早于名义片段 T−5 起点。
- `CL3_t11051`：Grim→JT 首伤 tick 10546（T−7.890625s），片内再伤在 tick 11039（T−0.187500s）。
- `CL6_t17936`：名义 demo 窗口从 tick 17616 开始，前序 R3 首杀 EliGE→nitr0 在 tick 17615，差 1 tick（0.015625s）。这是本地 demo 时间轴边界事实。**VOD 标定有 ±0.4s 不确定性，不能据此像素级断言输出视频一定漏掉该击杀。**
- 12 个名义窗口均未跨过记录中的 round_start / round_end / round_freeze_end；全部落在本地解析覆盖范围内。

## 重叠与额外击杀

**12 片不是独立统计样本。** 五个多杀簇中，四个与对应首杀片段重叠；R2 两片不重叠。

| 重叠 case | tick 交集 | 重叠时间跨度 |
|---|---|---|
| FB_R1_3628_nitr0 ↔ CL2_t4172 | 3852～4140 | 4.500000s |
| FB_R3_17615_EliGE ↔ CL6_t17936 | 17616～18127 | 7.984375s |
| FB_R4_21977_EliGE ↔ CL8_t22189 | 21869～22489 | 9.687500s |
| FB_R5_25668_malbsMd ↔ CL10_t25837 | 25517～26180 | 10.359375s |

下列是各窗口全部 `player_death`，包括目标之外事件；同一击杀可出现在多个重叠片段中。

| case_id | 全部击杀时间轴（相对 T） |
|---|---|
| FB_R1_3628_nitr0 | +0.000s nitr0→NAF (3628)；+1.016s malbsMd→jeorge (3693) |
| CL2_t4172 | +0.000s EliGE→nitr0 (4172)；+0.734s malbsMd→Sonic (4219)；+4.906s EliGE→hallzerk (4486) |
| FB_R2_9841_Grim | +0.000s Grim→Jorko (9841) |
| CL3_t11051 | -2.688s EliGE→hallzerk (10879)；+0.000s Grim→JT (11051)；+1.094s Sonic→EliGE (11121)；+1.156s malbsMd→Sonic (11125)；+3.406s nitr0→NAF (11269) |
| FB_R3_17615_EliGE | +0.000s EliGE→nitr0 (17615)；+0.016s Grim→NAF (17616)；+0.234s jeorge→EliGE (17630)；+1.938s Sonic→Jorko (17739)；+5.016s JT→Grim (17936)；+5.344s malbsMd→jeorge (17957) |
| CL6_t17936 | -5.000s Grim→NAF (17616)；-4.781s jeorge→EliGE (17630)；-3.078s Sonic→Jorko (17739)；+0.000s JT→Grim (17936)；+0.328s malbsMd→jeorge (17957)；+6.844s Sonic→malbsMd (18374) |
| R4_EMPTYWAIT_21080 | 无击杀 |
| FB_R4_21977_EliGE | +0.000s EliGE→Grim (21977)；+3.312s Sonic→EliGE (22189)；+3.812s Sonic→malbsMd (22221)；+7.234s hallzerk→NAF (22440)；+7.828s Sonic→JT (22478) |
| CL8_t22189 | -3.312s EliGE→Grim (21977)；+0.000s Sonic→EliGE (22189)；+0.500s Sonic→malbsMd (22221)；+3.922s hallzerk→NAF (22440)；+4.516s Sonic→JT (22478) |
| FB_R5_25668_malbsMd | +0.000s malbsMd→hallzerk (25668)；+2.641s EliGE→Sonic (25837)；+3.688s Grim→EliGE (25904) |
| CL10_t25837 | -2.641s malbsMd→hallzerk (25668)；+0.000s EliGE→Sonic (25837)；+1.047s Grim→EliGE (25904) |
| FB_R6_35930_EliGE | +0.000s EliGE→jeorge (35930)；+0.750s Grim→JT (35978)；+2.766s NAF→hallzerk (36107)；+3.188s Sonic→NAF (36134)；+4.234s malbsMd→Grim (36201)；+6.984s malbsMd→Sonic (36377) |

## R4 接近样本的可核事实

`R4_EMPTYWAIT_21080` 的 [20760, 21592] 窗口：全场 0 条 player_hurt、0 条 player_death；7 条 weapon_fire 均为刀或投掷物，NAF/Grim 本身无 weapon_fire。
T 的采样位置：NAF 为 T、Grim 为 CT，双方存活且 health=100；二维距离 1093.739053u，三维距离 1093.882626u。
这支持几何接近及该窗口无记录伤害的事实；无法推出不可见、被遮挡、画面空等、没有紧张感或职业导播选择错误。

## 来源与限制

- 输入为 `reference-cases.json`、`docs/vod-eval-r1r6/deliverable_A_events.jsonl` 与 `data/derived/liquid-vs-nrg-m2-mirage/{events.parquet,ticks.parquet}`，绝对路径、文件 SHA256 与行数写入 JSON。
- 原 demo `data/demos/liquid-vs-nrg-m2-mirage.dem` SHA256：`d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`，316605633 bytes。此次仅核对文件指纹，未从 raw demo 重解析。
- 事件使用整数 tick，位置快照 stride=8；同 tick 多事件的源行排列不能解释为 sub-tick 顺序。
- `player_hurt` 武器命名与 `weapon_fire` / `player_death` 可能不同，例如 USP-S 对应 hurt 的 hkp2000，M4A1-S 对应 hurt 的 m4a1；本产物保留原始字段。
- 官方 POV 旧读取、Rule 旧参考与 learned POV 均未在本次验真；不写 visual_rating 或 failure_reason。
- 本产物仅保存事件证据，不新增正式决策，不形成视觉验收或自动导播改善结论。
