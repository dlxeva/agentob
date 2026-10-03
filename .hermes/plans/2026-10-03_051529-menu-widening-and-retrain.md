# 计划：把「菜单」放宽（绑定档）+ 在放宽后的菜单上重训价值模型

> ## ⚠️ 执行记录（Step 1 已完成，2026-10-03，commit `481f67e`）
>
> **Step 1 查出的问题比预期严重，且推翻了本计划的两处前提。**
>
> ### 一、分母被换掉了（真 bug，已修）
> `evaluate` 的 `menu_col` 一列干两件事（筛行 + 当掩码）→ 行集变 → `oracle_mean` /
> `random_mean` 跟着变 → 两个百分比不可比。
> **第二层更隐蔽**：并列第一产出多行，**按行求均值**等于给并列多的时点更大权重，
> 而并列结构随各臂掩码而变 → 分母再次被换。实测 `oracle_mean` 有 **6 个不同取值**。
> 已修成「行集用 `row_col`、掩码用 `menu_col`、**一律按时点聚合**」，现在各只剩 1 个值。
>
> ### 二、⬛ 撤回：「光扩菜单不重训是负收益（34.4%→30.9%）」
> **那个下降是测量 bug。** 修正后放宽菜单对**所有臂**都是正收益
> （GBDT **+9.6pp** @H=1s / **+7.4pp** @H=3s）。
> **→ 下面 Step 5 的「必须与重训同做」前提不成立。重训仍值得做，但不再是"否则更糟"。**
>
> ### 三、绑定档的价码更新
> 上限 **51.3% → 80.5%**，即 **+29.2pp**（旧报的 71.3% / +27pp 已作废）。
>
> ### 四、修正后的基准表（H=1s，1176 时点，同一批行、同一分母）
>
> | 臂 | 已抓可达空间 | 命中第一 |
> |---|---|---|
> | oracle(参与者内) | **80.5%** | 87.5% |
> | **GBDT(参与者内)** | **42.4%** | 67.1% |
> | oracle(菜单内) | 51.3% | 73.5% |
> | GBDT(菜单内) | 32.8% | 63.3% |
> | LR(参与者内) | 30.7% | 62.4% |
> | rule | **24.1%** | 60.5% |
> | distance | 10.7% | 72.8% |
>
> H=3s 同向：oracle(参与者内) 80.4% / GBDT(参与者内) 34.7% / oracle(菜单内) 51.3% /
> GBDT(菜单内) 27.3% / rule 21.4% / distance 10.8%
>
> **模型在菜单内仍明显赢 rule（+18.3pp @1s）；但离扩后上限仍远（只有 53%）。**
>
> **→ Step 5 的验收线按新基准上调：`GBDT(参与者内)` 目标从 "≥55%" 改为 **"≥65%"**
> （因为扩菜单本身已把 GBDT 推到 42.4%，重训要证明的是额外增益）。**

- 计划文件：`.hermes/plans/2026-10-03_051529-menu-widening-and-retrain.md`
- 仓库：`/Volumes/ORICO/Projects/agentob`（分支 `main`，PRIVATE）
- 上游结论：`docs/menu-cost-v0.md`、`docs/menu-recall-attribution-v0.md`、`DECISIONS.md` D-019 / D-020 / D-021

---

## 0. Goal

**一句话**：让候选名单不再丢掉"上帝视角认为该看、而且离敌人很近"的玩家 ——
先把**绑定档**（菜单提到了他、却没把 POV 绑给他）修掉，把可达上限从 44% 推到 ~71%，
再在放宽后的菜单上重训价值模型，把模型实际拿到的分数从 30.9% 推上去。

**验收指标（唯一）**：`oracle(菜单内)` / `oracle(参与者内)` 在
`tools/oracle/learned_value.py` 的输出里 —— 绑定档修好后应 ≥ **65%**；
模型（重训后）应 ≥ **55%**。

---

## 1. Current context / assumptions

### 1.1 这个仓库是什么

CS2 自动导播（虚拟摄像师）。目录：

```
src/agentob/                 # 引擎
  candidates.py              # 候选生成（菜单就是这里产生的）
  engines/rule_baseline.py   # 手写规则臂（"Rule"）
  engines/jev_editorial.py   # LLM 臂（"Jev"）
  harness.py, state_builder.py, models.py
tools/
  oracle/learned_value.py    # 价值模型 + 菜单对照（本计划的主战场）
  arm-compare/run_arms.py    # 跑批 + 写决策日志
  judge/                     # 评测契约（新尺子）
tests/                       # pytest，基线 3 failed / 330 passed / 2 skipped
docs/                        # 所有结论文档
DECISIONS.md  SNAPSHOT.md  PROGRESS.md  FRAMING.md   # 治理层
```

跑批语料在 **`/Volumes/ORICO/Projects/agentob-corpus/derived-v2/`**（外置盘，必须先确认已挂载）。
venv 在 `/Volumes/ORICO/Projects/agentob/.venv`（已装 scikit-learn）。

### 1.2 已经测出来的东西（不要重测）

| 事实 | 数字 |
|---|---|
| 上帝第一名在菜单 `player_id` 里 | **47.4%** |
| 不在菜单，且离敌人 > 1200（规则没看错）| 8.0% |
| **不在菜单，离敌人 ≤ 1200：菜单提到了他、却绑给了别人** | **24.7%** ← 本计划要修 |
| **不在菜单，离敌人 ≤ 1200：菜单压根没提** | **19.9%** ← 本计划**不做** |
| 把菜单从 `player_id` 扩到 `participants` 后的上限 | 44.4% → **71.3%**（H=1s）/ 46.7% → **72.4%**（H=3s）|
| 但同一改动下模型反而降 | GBDT 34.4% → **30.9%** |

