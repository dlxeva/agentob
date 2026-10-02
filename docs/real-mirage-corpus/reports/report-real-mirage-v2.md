# 真实 Mirage 语料 v2：更多数据 + 运动/视角特征（预注册在先）

## 0. 预注册（PRE-REGISTRATION）——在下载/解析新 validation 数据之前写定

冻结时间：2026-10-02 00:13 Asia/Shanghai。写定时还没有下载任何新 demo；新数据的结果一个都没看过。冻结时本节的 SHA-256 记在 `prereg-v2.sha256`。

**数据来源与选择规则（冻结）**
- HLTV 仍被 Cloudflare 挡住，见第 1 节。替代来源是 Hugging Face 上的公开数据集 `blanchon/cs2_dataset_demo`：不需要登录（ungated），是 HLTV `/download/demo` 的镜像，元数据里带 `patch_version`。它的元数据只覆盖 patch **14141**（2026-03-23 到 04-20），**没有** 14185。
- 选择规则：`map_name == de_mirage`、`stars >= 1`，按 `match_date` 排序后取**最新的 30 张图**。series_id 用 HLTV match_id，match_id 用 hltv_demo_id 加地图名，sha256 是解出的 .dem 字节的哈希。
- split 按时间：最早 20 张为 **train**，最晚 10 张为 **validation**。上一轮的 5 场（2026-09，patch 14184/14185）**整体改作 test**：跨 patch、时间更晚，只用来报告，不参与拟合，也不参与选模型。Liquid–NRG 仍然只作 development。
- 排除规则在看标签之前定好：解析失败、event_parse 回执不完整、或 round 数与元数据 `rounds_played` 不一致的 demo 剔除，并在报告里列出。剔除之后不补选。
- 几何：Mirage 在 14141 到 14185 之间，按第三方整理的补丁说明，只有 2026-09-22 的 "Reinforced the scaffolding by Balcony on A site"，此外还有 04-29 的阴影渲染修复。这些说法我没有在地图资产层面核实过。所以 14141 与 14185 只能算"近似同几何"，Sept test 必须单独报告。

**任务与特征（冻结）**
- 任务是 kill，H=3s，cadence 0.5s（32 tick）；事件锚点取精确的 `event_tick − 192`。
- 区域：v0 AABB 加上 v1 训练集补区（K=16，z×2，q=0.99）。补区只用新的 train 20 张重新拟合。
- 运动/视角特征（只用 T 时刻及之前的状态，lookback 32 tick）：
  - 接近速度 closing_speed（u/s，正数表示在靠近）；
  - 双方速度 t_speed、ct_speed；
  - 双方 yaw 偏差 t_yaw_off、ct_yaw_off（0–180°，0 表示正对对方）；
  - 双方 pitch 偏差 t_pitch_off、ct_pitch_off（°）；
  - mutual_facing_30：双方 yaw 偏差都小于 30°；
  - los_proxy：mutual_facing_30 且距离 < 1500；
  - since_pair_damage_s：本回合内这一对之间最近一次伤害距今的秒数；
  - since_t_damage_s、since_ct_damage_s：本回合内该玩家最近一次参与伤害（打人或被打）距今的秒数。
  - 时间类特征上限 30s；本回合内没有发生过时置为缺失，并加缺失指示。
- 排序器（超参与 v1 相同，不调）：
  - distance：直接按距离排；
  - lr_distance：距离 + log 距离；
  - lr_move / gbdt_move：距离 + 运动/视角；
  - lr_zone / gbdt_zone：距离 + 区域；
  - lr_nozone / gbdt_nozone：full 去掉区域；
  - lr_full / gbdt_full：距离 + 运动/视角 + 区域 + 武器 + dz + 快照级字段（存活人数、时间桶、phase）。

**主指标（primary，只有一个）**
- validation 上的**精确锚点 R@3：gbdt_full − distance**，95% bootstrap CI。重抽样单位是 (match_id, round) 簇，2000 次，seed 0。
- 判定标准：CI 下界 > 0 才算"上下文在 distance 之上有增益"；否则结论是"没有可靠证据"。

