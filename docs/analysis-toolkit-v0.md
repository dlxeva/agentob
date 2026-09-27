# 分析工具链 v0

Liquid vs NRG · Mirage（地图 2）从 demo 到画面优先审片的一条路径。策略旋钮、`CLEAR_P0`、Jev 阈值不在这里改。

当前优先是 **Tree A Candidate Event Set**（最多 K=3 个空间上分开的接触），不是把 Jev 扩成多事件 Choice。硬预测指标是 **First Blood Pre-roll**（回合第一次 `player_death` 之前 3s/2s/1s，Rule 是否已在击杀者或死者身上）。R1–R6 基线：**−3s 0/6，−2s 3/6，−1s 3/6**。`agree(Rule↔Jev)`、一致率、candidate、DEFAULT_KEEP 仍是诊断，不是质量分。见 [`first-blood-preroll-v0.md`](first-blood-preroll-v0.md) 与 [`eval-metrics-v0.md`](eval-metrics-v0.md)。

`.dem`、parquet、对照 jsonl 和双视角导出都在本机。仓库里只有方法、小夹具和 Release 下载说明。

## 地图

```text
GitHub Release 资产
  liquid-vs-nrg-m2-mirage.dem          data/demos/MANIFEST.md
        │  parse_demo --tick-stride 8
        ▼
ticks.parquet + events.parquet          data/derived/liquid-vs-nrg-m2-mirage/
        │
        ├─ harness --engine rule        整图 Rule 时间线（可选）
        │
        ▼
r1_compare  Rule vs Jev                 docs/r1-compare.md
        │  --rounds 1,4
        ▼
compare.md + decisions_*.jsonl
        │
        ├─ summarize_round_compares     docs/eval-metrics-v0.md
        │
        ▼
export_dual_pov_timeline.py            docs/watchable-dual-pov-v0.md
        │
        ▼
画面优先 scrub（Shots → 清单）          docs/ob-priority-ladder-v0.md
                                       docs/question-sheet-v0.md
```

| 步骤 | 读什么 | 写出什么（本机，gitignore） |
| --- | --- | --- |
| 取得 demo | Release，失败再走 HLTV | `data/demos/liquid-vs-nrg-m2-mirage.dem` |
| 解析 | 上面的 `.dem` | `ticks.parquet`、`events.parquet`、`parse_meta.json` |
| 整图 Rule | 两份 parquet | `decisions.jsonl`、`timeline.txt` |
| Rule vs Jev | 同一份世界（≤T） | `r1-compare-v5/`、`r4-compare-v5/` |
| 评测 | compare 目录 + parquet 或 clutch facts | `NOTES-r1-r4.md` |
| 双视角 | 两份 `decisions_*.jsonl` | `dual_pov_timeline.md` / `.csv` |
| 审片 | 镜头段，再下到 tick | 笔记留在 `data/derived/` |

契约与优先级不在这条命令里：问题单是 [`question-sheet-v0.md`](question-sheet-v0.md)，镜头梯子是 [`ob-priority-ladder-v0.md`](ob-priority-ladder-v0.md)。

`tests/fixtures/dual_pov/` 只给 `export_dual_pov_timeline` 的单元测试，不是这场比赛的时间线。没有从现有夹具再生出 R1/R4 审片表，所以仓库不放 `data/samples/` 下的 jsonl。要审这场，用下面的命令在本机导出。

## 0. 安装与 demo

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
```

只要跑测试、不解析 demo：`pytest -q`（不需要 `.dem`，也不需要 `TYPESAFE_API_KEY`）。

Release 已发布。Tag `demo-liquid-nrg-m2-mirage-v0`，页面 https://github.com/dlxeva/agentob/releases/tag/demo-liquid-nrg-m2-mirage-v0 ，文件 316605633 字节（约 302 MiB），SHA256 `d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`。HLTV demo id `111966` 回退见 [`../data/demos/MANIFEST.md`](../data/demos/MANIFEST.md)。

```bash
mkdir -p data/demos
curl -L -o data/demos/liquid-vs-nrg-m2-mirage.dem \
  https://github.com/dlxeva/agentob/releases/download/demo-liquid-nrg-m2-mirage-v0/liquid-vs-nrg-m2-mirage.dem
