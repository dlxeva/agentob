# 接手说明：Real Mirage 语料实验 v0 → v5（Tree A / First Blood，Issue #12）

这份文档写给接手的人或 agent：做过什么、数字是多少、结论、怎样从零复现，以及还有哪些坑。
上下文是 Issue #12（Tree A Top-K Candidate Events + **First Blood Pre-roll**）。

- 所有结果都是**离线导播指标**（offline director metric），**不是观赛质量**（watch quality）。
- 所有新行为都在 flag 后面，**默认 OFF**；flag 关闭时，默认输出与 f94eb1e 逐字节相同。
- 详细报告、预注册和结果 JSON 在 [`real-mirage-corpus/`](real-mirage-corpus/README.md)；脚本在 [`../tools/real-mirage-corpus/`](../tools/real-mirage-corpus/README.md)。

## 1. 一句话结论

学到的 pair 排序器（motion/view 特征，GBDT）**确实能更好地找出 3 秒后会打起来的那一对**：离线 R@3 比 distance 高 +6 个百分点，CI 不含 0，在 test 上也成立。
**但把它放进导播之后，First Blood −3s 的 POV 命中率没有动**：无论只换排序（v4），还是让分数参与 ladder 和护栏（v5 的 A/B/C），都是这样。
瓶颈不在"哪一对"，而在 **FB 前 3 秒屏幕上是哪个 unit**：local_anchor 和 engagement_lock 占了大多数；v4 的 test 上，FB −3s 时 111 个决策里有 95 个是 KEEP。

## 2. 各轮做了什么、数字、判定

| 轮次 | 问题 | 关键数字（95% CI，按 (match, round) 簇 bootstrap 2000 次，seed 0） | 判定 |
| --- | --- | --- | --- |
| v0（5dcdd46） | 粗 AABB 区域的 map prior 能否胜过 distance | 固定快照 R@3：distance 0.644，prior 0.397，随机 0.274。事件锚定 R@3：0.629 vs 0.423。首杀 Top-3：23/47 vs 13/47。prior 的 Brier 不如常数基线 | **map prior < distance**（每个口径都输） |
| v1（d329f29） | 精确锚点、train 补区（k-means k16），以及在 distance 之上叠加组合打分器 | 补区把 unknown 从约 38% 降到 <1%。锚定 R@3 所有模型都在 0.599–0.632，CI 都跨 0；gbdt_full 的固定快照 [+0.005, +0.086] 是唯一的弱信号 | 5 张图上，上下文**没有可靠增益** |
| v2（19754db，预注册） | 数据加多（HF 18 train / 10 val，Sept 5 test），加 motion/view 特征 | **主指标**：val 锚定 R@3，gbdt_full − distance **+0.068 [+0.043, +0.092]**；test +0.063 [+0.025, +0.101]。首杀 Top-3：val +27 [+11, +43]，test +21 [+9, +33]。gbdt_move 单独 +0.045 [+0.021, +0.070] | **motion/view 特征对 pair 排序有效**；zone 加在其上的增量 CI 含 0，**zones no** |
| v3（f94eb1e，预注册附录） | 消融、冷热分层、POV 预滚代理 | (a) nodmg：val +0.062 [+0.037, +0.088]，test +0.061 [+0.022, +0.098]；(b) 纯运动学：+0.045 / +0.053。gbdt_full 在冷样本（10s 内无伤害）上 val +0.076 [+0.040, +0.112]。单 POV 代理（合并）0.549→0.621，+0.072 [+0.006, +0.135]，只看 test 时 CI 含 0。模型分不出谁会赢（击杀者 0.320 vs 0.329） | 增益不是"已经在交火"带来的；选定 **v3 variant (a) `gbdt_full_nodmg`** 进导播 |
| v4（cf37bb7，预注册） | 排序器进导播（`--contact-ranker pair_gbdt_v3a`），只替换 approaching-contact unit 内部的顺序 | **主指标**：test FB −3s，OFF 47/111 → ON 46/111，**Δ −0.009 [−0.063, +0.036]**。事后诊断：真实 FB pair 排在 contact set 首位的回合从 24 升到 38/111，+0.126 [+0.045, +0.216]；但 FB −3s 时胜出的 unit 主要是 local_anchor 47、engagement_lock 19，approaching_contact 只有 33 | **learned ranker inside director doesn't move FB pre-roll** |
| v5（7246b22，预注册） | 让分数参与决策：A ladder（contact 胜过 local_anchor）、B margin（在 p≥τ 时可越过软护栏）、C=A+B。τ 和校准只在 train 上确定 | **主指标 B − OFF**：test FB −3s 47→46，**−0.009 [−0.063, +0.036]**。A、C 也是 −0.009，CI [−0.063, +0.045]。kill −3s：A **−0.021 [−0.041, −0.001]**，C **−0.023 [−0.042, −0.003]**。B 在 test 上只触发 15 次（27,722 个决策中），在 val+test 上没有改变任何一个 FB −3s 结果。副作用限制全部满足；A 的 ping-pong 在 val 上 +17.8%，并且在 train 上任何 τ 都不可行 | **ladder/margin policies A/B/C don't help** |

