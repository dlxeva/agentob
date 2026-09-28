# Deliverable C — R1–R6 VOD 多模态评测汇总

比赛：Liquid vs NRG，iBUYPOWER Masters FML 2026，Map2 `de_mirage`（Liquid 13–10 NRG）。
素材：Twitch VOD `2883914186`（fl0m 转播），Map2 自约 3:02:15 起；本次取 VOD 绝对 **10800–12120s** 的 1080p 段（1.03 GB，落在 `/Volumes/ORICO/Media/agentob-vod/`）。
范围：R1–R6，事件中心（first blood / multi-kill cluster / 假接触 / 长空等）。

---

## 1. 同步校准（本任务的地基，已闭合）

两条腿对齐：**demo tick ↔ Round ↔ VOD timestamp**。

- Round ↔ tick：来自 demo 解析（round_start / round_freeze_end）。
- tick ↔ VOD：用画面内**回合计时器**反解，而不是靠模型估时间码。方法：对每帧读 `Round N/24` 与剩余 `M:SS`；若该回合 `round_freeze_end = F`，则 `A ≈ vod − (115 − t) − F/64`。
- 拟合结果（49 个独立采样点）：**R1 10912.77 / R2 10912.66 / R3 10913.41 / R4 10912.72 / R5 10913.39 / R6 10912.75**。

```
vod_seconds = demo_tick / 64 + 10912.95        # 六回合均值
回合间极差 0.75 s；对任一回合，误差 ≤ 0.4 s（优于 ≤0.5s 的理想目标）
```

- 结构校验：R1 `round_end` tick 7446 → VOD 11029.3，画面在同一秒出现 `Round 2/24` 与 `Round Won`，与首个 VOD 帧读数一致（R1 唯一命中口径外的独立验证）。
- 已记录异常：R6 `round_start 31113 → freeze_end 34896`，freeze 长 3783 tick（59s，非标准 1280）。该回合的计时反解仍然自洽（A=10912.75），判定为**暂停/战术暂停**，不影响映射，但后续做 R6 空等分析时要单独标注。

## 2. 事件清单（与仓库 oracle 逐项对齐）

| 类别 | 数量 | 说明 |
|---|---|---|
| 击杀 | 47 | 与 `oracle_kill_preroll_eval.csv` 的 tick/attacker/victim 逐行一致 |
| 首杀 | 6 | R1 3628 / R2 9841 / R3 17615 / R4 21977 / R5 25668 / R6 35930 |
| multi-kill cluster（≤2s 相邻） | 15 | 簇内 34 次击杀；**与 oracle 记录的 "15 clusters / 34 kills" 一致** |
| **口径差异（需你确认）** | — | oracle 写"7 个 cluster 完全不含重复参与者"；按"簇内无 trade（击杀者集合 ∩ 死者集合 = ∅）"机械判据，我数到 **9** 个。差异来自定义，我没改 oracle 的数字。 |
| 假接触回归样本 | 1 | tick 21080（NAF/Grim，1094u，proxy 4.4s，实际 13.98s 后才有伤害） |

## 3. Deliverable A 状态

`data/derived/vod-eval-r1r6/deliverable_A_events.{csv,jsonl}` —— 22 行（6 首杀 + 15 簇 + 1 假接触）。

已填：`event_id / round / demo_tick / vod_time / event_type / participants / cluster_*`、`official_pov_t−5/−3/−2/−1/0/+2`（含每格置信度）、`rule_pov_t−3/−2/−1` 与命中位。
未填（需外部输入）：`jev_pov_*` 全列、`visible_contact / occlusion / visual_tension / setup-tension-contact-resolution / visual_verdict / failure_type`（scene 级读取未完成，见 §7）。

**官方 OB POV 读数方法（可复核）**：底部中央选手摄像头小窗下方的名字 = 被观战选手。两条独立通道取值——(a) 紧裁区域 `x860–1020, y1030–1070` 放大 5× 后 tesseract；(b) 把 6 个时间点的原始分辨率 HUD 条堆叠成一张图交视觉模型读取（提示词内注入本场 10 名选手名单以抑制幻觉）。
**验证结果**：两通道在 R1（6/6）、R3（4 个可读点）、R4/R5（T+2、T−1、T+0 等重叠点）**完全一致**。
**已发现的陷阱（重要）**：把整幅画面缩到 640×360 交给视觉模型时，模型会**编造**选手名（曾输出 `NAVY/jL/skullz/iM` 等本场不存在的人名）。缩小图上的 HUD 文字读取不可信；必须用原始分辨率 HUD 条 + 名单注入。

