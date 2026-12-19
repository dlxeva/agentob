# 职业导播切镜标签管线（pro_ob）

把“职业转播录像 + HLTV demo”变成“每一刻官方导播在看谁”的标签，供学习和离线评测用。**不进入实时导播决策链。**

代码：`src/agentob/pro_ob/`，入口 `python -m agentob.pro_ob`。测试：`tests/test_pro_ob.py`。
前身是 [`docs/vod-eval-r1r6`](../vod-eval-r1r6/README.md) 的手工流程（只读事件前后几个时间点、路径写死）；这里改成整段逐帧、按清单批量跑。

## 一场比赛 = 一份清单

`data/pro_ob/manifests/<match_id>.json`，模板见 `_template.json.example`。要填的：

| 字段 | 说明 |
| --- | --- |
| `roster` | 画面上显示的 10 个选手名。OCR 结果只认这份名单，读不准记 `unknown`，不猜。HUD 写法不同就加 `aliases`。 |
| `demo` | `.dem` 路径（可选 sha256 校验），或已解析好的 `parsed_dir`（`agentob.parse_demo` 的输出）。 |
| `vod` | `twitch` / `youtube` / `file`，加上这张图在录像里的起止秒数。给了 `path` 且文件存在就不下载。 |
| `hud` | 转播包装的坐标方案（名字条、回合计时器的位置）。内置 `fl0m-ibp-2026`、`cs2-default-1080`，也可以直接写坐标。 |
| `calibration` | `auto`：读画面计时器自动对齐（需要计时器坐标）；`fixed`：沿用手工拟合的偏移。 |

## 流程

```bash
python -m agentob.pro_ob run   data/pro_ob/manifests/<match>.json      # 单场
python -m agentob.pro_ob batch data/pro_ob/manifests/                  # 整个目录，一场失败不影响其他
python -m agentob.pro_ob locate-hud data/pro_ob/manifests/<match>.json # 新转播包装：找名字条/计时器坐标
```

七个阶段，每个阶段的产物已存在就跳过（`--force` 重跑，`--stages ocr,calibrate` 只跑部分）：

1. **fetch**：下载录像片段，不重新编码。Twitch 走官方播放令牌（沿用 `tools/vod-eval/twitch_token.py` 的做法），YouTube 用 `yt-dlp` 取播放地址，再按 MP4 分片索引只下载所需区间，时间戳保留原视频时间。
2. **demo**：解析 demo（stride 8），取每回合 `freeze_end`/`round_end`、存活状态、死亡事件。
3. **extract**：一次解码，按 `sample_fps`（默认 4）只裁出名字条和计时器两小块灰度图。
4. **ocr**：tesseract（没装时在 macOS 上自动用系统自带的 Vision，也可用 `AGENTOB_OCR=tesseract|vision` 指定）读名字和计时器，对名单做模糊匹配。相同画面去重后再识别。
5. **calibrate**：求 `vod秒 = tick/64 + A_r`，每回合一个 `A_r`。
6. **label**：每个采样点映射到 demo tick 和回合，去掉单帧闪烁，拼成镜头段，并标注被看的人此刻在 demo 里是否还活着。
7. **qa**：质检报告。

产物在 `data/derived/pro_ob/<match_id>/`：

| 文件 | 内容 |
| --- | --- |
| `samples.parquet` | 每个采样点：`vod_s, round, tick, phase(live/post/between), ocr_raw, ocr_player, pov_player, pov_demo_name, pov_alive` |
| `segments.parquet` / `.csv` | 镜头段：`round, pov_player, start/end_vod_s, start/end_tick, duration_s, raw_agreement, live_fraction` |
| `calibration.json` | 每回合偏移、用到的计时器读数数、区间宽度、异常说明 |
| `qa.json` | 见下 |

## 自动对齐怎么做的

画面计时器显示 `d`（向上取整的剩余秒数），该回合 `freeze_end = F`，则 `A ∈ (x−1, x]`，`x = v − (115 − d) − F/64`。一个回合几百个读数取交集，区间能压到 0.25 秒（4 fps）。

**不需要识别“第几回合”**：每个读数和每个回合都配一次，正确的偏移会叠成最密的一簇；冻结期倒计时、下包倒计时、OCR 错读都落在簇外被丢弃。录像中间有剪切或暂停时，先认最大的一簇，再在剩下的回合里按时间顺序找下一簇，所以每回合偏移可以不同。偏移跨度超过 2 秒会写进 `notes`。

## 质检指标（`qa.json`）

- `live_named_frac`：回合进行中，能确定看的是谁的比例。`live_none_frac` 是没有名字条（回放、解说镜头、比分板），`live_unknown_frac` 是有字但对不上名单。
- `pov_dead_beyond_grace_frac`：**被看的人在 demo 里已经死了 3 秒以上**的比例。职业导播几乎不会长时间停在死人身上，所以这个值高说明对齐或识别出错，是不需要人工标注的独立核对。
- `golden`：清单给了 `golden_csv` 时，和人工核对过的点逐一对比。Liquid–NRG 的 16 个点来自 `docs/vod-eval-r1r6/deliverable_A_events.csv` 里置信度为 high 的官方 POV 读数。

## 已验证 / 未验证

- **已验证（合成录像）**：`tests/test_pro_ob.py` 画一段 960×540、x264 压缩、带名字条和计时器的假转播，跑完全部阶段：自动对齐误差 ≤0.2 秒，回合内标签 100% 正确，故意让镜头停在死人身上 3 秒能被质检抓到。
- **已验证（真实录像，2026-12-20）**：Liquid–NRG Mirage，fl0m 官方 YouTube 录像 1080p30，片段含 R1–R11，macOS Vision 识别。原 Twitch VOD 已过期。
  - 自动对齐：11 个回合的偏移全部拟合成功，极差 0.16 秒，每回合区间宽 0.25 秒。R1/R2/R4/R6 与手工值（整体平移后）相差不到 0.01 秒；R3/R5 的手工值比其他回合大约 0.75 秒，自动值没有这个跳变。
  - 回合进行中的 3617 个采样点：读出名字 74.7%，没有名字条 25.3%（Logo 转场、广告、自由视角，抽样看过画面），有字但对不上 0.03%。被看的人已死超过 3 秒的比例为 0。
  - 16 个人工核对点命中 12 个。4 个未命中都在切镜后约 0.3 秒内；核对点时间整体提前 0.25–0.375 秒则 16 个全中，说明差在时间换算，不是认错人。
- **未验证**：tesseract 在真实录像上的效果；其他赛事的转播包装。

## 已知限制

- 名字条坐标因赛事包装而异。换一家转播先跑 `locate-hud`，再用 `--stages extract,ocr` 看 `ocr.parquet` 里的读数是否正常。
- 回合结束后的精彩回放也会显示名字条，这些点标为 `post`/`between`，训练时只用 `live`。
- 回合中途的技术暂停会让同一回合前后偏移不同；目前每回合只有一个偏移，这种回合要看 `calibration.json` 的区间宽度。
- 双画面、分屏镜头只读主名字条。