已知的次要线索（只是 lead，没有做多重比较校正）：FB −1s 合并 val+test，R +0.034 [+0.003, +0.069]，B +0.047 [+0.013, +0.085]，C +0.056 [+0.016, +0.097]。−1s 已经晚于目标预卷时间，不是主指标。

**test split 已经用过两次（v4、v5）**。之后任何声称"更好"的结论，都需要**新的 holdout**。

## 3. Flag 一览（默认全部 OFF）

| Flag（`python -m agentob.harness`） | 默认 | 作用 |
| --- | --- | --- |
| `--contact-ranker distance\|pair_gbdt_v3a` | `distance` | v4：在 approaching-contact unit 内用模型分数排序。需要 `--contact-ranker-model PATH` 和 `--ticks`，并会打开 `StateBuilder(lookback_ticks=32)` |
| `--contact-ranker-model PATH` | – | 本地 pickle。加载前会拿 sha256 与 `models/contact_ranker_pair_gbdt_v3a.card.json` 核对，不一致就拒绝加载 |
| `--contact-ranker-sha256 HEX` | – | 只用于研究：固定一个不在 card 里的 artifact（例如 train 的 OOF fold 模型） |
| `--contact-policy off\|ladder\|margin\|ladder_margin` | `off` | v5 的 A / B / C。必须同时开启 ranker，否则退出码 2 |
| `--contact-calibration PATH` | 已提交的 calibration JSON | 只用 train 拟合的 isotonic 映射，`selected` 里是 τ |
| `--contact-ladder-tau` / `--contact-margin-tau` | `selected` 里的值 | 只用于研究的覆盖值 |
| adapter：`--motion-features`、`--drop-pre-live-duels`、`--zone-fill`、`--anchor-out` | 关 | v1/v2 的离线样本特征（见 `docs/map-event-prior-adapter-v0.md`） |
| parse_demo：`--anchor-horizons/--anchor-tick-rate/--anchor-lookback-ticks` | 关 | 精确锚点帧，以及锚点前 32 tick 的那一帧 |

语义变化（v5 的 A/B 一旦开启）：
- A 允许模型概率**改动共享的 ladder 顺序**（approaching_contact 可以排到 local_anchor 前面）。
- B 允许模型概率**像 clear P0 一样越过软护栏**（MIN_DWELL，包括 margin，以及 PING_PONG）。

硬护栏（DEAD_POV、INVALID_POV、INVALID_TARGET、TIME_TRAVEL/stale）先于这些判断执行，永远不能被越过，有单测覆盖。细节见 [`contact-ranker-v0.md`](contact-ranker-v0.md)。

### 默认输出 golden 测试

