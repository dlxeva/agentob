# AgentOB
**过程任务实验（2026-10-11，未采纳）：** [三个案例与两场对照结果](docs/research/process-task-results-v1.md)。H0过程/任务状态已补，三个镜头未改善，默认Rule保持；短镜减少与漏镜代价单独列出。

**第二阶段测试准备（2026-10-07）：** [实机测试包说明](docs/cs2-phase2-test-kit-v1.md)。已补本机GSI探测和因果单步联调；连续自动接手仍待真实播放时钟与程序切人接口验收。


**2026-10-06阶段收口：默认Rule，Jev暂停，实验代码与结果保留。** 当前成果、未解决问题、验证和恢复方式见[阶段检查点](docs/phase-checkpoint-20261006.md)。后文保留各历史模块的使用说明，不能据历史排名或调用结果认定整场导播质量已达标。

**后续验证路线已登记（2026-10-07）：2D → CS2 demo实时决策 → 直播观战。** [接入计划](docs/cs2-integration-plan-v1.md)明确：第二阶段只释放当前及过去信息，AI随播放当场切人，禁止预先算完整镜头时间线作为验收。计划已保存；本机接口探测与单步联调已准备，执行接口仍待实机验证。

CS2 自动 POV Observer MVP（离线 Demo 路径，**无需本机 CS2 客户端**）。

Stage 0：JSON fixtures → RuleBaseline → KEEP/SWITCH 决策。  
Stage 1：HLTV GOTV `.dem` → demoparser2 → parquet → GameStateBuilder（因果 ≤T）→ timeline。

## 本仓库的 demo（Liquid vs NRG · Mirage）

样本是 iBUYPOWER Masters FML 2026，Liquid vs NRG，地图 2 `de_mirage`。文件 `liquid-vs-nrg-m2-mirage.dem` 为 316605633 字节（约 302 MiB），不进 git 历史。Release 已发布：

- Tag：`demo-liquid-nrg-m2-mirage-v0`
- 页面：https://github.com/dlxeva/agentob/releases/tag/demo-liquid-nrg-m2-mirage-v0
- 下载：https://github.com/dlxeva/agentob/releases/download/demo-liquid-nrg-m2-mirage-v0/liquid-vs-nrg-m2-mirage.dem
- SHA256：`d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`

```bash
mkdir -p data/demos
curl -L -o data/demos/liquid-vs-nrg-m2-mirage.dem \
  https://github.com/dlxeva/agentob/releases/download/demo-liquid-nrg-m2-mirage-v0/liquid-vs-nrg-m2-mirage.dem
# optional verify:
echo 'd619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f  data/demos/liquid-vs-nrg-m2-mirage.dem' | sha256sum -c -
```

校验、HLTV demo id `111966` 回退、比赛与 VOD：[`data/demos/MANIFEST.md`](data/demos/MANIFEST.md)。  
从解析到 Rule/Jev 对照、评测和双视角审片：[`docs/analysis-toolkit-v0.md`](docs/analysis-toolkit-v0.md)。  
硬预测指标 First Blood Pre-roll（R1–R6：−3s 0/6，−2s 3/6，−1s 3/6）与审计语料：[`docs/first-blood-preroll-v0.md`](docs/first-blood-preroll-v0.md)。不需要 `.dem` 即可跑 `python -m agentob.eval_preroll --check-golden`。  
真实 Mirage 语料实验 v0–v5（map prior / pair 排序器 / 导播内 contact ranker 与策略，全部默认 OFF）：接手说明 [`docs/HANDOFF-real-mirage-v5.md`](docs/HANDOFF-real-mirage-v5.md)，报告与预注册 [`docs/real-mirage-corpus/`](docs/real-mirage-corpus/README.md)，脚本 `tools/real-mirage-corpus/`。  
VOD 多模态评测（转播画面侧，离线评测用）：[`docs/vod-eval-r1r6/`](docs/vod-eval-r1r6/)。含 tick↔VOD 标定、事件级数据表、Case Book 与逐问汇总；管线脚本在 `tools/vod-eval/`。

## 安装

