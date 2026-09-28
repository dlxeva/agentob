# Deliverable B — 关键 Case Book（R1–R6 · Liquid vs NRG · Mirage）

**口径声明**：每条 case 严格分层。
- `FACT`：demo/仓库事实 或 VOD 画面直接确认。
- `MODEL/OCR READ`：OCR 或视觉模型读数（可复核，但属于机器读数，不等于事实）。
- `ANALYST JUDGMENT`：本文作者判断，可被推翻。

标定：`vod_seconds = demo_tick / 64 + 10912.95`（拟合方法见 deliverable C §1）。
素材：Twitch VOD `2883914186`，Map2 从约 3:02:15 起；本次使用 VOD 绝对 10800–12120s 的 1080p 段。

---

## B1. R3 首杀前 3 秒：Rule 与官方 OB 同时选错对象（共同错误样本）

- **FACT（demo）**：R3 首杀 = `EliGE > nitr0`，tick 17615 → VOD 11188.2。同回合紧随的第二个击杀 `Grim > NAF`，tick 17616（相隔 1 tick）。
- **FACT（Rule 时间线，仓库 oracle CSV）**：Rule 在 −3s 的 POV = `Grim`。
- **MODEL/OCR READ（VOD）**：官方 OB 在 T−5s / T−3s / T−2s 的被观战选手 = `Grim`（HUD 选手卡读数，两条独立通道一致：tesseract 紧裁 OCR 在 T−3s 得 `Grim`；紧裁放大图的视觉读数在 T−5/−3/−2 均为 `Grim`）。
- **FACT（VOD）**：T−1s 官方 OB 切到 `jorko`，T+0s 切到 `nitr0`（死者），T+2s 切到 `jeorge`。

**ANALYST JUDGMENT**：R3 是"共同错误"的干净样本。Rule 的 −3s POV 与官方 OB 的 −3s POV 都是 `Grim`，而首杀发生在 `EliGE > nitr0` 身上——两边同时不在双方身上。这条把"Rule −3s 0/6"从"机器缺陷"重新解释为：**该时刻整个画面（包括专业导播）都不认为首杀会发生在那里**。至少说明 −3s 秒级提前量不是这个事件的合理评价口径，或需要一套与"是否命中 killer/victim"不同的判据（见 B6）。

**下一版应增加的信息**：`Grim>NAF` 发生在首杀后 1 tick。此处的正确叙事可能不是"提前 3 秒站到 EliGE 或 nitr0"，而是"站在 Grim 身上，同时把 EliGE 的交战放进画面/延迟回放"。当前 schema 缺一个"事件簇内次事件是否被覆盖"的字段，导致这类"站对了地方但没站对人"的样本被计为纯粹失败。

---

## B2. R1 首杀前 3 秒：官方 OB 唯一命中，命中的是死者

- **FACT（demo）**：R1 首杀 = `nitr0 > NAF`，tick 3628 → VOD 10969.6。
- **MODEL/OCR READ（VOD）**：官方 OB POV 序列 = T−5s `NAF`、T−3s `NAF`、T−2s `jeorge`、T−1s `jeorge`、T+0s `jeorge`、T+2s `EliGE`（两条独立通道完全一致：紧裁 OCR + HUD 切片视觉读数）。
- **MODEL READ（Rule 时间线）**：Rule 在 −3s/−2s/−1s = `Jorko` / `Sonic` / `Sonic`，三档全不命中。

**ANALYST JUDGMENT**：这是 6 个首杀里官方 OB 唯一在 −3s 命中双方的一次，而且命中对象是**死者** NAF，不是击杀者 nitr0。配合 B1，可以得出一个可检验的推断：**专业导播在首杀前更倾向"先看将要被打的人/正在被瞄准的人"，而不是击杀者**。如果这条成立，那么用"POV 是否等于 killer"作为主判据会系统性低估导播质量——建议 schema 把 `pov_role` 单独记成 `killer | victim | other`，而不是只记命中布尔。

---

## B3. R1 双故事簇（CL1）：镜头跟了第二个故事，第一个故事无人看