# optional verify:
echo 'd619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f  data/demos/liquid-vs-nrg-m2-mirage.dem' | sha256sum -c -
```

## 1. 解析 → parquet

树 A 只认 Mirage。`parse_meta.json` 里的 `map_name` 应为 `de_mirage`。`--tick-stride 8` 大约每 8 个 tick 留一帧（事件仍是全量）。

```bash
python -m agentob.parse_demo \
  data/demos/liquid-vs-nrg-m2-mirage.dem \
  -o data/derived/liquid-vs-nrg-m2-mirage \
  --tick-stride 8
```

目录：

- `data/derived/liquid-vs-nrg-m2-mirage/ticks.parquet`
- `data/derived/liquid-vs-nrg-m2-mirage/events.parquet`
- `data/derived/liquid-vs-nrg-m2-mirage/parse_meta.json`

## 2. 整图 Rule 时间线（可选）

`r1_compare` 不读这一步的 jsonl，它自己从 parquet 建状态。这一步是整场 Rule baseline 的人类时间线。

```bash
python -m agentob.harness \
  --ticks data/derived/liquid-vs-nrg-m2-mirage/ticks.parquet \
  --events data/derived/liquid-vs-nrg-m2-mirage/events.parquet \
  --every-n-ticks 32 \
  --engine rule \
  --quiet \
  -o data/derived/liquid-vs-nrg-m2-mirage
```

## 3. Rule vs Jev（R1 与 R4）

口径：同一世界、同一候选、同一套守卫；两边的镜头各自演化。分层（state / hold / value / timing / candidate / latency）见 [`r1-compare.md`](r1-compare.md)。

R1 是这场开发样本里的高一致回合，R4 是高分歧回合。要另一个高一致回合，把 `6` 放进 `--rounds`（`--rounds 1,4,6`）。这些比例不是调参目标。

没有密钥时用 mock，只证明链条，**不是效果报告**，也不会复现实况笔记里的一致率：

```bash
python -m agentob.r1_compare \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --rounds 1,4 \
  --out-root data/derived/liquid-vs-nrg-m2-mirage \
  --out-suffix compare-v5 \
  --jev-mode mock
```

实况（密钥只放环境变量，不要写进仓库）：

```bash
pip install -e ".[jev]"
TYPESAFE_API_KEY=... python -m agentob.r1_compare \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --rounds 1,4 \
  --out-root data/derived/liquid-vs-nrg-m2-mirage \
  --out-suffix compare-v5 \
  --jev-mode live
```

写出：

- `data/derived/liquid-vs-nrg-m2-mirage/r1-compare-v5/decisions_rule.jsonl`
- `data/derived/liquid-vs-nrg-m2-mirage/r1-compare-v5/decisions_jev.jsonl`
- `data/derived/liquid-vs-nrg-m2-mirage/r1-compare-v5/compare.md`
- `data/derived/liquid-vs-nrg-m2-mirage/r4-compare-v5/` 下同样三份

`--out-suffix` 只是目录名。另一次本机运行可以用别的后缀（例如 `compare-review`），避免盖掉还要留的目录。只跑第一回合、且目录名用 `r1-compare` 时，见 [`r1-compare.md`](r1-compare.md) 里的单回合命令。

`--jev-mode auto` 在没有密钥时仍写 Rule，`decisions_jev.jsonl` 为空，双视角还不能审。

`compare.md` 开头的 `identical world snapshots` 应为 yes，state 层应为 0。

## 4. 评测

一致率、candidate、下包前 DEFAULT_KEEP、post-plant clutch 的记法见 [`eval-metrics-v0.md`](eval-metrics-v0.md)。post-plant clutch 只对照全局 1vX（一方恰好 1 人存活，另一方至少 2 人），不用 reason code，也不用下包后最常见的 POV。缺日志记 unknown / error，不补 0。

有 parquet 时，对刚写的 R1/R4 目录出笔记，并导出 clutch 事实（事实文件很小，但仍放在 gitignore 的 derived 下；不要为了 CI 把 demo 或 parquet 提交进来）：

```bash
python scripts/summarize_round_compares.py \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --rounds 1,4 \
  --suffix compare-v5 \
  --emit-clutch-facts data/derived/liquid-vs-nrg-m2-mirage/clutch_facts_r1_r4.json \
  -o data/derived/liquid-vs-nrg-m2-mirage/NOTES-r1-r4.md
