# Mirage 语料适配器 v0

English: this is the process artifact after the offline `map_event_prior` kernel. It turns already-parsed Mirage tick/event tables into schema v1 samples and can run distance vs map-prior Recall@K. It does **not** change Top-K, RuleBaseline, Jev, CLEAR_P0, or any live director import. It does **not** show a First Blood −3s gain or OB watch quality.

中文：这是离线 `map_event_prior` 内核之后的流程产物。它把已经解析好的 Mirage tick/event 表变成 schema v1 样本，并跑通 distance 与 map prior 的 Recall@K。它不改 Top-K、RuleBaseline、Jev、CLEAR_P0，现场导演也不引用这些模块。它不证明 First Blood −3s 变好，也不证明观赛质量。

## 这一轮证明了什么

- 固定步长（默认 0.5 秒，64 tick 时为 32 tick）上，用现有 `StateBuilder.at(T)` 取因果快照。
- 样本走 `make_sample` / `validate_samples`，`schema_version=1`。存活的 T×CT 全保留，不做最近一对剪枝。
- 坐标缺失 → 该 pair 的 `distance_units` 为 null，组合仍保留；区域写 `unknown`。
- `events_complete` 只来自 `event_parse` 回执：`player_death` 与 `player_hurt` 都必须 `ok: true`（`rows: 0` 仍算成功的空导出）。解析器**请求**的 `event_names` 不算成功证明。调用方不能手写 `events_complete: true`。
- 回执不完整、伤害事件对不上攻受、或窗口越过 `round_end`，该快照所有 pair 的标签都是 null。
- 粗区域包 `zone_schema=mirage-coarse-aabb-v0`，`map_revision=cs2-mirage-experimental-geometry-v0`。XY 半开轴对齐盒子，`z` 不参与标注。这是实验几何，不是 navmesh，也不是 LOS。
- 夹具是 3 场更早的 train + 1 场更晚的 validation，`source_kind=synthetic`，互相独立的 `match_id` / `series_id` / `demo_sha256`。CI 不需要 300MB demo。
- 报告里的固定快照 Recall 与 `event_anchored_pair_recall` 分开命名。后者只在 `event_tick - H * tick_rate` **正好**有一帧时计入分母。

夹具上 map prior 的 Recall@1 高于距离，只说明这条合成枪线模式能被频率表记住。`evidence_level` 仍是 `synthetic_chain_only`。

## 这一轮没有证明什么

- First Blood −3s（R1–R6 的 0/6）没有变化，本 PR 也不评这个。
- 职业 OB / 观赛质量、校准后的概率、nav、LOS、烟雾、经济局覆盖。
- 多场真实同版本 Mirage 上先验是否优于距离。仓库里唯一的真实 demo（Liquid–NRG，SHA-256 `d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`）仍然只能是 `development`，不能进 train/validation/test。
- 区域名字（A site、B site、mid、connector、T/CT spawn 等）是围绕公开点位画的粗盒，不是官方报点网格。盒子外是 `unknown`，不会就近硬塞。

## 区域包

模块：`src/agentob/mirage_zones.py`。

盒子按固定顺序，先命中先生效，边界是半开区间 `[min, max)`。点位与 `tree_a` 里已经引用的公开出生点 / hold 点对齐（T spawn、A site、CT spawn、jungle、connector、mid window、B short、B apartments、B site、B apps）。`a_ramp` 只是 T 出生点到 A 之间的一条实验带，不是实测 palace 坐标。`triple` 折进 `a_site`，bench 折进 `b_site`。

换几何必须同时改 `map_revision` 或 `zone_schema`，否则会和旧样本混在同一个模型域里。

## CI：夹具 manifest

```bash
python scripts/smoke_map_event_prior_adapter.py --out-dir /tmp/agentob-adapter-smoke
python -m pytest -q tests/test_map_event_prior_adapter.py tests/test_map_event_prior.py
```

等价的两步：

```bash
python -m agentob.map_event_prior_adapter \
  --manifest tests/fixtures/map_event_prior/manifest.json \
  --out /tmp/agentob-adapter-samples.jsonl \
  --events-out /tmp/agentob-adapter-events.jsonl

python -m agentob.map_event_prior \
  --samples /tmp/agentob-adapter-samples.jsonl \
  --events /tmp/agentob-adapter-events.jsonl \
  --eval-split validation --min-matches 3 \
  --out /tmp/agentob-adapter-report.json
```

`--events` 可省略。省略时报告只有 `fixed_snapshot_pair_recall`。

夹具表是小 JSON。`*.parquet` 与 `.dem` 仍然 gitignore。大表放本机。

## 本机：已解析目录或别的 demo

先用现有解析器。步长不要粗过采样步长，否则 `StateBuilder.at(T)` 会拿更旧的位置。64 tick、0.5 秒对应 stride 32。

```bash
python -m agentob.parse_demo path/to/match.dem \
  -o data/derived/match --tick-stride 32
```