### 1.3 ⚠️ 三个必须先处理的前提问题（这就是 Step 1 和 Step 2 存在的理由）

**(a) 宽/窄两个对照数学上不可能。**
`oracle_mean` 在窄臂是 0.965、在宽臂是 0.946；`picked_mean` 窄 0.693、宽 0.679。
**宽臂的候选集是窄臂的超集，max 只能升不能降。** 说明两臂**不是在同一批行上打分**的
（`evaluate` 的 `menu_col` 过滤把行集也换了）。
**→ 在修掉之前，71.3% 这个数是不可信的。Step 1 必须修。**

**(b) 菜单是近似的。** `tools/oracle/learned_value.py` 现在用
`candidates[].participants`（事件的参与者）当"菜单提到了谁"。
但引擎真正允许切的 POV 是 `candidates[].pov_options[].player_id`。
两者对 contact 候选恰好相同，对别的候选类型不一定。
**→ Step 2 改成读真字段。**

**(c) `pov_options` 已经算好了，只是被日志丢掉了。**
`rule_baseline.py:137` 写的是 `"generated_candidates": [item.as_dict() for item in generated]`，
`GeneratedCandidate.as_dict()` 是 `asdict(self)` → **包含 `pov_options`**。
是 `tools/arm-compare/run_arms.py:188` 在写日志时把它**裁掉了**。
**→ Step 2 只需把这一处补回来。**

### 1.4 绑定点在哪（代码事实）

`src/agentob/candidates.py:482` `_contact_candidate()`：

```python
    options: list[PovOption] = []
    for player, threat in ((attacker, defender), (defender, attacker)):
        ...
        options.append(PovOption(player_id=player.id, expression=score, ...))
    options.sort(key=lambda opt: (-opt.expression, opt.player_id))
    focus = options[0]                       # ← 绑定 = expression 最高的那一个
    ...
    return GeneratedCandidate(
        type="approaching_contact",
        player_id=focus.player_id,           # ← 只有它进了 player_id
        participants=[attacker.id, defender.id],
        pov_options=options,                 # ← 另一个 POV 在这里，下游看不见
        ...)
```

**`pov_options` 里两个 POV 都在。** 所以"绑定档"的修法有两种，本计划选后者：

- ❌ 改 `focus` 的排序规则 —— 会把人类先验再写死一层，且无法验证
- ✅ **让下游能看见 `pov_options`，由选择器在它们之间挑** —— 复用已有数据，改动面小

### 1.5 假设

- 外置盘 `/Volumes/ORICO` 已挂载（`ls /Volumes/ORICO/Projects/agentob-corpus/derived-v2 | head`）。
- 跑批产物 `ab-cfg-orig` 与 split 文件 `hf-selection-v2.json` 仍在原位。
- **不碰** `_spatially_distinct_pairs`（那是 19.9% 的召回缺口，本计划明确不做）。

---

## 2. Architecture / proposed approach

三步走，每步都能独立验证：
**先修测量**（同一批行上比宽窄，否则一切结论不可信）→
**让日志带上真菜单**（`pov_options`），把 71.3% 的近似值换成真值 →
**在引擎里开一个默认关闭的开关**，让 Rule 也能选 `pov_options` 里的另一个 POV，
然后在这个放宽后的菜单上重训价值模型。

每一步都遵守本仓库既有纪律：**默认路径输出必须逐字节不变**（靠 `tests/default_output_golden.py` 证明），
新行为一律进 flag，flag 默认 OFF。

---

## 3. Step-by-step tasks

> 每个 Step 都按 TDD：写失败测试 → 跑测试看它失败 → 最小实现 → 跑测试看它通过 → commit。
> 所有命令都在 `/Volumes/ORICO/Projects/agentob` 下执行，用 `.venv/bin/python`。

---

### Step 1 —— 修测量：宽/窄必须在同一批行上打分

**为什么**：见 §1.3(a)。现在 `evaluate(df, score, label, menu_col)` 用 `menu_col` **同时**
过滤行、又当可选项掩码，导致两臂行集不同，宽臂反而更低 —— 这个方向错误正是 D-021 记的类型。

**1.1 写失败测试** `tests/test_menu_eval_nested.py`（新文件）：