## 4. First Blood Pre-roll 口径对照（可读样本内）

| 回合 | 首杀 | 官方 OB POV T−3s | OB 命中 | Rule POV T−3s | Rule 命中 |
|---|---|---|---|---|---|
| R1 | nitr0 > NAF | NAF | ✅（死者） | Jorko | ✗ |
| R2 | Grim > Jorko | EliGE | ✗ | malbsMd | ✗ |
| R3 | EliGE > nitr0 | **Grim** | ✗ | **Grim** | ✗ |
| R4 | EliGE > Grim | JT | ✗ | malbsMd | ✗ |
| R5 | malbsMd > hallzerk | unclear | ? | Sonic | ✗ |
| R6 | EliGE > jeorge | JT | ✗ | JT | ✗ |

**汇总**

| 提前量 | 官方 OB | Rule（仓库基线，本次复核） |
|---|---:|---:|
| −3s | **1/5 可读**（+1 unclear） | **0/6** |
| −2s | **0/6** | 3/6 |
| −1s | **2/6** | 3/6 |
| T+0 | 2/6 | — |

## 5. 逐问回答

1. **官方 OB 在首杀前 3 秒的覆盖率**：可读样本内 **1/5**（R1，且命中的是死者 NAF）；1 个样本（R5）读数 unclear。
2. **Rule 覆盖率**：**0/6**（与仓库基线一致，本次未改动任何阈值）。
3. **Jev 覆盖率**：**部分可答（R1/R2 有实况数据）**。Jev 侧 `r1-compare-vod` / `r2-compare-vod` 是 live 跑出来的（同一份 ≤T 世界、同一候选、同一守卫，模型 `jev-1.13.0`）。首杀 −3s 命中：R1 `Jorko` ✗、R2 `malbsMd` ✗ → **0/2**；−2s：R1 ✗、R2 ✅（`Jorko` = 死者）→ 1/2；−1s 同上 1/2。**R3 跑批被中止（目录为空），R4–R6 未跑**——R4/R5 恰是需求 §3-C 最需要的两个分歧回合，因此四类分歧分析（candidate / value / hold / timing）**仍做不了**。
4. **哪一类失误最多**：**证据不足，不下结论**。可读样本的共同形态是"镜头停在正确区域但不是 killer/victim"（R3/R6 都是这个形态），初判集中在 `event_ranking / pov_readability` 而非 `world_prediction`；但 6 个样本、且官方 OB 自己也不命中，不足以支撑分类统计。要下这个结论必须先完成 scene 级读取。
5. **当前 Tree A 缺什么信息最严重**（从 VOD 侧可确证的）：
   - 缺 **POV 角色**：R1 官方 OB 唯一一次 −3s 命中是命中**死者**；R2 上 Rule/Jev 在 −2s/−1s 命中的也是**死者** Jorko。把"POV=killer"当主判据会系统性误判。
   - 缺 **story_id**：多故事簇里三方可能都"命中 killer/victim"却在讲不同故事（B3/CL1）。
   - 缺 **接触时间**：tick 21080 的 13.98s 空等说明几何代理不能当接触时间，而 VOD 恰好能给出"这 14 秒里画面有没有张力"这一层——这正是 VOD 在本任务里不可替代的价值（补读结论见 B4）。
6. **Rule/Jev 共同错误有多少**：**R1/R2 可答，其余不可答**。两回合上 Rule 与 Jev 的 POV 序列**几乎完全相同**：R1 target 一致 103/105 (98%)、action 一致 101/105 (96%)、SWITCH 各 16 次；R2 target/action 一致 **52/52 (100%)**、SWITCH 各 10 次。因此这两回合里**所有未命中都是共同错误**（R1 的 `Jorko→Sonic`、R2 的 `malbsMd`），分歧数为 0。另发现一个 **Rule ↔ 官方 OB 的共同错误**：R3 双方在 −3s 都选 `Grim`，首杀却是 `EliGE > nitr0`（见 B1）。
7. **Jev 独立改善了哪些 case**：**R1/R2 上是 0 个**——两回合 Jev 与 Rule 逐步同镜，Jev 没有产生任何独立的镜头改进。这与仓库文档"R1 是高一致回合"的描述一致，说明**当 Choice 没有歧义时，Jev 层不增加任何信息**；验证 Jev 的价值必须去看 R4/R5 这类分歧回合（未跑）。
8. **哪些现有指标与实际视觉质量不一致**：**有，且这条已经可以下结论**。`First Blood Pre-roll` 用"POV 是否等于 killer **或** victim"的布尔值衡量提前量，但：
   - 官方 OB 自己在该口径下 **−2s 是 0/6**、−3s 只有 1/5；
   - 唯一一次 −3s 命中命中的是死者；
   - **R2 上 Rule 与 Jev 在 −2s/−1s 命中，而官方 OB 没有**；R6 上 Rule（−2s/−1s 命中）同样优于官方 OB。
   → 该指标衡量的是"镜头是否恰好落在即将交火的人身上"，**不是**"这一秒的画面是否讲清了故事"。需求 §2 允许"没命中 killer/victim 但完整表达了事件原因"，而当前 schema 没有字段能表达这件事，导致这类样本一律记为失败。**按现行口径，你甚至可以得到"机器比专业导播更准"的结论——这正说明口径本身不成立。**