```

R1–R6、后缀 `compare-v2` 的再生命令在 [`eval-metrics-v0.md`](eval-metrics-v0.md)。没有 parquet 时，把已有的 `clutch_facts.json` 传给 `--clutch-facts`。

## 5. 双视角导出

导出只读两份 jsonl，不读 `compare.md`，也不需要 demo。

```bash
python scripts/export_dual_pov_timeline.py \
  --compare-dir data/derived/liquid-vs-nrg-m2-mirage/r1-compare-v5 \
  --format both

python scripts/export_dual_pov_timeline.py \
  --compare-dir data/derived/liquid-vs-nrg-m2-mirage/r4-compare-v5 \
  --format both
```

默认写到该目录的 `dual_pov_timeline.md`。`--format both` 再写旁边的 `dual_pov_timeline.csv`。

本表的 `agree` 只比最终 `target_player_id`。`compare.md` 的一致还要求 KEEP/SWITCH 相同。两套定义不要混用。列、镜头段和空 event id 的含义见 [`watchable-dual-pov-v0.md`](watchable-dual-pov-v0.md)。

## 6. 画面优先 scrub

先看镜头段，再看日志。理由不能推翻一个已经看得出的坏画面。清单四项：铺垫、覆盖、切早、空等。官方 VOD 只说明转播把镜头放在哪，不是 Rule 或 Jev 的标准答案，也不能据此改阈值。

Mirage 这场的 VOD（fl0m，地图 2 从约 3h2m17s 起）：https://www.twitch.tv/videos/2883914186?t=3h2m17s

建议顺序：

1. 打开 `r1-compare-v5/dual_pov_timeline.md` 的 **Shots**，从上到下。R1 用来看「两边同镜时，铺垫和覆盖是否仍难看」。
2. 打开 `r4-compare-v5/dual_pov_timeline.md` 的 **Shots**。先扫两边一致的开局，再只 scrub `agree` 为否、或动作不同的段。
3. 某一段要细看，再打开该段的 **Ticks**，对照同目录 `compare.md` 的分歧层。
4. 笔记写在 `data/derived/` 下。不要把 demo、parquet 或大段 jsonl 提交进 git。

逐步清单和人工回放在 [`watchable-dual-pov-v0.md`](watchable-dual-pov-v0.md)。

## 7. First Blood Pre-roll（不需要 .dem）

审计语料在 [`oracle-raw-demo-r1-r6/`](oracle-raw-demo-r1-r6/README.md)。黄金检查只读 CSV：

```bash
python -m agentob.eval_preroll --check-golden
```

有本机 decisions jsonl 和 events parquet 时，同一模块可以重算覆盖率。口径、R4 tick 21080，以及从 Release dem 再生的命令在 [`first-blood-preroll-v0.md`](first-blood-preroll-v0.md)。

## 相关文档

| 文档 | 内容 |
| --- | --- |
| [`first-blood-preroll-v0.md`](first-blood-preroll-v0.md) | 硬指标：First Blood Pre-roll；R1–R6 基线；R4 tick 21080 |
| [`oracle-raw-demo-r1-r6/README.md`](oracle-raw-demo-r1-r6/README.md) | 独立重解析的审计语料（对照 Release dem） |
| [`../data/demos/MANIFEST.md`](../data/demos/MANIFEST.md) | Release 下载、SHA256、HLTV 回退、比赛与 VOD |
| [`r1-compare.md`](r1-compare.md) | 同一世界输入下的 Rule vs Jev |
| [`eval-metrics-v0.md`](eval-metrics-v0.md) | 诊断尺子、clutch 事实、Jev 账本 |
| [`watchable-dual-pov-v0.md`](watchable-dual-pov-v0.md) | 双视角镜头段与画面优先清单 |
| [`ob-priority-ladder-v0.md`](ob-priority-ladder-v0.md) | 先事件、再 POV、最后 KEEP/SWITCH |
| [`question-sheet-v0.md`](question-sheet-v0.md) | 树 A / 树 B 问题单（Choice、Score、Noul） |