```bash
cd /workspace/agentob
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

> 若系统 Python 为 PEP 668 externally-managed，必须使用 venv（如上）。

仅跑规则/测试（不装 demoparser2）：

```bash
pip install -e .
pip install pytest
```

## 跑测试（无需任何 .dem）

```bash
cd /workspace/agentob
pytest -q
```

覆盖：因果断言（未来事件不可见）、DU-01/02/03/04/08/10、Passthrough sanity、JevEditorial（mock，不需要 `TYPESAFE_API_KEY`）。

## Harness（fixtures → timeline）

```bash
python -m agentob.harness --fixtures tests/fixtures -o data/derived
# 或
agentob-harness --engine rule --fixtures tests/fixtures
```

输出：`data/derived/decisions.jsonl` 与 `decisions_timeline.txt`。

引擎选择：`--engine rule`（默认）、`passthrough`、`jev`。

## JevEditorial（树 A → 树 B）

树 A 回答「接下来世界会怎样」，把证据放进 `GameState.meta["tree_a"]`。树 B 是导播。TypeSafe 同一次请求里的题目彼此独立，所以 `JevEditorialEngine`（`--engine jev`）把对象写进题干，而不是让 Score/Noul 去读 Choice：

1. **Choice**：在当前主事件绑定的 POV 里，哪个视角最能把这件事讲清楚（不是全场谁更像要杀人）。
2. **Score(X)**：未来一段 horizon 里跟住 X 的预期观看价值（击杀只是其中一项，还要看事件分量和因果能不能看懂）。
3. **Noul(Current→X)**：从当前 POV 切到这一个 X，收益够不够付打断当前故事的成本。

代码再合成 KEEP/SWITCH。死亡、无效目标和时间倒退是 Hard Guard。最短停留、乒乓和普通故事延续是 Soft Guard，明确的 P0 可以盖过它们；Soft 真的拦住一次 P0 切换时会打日志。当前 POV 自己的交战/补枪窗是 P0 Engagement Lock，用来把这场讲完。全局 1vX 跟少人方（`CLUTCH`）；局部一守多攻是另一条 Local Anchor，不会被记成全局 clutch。

前两名 Choice 概率差在 0.15 以内时记 `DUAL_STORY`：镜头承诺一条主线（默认接触时钟更短的那条），另一条进 `watchlist`，并写明升级条件（对线接触概率反超、那一侧交火、或 Choice 领先超过 0.15）。概率只是来回晃、条件没满足时，不每 tick 对切。

`Decision.confidence` 只保留 Choice 模型自己的置信度。规则优先级、概率分布、观赏 Score 分开放。Jev 的建议动作（守卫之前）和守卫放行后的最终动作也分开记在 `Decision.meta`。发给模型的树 A 会丢掉分析备注，以及 tick 晚于 T 的 notes / evidence / summary / 事件；`tick: null` 不会进请求。

契约：`docs/question-sheet-v0.md`。第一回合样例：`data/fixtures/liquid-nrg-mirage-r1/`。

没有 `TYPESAFE_API_KEY` 时引擎直接报错，不会访问网络。单元测试注入假客户端。实况调用需要可选依赖，密钥只放环境变量，不要写进仓库：

```bash
pip install -e ".[jev]"
export TYPESAFE_API_KEY=...   # 仅本机
python -m agentob.jev_smoke
# 或 agentob-jev-smoke
```

默认读取 Liquid–NRG Mirage R1 约 +10s 的模型可见夹具（`tick` 640，freeze_end 记为 0），模型 `jev-1.13.0`。事后备注在 `tree_a_t10_analyst.json`，不会被这条命令读入。早先一次冒烟的 Choice 大约是 malbsMd 0.56 vs JT 0.43，但那次用的是泄漏了 +15s 走位和后来 A 点下包的夹具，不能当作无前瞻证据。按双故事规则，第一次承诺跟接触时钟更短的 JT，malbsMd 留在 watchlist；Score / Noul 要按「跟 JT」「离开 Grim 去跟 JT」分别问。

## Round-1 Rule vs Jev（同一世界输入）

自动树 A 和双臂对照不读手填夹具。决策 tick 来自本机 `data/derived/liquid-vs-nrg-m2-mirage/` 里的 `ticks.parquet` / `events.parquet`。这份目录由 Release 上的 `liquid-vs-nrg-m2-mirage.dem` 解析而来（下载见 [`data/demos/MANIFEST.md`](data/demos/MANIFEST.md)）。`.dem`、parquet 和 derived 输出留在本机，不进 git。每个 tick 只把 ≤T 的 `GameState` 交给 `build_tree_a` 和 `generate_candidates`。Rule 与 Jev 共用这份世界、候选和守卫配置；镜头、story、watchlist 各自演化。

没有密钥时 `pytest` 用 mock，不访问网络。实况效果报告要等本机 derived 数据和 `TYPESAFE_API_KEY` 都在。整条方法见 [`docs/analysis-toolkit-v0.md`](docs/analysis-toolkit-v0.md)；对照口径见 `docs/r1-compare.md`。有数据时的效果命令是：

```bash
TYPESAFE_API_KEY=... python -m agentob.r1_compare \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --jev-mode live \
  -o data/derived/liquid-vs-nrg-m2-mirage/r1-compare