```python
"""宽菜单的候选集是窄菜单的超集 → 同一批行上，宽臂的 picked 只能 >= 窄臂。

这是 D-021「方向正确」检查的可执行版本：放松约束后指标下降 = 测量错了，不是结论。
"""
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "oracle"))
from learned_value import evaluate  # noqa: E402


def _df():
    """2 场 × 2 时点 × 3 玩家。menu_known 全 True。

    in_menu_any ⊇ in_menu（这是引擎事实）。
    y 刻意设计成：真正的第一名「c」只在 in_menu_any 里，
    所以宽臂应该能挑到它、窄臂挑不到。
    """
    rows = []
    for m in ("m1", "m2"):
        for t in (100, 200):
            spec = [
                # player, y,   in_menu, in_menu_any, score
                ("a", 0.2, True,  True,  0.50),
                ("b", 0.3, True,  True,  0.40),
                ("c", 1.0, False, True,  0.90),   # 只有宽菜单能选到
            ]
            for p, y, im, ia, s in spec:
                rows.append({"match": m, "tick": t, "player": p, "y": y,
                             "oracle_top": 1.0, "has_signal": True,
                             "menu_known": True, "in_menu": im, "in_menu_any": ia,
                             "s": s, "is_distance_pick": False, "is_rule_pick": False})
    return pd.DataFrame(rows)


def test_widening_never_lowers_picked_mean():
    df = _df()
    narrow = evaluate(df, "s", "narrow", menu_col="in_menu")
    wide = evaluate(df, "s", "wide", menu_col="in_menu_any")
    assert wide["n"] == narrow["n"], "两臂必须在同一批时点上"
    assert wide["picked_mean"] >= narrow["picked_mean"], (
        f"放宽菜单后选中者价值下降（{narrow['picked_mean']} -> {wide['picked_mean']}）"
        "—— 超集不可能更低，说明行集没对齐"
    )
    assert wide["oracle_mean"] == narrow["oracle_mean"], "同一批行 → 上限必须相同"
    assert wide["random_mean"] == narrow["random_mean"], "同一批行 → 随机基线必须相同"
```

**1.2 跑它，确认失败**：

```bash
cd /Volumes/ORICO/Projects/agentob
.venv/bin/python -m pytest tests/test_menu_eval_nested.py -q
```

预期（当前代码）：
```
FAILED tests/test_menu_eval_nested.py::test_widening_never_lowers_picked_mean
AssertionError: 放宽菜单后选中者价值下降（... -> ...）—— 超集不可能更低，说明行集没对齐
```
（若报的是 `oracle_mean` 那条断言失败，同样算失败，说明 bug 存在。）

**1.3 最小实现** —— 改 `tools/oracle/learned_value.py` 的 `evaluate`（约 384–421 行）。

把签名拆成两个概念：**行集用最宽的那一列，掩码用各臂自己的列。**

```python
def evaluate(df: pd.DataFrame, score_col: str, label: str,
             menu_col: str | None = None, row_col: str | None = None) -> dict:
    """对一个打分列做排名评估（只在"有信号"的时点上）。

    `menu_col` = 这一臂**允许挑**的玩家掩码（in_menu / in_menu_any）。
    `row_col`  = **参与打分**的行集掩码；必须宽于等于所有待比臂的 menu_col。
                两臂比大小时传同一个 row_col，否则行集不同、分母不同，比较无意义。
    """
    sig = df[df["has_signal"]].copy()
    rowc = row_col or menu_col
    if rowc:
        sig = sig[sig["menu_known"] & sig[rowc]]
    if sig.empty:
        return {"label": label, "n": 0}
    sc = sig[score_col]
    if menu_col and menu_col != rowc:
        sc = sc.where(sig[menu_col], float("-inf"))     # 不许选的打 -inf
    sig["_sc"] = sc
    sig["rank"] = sig.groupby(["match", "tick"])["_sc"].rank(ascending=False, method="min")
    # tie-aware：并列第一只保留一行，避免同一组贡献多行把均值稀释
    top = sig[sig["rank"] == 1].sort_values(["_sc"], ascending=False) \
                             .drop_duplicates(["match", "tick"])
    n = len(top)
    hit = float((top["y"] >= top["oracle_top"] - 1e-9).mean())
    oracle_mean = float(top["oracle_top"].mean())
    picked = float(top["y"].mean())
    rnd = float(sig.groupby(["match", "tick"])["y"].transform("mean").loc[top.index].mean())
    dm = float(top["is_distance_pick"].mean())
    dval = df[df["is_distance_pick"] & df["has_signal"]].groupby(["match", "tick"])["y"].first().mean()
    rval = df[df["is_rule_pick"] & df["has_signal"]].groupby(["match", "tick"])["y"].first().mean()
    denom = oracle_mean - rnd
    return {
        "label": label, "n": n,
        "oracle_mean": round(oracle_mean, 4),
        "picked_mean": round(picked, 4),
        "random_mean": round(rnd, 4),
        "distance_pick_mean": round(float(dval), 4) if dval == dval else None,
        "rule_pick_mean": round(float(rval), 4) if rval == rval else None,
        "top1_is_oracle": round(hit, 4),
        "headroom_captured": round((picked - rnd) / denom, 4) if denom > 1e-9 else None,
        "headroom_distance": round((float(dval) - rnd) / denom, 4) if denom > 1e-9 and dval == dval else None,
        "headroom_rule": round((float(rval) - rnd) / denom, 4) if denom > 1e-9 and rval == rval else None,
    }
```

> 注意 `_sc` 是**临时列**，不写回 `df`；`evaluate` 原本就地改了传入的 df 的 `rank` 列，
> 顺手改成用副本内的 `_sc`，避免污染调用方。
> 若 `float("-inf")` 让 `rank` 出现 `-inf` 并列且 `picked` 变 NaN，用 `-1e9` 代替 `-inf`。

**1.4 把菜单对照的调用点全部改成"同一批行"** ——
`tools/oracle/learned_value.py` 的菜单对照块（约 530–565 行，`menu_rows` 那段）。

- 所有 `evaluate(v, "m_score", f"{tag}(菜单内)", menu_col="in_menu")`
  → 加 `row_col="in_menu_any"`；
- 所有 `evaluate(v2, "m_score2", f"{tag}(参与者内)", menu_col="in_menu_any")`
  → 加 `row_col="in_menu_any"`；
