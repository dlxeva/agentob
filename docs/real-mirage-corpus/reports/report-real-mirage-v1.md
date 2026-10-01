# 真实 Mirage 语料 v1：在 distance 之上，map/zone 上下文有没有增益

生成时间：2026-10-02 00:08（Asia/Shanghai）。代码在本地分支 `local/real-mirage-v0`，commit `d329f29`（基于 `5dcdd46` ← main `c132f42`），**没有 push**。
语料、split、demo 清单和 v0 报告相同，见 `report-real-mirage-v0.md`：train 3 场，validation 2 场（Wildcard–NRG、DENDELE–Wildcard），Liquid–NRG 只作 development。
任务：kill，H=3s，cadence 0.5s。证据等级：`offline_experiment_not_ob_quality`。下面所有指标都**不是** First Blood POV 预卷，也**不是**观赛质量。

## 1. 精确事件锚点（已进 adapter）

- `parse_demo --anchor-horizons 3 --anchor-tick-rate 64` 另写 `anchor_ticks.parquet`。6 份 demo 重解析后，`ticks.parquet` 和 `events.parquet` 与 v0 的 frame 完全相等（`DataFrame.equals` 为 True）。
- `--anchor-out` 输出 `sample_kind=event_anchor` 样本，用 `StateBuilder.at(anchor)` 取，只在恰好有帧时输出。6 场里每场的锚点都全部输出：no_exact_frame / outside_live_window / bad_roster / censored 都是 0。validation 共 150+157=307 个锚点。
- 一致性核对：新 adapter 的 22044 个固定步长样本，去掉新增的 `dz_units` 后，与 v0（knife 修正版）逐条相同。307 个 validation 锚点样本与 v0 的本地 `anchor_eval.py` 逐条相同。
- kernel `--anchor-samples`：307/307 次击杀锚定成功，unaligned 0。对比：v0 直接用固定步长快照时，只有 6/307 能对齐。

## 2. 区域覆盖（v0 → v1）

v1 = `mirage-aabb-v0-trainfill-k16-v1`。做法：先套 v0 的 11 个盒子；落在盒子外的点，用**只在 3 场 train**上拟合的 k-means 码本（K=16，xyz，z×2，种子 0）找最近中心，在 99 分位半径（505.06 单位）以内就记为 `fill_NN`，否则仍是 unknown。拟合点数：train 存活位置 135536 个，其中 53344 个在 v0 盒子外。K、z 权重、分位数都在看 validation 之前就定了，没有调过。产物：`runs-v1/zone-fill-k16.json`。

为什么没用 nav：awpy 2.0.2 能下载的 nav 产物属于 patch 17595823（2025-03-04），与这批 demo（2026-09，patch 14184/14185）不是同一版本。文档要求几何和 demo 版本一致，所以没用。

| 场次 | split | 存活玩家 unknown，v0 | v1 |
|---|---|---|---|
| M80–BESTIA | train | 39.8% | 0.6% |
| BESTIA–Voca | train | 38.6% | 0.7% |
| M80–DENDELE | train | 39.7% | 0.5% |
| Wildcard–NRG | validation | 36.9% | 0.3% |
| DENDELE–Wildcard | validation | 38.9% | 0.5% |
| Liquid–NRG | development | 36.9% | 0.4% |

pair 层面，至少一方是 unknown 的比例：train 72.1% → 1.2%，validation 69.3% → 0.8%。区域数从 12 个（含 unknown）增加到 28 个。

## 3. 组合打分器（`agentob.pair_scorer`，只用 train 拟合，超参事先固定）

- `lr_distance`：只用 distance 和 log distance。
- `lr_nozone`：再加 |dz|、双方武器类别、双方存活人数、时间桶、phase。
- `lr_full`：再加 T 区、CT 区、区域对（one-hot）。
- `gbdt_nozone` / `gbdt_full`：HistGradientBoosting，200 轮，学习率 0.05，15 叶，min_leaf 200；`gbdt_full` 把 T/CT 区当类别特征。
- 存活人数、时间、phase 是整个快照共用的。加性模型里它们不改变快照内 pair 的排序，只影响校准。

validation：固定步长 7426 个有标签快照，1625 个正例 pair-window，47 个回合；锚点 307 次击杀；首杀 47 个回合（锚点时刻全是 5v5，即 25 个 pair）。

### 3a. 固定快照 Recall@K 与 Brier（validation 所有 pair）