- 文件是 `tests/default_output_golden.py` 和 `tests/fixtures/default_output_golden/golden.json`，由 `tests/test_contact_ranker.py::test_default_outputs_match_pre_ranker_golden` 调用。脚本 docstring 里写的测试文件名已经过时，以这里为准。
- 覆盖范围：DU fixtures 上的 Rule / Passthrough，Liquid–NRG R1 Tree A fixture 上的 Jev（fake client），Tree A 和 candidates，以及一段固定种子的合成 Mirage 流。不需要任何 demo。
- golden 是在 **f94eb1e**（ranker 出现之前）生成的。只有在**有意改变默认行为**、并且经过 review 之后，才应该重新生成：`PYTHONPATH=src python tests/default_output_golden.py --write`。生成后要在 PR 里说明原因。
- 本地还额外验证过：flags 关闭时，16 个真实输入（10 val + 5 test + Liquid–NRG）的 `decisions.jsonl` 与 f94eb1e **16/16 逐字节相同**。

## 4. 从零复现（端到端）

环境：Python 3.13.5，`pip install -e ".[research,demo,dev]"`，外加 `curl_cffi` 和 `huggingface_hub`。实际用的版本是 sklearn 1.9.1、numpy 2.5.3、polars 1.44.2。
设置 `export AGENTOB_REPO=$PWD AGENTOB_CORPUS=/path/to/corpus`，然后 `cd $AGENTOB_CORPUS`。
跑重任务时一律加上 `POLARS_MAX_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1`。
下面的步骤根据报告和脚本整理。逐条命令的原始记录只部分保留，凡是"约"或"见报告"的地方，请以报告为准。

1. **数据源**
   - **HF `blanchon/cs2_dataset_demo`**：公开数据集，是 HLTV `/download/demo` 的镜像，全部是 patch 14141。
     - 先下载元数据 parquet（`data/*.parquet`，例如 `huggingface-cli download blanchon/cs2_dataset_demo --repo-type dataset --include "data/*" --local-dir hf/blanchon`）。
     - 选择：`python $AGENTOB_REPO/tools/real-mirage-corpus/hf_select.py`。冻结规则是 `map_name=de_mirage`、`stars>=1`、按 `match_date` 取最近 30 张，前 20 张 train、后 10 张 validation。结果应与 `docs/real-mirage-corpus/data/hf-selection-v2.json` 一致。
     - 下载：`hf_dl.py`，约 15 GB。
     - 按预注册规则剔除 2 张，不补选：106891（round_end 数与 meta 不符）和 2393035（回合号冲突，fail-closed）。剩下 18 train / 10 val。
   - **Sept iBUYPOWER Masters FML 2026（test）**：HLTV demo id 111955 / 111971 / 111972 / 112013 / 112032。
     - 下载：`dl_hltv_demo.py <id…>`，用 curl_cffi 模拟浏览器指纹，得到 `raw/hltv-demo-<id>.rar`。解压到 `demos/hltv-demo-<id>/`；当时用的解压工具没有记录。
     - .dem 的 sha256 见 `manifest-v1.json`。
     - **HLTV 目前被 Cloudflare 拦截**（2026-10-02 起，`/results` 和 `/events/archive` 都返回 403 "Just a moment"）。下载很可能需要人工浏览器，或者换别的镜像。
   - **Liquid–NRG**（development，不进入任何 split）：仓库 Release `demo-liquid-nrg-m2-mirage-v0`，按 README 的步骤用 `--tick-stride 8` 解析，放到 `derived-v4/liquid-vs-nrg-m2-mirage-s8`。