- **FACT（demo）**：R1 `t3628 nitr0>NAF` 与 `t3693 malbsMd>jeorge` 相隔 1.02 秒，四个参与者互不重复（`nitr0, NAF, malbsMd, jeorge`）。
- **MODEL/OCR READ（VOD）**：官方 OB 在 T−2s/T−1s/T+0s 都在 `jeorge`（第二个击杀的死者），T+2s 切 `EliGE`。
- **FACT（Rule 时间线）**：Rule 在 −3s/−2s/−1s = `Jorko/Sonic/Sonic`，即第三个位置。

**ANALYST JUDGMENT**：两个真实故事在 1 秒内同时兑现，官方 OB 选择了第二个（jeorge）。这不是错误——它也满足"命中 victim"的口径。但它说明：**在多故事簇里，"命中 killer/victim"的布尔判据对三方（官方 OB / Rule / Jev）都可能同时成立却讲的是不同故事**。要看谁讲得更好，必须记录"选择的是哪一个故事"，这正是本需求 §3-B 的原始问题。

**下一版应增加的信息**：cluster 级 `story_id`（候选事件 id），把 POV 命中改写成"命中哪个 story 的哪个角色"。

---

## B4. R4 tick 21080 假接触（`r4_tick_21080_naf_grim`）

- **FACT（demo，仓库 oracle）**：tick 21080 全局最近敌对 pair = NAF/Grim，距离约 1094 units，`distance/250` 代理 ≈ 4.4s；实际下一次敌方伤害在 tick 21977（约 14.0s 后），且那就是首杀 `EliGE>Grim`。Rule 因 `approaching_contact` 切到 Grim。
- **FACT（本次标定）**：tick 21080 → VOD 11242.3；tick 21977 → VOD 11256.3。两者相差 13.98s，与 demo 侧 (21977−21080)/64 = 14.0s 一致 → 标定在该区间自洽。
- **MODEL/OCR READ（VOD，待复核）**：在 VOD 11230.3 / 11234.3 / 11238.3 / 11242.3 / 11249.3 / 11256.3 六个采样点，底部中央选手卡标签**均无可读文本**（唯一可读的是 T−12s = `jeorge`）。

**ANALYST JUDGMENT（谨慎）**：`unclear` 不能直接读成"官方当时没有跟人"。它有两种解释：(a) 那一刻广播不在选手 POV（固定机位/回放/舞台镜头），(b) 该帧选手卡文字 OCR 失败。要区分这两者，必须做 scene 级读取（本 case 尚未完成，见 deliverable C §7）。**在这个区分完成之前，不能下"官方也在空等"的结论。**

**这个 case 最有价值的、已经可确证的一点**：它演示了"几何代理 ≠ 接触时间"，而 VOD 恰好能提供 demo 给不了的那一半信息——**这 14 秒里 Grim 的镜头画面有没有视觉张力**。

### B4 补读（scene 级，2026-09-28 追加）

在 tick 21080 窗口做了 2×2 画面级读取（T−12s / T−6s / T+0s / T+7s，每格 960×540 全画面，提示词注入名单）。

- **MODEL READ（单通道，中等置信度）**：T−12s 与 T−6s 两格都是**观察者/固定机位**，画面内**看不到任何敌人**，无枪口火焰、无伤害数字、无击杀提示；T−12s 的选手卡读数为 `jeorge`（与 OCR 通道一致 ✓）；T+0s 一格被读为 `Sonic` 的第一人称且有枪口火焰，T+7s 为第三人称观察者机位。
- **FACT（demo，可交叉）**：tick 21080 附近**没有任何击杀**（R4 killer 列表为 21977 / 22189 / 22221 / 22440 / 22478 / 22783 / 22951）。tick 21080 到 tick 21977 之间只有 `weapon_fire` 级别的活动，没有 `player_hurt`。
- **ANALYST JUDGMENT**：三个格子里看不到敌人、看不到交战迹象，与 demo 侧"该窗口内没有伤害事件"一致。这支持一个对 Rule 不利的解释：**这 14 秒在画面上是空的，不是因为镜头没跟对人，而是因为当时确实没有可看的事件**；`distance/250` 给出的 4.4s 是几何代理的产物，不是可观看的接触。可以用一句更硬的话表述：**在这个窗口，官方 OB 也没有把镜头投资在 Grim 身上**。
  **但**：T+0s 一格被读为 `Sonic` 第一人称且有枪口火焰，与同一时刻 OCR 通道的 `unclear` 冲突，且视觉模型在本项目里出现过编造选手名的问题。因此"官方当时在 Sonic POV"**不能定为事实**，只能算一条单通道读数。要坐实，需要在 tick 21080 附近再做一次原始分辨率 HUD 条读数（同 B 系列其他 case 的两通道方法）。