**次要指标（secondary，只描述不判定，多重比较）**
1. 首杀 pair 在 −3s 进 Top-3 的计数：gbdt_full − distance，带 CI。
2. 区域对比（zones vs no zones）：gbdt_full − gbdt_nozone 的精确锚点 R@3，带 CI；LR 版本 lr_full − lr_nozone 一并列出。
3. 其余排序器的精确锚点 R@1/3、固定快照 R@1/3/5、Brier（与 train 正例率常数基线对比）、逐场数字。
4. 同一组冻结模型在 Sept **test**（5 场）上的同样指标，算跨 patch 转移，不改变主结论。

---
（以下各节写于预注册冻结之后。第 0 节一个字节都没改：`prereg-v2-frozen.md` 的 sha256 是 `69bf8694…fd07`，与 `prereg-v2.sha256` 一致。）

## 1. 数据获取（A）

**被挡的路线（2026-10-02 约 00:10 CST）**
- HLTV：用 curl_cffi 的 chrome131 指纹、低并发、请求间隔较长，`/results` 和 `/events/archive` 仍然返回 Cloudflare 403 "Just a moment"，没能拿到新数据。
- FACEIT：demo 需要 Downloads API 授权（签名 URL，审批约 30 天），用不了。
- HF `KEDevO/CounterQuant-CS2-Demos`：返回 401 或不存在。

**能用的路线：HF `blanchon/cs2_dataset_demo`**
- 公开、不需要登录，是 HLTV `/download/demo` 的镜像，说明里写明可用于研究/ML。
- 它的元数据（1988 张图）**全部是 patch 14141**（2026-03-23 到 04-20），没有 14185。
- 下载 30 张、约 15 GB，存在 `/workspace/agentob-corpus/hf/blanchon/`，不进 git。

**按预注册规则选出 30 张，剔除 2 张，不补选**
- `hltv_demo_id 106891`（2393016 legacy-vs-inner-circle m3，PGL Bucharest，train）：有 winner 的 round_end 是 23 个，元数据写 22。多出来的是开局 tick 576 的一个 `time_ran_out`。按规则剔除。
- `2393035 parivision-vs-wildcard m1`（54 回合加时，train）：适配器 fail-closed，报 "round numbers collided"，第 38 回合出现在两个 live 窗口里，像是回合被重开。按"处理失败"剔除。
- 补区码本是在最终 18 张 train 上**重新拟合**的（`zone-fill-v2.json`，schema `...-c14141tr18`）。先前在 19 张上拟合的版本作废，留存为 `zone-fill-v2-tr19-superseded.json`，没有用于任何结果。

**最终语料**

| split | 场数 | 赛事 | 时间（UTC） | 来源 |
|---|---|---|---|---|
| train | 18 | PGL Bucharest 2026 ×10，IEM Rio 2026 ×6，HLC Belgrade PRO 2026 ×2 | 04-05 → 04-14 21:18 | HF 镜像，patch 14141 |
| validation | 10 | 全部是 IEM Rio 2026（时间顺序规则的结果） | 04-14 23:15 → 04-19 | HF 镜像，patch 14141 |
| test | 5 | iBUYPOWER Masters FML 2026（上一轮的 5 场） | 2026-09 | HLTV 直连，patch 14184/14185 |
| development | Liquid–NRG | 不参与 | | |

- 33 场的 sha256 全部不同，match_id 和 series_id（HLTV match id）也都不同。
- Sept 那 5 场重新解析后，sha256 与 v1 一致。
- 每场都有 `source_uri`（`hf://datasets/blanchon/cs2_dataset_demo/<file_name>`）和 `hltv_demo_id`。
- **队伍有重叠**：Spirit、Falcons、FURIA、Aurora、MOUZ 在 train 和 validation 里都出现过。特征里没有选手或队伍身份，但打法风格仍可能在两边共享。
- tick rate 64 是核实过的：最长的 live 回合约 137 s，合 115 s 回合时间加 C4 时间。

**几何**
- 只按第三方整理的补丁说明，没有核对地图资产。
- 做了经验检查（`runs-v2/geometry-occupancy-check.json`）：把存活玩家位置落进 64×64×96 单位的格子。Sept test 有 **99.97%** 的点落在 April train 占用过的格子里；April validation 是 99.92%（同样本量）。
- 这说明可走区域在粗粒度上一致，**但不等于逐面几何相同**（例如 9-22 加固的 A 点 Balcony 脚手架）。

## 2. 处理流程与偏离预注册之处