`parse_meta.json` 现在会写 `event_parse`。旧的 meta 只有 `event_names` 时，适配器把导出当成不完整，标签全部 null。需要标签就重新解析。

`context.json`（不要写 `events_complete`）：

```json
{
  "match_id": "local-match-id",
  "series_id": "local-series-id",
  "demo_sha256": "<lowercase sha256 of the .dem bytes>",
  "played_at": "2026-03-01T18:00:00+00:00",
  "split": "development",
  "source_kind": "real",
  "tick_rate": 64
}
```

`map` 可省略，这时用 `parse_meta.json` 的 `map_name`，且必须是 `de_mirage`。`map_revision` / `zone_schema` 可省略，会盖上 v0 常量。`tick_rate` 必填，不要把 128 tick 的 demo 猜成 64。

```bash
python -m agentob.map_event_prior_adapter \
  --derived data/derived/match \
  --context path/to/context.json \
  --out /tmp/match-samples.jsonl \
  --events-out /tmp/match-events.jsonl
```

多场用 manifest。每一项指向自己的 `ticks` / `events`（`.json`、`.jsonl` 或 `.parquet`），并带自己的 `event_parse`，或用 `parse_meta_path` 指向那次解析的 meta。不要两项都写。train 的 `played_at` 必须早于 validation/test。同一 `demo_sha256`、`match_id` 或 `series_id` 不能跨 split。

Liquid–NRG 若要抽发展样本：`split` 必须是 `development`，`source_kind` 用 `real`。把它放进 train 或 validation 会直接失败。只有这一场时，做不了 held-out 报告；用上面的合成夹具看链路，把这场留在 development。

玩家 id 优先 SteamID（tick 的 `steamid`，事件的 `attacker_steamid` / `user_steamid`），没有才退回名字。侧别用当时的 `team` / `team_name`。

## 下一道门槛

1. 多场真实、同一 `map_revision` 的 Mirage。场次在调参前冻结，train 早于 validation/test。Liquid–NRG 不进入这些 split。
2. 用 nav / LOS 替换或并列这套 AABB，并升 `zone_schema`。静态射线仍不等于选手画面。
3. 在那份真实语料上比较距离、几何/运动、历史先验。逐场看，不把夹具 Recall 写成结论。
4. 导播接入仍然后置：先验先作为可解释信号，不进现场导演。

## 本地 v1 补充（精确锚点、训练集补区、组合打分器）

这一节是本地实验分支的补充，不改 Top-K、RuleBaseline、Jev、CLEAR_P0 或任何护栏。

- **精确事件锚点**：`parse_demo --anchor-horizons 3 --anchor-tick-rate 64` 另写一份 `anchor_ticks.parquet`，内容是每个 death/hurt 的 `tick − H·tick_rate` 那一帧。`ticks.parquet` 不变。适配器加 `--anchor-out` 后，每个去重后的锚点 tick 输出一条 `sample_kind=event_anchor` 样本，用 `StateBuilder.at(anchor)` 取，是因果的；只有恰好有帧、且在同回合 live 窗口内才输出，其余计数。固定步长样本逐字节不变。kernel 用 `--anchor-samples` 把它们当 `event_anchored_pair_recall` 的查询集；训练时拒收，也不能混进 `--samples`。
- **可选特征 `dz_units`**：`|z_T − z_CT|`，坐标缺失时为 null。没有它的旧样本仍然有效。FrequencyPrior 不使用它。
- **区域 v1 `mirage-aabb-v0-trainfill-k16-v1`**：先用 v0 盒子；落在盒子外的点，用**只在 train 场次**上拟合的 k-means（xyz，z×2）找最近中心；在 99 分位半径以内记为 `fill_NN`，否则仍是 unknown。拟合命令：`python -m agentob.map_event_prior_adapter --manifest M --fit-zone-fill --out fill.json`。使用：`--zone-fill fill.json`，样本会盖上新的 `zone_schema`。仍然不是 navmesh，也不是 LOS。awpy 2.0.2 的 nav 产物是 2025-03-04 的 patch，与 demo 版本不一致，所以没有用。
- **组合打分器**：`python -m agentob.pair_scorer --samples S --anchor-samples A --events E --out R`，需要 `.[research]`。只用 train 拟合 LR / GBDT，超参事先固定；把 distance、map_prior、lr_distance、lr_nozone、lr_full、gbdt_nozone、gbdt_full 和随机基线放在一起比，并按 (match, round) 做 bootstrap。不是观赛质量。

## 本地 v2 补充（运动/视角特征、列式打分器）

仍是本地实验分支，不改 Top-K、RuleBaseline、Jev、CLEAR_P0 或任何护栏；现场导演不 import 这些模块（隔离测试已覆盖 `pair_scorer_v2.py`）。