```

写出 `decisions_rule.jsonl`、`decisions_jev.jsonl` 和 `compare.md`。

汇总脚本 `scripts/summarize_round_compares.py` 里的一致率、candidate 计数和 DEFAULT_KEEP 只是诊断。post-plant clutch 只认独立的全局 1vX 事实，不用最常见 POV。见 `docs/eval-metrics-v0.md`。

同一回合要并排审 Rule 与 Jev 的镜头，而不只看 `compare.md` 的 tick 表。优先一个高一致回合（R1 或 R6）加高分歧的 R4。步骤见 `docs/watchable-dual-pov-v0.md`，命令汇总在 [`docs/analysis-toolkit-v0.md`](docs/analysis-toolkit-v0.md)。本机已有 `r1-compare-v5` 时：

```bash
python scripts/export_dual_pov_timeline.py \
  --compare-dir data/derived/liquid-vs-nrg-m2-mirage/r1-compare-v5
```

## 解析本仓库的 Mirage demo

1. 把 Release 上的 `liquid-vs-nrg-m2-mirage.dem` 放到 `data/demos/`（地址、SHA256、HLTV 回退见 [`data/demos/MANIFEST.md`](data/demos/MANIFEST.md)）。
2. 解析（需 `demoparser2`）：

```bash
pip install "agentob[demo]"   # 或 pip install demoparser2
python -m agentob.parse_demo \
  data/demos/liquid-vs-nrg-m2-mirage.dem \
  -o data/derived/liquid-vs-nrg-m2-mirage \
  --tick-stride 8
# 或: agentob-parse data/demos/liquid-vs-nrg-m2-mirage.dem -o data/derived/liquid-vs-nrg-m2-mirage --tick-stride 8
```

3. 对 derived 跑整图 Rule 时间线：

```bash
python -m agentob.harness \
  --ticks data/derived/liquid-vs-nrg-m2-mirage/ticks.parquet \
  --events data/derived/liquid-vs-nrg-m2-mirage/events.parquet \
  --every-n-ticks 32 \
  --engine rule \
  -o data/derived/liquid-vs-nrg-m2-mirage
```

R1/R4 的 Rule vs Jev、评测和双视角导出见 [`docs/analysis-toolkit-v0.md`](docs/analysis-toolkit-v0.md)。

无 `.dem` / 未安装 demoparser2 时，`parse_demo` 会给出清晰错误，不会崩溃。换一场别的 GOTV 时，同样放到 `data/demos/`（该目录下的 `*.dem` 已被 gitignore），再把路径换进上面的命令。

## 仓库结构

```text
src/agentob/          # models / parse_demo / state_builder / tree_a / engines / harness / r1_compare
scripts/export_dual_pov_timeline.py
scripts/summarize_round_compares.py
docs/analysis-toolkit-v0.md   # 下载后的整条分析路径
docs/question-sheet-v0.md
docs/r1-compare.md
docs/eval-metrics-v0.md
docs/watchable-dual-pov-v0.md
docs/ob-priority-ladder-v0.md
docs/HANDOFF-real-mirage-v5.md   # real Mirage v0–v5 接手说明
docs/real-mirage-corpus/      # 报告、预注册、manifest、结果 JSON（小文本）
docs/proposals/               # 未验证的提案：weapon-economy-context-v0.md、round-plan-recognition-v0.md
tools/real-mirage-corpus/     # 语料下载/解析/评测脚本（研究用）
schemas/              # GameState、Decision、Tree A snapshot
tests/fixtures/       # Stage 0 DU JSON；dual_pov 仅导出器单测
data/fixtures/        # Tree A / Tree B 样例（Liquid–NRG Mirage R1）
data/demos/           # 本机 .dem（gitignore）。样本从 Release 下载，见 MANIFEST.md
data/derived/         # parquet / jsonl / 对照输出（gitignore）
```

详见 `SCAFFOLD_NOTES.md`。
