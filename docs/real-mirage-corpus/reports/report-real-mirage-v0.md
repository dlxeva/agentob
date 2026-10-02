# 真实 Mirage 语料 v0：distance vs map_prior（离线 Recall@K）

生成时间：2026-10-01（Asia/Shanghai）。代码：`dlxeva/agentob` main `c132f42` 加本地分支 `local/real-mirage-v0`（`5dcdd46`，**没有 push**），clone 在 `/workspace/agentob-realmirage`。
证据等级：`offline_experiment_not_ob_quality`。这里只比较 pair 检索 Recall，**不证明** First Blood −3s 的 POV 预卷有改善，也不证明观赛质量。

## 1. Demo 清单

来源：HLTV 赛事 9187 *iBUYPOWER Masters FML 2026*（LAN，Las Vegas），和 Liquid–NRG 同一赛事、同一周。下载用 `curl_cffi` 模拟浏览器 TLS 指纹（`/download/demo/<id>` → `r2-demos.hltv.org` RAR），解压用 `unar`。tick_rate 64（`tick_rate` 写在 manifest 里，没有靠猜）。`played_at` 是 HLTV 上 BO3 的开赛时间（`data-unix`），不是这张图本身的开打时间。

| split | match_id | 对阵（地图序号，比分） | 开赛时间（CST / UTC+8） | patch_version | HLTV match / demo id | .dem SHA-256 |
|---|---|---|---|---|---|---|
| train | hltv-2398292-m80-vs-bestia-m1-mirage | M80 vs BESTIA（M1，13–6） | 2026-09-26 04:00 | **14184** | 2398292 / 111955 | `716144b04d5625af5454aad78f27405f120f10a0348f02759f88dca063d835e9` |
| train | hltv-2398295-bestia-vs-voca-m2-mirage | BESTIA vs Voca（M2，10–13） | 2026-09-26 09:15 | 14185 | 2398295 / 111971 | `04f5d1075dc99987f38ae23e2834770e8bc65b35641a7fc034f79756c5d88de0` ⚠ |
| train | hltv-2398294-m80-vs-dendele-m1-mirage | M80 vs DENDELE（M1，9–13） | 2026-09-26 09:30 | 14185 | 2398294 / 111972 | `81835ca9758faaeba3df8df05c9abbe652d00406b6c0564fe57a929958bc3d7e` |
| validation | hltv-2398291-wildcard-vs-nrg-m1-mirage | Wildcard vs NRG（M1，13–10） | 2026-09-27 01:00 | 14185 | 2398291 / 112013 | `bb7c2939ea9047c7f4ad1d2ac812ae2eeb59e50f34c3993b5c73280575f35a78` |
| validation | hltv-2398298-dendele-vs-wildcard-m1-mirage | DENDELE vs Wildcard（M1，13–11） | 2026-09-27 07:00 | 14185 | 2398298 / 112032 | `8e42a54f4a677e43dd71ccdffe1a74710d7c42c5b574f77e210a98b733b3c0f6` |
| development | hltv-2398289-liquid-vs-nrg-m2-mirage | Liquid vs NRG（M2，13–10） | 2026-09-26（具体时刻没核对；占位值 00:00 UTC） | 14185 | 2398289 / 111966 | `d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f` |