- `oracle(菜单内)` / `oracle(参与者内)` / `rule` / `distance` 同样加 `row_col="in_menu_any"`。

同时把那段里的 `v2["m_score2"] = v2[arm_col].where(v2["in_menu_any"], float("-inf"))`
**删掉**（掩码已由 `evaluate` 内的 `menu_col` 处理，留着会双重惩罚）。

**1.5 跑测试，确认通过**：

```bash
.venv/bin/python -m pytest tests/test_menu_eval_nested.py -q
```
预期：`1 passed`

**1.6 跑真实数据，复核方向**：

```bash
.venv/bin/python tools/oracle/learned_value.py \
  --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
  --subdir ab-cfg-orig --arm baseline \
  --split /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json \
  --horizon 1 --stride 4 --model both --out /tmp/learned-menu-fixed-h1.json \
  > /tmp/menu-fixed-h1.txt 2>&1
grep -A14 "^公平性对照" /tmp/menu-fixed-h1.txt
```
预期：`oracle(参与者内)` 与 `oracle(菜单内)` 的 `Oracle` 列**完全相同**，
且 `参与者内` 的头名比例 ≥ `菜单内`。**如果 71.3% 掉到 50% 上下，不要慌 ——
那说明旧数是虚高的，以新数为准，并在报告里点名旧数作废。**

**1.7 全量回归**：

```bash
.venv/bin/python -m pytest -q 2>&1 | tail -3
```
预期：`3 failed, 330 passed, 2 skipped`（3 个既有 golden 失败与本次改动无关，先记录不修）。

**1.8 commit**：
`.hermes/plans/` 与 `tools/oracle/learned_value.py`、`tests/test_menu_eval_nested.py` 一起：
`fix(oracle): 宽窄菜单对照必须同批行打分（D-021 方向检查）`

---

### Step 2 —— 让决策日志带上真菜单（`pov_options`）

**为什么**：见 §1.3(b)(c)。数据已经算好了，只是写日志时被裁掉。

**2.1 写失败测试** `tests/test_arm_log_keeps_pov_options.py`（新文件）：

```python
"""决策日志必须带 pov_options —— 否则"菜单提到了谁"只能用 participants 近似。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "arm-compare"))
import run_arms  # noqa: E402


def test_candidate_dict_carries_pov_options():
    """pov_options 里每个 POV 的 player_id 都必须出现在日志里。"""
    fake = [{
        "type": "approaching_contact", "player_id": "A", "participants": ["A", "B"],
        "pov_options": [{"player_id": "A", "expression": 0.7}, {"player_id": "B", "expression": 0.5}],
    }]
    out = run_arms._candidate_rows(fake)          # 见 2.3
    assert out[0]["player_id"] == "A"
    assert [o["player_id"] for o in out[0]["pov_options"]] == ["A", "B"]
```

**2.2 跑它确认失败**：
```bash
.venv/bin/python -m pytest tests/test_arm_log_keeps_pov_options.py -q
```
预期：`AttributeError: module 'run_arms' has no attribute '_candidate_rows'`

**2.3 最小实现** —— 改 `tools/arm-compare/run_arms.py`（约 188–195 行）。

把内联的列表推导抽成一个可测的模块级函数，并补上 `pov_options`：

```python
def _candidate_rows(cands) -> list[dict]:
    """决策日志里每个候选的精简视图。

    必须带 pov_options：引擎真正允许切的 POV 是 pov_options[].player_id，
    player_id 只是它的默认第一名。缺了它，"菜单"就只能用 participants 近似
    （见 docs/menu-recall-attribution-v0.md §7）。
    """
    def g(c, key, default=None):
        return c.get(key, default) if isinstance(c, dict) else getattr(c, key, default)

    rows = []
    for c in cands or []:
        opts = g(c, "pov_options") or []
        rows.append({
            "type": g(c, "type"),
            "participants": list(g(c, "participants", []) or []),
            "player_id": g(c, "player_id"),
            "pov_options": [
                {"player_id": (o.get("player_id") if isinstance(o, dict)
                               else getattr(o, "player_id", None)),
                 "expression": float((o.get("expression") if isinstance(o, dict)
                                      else getattr(o, "expression", 0.0)) or 0.0)}
                for o in opts
            ],
        })
    return rows
```

然后把 188 行那段替换成：

```python
                "candidates": _candidate_rows(meta.get("generated_candidates")),
```

**2.4 跑测试确认通过**：
```bash
.venv/bin/python -m pytest tests/test_arm_log_keeps_pov_options.py -q
```
预期：`1 passed`

**2.5 重跑一小批，确认日志真带上**：

```bash
cd /Volumes/ORICO/Projects/agentob
.venv/bin/python tools/arm-compare/run_arms.py \
  --rounds 1-1 --every-n-ticks 256 --arms rule \
  --out /tmp/povopt-smoke 2>&1 | tail -5
python3 -c "
import json,glob
f=sorted(glob.glob('/tmp/povopt-smoke/decisions_*.jsonl'))[0]
n=0; tot=0
for line in open(f):
    r=json.loads(line); tot+=1
    for c in (r.get('candidates') or []):
        if c.get('pov_options'): n+=1
print(f'候选总数 {tot}, 带 pov_options 的 {n}')
"
```
预期：`带 pov_options 的` > 0（多数 contact 候选应有 2 个 POV）。
**若为 0**：说明 `--out` 或 rounds 参数不对，先用 `head -1` 看一条日志的 `candidates` 结构再调。

