# AgentOB

CS2 自动 POV Observer MVP（离线 Demo 路径，**无需本机 CS2 客户端**）。

Stage 0：JSON fixtures → RuleBaseline → KEEP/SWITCH 决策。  
Stage 1：HLTV GOTV `.dem` → demoparser2 → parquet → GameStateBuilder（因果 ≤T）→ timeline。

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

树 A 回答「接下来世界会怎样」，把证据放进 `GameState.meta["tree_a"]`。树 B 是导播三问，由 `JevEditorialEngine`（`--engine jev`）一次问完：

1. **Choice**：下一秒最该给谁看，作为默认 POV。
2. **Score**（0 低 / 1 中 / 2 高）：这一刻值不值得看。低分抑制乱切。
3. **Noul**：离开当前 POV 有没有必要。高，并且过了最短停留、不在击杀补枪窗、也不是乒乓来回，才 `SWITCH`。1vX 仍由规则层跟少人方（`CLUTCH`），不交给 Noul。

前两名 Choice 概率差在 0.15 以内时记 `DUAL_STORY`：不盲信第一名，默认跟 Tree A 里 `t_contact_s` 更短的候选人，另一个放进 `watchlist`。另一条线的接触概率明显反超，或那一侧已经交火，才改跟另一边。判断写在 `Decision.meta`（概率、Score、Noul、watchlist），`engine` 字段为 `jev`。

契约：`docs/question-sheet-v0.md`。第一回合样例：`data/fixtures/liquid-nrg-mirage-r1/`。

没有 `TYPESAFE_API_KEY` 时引擎直接报错，不会访问网络。单元测试注入假客户端。实况调用需要可选依赖，密钥只放环境变量，不要写进仓库：

```bash
pip install -e ".[jev]"
export TYPESAFE_API_KEY=...   # 仅本机
python -m agentob.jev_smoke
# 或 agentob-jev-smoke
```

默认读取 Liquid–NRG Mirage R1 约 +10s 的树 A / 树 B 夹具，模型 `jev-1.13.0`。先前一次冒烟大约是 Choice malbsMd 0.56 vs JT 0.43（双故事，接触时钟更短的是 JT）、Score ~1.56、Noul（切离 Grim）~0.66。

## 有 .dem 时的下一步

1. 从 HLTV 下载一场职业 GOTV `.dem`，放到 `data/demos/`。
2. 解析（需 `demoparser2`）：

```bash
pip install "agentob[demo]"   # 或 pip install demoparser2
python -m agentob.parse_demo data/demos/your_match.dem -o data/derived/match1
# 或: agentob-parse data/demos/your_match.dem -o data/derived/match1
```

3. 对 derived 跑决策：

```bash
python -m agentob.harness \
  --ticks data/derived/match1/ticks.parquet \
  --events data/derived/match1/events.parquet \
  --every-n-ticks 32 \
  --engine rule \
  -o data/derived/match1
```

无 `.dem` / 未安装 demoparser2 时，`parse_demo` 会给出清晰错误，不会崩溃。

## 仓库结构

```text
src/agentob/          # models / parse_demo / state_builder / engines / harness / metrics
docs/question-sheet-v0.md
schemas/              # GameState、Decision、Tree A snapshot
tests/fixtures/       # Stage 0 DU JSON
data/fixtures/        # Tree A / Tree B 样例（Liquid–NRG Mirage R1）
data/demos/           # 放置 .dem（gitkeep）
data/derived/         # parquet / jsonl 输出（gitignore）
```

详见 `SCAFFOLD_NOTES.md`。