**下一版应增加的信息**：把"空等"定义成**可观看性缺口**而不是**时间缺口**——需要 `tension` 与 `visible_contact` 两个字段同时为 0 才算真空等；仅有几何接近不算。本例正是这条规则的第一个正样本。

---

## B5. R6：官方 OB 长时间停在 JT（首杀是 EliGE>jeorge）

- **FACT（demo）**：R6 首杀 = `EliGE > jeorge`，tick 35930 → VOD 11474.4。
- **MODEL READ（VOD，紧裁放大图）**：T−5s / T−3s / T−2s / T−1s / T+0s 的被观战选手读数**连续五档均为 `JT`**，T+2s 变 `Sonic`。
- **MODEL READ（Rule 时间线）**：Rule 在 −3s/−2s/−1s = `JT` / `jeorge` / `jeorge`（−2s、−1s 命中死者 jeorge）。

**ANALYST JUDGMENT**：如果该读数成立，R6 是一个教科书式的对照：**官方 OB 在整个首杀窗口停在 JT（既非 killer 也非 victim），而 Rule 在 −2s 就切到了死者 jeorge**。这会**推翻"Rule 全面弱于官方 OB"的直觉**——在这个样本上 Rule 的 −2s/−1s 命中而官方没有。同时它天然属于需求里的 `STORY_OVER_HOLD` 候选（为了某条故事线停住不动，错过更高价值事件），但**必须先确认 JT 那条线当时是否真有内容**，否则不能归类（可能只是导播的延迟/播片选择）。

**下一版应增加的信息**：`dwell_reason`——镜头停在非事件对象上时，是因为该对象正处在另一条真实故事里，还是因为导播流程（回放、买枪期交代、转场）？

---

## B6. 标定修正：昨天 R1 分析的时间码整体偏移约 16 秒

- **FACT（昨天产物）**：`~/.hermes/cache/scratch/bs/r1_broadcast_annotation.json` 把"首次交火 4v4→2v4"标在 `3:03:06`，把 `ELiGE 杀 hallzerk` 标在 `3:03:19`。
- **FACT（本次标定）**：R1 freeze_end = tick 1359；用 VOD 内回合计时（`Round 1/24` + 剩余 1:55→1:39…）反解，得 `A = 10912.77`，与 R2/R4/R6 的 `A ≈ 10912.7`、R3/R5 的 `A ≈ 10913.4` 一致，六回合极差 0.75s。
- **换算**：R1 第二杀 `malbsMd>jeorge` tick 3693 → VOD 10970.7（= 3:02:50.7）；R1 第五杀 `EliGE>hallzerk` tick 4486 → VOD 11003.0（= 3:03:23.0）。
- **ANALYST JUDGMENT**：昨天那份 JSON 的 `vod_timecode` 字段与它自己的相对秒字段不自洽（相对秒 + 基准 10935 与所写时间码相差约 15–16 秒），应以本次标定为准。**教训：相对秒与绝对时间码必须由同一个基准推导，且基准必须用画面内的独立信号（回合计时）反解，不能用模型估计的"大概"。**

---

## 待补（本 case book 的缺口，按优先级）

1. **R4 14 秒空等的画面读取**（B4 的关键一半）：需要 scene 级读数（是否有敌人进画、是否架好枪线、墙/烟/几何遮挡、视觉张力 0–3）。
2. **CL14（R6 `EliGE>jeorge` + `Grim>JT`，相隔 0.75s，四参与者互不重复）**：六个采样点全部 `unclear`，多故事簇的代表样本尚未读到。
3. **`Rule/Jev 分歧`（需求 §3-C，重点 R4/R5）**：需要 Jev 决策时间线文件（本机只有 Rule 侧与仓库 oracle CSV）。
4. **叙事四段覆盖（setup/tension/contact/resolution）与 error taxonomy 归类**：依赖 1、2 完成后才能给出，避免把"没读到"当作"没覆盖"。