**2.6 跑全量 rule 臂重生成日志**（便宜，rule 不调模型）：

```bash
.venv/bin/python tools/arm-compare/run_arms.py \
  --rounds 1-6 --every-n-ticks 4 --arms rule \
  --out /Volumes/ORICO/Projects/agentob-corpus/derived-v2/../povopt-cfg-orig 2>&1 | tail -5
```
（路径按实际语料布局调整；关键是产出与 `ab-cfg-orig` 同构但带 `pov_options` 的目录。）

**2.7 commit**：`feat(arm-compare): 决策日志带上 pov_options（真菜单）`

---

### Step 3 —— 用真菜单重测上限

**为什么**：把 §1.2 里 71.3% 这个**近似值**换成真值，并复核 D-020 的 +27pp 是否成立。

**3.1 改 `tools/oracle/learned_value.py` 的 `MatchView`**（约 115–140 行的菜单解析）。

```python
                cands = r.get("candidates") or []
                pid = {c.get("player_id") for c in cands
                       if isinstance(c, dict) and c.get("player_id")}
                # 真菜单 = 每个候选 pov_options 里所有可选 POV（缺字段时退回旧口径）
                allp: set[str] = set()
                for c in cands:
                    if not isinstance(c, dict):
                        continue
                    opts = [o.get("player_id") for o in (c.get("pov_options") or [])
                            if isinstance(o, dict) and o.get("player_id")]
                    if opts:
                        allp |= set(opts)
                    else:                      # 旧日志兼容
                        allp |= set(c.get("participants") or [])
                        if c.get("player_id"):
                            allp.add(c["player_id"])
                if r.get("target_player_id"):
                    pid.add(r["target_player_id"])
```

并把 `in_menu_any` 的 docstring 改成"引擎真正允许切的 POV 集合"。

**3.2 跑，对比新旧的 71.3%**：

```bash
for H in 1 3; do
  .venv/bin/python tools/oracle/learned_value.py \
    --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
    --subdir <Step 2.6 产出的目录名> --arm baseline \
    --split /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json \
    --horizon $H --stride 4 --model both --out /tmp/learned-realmenu-h$H.json \
    > /tmp/realmenu-h$H.txt 2>&1
  echo "== H=$H =="; grep -A14 "^公平性对照" /tmp/realmenu-h$H.txt
done
```
预期：`oracle(参与者内)` 落在 **60–75%** 区间，且两个 horizon 同向。
**若 < 55%**：`pov_options` 里可能只有"默认第一名"一个 POV（即 `options` 只 append 了一次）。
用 `python3 -c` 数一下日志里 `pov_options` 的长度分布，再决定是否回到 Step 2。

**3.3 更新 `docs/menu-recall-attribution-v0.md`**：把 71.3%/72.4% 标为"近似值，已由真值 X% 取代"，
并在文件顶部加一行更正。**不要删旧数** —— 保留以便追溯。

**3.4 commit**：`feat(oracle): 菜单改用 pov_options 真值 + 更正近似上限`

---

### Step 4 —— 引擎侧放宽：让 Rule 也能选 `pov_options` 里的另一个 POV（flag，默认关）

**为什么**：这才是真正把 24.7% 拿回来的动作。**默认必须逐字节不变。**

---

#### Step 4.0 —— 把价值模型落盘（Step 4/5 的前提，约 5 分钟）

**为什么**：`learned_value.py` 现在每次都现训、只写 JSON。Step 4 要在引擎里按 tick 调它，必须能加载。
`joblib` 随 scikit-learn 自带，**不需要新依赖、不需要联网、不花钱**。

**4.0.1** 在 `tools/oracle/learned_value.py` 加参数：

```python
    ap.add_argument("--dump-model", type=Path, default=None,
                    help="把训练好的价值模型写到这个目录（供引擎加载）")
```

在 `va_model` 建好之后（约 508 行 `va_model["score_rule"] = ...` 之后）加：

```python
    if args.dump_model:
        import joblib
        args.dump_model.mkdir(parents=True, exist_ok=True)
        for col, name, est in (
            ("score_lr",   "lr",   Ridge(alpha=1.0)),
            ("score_gbdt", "gbdt", HistGradientBoostingRegressor(
                max_iter=300, learning_rate=0.06, max_depth=4, random_state=0)),
        ):
            if col not in va_model.columns:
                continue
            est.fit(Xtr, ytr)          # 重新 fit 一份干净的、可持久化的
            joblib.dump({"model": est, "features": list(FEATURES),
                         "horizon": args.horizon, "menu_col": args.menu_col},
                        args.dump_model / f"value_{name}_h{args.horizon}.pkl")
        print(f"\n写出 {args.dump_model}/value_*_h{args.horizon}.pkl", file=sys.stderr)
```

**4.0.2** 生成并确认落盘：

```bash
cd /Volumes/ORICO/Projects/agentob
.venv/bin/python tools/oracle/learned_value.py \
  --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
  --subdir ab-cfg-orig --arm baseline \
  --split /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json \
  --horizon 1 --stride 4 --model both \
  --dump-model /Volumes/ORICO/Projects/agentob/models \
  --out /tmp/learned-dump.json > /dev/null 2>&1
ls -la models/value_*.pkl
```
预期：`value_gbdt_h1.pkl` 与 `value_lr_h1.pkl` 存在，**各 5 KB – 1 MB**。

**4.0.3** 写一致性测试 `tests/test_value_model_roundtrip.py`（新文件）：