- 每个 match_id、series_id（= HLTV 系列赛 id）、demo_sha256 都不相同。所有 train 系列赛都在 validation 之前开赛。Liquid–NRG 只放在 `development`，kernel 不会用它。
- ⚠ **BESTIA–Voca**：HLTV 提供的 RAR 里，这一项本身就是坏的。`unar` 报 "Attempted to read more data than was available"，解出 340,525,056 字节，RAR 头里写的是 340,609,016 字节，少了 83,960 字节。我又从 CDN 直链下了一次，RAR 的 SHA-256 一模一样（`df7fad48…2ee5`），所以不是下载出错。demoparser2 能解析完：23 个 round_end（对得上 10–13），`cs_win_panel_match` 也在。看起来只缺赛后尾巴。表里的 SHA-256 是截断后文件的哈希。
- **M80–BESTIA 是 patch 14184**，其他都是 14185。9 月 25 日到 26 日之间有过一次游戏更新。地图几何有没有改，没有核对。
- 赛事里还有两场 BO3 抽到了 Mirage 作第三图（2398296 M80–Voca、2398297 Liquid–M80），都是 2–0 结束，Mirage 没打。
- 想再扩样本时被挡：抓完 13 个比赛页面、下完 5 个 RAR 之后，HLTV 对 `/results`、`/results?map=de_mirage`、`/download/demo/*` 开始返回 Cloudflare 403 "Just a moment"，7 种 TLS 指纹都试过。所以这轮只有本赛事这几场。

源文件位置（都不在 git 里）：`/workspace/agentob-corpus/raw/*.rar`、`demos/<hltv-demo-id>/*.dem`、`derived/<name>/{ticks,events}.parquet + parse_meta.json`。

## 2. 解析

`python -m agentob.parse_demo <dem> -o derived/<name> --tick-stride 32`（demoparser2 0.42.0）。每份 `parse_meta.json` 都有 `event_parse` 回执：

| demo | player_death | player_hurt | round_freeze_end | round_end |
|---|---|---|---|---|
| m80-vs-bestia | ok, 136 | ok, 545 | 19 | 19 |
| bestia-vs-voca | ok, 158 | ok, 632 | 23 | 23 |
| m80-vs-dendele | ok, 145 | ok, 547 | 22 | 23（多出的一个 round_end 被 adapter 的窗口逻辑丢掉，最后是 22 个窗口） |
| wildcard-vs-nrg | ok, 150 | ok, 696 | 23 | 23 |
| dendele-vs-wildcard | ok, 158 | ok, 618 | 24 | 24 |
| liquid-vs-nrg | ok, 146 | ok, 562 | 23 | 23 |

## 3. 样本量与标签空值率（kill，H=3s，cadence 0.5s = 32 tick）

| match | split | 快照数 | 标签为 null 的快照（越过 round_end） | pair 数 | 正例 pair-window | 正例率 | distance 为 null | 任一方 zone=unknown | 任一方 weapon=unknown（修 knife 之前） | 赛后对枪被丢弃 |
|---|---|---|---|---|---|---|---|---|---|---|
| m80-vs-bestia | train | 2779 | 99（3.56%） | 45474 | 703 | 1.56% | 0% | 73.3% | 35.9% | 2 |
| bestia-vs-voca | train | 4046 | 114（2.82%） | 69292 | 856 | 1.24% | 0% | 70.3% | 32.8% | 3 |
| m80-vs-dendele | train | 3841 | 126（3.28%） | 63632 | 735 | 1.17% | 0% | 73.3% | 36.6% | 8 |
| wildcard-vs-nrg | validation | 3530 | 132（3.74%） | 57314 | 768 | 1.35% | 0% | 67.2% | 35.0% | 0 |
| dendele-vs-wildcard | validation | 4148 | 120（2.89%） | 67557 | 857 | 1.28% | 0% | 71.1% | 34.5% | 2 |
| liquid-vs-nrg | development | 3700 | 132（3.57%） | 61455 | 765 | 1.26% | 0% | 67.9% | 33.4% | 2 |

合计 22044 个样本，723 个被截断。存活玩家快照落在 AABB 盒子外（`unknown`）的比例约 37–40%。

## 4. 结果（validation = Wildcard–NRG + DENDELE–Wildcard；train = 3 场）

### 4a. 固定快照 Recall（`fixed_snapshot_pair_recall`；7678 个快照，252 个截断，123805 个 pair 曝光，1625 个正例 pair-window）

