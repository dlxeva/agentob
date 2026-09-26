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

覆盖：因果断言（未来事件不可见）、DU-01/02/03/04/08/10、Passthrough sanity。

## Harness（fixtures → timeline）

```bash
python -m agentob.harness --fixtures tests/fixtures -o data/derived
# 或
agentob-harness --engine rule --fixtures tests/fixtures
```

输出：`data/derived/decisions.jsonl` 与 `decisions_timeline.txt`。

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
schemas/              # GameState & Decision JSON Schema
tests/fixtures/       # Stage 0 DU JSON
data/demos/           # 放置 .dem（gitkeep）
data/derived/         # parquet / jsonl 输出
```

详见 `SCAFFOLD_NOTES.md`。