**处理流程**
- 解析参数：`--tick-stride 32 --anchor-horizons 3 --anchor-tick-rate 64 --anchor-lookback-ticks 32`。
- 适配器参数：`--zone-fill zone-fill-v2.json --motion-features --drop-pre-live-duels`，逐场运行。
- 之后转成列式 pair 表 `pairs-v2.parquet`：2,033,681 行，120,676 个快照。
- 33 场的 `events_complete` 全部为 true；锚点的 `no_exact_frame`、`outside_live_window`、`bad_roster`、`censored` 都是 0。

**偏离预注册之处**（都是在看任何 validation 结果之前定下的）
1. train 只有 18 张，不是 20 张（剔除 2 张，不补选，见上）。
2. 预注册里"round 数"一开始用的是全部 round_end 事件。这样会把每个 demo 开头 tick 0/1 的一个 `winner=null` 占位事件也算进去，导致 17 张对不上。改为只数有 winner 的 round_end；只用元数据核对，没有看标签。
3. HF 这批 demo 开局前有热身击杀，tick < 第 1 回合 live 开始。旧规则遇到这种情况会让整场 fail-closed，标签全部被删失。新加了**可选开关** `--drop-pre-live-duels`：把这些击杀丢掉并计数（每场 0–15 条，见 `adapter-overview.json`）。默认行为不变，原来的 fail-closed 测试仍然保留。它们不可能落进任何标签窗口。
4. 实现细节：缺失的 `since_*` 特征按上限 30 s 填充，并加缺失指示。速度和视角取"T 及之前最近的帧"：固定步长样本最多比 T 早 31 tick，锚点样本恰好在 T。
5. 下载速度测试时，提前下了一个 validation 文件（falcons-vs-furia m2）的 .dem 字节，但在预注册之前没有解析过。

## 3. 结果（kill，H=3s；validation：10 场，209 回合，1392 次锚定击杀；test：5 场，111 回合，742 次）

### 3.1 主指标（预注册）：精确锚点 R@3，gbdt_full − distance

| | distance | gbdt_full | 差值 | 95% CI（(match, round) bootstrap，2000 次，seed 0） |
|---|---|---|---|---|
| **validation** | 0.642 | 0.710 | **+0.068** | **[+0.043, +0.092]** |
| test（Sept，跨 patch） | 0.621 | 0.685 | +0.063 | [+0.025, +0.101] |

- 判定：validation 的 CI 下界大于 0，**主指标通过**。
- 逐场看，gbdt_full 在 validation 10 场中有 9 场高于 distance。例外是 falcons-vs-furia m2：0.607 对 0.630。test 5 场中有 4 场更高，wildcard-vs-nrg 两者持平。

### 3.2 次要指标（只作描述，未做多重比较校正）

**首杀 pair 在 −3s 进 Top-3**（validation 208 回合，全部可锚定）

| | 计数 |
|---|---|
| distance | 126 |
| gbdt_full | 153 |
| 差值 | **+27，CI [+11, +43]** |
| 随机基线（期望） | 25.0 |

test（111 回合）：53 对 74，差值 +21，CI [+9, +33]。

**区域对比（zones vs no zones），精确锚点 R@3**

| | validation | test |
|---|---|---|
| gbdt_full − gbdt_nozone | +0.0065，CI [−0.008, +0.022] | +0.011，CI [−0.009, +0.031] |
| lr_full − lr_nozone | +0.011，CI [−0.004, +0.026] | −0.001，CI [−0.025, +0.021] |

固定快照 R@3 上，只有 LR 的 CI 不含 0：+0.015，CI [+0.006, +0.023]。

**validation 全表**

| 排序器 | 锚点 R@1 | 锚点 R@3 | 锚点 R@5 | 固定快照 R@3 | 首杀 Top-3 | Brier |
|---|---|---|---|---|---|---|
| distance | 0.304 | 0.642 | 0.795 | 0.669 | 126 | – |
| lr_distance | 0.303 | 0.642 | 0.795 | 0.669 | 126 | 0.01070 |
| lr_move | 0.339 | 0.686 | 0.825 | 0.761 | 146 | 0.00954 |
| gbdt_move | 0.333 | 0.688 | 0.842 | 0.782 | 146 | 0.00925 |
| lr_zone | 0.322 | 0.665 | 0.827 | 0.704 | 134 | 0.01021 |
| gbdt_zone | 0.335 | 0.670 | 0.831 | 0.712 | 132 | 0.01007 |
| lr_nozone | 0.336 | 0.684 | 0.827 | 0.761 | 145 | 0.00949 |
| gbdt_nozone | 0.348 | 0.704 | 0.851 | 0.793 | 148 | 0.00909 |
| lr_full | 0.350 | 0.695 | 0.855 | 0.775 | 145 | 0.00943 |
| **gbdt_full** | **0.358** | **0.710** | **0.858** | **0.796** | **153** | **0.00908** |
| random | 0.122 | 0.322 | 0.464 | 0.283 | 25.0（期望） | – |