- **锚点回看帧**：`parse_demo ... --anchor-lookback-ticks 32` 会在 `anchor_ticks.parquet` 里同时导出 `anchor − 32` 那一帧，用来算锚点时刻的速度。这一帧只会更早，不会更晚。
- **运动/视角特征**（适配器 `--motion-features` 开启，默认关；不开时旧样本逐字节不变）。全部只用 T 时刻及之前的数据：
  - 速度：当前帧和 32 tick 前那一帧的位移之差。
  - 视角：当前帧的 yaw / pitch。
  - 伤害时间：本回合内 tick ≤ T 的 `player_hurt`。
  - 由此得到的 pair 特征：`closing_speed`（u/s，正数表示在靠近）、`t_speed` / `ct_speed`（水平速度）、`t_yaw_off` / `ct_yaw_off`（0–180°，0 表示正对对方）、`t_pitch_off` / `ct_pitch_off`（绝对差；Source 约定 pitch 为正是往下看）、`mutual_facing_30`、`los_proxy`（双方 yaw 偏差都小于 30° 且距离 < 1500）、`since_pair_damage_s` / `since_t_damage_s` / `since_ct_damage_s`（上限 30 s；本回合没有过伤害时为 null）。
  - 输入缺失时一律记为 null，不会编造。`los_proxy` 只是"朝向加距离"的代理，**不是**射线 LOS，也不是选手画面。
- **区域补区 tag**：`--fit-zone-fill --fill-tag X` 生成的 `zone_schema` 名为 `...-k16-v1-X`。在不同 train 语料上重新拟合的码本，不会和旧码本同名。
- **列式打分器**：
  - `python -m agentob.pair_scorer_v2 table --samples S1 S2 ... --anchors A1 A2 ... --out pairs.parquet`：每个文件用 kernel 自带的校验器逐个检查，再跨文件检查 split 泄漏。
  - `python -m agentob.pair_scorer_v2 score --table pairs.parquet --events E.jsonl --out R.json --eval-split validation|test`：变体为 distance、lr_distance、lr/gbdt_move、lr/gbdt_zone、lr/gbdt_nozone、lr/gbdt_full。超参与 v1 相同。报告里有按 (match, round) 的 bootstrap 对比；第一个对比 `primary_gbdt_full_vs_distance` 是预注册的主指标。
  - 不含 map_prior（v1 的 FrequencyPrior 需要整份 JSONL 进内存）。

## 本地 v3 补充（消融、冷热分层、POV 预滚代理）

- `pair_scorer_v2` 增加两个冻结的消融变体：
  - `gbdt_full_nodmg`：去掉 3 个 `since_*` 伤害特征。
  - `gbdt_full_kin`：再去掉 mutual_facing_30、los_proxy 和 yaw 偏差，只保留接近速度、速度、pitch 偏差。
- 报告新增 `strata`：按真实击杀 pair 在锚点 T 时的"热度"分层。热度只看 tick ≤ T 的伤害：hot 指 5s 内有过，cold 指 10s 内都没有，warm 在两者之间；另有 pair_hot5，指这两人在 5s 内互相伤害过。
- 报告新增 `pov_preroll_proxy`：在每回合首杀的 −3s 锚点上，看排序器的 Top-1 pair、Top-3 并集，以及按固定规则选出的单个 POV，是否包含最终的首杀击杀者或受害者。这只是**代理**，不是 Tree B / Rule 导播的指标。
- `--eval-split validation+test` 可以把两个 split 合并评估，用的是同一个只在 train 上拟合的模型。

## 本地 v4 / v5 补充与索引

- **v4**：把 v3 variant (a) 的排序器接进导播，flag 是 `--contact-ranker pair_gbdt_v3a`，默认关。test 上 FB −3s 没有变化：Δ −0.009，CI [−0.063, +0.036]。见 [`contact-ranker-v0.md`](contact-ranker-v0.md)。
- **v5**：`--contact-policy ladder|margin|ladder_margin`，默认 `off`。三个变体都没有超过 OFF。
- 总结、复现步骤和下一步见 [`HANDOFF-real-mirage-v5.md`](HANDOFF-real-mirage-v5.md)。
- 报告和预注册：[`real-mirage-corpus/`](real-mirage-corpus/README.md)。
- 语料脚本：[`../tools/real-mirage-corpus/`](../tools/real-mirage-corpus/README.md)。

| 轮次 | 报告 |
| --- | --- |
| v0 distance vs map_prior | [`report-real-mirage-v0.md`](real-mirage-corpus/reports/report-real-mirage-v0.md) |
| v1 锚点 / 补区 / 组合打分器 | [`report-real-mirage-v1.md`](real-mirage-corpus/reports/report-real-mirage-v1.md) |
| v2 motion/view，预注册 | [`report-real-mirage-v2.md`](real-mirage-corpus/reports/report-real-mirage-v2.md) |
| v3 消融 / 分层 / POV 代理 | [`report-real-mirage-v3.md`](real-mirage-corpus/reports/report-real-mirage-v3.md) |
| v4 导播内排序器 | [`report-real-mirage-v4.md`](real-mirage-corpus/reports/report-real-mirage-v4.md) |
| v5 ladder / margin 策略 | [`report-real-mirage-v5.md`](real-mirage-corpus/reports/report-real-mirage-v5.md) |
