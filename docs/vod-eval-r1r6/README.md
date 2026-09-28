# VOD 多模态评测 · R1–R6（Liquid vs NRG · Mirage）

AgentOB 的**离线评测**材料：用转播 VOD 补充结构化 demo 无法可靠判断的那一层（画面实际能看到什么、官方 OB 当时跟谁、镜头是否讲清了故事）。**不进入 AgentOB 实时决策链。**

比赛：iBUYPOWER Masters FML 2026，Liquid vs NRG，Map2 `de_mirage`（Liquid 13–10 NRG）。
VOD：`https://www.twitch.tv/videos/2883914186`（fl0m 转播），Map2 自约 3:02:15 起。

## 交付物

| 文件 | 内容 |
| --- | --- |
| `deliverable_A_events.csv` / `.jsonl` | 事件级数据表：6 首杀 + 15 个 multi-kill cluster + 1 个假接触回归样本（tick 21080）。含各时间点的官方 OB / Rule / Jev POV 与命中位。 |
| `deliverable_B_casebook.md` | 6 个 case：R3 Rule↔官方 OB 共同错误、R1 命中死者、R1 双故事簇、R4 tick 21080 空等（含画面级补读）、R6 长时间停在 JT、昨天的标定偏移修正。 |
| `deliverable_C_summary.md` | 逐问汇总：标定、事件清单、8 个问题的回答与不可答项、对 H1–H3 的 VOD 侧证据。 |

分层约定（贯穿全部文件）：`FACT` / `MODEL·OCR READ` / `ANALYST JUDGMENT` 三段分开写，机器读数不包装成事实。

## 同步校准

```
vod_seconds = demo_tick / 64 + 10912.95
```

用画面内的**回合计时器**反解基准，而不是靠模型估时间码：读每帧 `Round N/24` 与剩余 `M:SS`，以该回合 `round_freeze_end = F` 反推 `A ≈ vod − (115 − t) − F/64`。
49 个独立采样点得 R1 10912.77 / R2 10912.66 / R3 10913.41 / R4 10912.72 / R5 10913.39 / R6 10912.75 —— **回合间极差 0.75s，单回合误差 ≤0.4s**。
独立校验：R1 `round_end` tick 7446 → VOD 11029.3，同秒画面出现 `Round 2/24` + `Round Won`。
已知异常：R6 `round_start 31113 → freeze_end 34896`（freeze 59s，非标准 20s），判定为暂停，映射自洽。

## 复现管线

```bash
# 0) demo（302 MiB Release 资产，不进 git）
gh release download demo-liquid-nrg-m2-mirage-v0 --repo dlxeva/agentob --dir data/demos
shasum -a 256 data/demos/liquid-vs-nrg-m2-mirage.dem   # d619e3c0…6ed1f

# 1) 事实层
python -m agentob.parse_demo data/demos/liquid-vs-nrg-m2-mirage.dem \
  -o data/derived/liquid-vs-nrg-m2-mirage --tick-stride 8

# 2) VOD 取流（yt-dlp 的 twitch 提取器在本机 SSL EOF，改走官方 GQL 拿播放令牌）
python tools/vod-eval/twitch_token.py 2883914186            # → m3u8 URL
ffmpeg -i "<m3u8>" -c copy -ss 10800 -t 1320 -y map2_r1r6_1080.mp4   # 1080p，注意 PTS 基准是 10800

# 3) 事件 POV 批读（底部中央选手卡 = 官方 OB 当前 POV）
#    先按事件 tick 生成 event_spec.json，再跑
python tools/vod-eval/read_pov.py

# 4) 事件接触表（多时间点拼一张图，交多模态读取）
python tools/vod-eval/make_sheets.py sheet_spec.json
```

## 两个必须记住的坑

1. **缩小图上的 HUD 文字不可信**。把整幅画面缩到 640×360 再交视觉模型，模型会**编造**选手名（实测输出过本场不存在的 `NAVY / jL / skullz / iM`）。
   可用做法：**原始分辨率 HUD 条 + 提示词内注入本场 10 名选手名单**，并要求读不清写 `unclear`。
   官方 OB 的 POV 一律走**两通道互证**：紧裁 `x860–1020, y1030–1070` 放大 5× 走 tesseract ↔ 原始分辨率 HUD 条堆叠图交视觉模型。两通道一致才记为高置信度。
2. **`-c copy` 出来的 HLS 片段 PTS 基准不是 0**（本例是 10800）。`ffmpeg -ss` 必须减去该基准，否则会静默产出 0 帧、不报错。

## 主要结论（详见 deliverable C）

- **官方 OB 在同一口径下也不命中**：首杀前 −3s 1/5（唯一命中还是死者），−2s **0/6**。R2/R6 上 Rule（−2s/−1s）反而命中而官方没有。→ 现行 `First Blood Pre-roll` 的"POV = killer 或 victim"布尔口径**不等于观看质量**，按它算甚至会得出"机器比专业导播更准"。建议拆成 `pov_role`(killer/victim/other/story) + `story_id`。
- **R3 是 Rule 与官方 OB 的共同错误**：两边在 −3s 都选 `Grim`，首杀却是 `EliGE > nitr0`。
- **R1/R2 上 Jev 与 Rule 完全同镜**（target 一致 98% / 100%），Jev 独立改善 **0 个 case**；验证 Jev 必须看 R4/R5 这类分歧回合。
- **R4 tick 21080 的 14 秒不是镜头问题**：该窗口内 demo 侧无 `player_hurt`、无击杀，画面级补读三格均为无敌人、无交战迹象。建议把"空等"定义为**可观看性缺口**（`tension` 与 `visible_contact` 同时为 0），而不是时间缺口。

## 未完成 / 需要外部输入

- `jev_pov_*` 仅 R1/R2 有实况数据（R3 跑批中止，R4–R6 未跑）。
- `visible_contact / occlusion / visual_tension / setup-tension-contact-resolution / failure_type`：scene 级读取只做了 R4 一例，其余未读——**未读 ≠ 未覆盖**。
- CL14（R6 双故事簇）与 R5 的 −5s/−3s 读数为 `unclear`，待补。