| 排序器 | v0 区域 R@1 / R@3 / R@5 | v1 区域 R@1 / R@3 / R@5 | Brier v0 / v1 |
|---|---|---|---|
| random（期望值） | 0.099 / 0.274 / 0.418 | 同左 | — |
| train 正例率常数（0.01295） | — | — | 0.01295 |
| **distance** | **0.305 / 0.644 / 0.814** | 同左 | — |
| map_prior（mm=3） | 0.175 / 0.397 / 0.561 | 0.200 / 0.450 / 0.614 | 0.01324 / 0.01328 |
| lr_distance | 0.300 / 0.644 / 0.815 | 同左 | 0.01227 |
| lr_nozone | 0.327 / 0.660 / 0.827 | 同左 | 0.01183 |
| lr_full | 0.335 / 0.672 / 0.830 | 0.337 / 0.671 / 0.829 | 0.01172 / 0.01166 |
| gbdt_nozone | 0.301 / 0.634 / 0.807 | 同左 | 0.01184 |
| gbdt_full | 0.333 / 0.689 / 0.834 | 0.327 / 0.677 / 0.842 | 0.01159 / 0.01145 |

逐场 R@3，格式为 distance / lr_full / gbdt_full：

| 场次 | v0 | v1 |
|---|---|---|
| Wildcard–NRG | 0.648 / 0.673 / 0.699 | 0.648 / 0.671 / 0.663 |
| DENDELE–Wildcard | 0.639 / 0.671 / 0.680 | 0.639 / 0.671 / 0.690 |

### 3b. 事件锚定 Recall（`event_anchored_pair_recall`，精确锚点查询集，n=307）

| 排序器 | v0 R@1 / R@3 / R@5 | v1 R@1 / R@3 / R@5 |
|---|---|---|
| random | 0.119 / 0.307 / 0.444 | 同左 |
| **distance** | **0.277 / 0.629 / 0.788** | 同左 |
| map_prior | 0.186 / 0.423 / 0.564 | 0.179 / 0.463 / 0.625 |
| lr_distance | 0.277 / 0.625 / 0.788 | 同左 |
| lr_nozone | 0.300 / 0.619 / 0.785 | 同左 |
| lr_full | 0.283 / 0.622 / 0.785 | 0.296 / 0.619 / 0.779 |
| gbdt_nozone | 0.290 / 0.599 / 0.762 | 同左 |
| gbdt_full | 0.290 / 0.629 / 0.782 | 0.296 / 0.632 / 0.801 |

逐场 R@3，格式为 distance / lr_full / gbdt_full：

| 场次 | v0 | v1 |
|---|---|---|
| Wildcard–NRG | 0.647 / 0.633 / 0.647 | 0.647 / 0.613 / 0.627 |
| DENDELE–Wildcard | 0.611 / 0.611 / 0.611 | 0.611 / 0.624 / 0.637 |

### 3c. 每回合首杀 pair 在 −3s 的排名（47 个回合；pair 排序指标，不是 POV 预卷）

| 排序器 | v0 Top-1 / Top-3 | v1 Top-1 / Top-3 |
|---|---|---|
| random 期望 | — / 5.64 | 同左 |
| **distance** | 13 / **23** | 同左 |
| map_prior | 7 / 13 | 6 / 12 |
| lr_distance | 13 / 23 | 同左 |
| lr_nozone | 13 / 20 | 同左 |
| lr_full | 14 / 24 | 12 / 21 |
| gbdt_nozone | 17 / 22 | 同左 |
| gbdt_full | 13 / **27** | 12 / 23 |

逐场 Top-3（distance / lr_full / gbdt_full），v0：Wildcard–NRG 12/13/13（共 23 回合），DENDELE–Wildcard 11/11/14（共 24 回合）。v1：12/12/11，11/9/12。

### 3d. 相对 distance 的差值 95% CI（按 (match, round) 共 47 个簇重抽样 2000 次，种子 0）

| 排序器 | 固定 R@3 差值，v0 | v1 | 锚定 R@3 差值，v0 | v1 | 首杀 Top-3 计数差，v0 | v1 |
|---|---|---|---|---|---|---|
| map_prior | [−0.308, −0.182] | [−0.250, −0.135] | [−0.273, −0.131] | [−0.229, −0.100] | [−18, −3] | [−19, −3] |
| lr_distance | [−0.002, 0.002] | 同左 | [−0.010, 0.000] | 同左 | [0, 0] | 同左 |
| lr_nozone | [−0.013, 0.050] | 同左 | [−0.045, 0.031] | 同左 | [−8, 2] | 同左 |
| lr_full | [−0.007, 0.066] | [−0.013, 0.070] | [−0.053, 0.040] | [−0.062, 0.044] | [−4, 6] | [−9, 5] |
| gbdt_nozone | [−0.042, 0.025] | 同左 | [−0.080, 0.027] | 同左 | [−8, 6] | 同左 |
| gbdt_full | **[0.005, 0.086]** | [−0.012, 0.082] | [−0.046, 0.046] | [−0.046, 0.055] | [−2, 10] | [−6, 6] |