2. **解析**：`parse_v2.py`。stride 32，输出 anchor_ticks 和 lookback 帧，到 `derived-v2/<hltvNNNNNN|sept-*>/`。
3. **manifest 与检查**：`build_manifest_v2.py`（需要 `manifest-v1.json`）→ `manifest-v2.json`、`corpus-v2-checks.json`。然后跑 `geometry_check_v2.py`。
4. **区域补全**：`python -m agentob.map_event_prior_adapter --manifest <train-only manifest> --fit-zone-fill --fill-tag c14141tr18 --out runs-v2/zone-fill-v2.json`，只用 18 张 train。结果应与已提交的 `data/runs-v2/zone-fill-v2.json` 一致，schema 为 `…-k16-v1-c14141tr18`。
5. **逐场适配器**：把每个 entry 写成单条 manifest（参考 `data/runs-v2/manifests/`），然后在 `runs-v2/` 下逐个跑 `run_adapter_v2.sh <manifest>`，得到 samples、anchors、events 和 summaries。
6. **pair 表与打分器**（v2/v3）：
   - `python -m agentob.pair_scorer_v2 table --samples runs-v2/samples/*.jsonl --anchors runs-v2/anchors/*.jsonl --out runs-v2/pairs-v2.parquet`，sha256 应为 `0a1db101…7158`。
   - `cat runs-v2/events/*.jsonl > runs-v2/events-all.jsonl`。
   - `python -m agentob.pair_scorer_v2 score --table runs-v2/pairs-v2.parquet --events runs-v2/events-all.jsonl --out runs-v2/scorer-v3-validation.json --eval-split validation`，test 和 validation+test 同理。
   - 用 `summarize_v3.py` 查看。
7. **模型 pickle**（不进 git）：
   - `PYTHONPATH=src python scripts/export_contact_ranker_v3a.py --table runs-v2/pairs-v2.parquet --zone-fill runs-v2/zone-fill-v2.json --out models/pair_gbdt_v3a.pkl`。
   - 必须使用 **scikit-learn 1.9.1**。期望 sha256 `da1b96bb8473723aee7a8b971368021b7b1b5f0605fd4c4d1d792dfde08aa158`，459,794 字节。
   - 换 sklearn 版本可能导致字节不同，这时需要**有意地**更新 card。
   - 也可以直接从 Release 资产下载，见 PR 描述。
8. **v5 校准与 fold 模型**：
   - `PYTHONPATH=src python scripts/fit_contact_calibration_v5.py --table runs-v2/pairs-v2.parquet --zone-fill runs-v2/zone-fill-v2.json --full-model models/pair_gbdt_v3a.pkl --fold-dir models/v5 --out <json>`。
   - fold 0–5 的 sha256 记在 calibration JSON 的 `folds` 里。
   - 已提交的 JSON 里还多一个 `selected` 字段，由第 10 步写入。
9. **v4 导播 arm**：先按 tools README 用 `git archive` 准备 f94eb1e 快照，然后跑 `run_pre_v4.sh`、`run_arms_v4.sh off|on <derived…>` 和 `v4_eval.py`。
10. **v5**：
    - 先跑 `jobs/train_jobs_v5.txt`（train 用 OOF fold 模型），再跑 `v5_select_train.py` 选出 τ，写入 `selected`，并记录哈希。
    - 然后跑 `jobs/eval_jobs_v5.txt` 和 `v5_final_eval.py`，得到 `v5_results.json`。
    - 期望结果见 `docs/real-mirage-corpus/data/v5/`。
11. **测试**：`PYTHONPATH=src pytest -q`。当前是 322 passed，不需要任何 demo。

## 5. 已知注意事项（caveats）

- 只有一张图（Mirage）。train 和 val 都是 April patch 14141，test 是 Sept 14184/14185。几何只做了粗粒度占用检查：test 有 99.97% 的点落在 train 占用过的格子里，但这**不等于逐面几何相同**。
- 队伍在 train 和 val 之间有重叠（Spirit、Falcons、FURIA、Aurora、MOUZ）。val 全部来自 IEM Rio 2026。
- 区域是 AABB 加 k-means 补区，不是 navmesh。`los_proxy` 只是"朝向加距离"，**不是射线 LOS，也不是选手画面**。awpy 的 nav 产物和 demo 版本对不上，所以没有使用。
- 指标的 n 很小：test 只有 111 个 FB 回合，test 上的 CI 宽度约 ±5 个百分点。val 和 test 都已经被反复看过。
- FB 的回合归属用 ticks.parquet 里 ≤ 死亡 tick 的最近一帧所在的 round；比赛开始前的死亡会被排除。
- Jev 一侧没有跑：没有 `TYPESAFE_API_KEY`。`r1_compare` 还没有接上 `--contact-ranker`。
- 本地分支的提交作者是 `local <local@localhost>`，提交信息带 `local:` 前缀，都是同一条实验线。
- `pair_gbdt_v3a` 是一个 pickle，与 sklearn 版本绑定，加载前会做 sha 校验。calibration JSON 绑定的就是这个 artifact 的 sha。