```python
"""落盘的价值模型必须能加载、特征顺序一致、能对单行打分。"""
import sys
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools" / "oracle"))
from learned_value import FEATURES  # noqa: E402

PKL = Path(__file__).resolve().parents[1] / "models" / "value_gbdt_h1.pkl"


@pytest.mark.skipif(not PKL.exists(), reason="先跑 Step 4.0.2 生成 models/value_gbdt_h1.pkl")
def test_model_loads_and_predicts():
    b = joblib.load(PKL)
    assert b["features"] == FEATURES, "特征顺序必须与训练时一致，否则分数全错"
    X = pd.DataFrame([[0.0] * len(FEATURES)], columns=FEATURES).to_numpy(dtype=float)
    y = b["model"].predict(X)
    assert y.shape == (1,) and np.isfinite(y[0])
```

> `models/*.pkl` 已在 `.gitignore`（不进库）—— 这个测试用 `skipif`，克隆后不会红。

**4.0.4** 跑测试确认通过：

```bash
.venv/bin/python -m pytest tests/test_value_model_roundtrip.py -q
```
预期：`1 passed`（若先跳过 4.0.2 则为 `1 skipped`）

**4.0.5 commit**：`feat(oracle): 价值模型落盘（--dump-model）供引擎加载`

---

**Step 4 的 `pov_value` 就用 4.0 落盘的 `models/value_gbdt_h1.pkl`：**

```python
import joblib
_b = joblib.load("models/value_gbdt_h1.pkl")
_value_model, _FEATS = _b["model"], _b["features"]

def pov_value_from_model(features_by_player: dict[str, dict[str, float]]) -> dict[str, float]:
    """把每个玩家的当刻特征喂给本地 GBDT → 每人一个价值分。完全 CPU、微秒级、零成本。"""
    if not features_by_player:
        return {}
    ids = list(features_by_player)
    X = pd.DataFrame([[features_by_player[p].get(f, 0.0) for f in _FEATS] for p in ids],
                     columns=_FEATS).to_numpy(dtype=float)
    return dict(zip(ids, _value_model.predict(X)))
```

**降级路径**：模型文件不在（新机器 / 未 dump）→ 自动退回纯几何信号 `-d_nearest_enemy`。
**两条路都不花钱，都不联网。**

---

**4.1 写失败测试** `tests/test_pov_expansion.py`（新文件）：

```python
"""pov_expansion 开关：开启后 Rule 可以在同一候选的 pov_options 里挑更好的 POV。

两条断言：
  1. 默认（关）时决策与改动前逐字段一致 —— 由既有 golden 测试兜底，这里只测开关语义。
  2. 开启时，若 pov_options 里存在"表达分更低但 Oracle 位置更好"的 POV，必须能选到它。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from agentob.candidates import GeneratedCandidate, PovOption   # noqa: E402
from agentob.engines import rule_baseline                     # noqa: E402


def test_flag_off_by_default():
    assert rule_baseline.POV_EXPANSION_DEFAULT is False


def test_expansion_picks_alternate_pov_when_enabled():
    cand = GeneratedCandidate(
        type="approaching_contact", player_id="A", participants=["A", "B"],
        area="proximity", evidence=[], valid_from_tick=0, valid_until_tick=100,
        score=0.7, decision_unit="approaching_contact", priority="P0-2",
        pov_options=[PovOption(player_id="A", expression=0.70, features={}),
                     PovOption(player_id="B", expression=0.65, features={})],
    )
    assert rule_baseline.expanded_pov(cand, {"B": 0.9, "A": 0.1}, enabled=False) == "A"
    assert rule_baseline.expanded_pov(cand, {"B": 0.9, "A": 0.1}, enabled=True) == "B"
```

**4.2 跑它确认失败**：
```bash
.venv/bin/python -m pytest tests/test_pov_expansion.py -q
```
预期：`AttributeError: module 'agentob.engines.rule_baseline' has no attribute 'POV_EXPANSION_DEFAULT'`

**4.3 最小实现** —— 改 `src/agentob/engines/rule_baseline.py`：

在文件顶部常量区加：

```python
POV_EXPANSION_DEFAULT = False
```

在 `_from_event`（约 385 行）附近加纯函数（**不碰引擎状态**，便于测试）：

```python
def expanded_pov(cand: GeneratedCandidate, value_by_player: dict[str, float], *,
                 enabled: bool) -> str | None:
    """在同一候选的 pov_options 里挑价值最高的 POV。

    enabled=False → 原样返回 cand.player_id（保证默认路径逐字节不变）。
    value_by_player 是"这个玩家作为 POV 值多少"的外部打分（Step 5 的模型，
    或任何可用信号）；缺人时退回 cand.player_id。
    """
    if not enabled:
        return cand.player_id
    opts = [o.player_id for o in (cand.pov_options or []) if o.player_id]
    if not opts:
        return cand.player_id
    live = [p for p in opts if p in value_by_player]
    if not live:
        return cand.player_id
    return max(live, key=lambda p: value_by_player[p])
```

在 `_choose`（约 173 行）里，`_from_event(primary)` 之前插入一次改写：
当 `state.meta.get("pov_expansion")` 为真，且 `state.meta.get("pov_value")` 是
`{player_id: value}` 字典时，用 `expanded_pov` 换掉 `primary.player_id`：