- 常数基线（train 正例率 0.01231）的 Brier 是 0.01126。所有模型都**没有校准**。
- 与 distance 相比的锚点 R@3 差值及 CI（validation）：

| 排序器 | 差值 | 95% CI |
|---|---|---|
| gbdt_move | +0.045 | [+0.021, +0.070] |
| lr_move | +0.044 | [+0.023, +0.067] |
| gbdt_zone | +0.027 | [+0.006, +0.047] |
| lr_zone | +0.022 | [+0.002, +0.043] |
| gbdt_nozone | +0.062 | [+0.036, +0.087] |
| lr_full | +0.052 | [+0.029, +0.075] |

- test 上 gbdt_move − distance 是 +0.023，CI [−0.018, +0.063]，不显著；gbdt_nozone 是 +0.053，CI [+0.012, +0.090]。

## 4. 结论

- **预注册的主指标通过。** 在 18 张 train、10 张时间上更晚的 validation 上，冻结的 gbdt_full 在精确 −3s 锚点的 R@3 比 distance 高 6.8 个百分点，CI [+4.3, +9.2]。
- 在跨 patch、跨赛事、晚 5 个月的 Sept test 上方向一致，幅度相近：+6.3，CI [+2.5, +10.1]。首杀 Top-3 也一致更好。
- **增益主要来自运动/视角，而不是区域。**
  - 单加运动/视角就有大约 +4.5 个百分点。
  - 在已有运动/视角和其他上下文的前提下，再加区域：两个对比的 CI 都含 0。在本语料上，**没有可靠证据表明区域有增量**。
  - 单独的区域模型（只有距离加区域）比 distance 略好，大约 +2–3 个百分点，CI 刚过 0。
- 这些都是 pair 排序的代理指标，**不是** First Blood 的 POV 预滚，也**不是**观赛质量。

## 5. 注意事项

- validation 只来自 IEM Rio 一项赛事，这是时间顺序规则的结果；队伍和 train 有重叠。test 只有 5 场。
- 14141 和 14185 的几何只做了粗粒度检查，没有在地图资产层面核实。
- `los_proxy` 只是"朝向加距离"，不是射线，也没有考虑烟雾或墙体。`since_*` 和朝向特征可能在一定程度上反映"已经在交火"：在 −3s 时刻这仍然是因果的信号，但它对"提前发现"的价值可能低于这里的数字。
- 没有调过任何超参，只跑了一次预注册的打分；固定快照的提升比锚点大，两者不能互相替代。
- v2 不含 map_prior（v1 的 FrequencyPrior 需要把整份 JSONL 读进内存）。

## 6. 文件

- 预注册：`prereg-v2-frozen.md`、`prereg-v2.sha256`
- 选择与语料：`hf_select.py`、`hf-selection-v2.json`、`hf_dl.py`、`parse_v2.py`、`build_manifest_v2.py`、`manifest-v2.json`（含 `excluded`）、`corpus-v2-checks.json`、`geometry_check_v2.py`
- 解析产物：`derived-v2/<hltvNNNNNN | sept-*>/`（ticks、events、anchor_ticks、parse_meta、sha256.txt）
- 运行产物：`runs-v2/`
  - `zone-fill-v2.json`
  - `manifests/`、`samples/`、`anchors/`、`events/`、`summaries/`、`adapter-overview.json`
  - `pairs-v2.parquet`（sha256 `0a1db101…7158`）
  - `events-all.jsonl`
  - **`scorer-v2-validation.json`**、`scorer-v2-test.json`（implementation sha256 `0d0ba6ec…ac3a`，与提交的版本一致）
- 代码补丁：`0001-local-causal-motion-view-pair-features-anchor-lookba.patch`

> 后续：v3（消融、冷热分层、POV 代理）见 `report-real-mirage-v3.md`。