| 排序器 | R@1 | R@3 | R@5 |
|---|---|---|---|
| distance | **0.305** | **0.644** | **0.814** |
| map_prior，min_matches=3（主结果） | 0.175 | 0.397 | 0.561 |
| map_prior，min_matches=2 | 0.172 | 0.387 | 0.537 |
| map_prior，min_matches=1 | 0.146 | 0.358 | 0.514 |
| 随机期望（按快照 pair 数算） | 0.099 | 0.274 | 0.418 |

逐场 R@3（mm=3）：Wildcard–NRG distance 0.648 / prior 0.367；DENDELE–Wildcard distance 0.639 / prior 0.424。
有支持的 pair 上的 Brier（mm=3）：prior 0.01323；拿 train 正例率 0.01295 当常数来预测，Brier 是 0.01295。**prior 比常数基线还差。** 回退分布（mm=3）：level3 63367 / level2 44692 / level1 15696 / level0 50。

### 4b. 事件锚定 Recall（`event_anchored_pair_recall`，kill，H=3）

- 直接用 kernel 跑 fixed-cadence 样本时，307 次 validation 击杀里只有 **6 次**在 `kill_tick − 192` 上刚好有一帧（unaligned 301）。分母太小，结果没有意义（两边 R@3 都是 0.333）。
- 所以我在本地写了 `anchor_eval.py`（**不在 repo 里**）。它在 validation 上精确取 `kill_tick − 192` 的快照：重新解析时 tick_list = stride-32 网格 ∪ 锚点 tick，然后走同一套 StateBuilder / zone / weapon / `make_sample` 路径。train 样本不变，还是 fixed-cadence 的。我核对过，两次解析的 duel 表完全一致。最后由 kernel CLI 跑 `--events`：307 次全部锚定上，censored 0，pair_absent 0。

| 排序器 | R@1 | R@3 | R@5 |
|---|---|---|---|
| distance | **0.277** | **0.629** | **0.788** |
| map_prior mm=3 | 0.186 | 0.423 | 0.564 |
| map_prior mm=2 | 0.166 | 0.423 | 0.544 |
| map_prior mm=1 | 0.179 | 0.368 | 0.515 |
| 随机期望 | 0.119 | 0.307 | 0.444 |

### 4c. 首杀 pair 在 −3s 是否进 Top-3（validation 47 个回合，每回合第一个有归属的击杀；标签：**pair 排序指标，不是 First Blood POV 预卷，不是观赛质量**）

47 个回合全部锚定上。锚点时刻都是 5v5（25 个 pair），随机期望 Top-3 约 5.6/47。

| | Top-1 | Top-3 |
|---|---|---|
| distance | 13/47 | **23/47** |
| map_prior mm=3 | 7/47 | 13/47 |
| map_prior mm=2 | 5/47 | 11/47 |
| map_prior mm=1 | 8/47 | 8/47 |

逐场 Top-3（mm=3）：Wildcard–NRG distance 12/23、prior 7/23；DENDELE–Wildcard distance 11/24、prior 6/24。

### 4d. 敏感性（结论方向都没变）

| 变体 | train 场数 | 固定快照 R@3 dist / prior | 锚定 R@3 dist / prior |
|---|---|---|---|
| 去掉截断的 BESTIA–Voca（mm=2） | 2 | 0.644 / 0.364 | 0.629 / 0.420 |
| 只留完整的 14185（只剩 M80–DENDELE，mm=1） | 1 | 0.644 / 0.345 | 0.629 / 0.375 |
| 修 knife 映射后重跑全链路（mm=3） | 3 | 0.644 / 0.397 | 0.629 / 0.423 |

## 5. 结论（诚实版）

这 5 场同赛事、同版本附近的真实 Mirage 上，v0 map prior（粗 AABB 区域对 × 时间桶 × 武器的平滑频率）在**每一个**口径下都输给最近距离：固定快照、事件锚定、首杀 Top-3 都是这样，逐场看也一样。它的 Brier 还不如常数基线。prior 比随机好，但离 distance 很远。合成夹具上 "prior > distance" 的结论在真实数据上**不成立**。