```python
        if primary is not None and state.meta.get("pov_expansion"):
            alt = expanded_pov(primary, state.meta.get("pov_value") or {}, enabled=True)
            if alt and alt != primary.player_id:
                primary = replace(primary, player_id=alt,
                                  extra={**primary.extra, "reason_codes": [
                                      *(primary.extra.get("reason_codes") or []),
                                      "POV_EXPANSION"]})
```

（`replace` 已在 `candidates.py` 里 import；若没 import 就 `from dataclasses import replace`。）

**4.4 跑测试确认通过**：
```bash
.venv/bin/python -m pytest tests/test_pov_expansion.py -q
```
预期：`2 passed`

**4.5 证明默认路径没变（关键）**：
```bash
.venv/bin/python -m pytest tests/default_output_golden.py tests/test_candidate_set.py tests/test_causal.py -q
```
预期：与改动前同样通过（既有 3 个 golden 失败数**不增加**）。
**若新增失败，说明 flag 没真正默认关 —— 先修，不要继续。**

**4.6 commit**：`feat(rule): pov_expansion 开关（默认关）—— 让 Rule 能选候选内的另一个 POV`

---

### Step 5 —— 在放宽后的菜单上重训价值模型

**为什么**：§1.2 实测"光扩菜单不重训 = 负收益（34.4%→30.9%）"。放宽是**换了一道题**，
模型必须重新学。

**5.1 加一个训练模式** —— 改 `tools/oracle/learned_value.py` 的 `main`：

新增参数：
```python
    ap.add_argument("--menu-col", default="in_menu",
                    choices=["in_menu", "in_menu_any"],
                    help="训练/评估时限制可选玩家集合的列")
```

在 `Xtr = tr[FEATURES]...` 之前，把训练集按 `--menu-col` 过滤（train 与 validation 用**同一列**）：
```python
    if args.menu_col != "in_menu":
        tr = tr[tr["menu_known"] & tr[args.menu_col]]
        va = va[va["menu_known"] & va[args.menu_col]]
```

**5.2 训练 + 验证**（宽菜单）：

```bash
for H in 1 3; do
  .venv/bin/python tools/oracle/learned_value.py \
    --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
    --subdir <Step 2.6 产出的目录名> --arm baseline \
    --split /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json \
    --horizon $H --stride 4 --model both --menu-col in_menu_any \
    --out /tmp/learned-wide-h$H.json > /tmp/wide-h$H.txt 2>&1
  grep -E "^GBDT|^LR|^oracle|^rule" /tmp/wide-h$H.txt
done
```
预期：
- `oracle(参与者内)` ≥ 65%
- `GBDT(参与者内)` **≥ 55%**（基准：窄菜单下 34.4%）
- `GBDT − rule` 仍为正

**5.3 若 GBDT 没到 55%**：不要直接调参。先看 `top1_is_oracle` 是否也低 ——
低说明特征不含"谁在这个候选里"这类信息。**唯一允许的加特征动作**：
把 `in_menu_any` 与 `pov_options` 里的 `expression` 作为**当刻可得**的特征加进 `FEATURES`，
**不得**加入任何未来量（`test_causal.py` 会挡）。

**5.4 验收判定**（写进 `docs/menu-widening-v0.md`）：
- 通过：`GBDT(参与者内) ≥ 55%` 且 `oracle(参与者内) ≥ 65%` → 可以进 Step 6
- 不通过：**照实写"尚未证实"**，flag 保持 OFF，不做留出集验收

**5.5 commit**：`feat(oracle): 在放宽菜单上重训价值模型（--menu-col）`

---

### Step 6 —— 留出集验收（只在 5.4 通过时做）

**6.1 冻结**：记录 commit SHA，并写进报告。

**6.2 跑留出集**（只用两个臂：冻结的 GBDT 与 rule）：

```bash
.venv/bin/python tools/oracle/learned_value.py \
  --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2 \
  --subdir <Step 2.6 产出的目录名> --arm baseline \
  --split /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json \
  --horizon 3 --stride 4 --model gbdt --menu-col in_menu_any \
  --out /tmp/learned-wide-holdout.json
```

**6.3 判定**：校正阈值由 family 决定（脚本自动算）。**只看一个数：配对 t 是否超过阈值。**
不超 → 写"尚未证实"，flag 保持 OFF。

**6.4 交付**：`docs/menu-widening-v0.md` + 治理同步（`SNAPSHOT.md` / `DECISIONS.md` /
`PROGRESS.md` / `.flg/state.json` / `docs/README.md`）+ `flg reindex && flg doctor`。

---

## 4. Tests / validation

| 层 | 命令 | 预期 |
|---|---|---|
| 单元 | `.venv/bin/python -m pytest tests/test_menu_eval_nested.py -q` | `1 passed` |
| 单元 | `.venv/bin/python -m pytest tests/test_arm_log_keeps_pov_options.py -q` | `1 passed` |
| 单元 | `.venv/bin/python -m pytest tests/test_pov_expansion.py -q` | `2 passed` |
| 默认不变 | `.venv/bin/python -m pytest tests/default_output_golden.py tests/test_candidate_set.py -q` | 失败数不增加 |
| 因果 | `.venv/bin/python -m pytest tests/test_causal.py tests/test_future_tail_invariance.py -q` | 全绿 |
| 全量 | `.venv/bin/python -m pytest -q` | `3 failed, N passed, 2 skipped`，`N ≥ 330` |
| 治理 | `~/Projects/Oh-My-Project/framing-ledger/.venv/bin/flg doctor` | `Broken evidence refs = 0` |
| **方向断言（最重要）** | Step 1.6 / 5.2 的对照表 | **宽臂 ≥ 窄臂，且 Oracle 列相同** |

