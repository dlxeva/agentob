# AgentOB Scaffold Notes

**日期：** 2026-09-26  
**路径：** `/workspace/agentob`  
**对齐：** `cs2-ob-research/recommended-stack.md`、`decision-unit-seeds.md`、`AgentOB_Project_Master_v0.1.md`

## 已实现

| 模块 | 说明 |
|------|------|
| `pyproject.toml` | pydantic、polars；可选 `demoparser2`；pytest；Python ≥3.11 |
| `schemas/*.schema.json` | GameState / Decision JSON Schema v0 |
| `models.py` | Pydantic：GameState、Player、Bomb、Story、Decision |
| `parse_demo.py` | demoparser2 → ticks/events parquet；缺包/缺文件 graceful 报错 |
| `state_builder.py` | from_parquet / from_frames；`at(tick)` 仅 ≤T；`CausalLeakError` |
| `engines/base.py` | `DecisionEngine` Protocol |
| `engines/passthrough.py` | 始终 KEEP 当前或第一个存活 |
| `engines/rule_baseline.py` | DU-01,02,03,04,08,10 + ping-pong 守卫 |
| `harness.py` | CLI：fixtures 或 parquet → decisions.jsonl + timeline |
| `metrics.py` | ping-pong rate / dwell stats stubs |
| `tests/fixtures/` | 六个核心 DU JSON（含 expected action/target） |
| `tests/test_causal.py` | 未来事件不可见 |
| `tests/test_decision_units.py` | 核心 DU 硬断言 action+target，软断言 reason_codes |

### RuleBaseline 覆盖的 DU

1. **DU-01** Clutch few-side（1vX → lone）
2. **DU-02** Site anchor（`role=site_anchor` / tags + 人数）
3. **DU-03** Early round T bias（`round_phase=early` / `role=entry`）
4. **DU-04** Execute handoff（`execute_imminent` → CT anchor）
5. **DU-08** Switch cost / min dwell（marginal bump → KEEP）
6. **DU-10** Defuse hero（bomb defusing → defuser）
7. Ping-pong 短窗禁止来回（meta / history）

几何全部用 tags / role / meta，不依赖真实地图坐标精度。

## 未实现（有意后置）

- ~~真实 `.dem` 端到端跑通与人工抽查 timeline~~ → **done** (`data/derived/liquid-vs-nrg-m2-mirage/RUN.md`)
- DU-05..07, 09, 11–16 规则与 fixtures
- awpy 封装、地图区域/视线几何
- Jev / Learned / Hybrid 引擎
- 完整评测（Lead Time、Story Completion、Human OB agreement）
- Live Shadow、Camera Controller、GSI/VConsole
- HLTV 批量下载与合规自动化

## 如何接真实 dem

1. `pip install demoparser2`（或 `pip install -e ".[demo]"`）。
2. 将 GOTV `.dem` 放入 `data/demos/`。
3. `python -m agentob.parse_demo data/demos/X.dem -o data/derived/X`。
4. 用 `StateBuilder.from_parquet` 或 harness `--ticks/--events` 生成决策。
5. 若 demoparser2 字段名与 `state_builder` 假设不一致，在 `parse_demo` 或 builder 映射层补列名（`X/Y/Z`、`team_name`、`is_alive` 等）。
6. 回合边界 / `current_pov` 种子：MVP 用上一决策的 target；完整 round 状态机未做。

## 已知简化 / 风险

- Site anchor / execute 依赖 fixture tags，上真实 dem 需补距离/区域特征。
- Switch cost 的「候选分」在规则引擎内是启发式；真实 dem 需 Candidate Event Generator。
- demoparser2 需匹配当前 CS2 demo 版本的 wheel；若 pip 装不上，见阻塞记录。

## 安装验收（本机盒子）

- `python3 -m venv .venv && pip install -e ".[dev]"`：**成功**
- `demoparser2==0.42.0`（cp313 manylinux）：**已装上，无阻塞**
- `pytest -q`：**15 passed**
- 真实 dem 端到端：`liquid-vs-nrg-m2-mirage` → parse (~5.9s, stride 8) → harness (~19s, 5445 decisions) → `data/derived/liquid-vs-nrg-m2-mirage/`（见 RUN.md）