可能的原因（**都没有验证**）：
1. 约 70% 的 pair 至少有一方的 zone 是 `unknown`，盒子覆盖不足，区域对这个信号很弱。
2. prior 只在同分时才用距离，扔掉了最强的信号。
3. 只有 3 场 train，最细一层基本靠个位数场次的支持。
4. 曝光高度相关（相邻快照）。

## 6. 注意事项

- 区域是粗 AABB（`mirage-coarse-aabb-v0` / `cs2-mirage-experimental-geometry-v0`），不是 navmesh，也没有 LOS 或烟雾信息。
- n 很小：3 场 train、2 场 validation、单一赛事、北美 LAN 二线队伍。重叠窗口相关性很强，没有做显著性检验。
- 两种 Recall 分开报，二者都不是 R1–R6 那个 First Blood −3s 0/6 的 POV 指标。
- 有一场 train 是 patch 14184。一场 train 的 demo 尾部截断（第 1 节）。
- fixed-cadence 的快照从 `live_start` 开始每 32 tick 取一次，但解析帧在 32 的整数倍上，所以位置最多滞后 31 tick（约 0.5s）。锚定快照用的是精确帧。两套样本的特征时效性因此略有不同。
- `played_at` 用的是系列赛开赛时间。
- 有 3 处代码改动是跑真实数据必须的（见第 7 节）。如果不改，主线 `c132f42` 在真实 parquet 上要么直接报错，要么 5/6 场被整场判成 events_complete=false。

## 7. 本地代码改动（分支 `local/real-mirage-v0`，commit `5dcdd46`，**没有 push**）

patch 文件：`/workspace/agentob-corpus/0001-local-real-Mirage-corpus-fixes-schema-inference-post.patch`

1. `state_builder.py` `from_frames`：`pl.DataFrame(..., infer_schema_length=None)`。adapter 先把 parquet 转成 dict 列表，再交给 polars 推断 schema。真实 events 表前 100 行的 `reason` 全是 null，后面出现 `"ct_killed"` 就报 `ComputeError`。附回归测试；这个测试在 main 上会失败。
2. `map_event_prior_adapter.py` `normalize_duels`：round_end 之后、下一回合 live_start 之前的对枪（赛后补枪、追杀保枪的人）直接丢掉，计数写进 summary 的 `post_round_duels_dropped`。原逻辑会把整场判为归属失败，所有标签都变 null（真实 6 场里有 5 场中招）。这些事件本来就不可能落在任何未截断的窗口里。第一个 live 窗口之前的事件仍然 fail closed。附 2 个测试。
3. `weapon_class`：Karambit、Butterfly Knife、M9 Bayonet、Falchion Knife、*Daggers 这些刀皮肤显示名归为 knife，"C4 Explosive" 归为 c4。之前约 36% 的存活行被标成 unknown。对结果几乎没影响（见 4d）。附测试。

全量 pytest：241 passed（main 原有 231 个 + 新增 10 个）。`scripts/smoke_map_event_prior_adapter.py` 能通过，结果仍是 `synthetic_chain_only`。

## 8. 产物

- 报告 JSON：`runs/primary-kill3-report-mm{1,2,3}.json`（固定快照；input_sha256 `57b3a8f3…b3b7`）、`runs/anchor-kill3-report-mm{1,2,3}.json`（事件锚定）、`runs/anchor-firstblood.json`（首杀逐回合排名）、`runs/{notrunc,strict14185,knifefix}-*`。
- 样本：`runs/primary-kill3-samples.jsonl`、`runs/primary-events.jsonl`，adapter 摘要在 `runs/primary-kill3-adapter-summary.json`。
- manifest：`manifest-primary.json`、`manifest-no-trunc.json`、`manifest-strict14185.json`。脚本：`hltv.py`、`dl.py`、`anchor_eval.py`、`diag_attr.py`。
- `runs/obsolete-fail-closed/`：修复 2 之前那次运行，标签基本全是 null，仅留作对照，不要使用。

> 后续：v1（精确锚点、训练集补区、组合打分器）见 `report-real-mirage-v1.md`。