**每次 commit 前都跑一遍全量 pytest。3 个既有 golden 失败是已知的，
只在数量增加时才算回归。**

---

## 5. Risks, tradeoffs, and open questions

### 风险

1. **71.3% 可能是虚高的。** §1.3(a) 已证两臂不在同一批行上打分。
   **缓解**：Step 1 先修测量；Step 3 用 `pov_options` 真值复核。
   **如果真值只有 50% 左右，D-020 的"+27pp"要整体改写** —— 照实改，不要维护旧结论。

2. **`pov_options` 可能只有一个元素。** `_contact_candidate` 里 `options` 恒有 2 个，
   但别的候选类型（`_site_pressure` / `_trade_windows` / `plant` 等）可能只 append 一次。
   **缓解**：Step 3.2 的 fallback 分支 + 先数一遍 `pov_options` 长度分布。

3. **改绑定可能让镜头在队友之间乱跳。** 放宽的可选项变多 = 抖动风险上升。
   **缓解**：沿用 D-019 的约束 —— **验收必须同时报切换成本**（churn / 切镜次数）。
   Step 5.4 的判定要带上这个数，不能只看覆盖率。

4. **训练/验证用同一列过滤会缩小样本。** `in_menu_any` 只覆盖 76.6% 的决策行，
   再叠加过滤后有效样本会掉。
   **缓解**：Step 5.2 必须报 `n`；若 `n` 掉超过 30%，先补全日志的 `candidates` 字段。

5. **`--every-n-ticks 4` 的全量重生成很慢。** 30 场 × 6 回合 × 每 4 tick。
   **缓解**：先只跑 validation 的 10 场验证链路，全量放后台（`background=True, notify=True`）。

### 权衡

- **选了 `pov_options` 扩菜单，而不是改 `focus` 排序。** 后者会把人类先验再写死一层，
  且"改到什么阈值"无法从数据回答。前者复用已有数据、可回滚、可用开关关掉。
- **不碰 `_spatially_distinct_pairs`。** 那是 19.9% 的召回缺口，改动面大、有候选爆炸风险，
  且本计划已经有一个便宜且（近似）值 +27pp 的目标。**先做便宜的。**

### 开放问题

- ~~Q1：`pov_value` 交给模型还是先用便宜的几何信号？~~ **已定（2026-10-03）。**

  **板子问**：「4 有本地模型能搞定吗，不要花钱的」。

  **答案：能，而且那个"模型"不是 LLM —— 是本仓库 C 交付刚训出来的 sklearn GBDT。
  完全本地、CPU、微秒级、零成本、已经验证过准头。**

  **为什么不选本地 LLM**（虽然 M4/16GB 跑得动 7B 量化模型）：

  | | 每次打分耗时 | 11.5 万时点 × 10 人 | 准头证据 | 花钱 |
  |---|---|---|---|---|
  | **sklearn GBDT**（现成）| **微秒级** | **秒级** | **有**（H=1s 67.1% vs rule 45.8%）| **0** |
  | 本地 LLM（7B 量化）| ~0.3–2 秒/次 | **10–60 小时** | 无 | 0（电费）|
  | 云端 LLM（DeepSeek）| 305 毫秒/次 | **9.8 小时** | 无 | 按量付费 |

  **Step 4 要的不是"请个更聪明的导播"，是"每一刻给场上 10 个人各打一个分"。这是体力活，不是智力活。**
  用 LLM 干这个，等于请文学教授来数人头 —— 他会数，只是每次要摸 300 毫秒的胡子。

  **另一个决定性理由**：GBDT 一次前向就把 10 个人全打分了（16 维特征 × 10 行），
  正是 `value_by_player` 要的形式；LLM 得调 10 次。

  **唯一前提**：C 交付的 GBDT **没落盘**（`learned_value.py` 只写 JSON，不 dump 模型），
  每次跑都是现训。→ 见下面的 **Step 4.0**。

- **Q2（新，非本计划范围）：以后要不要用本地 LLM 替掉付钱的 DeepSeek 臂？**
  技术上可以（M4/16GB 用 MLX 跑 Qwen2.5-7B 量化是够的），**但这是另一件事**：
  ① D-014 已把"模型 vs 规则"的结论撤回（题面污染），**现在付钱也没买到结论**；
  ② 本地 LLM 在 305ms→1–3s 这个量级上并不更快。
  → **本阶段不为它花钱，也不为它装运行时。**

---

## 6. 执行顺序总览

```
Step 1  修测量（同批行）        ← 必须先做，否则后面所有数都不可信
  ↓
Step 2  日志带上 pov_options
  ↓
Step 3  用真菜单重测上限（复核 71.3%）
  ↓
Step 4.0  价值模型落盘（--dump-model）                        ← 5 分钟，零成本
  ↓
Step 4  引擎开关 pov_expansion（默认关），pov_value 用本地 GBDT  ← 不花钱、不联网
  ↓                                                          ← 若够，可跳过 Step 5/6
Step 5  在放宽菜单上重训模型
  ↓
Step 6  留出集验收（只在 Step 5 通过时）
```

**每一步都 commit。Step 1 的 commit 是其余所有步骤的前提。**

**成本**：全流程 **0 元**。只用本机 CPU 的 sklearn，不调任何云 API，不装本地 LLM 运行时。