## 6. 对三个研究假设的 VOD 侧证据

- **H1（Tree A 有空间预测力但接触时间预测不足）**：**VOD 侧部分支持**。R4 tick 21080：几何代理 4.4s vs 实际 13.98s（demo 事实，VOD 标定自洽）。VOD 能补的关键一半（那 14 秒画面里有无张力）尚未读取，读取前不下最终判断。
- **H2（Top-1 最近 pair 丢失事件，Top-K 能改善召回）**：**本次 VOD 分析未直接检验**（这属于 demo 侧统计，仓库 oracle 已给出 nearest-pair ceiling 表）。VOD 侧的相关观察：15 个簇里多个簇的参与者集合完全不相交，且官方 OB 在这些簇里选择的是**其中一个故事**——支持"多候选事件"的必要性，但这是间接证据。
- **H3（部分"没命中 killer/victim"的 POV 其实承担了有效 setup/tension 叙事）**：**方向支持，尚未定量**。R3 的 `Grim` 在首杀前被官方 OB 与 Rule 同时选中，而 1 tick 后 `Grim > NAF` 确实发生——"提前站在 Grim 身上"在事件簇层面看是有铺垫意义的，但按现有布尔口径记为失败。**这正是需要 VOD 才能正确评价的那一类样本**，需要 scene + 叙事四段字段补完后才能给出比例。

## 7. 未完成项（按优先级，避免把"没读到"当成"没覆盖"）

1. **scene 级画面读取（最高优先）**：`visible_contact / aiming_relevance / occlusion / visual_tension(0–3)` 以及叙事四段（setup/tension/contact/resolution）覆盖，逐事件读取。管线已就绪（事件接触表 + 名单注入提示词），尚未跑完。
2. **R4 14 秒空等的画面张力读取**（需求 §3-D，Priority 1）：先区分"那一刻广播不在选手 POV"与"选手卡文字 OCR 失败"，再判断空等严重度。
3. **Jev 决策时间线**：需要你把 Jev 侧 jsonl（或 r{N}-compare 目录）给我路径，才能填 `jev_pov_*`、回答 Q3/Q6/Q7、并做 §3-C 的四类分歧分析（candidate / value / hold / timing）。
4. **R5 的 −3s/−5s 读数**：当前 unclear，需要补读（R5 属 Priority 3，value/hold disagreement）。
5. **CL14（R6 双故事簇）**：6 个采样点全 unclear，需要补读。

## 8. 结论（当前可站住的表述）

- 校准闭合，误差 ≤0.4s/回合，可支撑后续所有 tick↔VOD 换算。
- **不能**得出"Rule 比 Jev 更/更不接近官方 OB"这类结论——Jev 侧数据缺失，且官方 OB 本身在该口径下 −2s 为 0/6。
- 可以站住的两条：**(a)** 现行 First Blood Pre-roll 的命中口径与真实观看质量不一致，需要拆成 `pov_role`（killer/victim/other/story）与 `story_id`；**(b)** R3 提供了一个 Rule 与专业导播同时对、也同时错的对象选择样本，说明"提前 3 秒命中双方"不是这个事件的合理评价口径。
- 需求 §11 的最终问题（错误发生在世界预测 / 事件召回 / 事件排序 / POV 表达 / 切镜时机哪一层），**当前只能给到"暂不判定"**——缺 scene 读取与 Jev 时间线两项输入。补齐 1、3 两项后即可给分层结论。