## 6. 推荐的下一步

1. **直接针对 FB 前 3 秒的 local_anchor POV 选择**：在 FB −3s 时，local_anchor 胜出约 45%（val+test 合并 146/319）。可以做一个预测目标："这个 anchor 视角 3–5 秒内会不会出现首次交火"，或者一条考虑预卷时间的提前切换/锁定规则，并把它放在 local_anchor 这个 unit 内部评估。需要重新预注册，涉及 ladder 语义的改动要单独 review。
2. **新的 holdout**：从另一个赛事取 patch 14185 及之后的 Mirage 地图，场次在实验前冻结。当前 test 已经用过两次。HLTV 被 Cloudflare 拦，可以考虑 HF 镜像的新快照、FACEIT（需要 Downloads API 授权）或者人工下载。
3. **真实可见性检查**：用射线和地图几何（与 demo 同版本的 nav/BSP）替换 `los_proxy`，或者用 VOD/画面验证一个"屏幕上可见"的标签（见 `docs/vod-eval-r1r6/`）。
4. 不建议继续在当前 val/test 上调 τ 或 A/B 的规则。
5. 候选特征提案（未验证）：武器射程适配、护甲/头盔、弹匣/换弹、补枪支援、烟遮挡的 LOS、买枪状态，以及把经济类型作为 ladder 的候选先验。见 [`proposals/weapon-economy-context-v0.md`](proposals/weapon-economy-context-v0.md)；依据是用户提供的内部研究报告（2026-10-01），属定性材料。
6. 回合计划识别 / 教练视角提案（未验证）：在 Tree A 之前加计划层，包括计划阶段、计划类型、角色推断，以及 plan carrier（谁最可能先接触），用来改进 local_anchor 内部的 POV 选择。见 [`proposals/round-plan-recognition-v0.md`](proposals/round-plan-recognition-v0.md)。
7. 2026-10-02 讨论结论（建议，未验证，未写代码）：多线交火锚定主线 + watchlist、暂停态锁镜头、空窗画面策略（待定）、对枪胜率作为 Jev 预期观看价值的第三个分量、用 nav mesh + 视线替换 `distance/250`、按地图分别建模 Tree A。见 [`proposals/round-plan-recognition-v0.md` §8](proposals/round-plan-recognition-v0.md#8-2026-10-02-讨论结论建议未验证未写代码)。

## 7. 文件索引

- 代码：
  - `src/agentob/{contact_ranker,candidates,harness,state_builder,parse_demo,map_event_prior,map_event_prior_adapter,mirage_zones,pair_scorer,pair_scorer_v2}.py`
  - `src/agentob/engines/rule_baseline.py`
- 模型元数据：
  - `models/contact_ranker_pair_gbdt_v3a.{card.json,md}`
  - `models/contact_ranker_pair_gbdt_v3a.calibration.json`
- 脚本：`scripts/export_contact_ranker_v3a.py`、`scripts/fit_contact_calibration_v5.py`、`tools/real-mirage-corpus/`
- 测试：
  - `tests/test_contact_ranker.py`、`tests/test_contact_policy.py`
  - `tests/test_event_anchor_and_scorer.py`、`tests/test_motion_and_scorer_v2.py`、`tests/test_map_event_prior_adapter.py`
  - `tests/default_output_golden.py`
- 文档：
  - `docs/contact-ranker-v0.md`
  - `docs/map-event-prior-adapter-v0.md`（v1–v5 小节）
  - `docs/real-mirage-corpus/`（报告、预注册、数据）