## 4. 结论（诚实版）

1. **单独的 map prior 明显差于 distance。** 补区之后它从 R@3 0.397 升到 0.450（固定快照），但每个口径的 CI 仍然整体在 0 以下。
2. **上下文叠加在 distance 之上：固定快照指标有一点正向信号，事件锚定和首杀指标没有。**
   - 固定快照 R@3：distance 0.644；lr_full 约 0.67；gbdt_full 0.689（v0）/ 0.677（v1）。约 30 个 CI 里只有 gbdt_full@v0 一个排除了 0，下限是 +0.005。考虑到这么多次比较，这点证据很弱。
   - 事件锚定 R@3：所有模型都在 0.599–0.632 之间，distance 是 0.629，所有 CI 都跨 0。
   - 首杀 Top-3：gbdt_full@v0 是 27/47，distance 是 23/47，CI [−2, 10]。v1 区域下回到 23/47。这个数不稳定。
   - 固定快照的正例偏向"已经在交火"的窗口，同一次击杀会在相邻快照里重复出现。真正要回答的问题是"事件发生前 3s 能否排对"，而在这个口径上，看不到上下文带来增益。
3. **区域本身的贡献（full 对比 nozone）很小，也不一致**：固定快照 R@3 lr +0.011，gbdt +0.04 到 +0.055；锚定 R@3 lr 约 0，gbdt +0.03。这里没有单独做 full 对 nozone 的 CI。
4. **v1 补区**把 unknown 从约 38% 压到 0.5% 以下。它帮了 map_prior，对组合模型没有可见增益。
5. **校准方面**，所有 LR / GBDT 的 Brier 都比常数基线好：gbdt_full 是 0.01145–0.01159，lr_distance 是 0.01227，常数基线 0.01295。这只说明概率更准，不说明排序更好。概率都**没有**校准过，不能当成真实概率。
6. **总判断：这 5 场真实 Mirage 上，没有可靠证据表明 map/zone 上下文在 distance 之上提升事件前 3s 的 pair 排序。** 只看到一个弱的、只出现在固定快照口径上的信号，值得在更大语料上复查。

## 5. 注意事项

- 只有 3 场 train、2 场 validation，同一个赛事，都是北美 LAN 二线队伍；bootstrap 只有 47 个簇。M80–BESTIA 是 patch 14184。BESTIA–Voca 的 demo 尾部截断（见 v0 报告）。
- 区域仍然只是 AABB 加 k-means 码本，不是 nav，没有 LOS，没有烟雾。fill 区域没有语义名字。
- 一次跑了 5 个模型 × 2 套区域 × 3 个指标，属于多重比较。所有超参都事先固定，没有在 validation 上调过，但"选哪组结果来报"本身也是自由度。
- fixed-cadence 快照的位置最多滞后 31 tick；锚点快照用的是精确帧。

## 6. 产物

- 运行目录：`/workspace/agentob-corpus/runs-v1/`。
  - 样本 / 锚点 / 事件：`z0-kill3-samples.jsonl`、`z0-kill3-anchors.jsonl`、`z0-events.jsonl`；v1 区域对应 `z1-*`。
  - adapter 摘要：`z{0,1}-adapter-summary.json`。
  - kernel 报告：`z{0,1}-kernel-report-mm3.json`。
  - 打分器报告：`z{0,1}-scorer-report.json`。
  - 区域码本：`zone-fill-k16.json`。
- 重解析目录：`derived-v1/<name>/`（`ticks`、`events`、`anchor_ticks.parquet`、`parse_meta.json`）。manifest：`manifest-v1.json`。
- patch 文件：`0001-local-exact-event-anchors-train-fill-zones-v1-combin.patch`（d329f29）和 `0001-local-real-Mirage-corpus-fixes-schema-inference-post.patch`（5dcdd46）。

> 后续：v2（33 场，运动/视角特征，预注册）见 `report-real-mirage-v2.md`。
