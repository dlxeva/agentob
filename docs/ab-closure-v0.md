# 导播改进闭环 v0 —— 四组对照可复跑报告

日期 2026-10-02 · 边界：**录播中的因果导播验证**（所有决策只用 ≤T 信息；所有新增行为默认关闭）

---

## 1. 这轮要回答什么

在**冻结**代码/模型/配置/数据清单的前提下，用**四组独立时序对照**回答：
「P0 最短停留政策」和「closing_speed ETA」这两个改动，能否解释具体的失败回合？

- 主指标：**FB −3s**（每回合首杀前 3 秒，POV ∈ {killer, victim}）
- 同时报：关键时刻覆盖、全部击杀预滚、切换代价、**提前离开**
- 必须列出「原来漏、现在命中」和「原来命中、现在漏」的**具体回合**

**方法纪律**（`docs/question-sheet-v0.md` §10）：每组从开局独立运行完整导播时序，
维护自己的 current POV / 停留历史 / 交战锁；每 tick 从同一个只读 world 快照独立 decide。
**旧决策记录上的动作替换只能作诊断**——本轮不使用该口径。

---

## 2. 数据

| | |
|---|---|
| 冻结清单 | `docs/real-mirage-corpus/data/hf-selection-v2.json`（30 条：train 20 / validation 10） |
| 语料 | `/Volumes/ORICO/Projects/agentob-corpus/hf/blanchon/`（30/30 已下） |
| 解析产物 | `/Volumes/ORICO/Projects/agentob-corpus/derived-v2/hltv<id>/`（ticks/events parquet，stride 32，anchor lookback 32） |
| 开发集 | **validation 10 场 = 210 回合** |
| 参考集 | train 20 场 = 449 回合（**v4/v5 训练用过，非开发集**） |
| 地图 | 全部 `de_mirage` |
| 未纳入 | HLTV test 5 张（`sept-*`）未能获得（Cloudflare 拦），因此本轮**没有新留出验收** |

---

## 3. 四组改动

| arm | 改动 | 默认 |
|---|---|---|
| `baseline` | 原基线 | — |
| `p0_hardened` | 软 P0（`local_anchor` / `execute_handoff` / `approaching_contact` / `early_round` / `initiative`）不再覆盖 MIN_DWELL / PING_PONG；硬事件（`global_clutch` / `defuse` / `plant`）保留旁路权 | OFF |
| `closing_speed` | 接触候选按 **ETA = dist / 实测接近速度**（clamp 0.5×–3× 跑速）排序，替代 distance-minus-credit | OFF |
| `p0_cs` | 两者组合 | OFF |

`ab_runner.py` 每组 3947 决策左右（stride 16），单场约 46 秒。

---

## 4. 结果

### 4.1 开发集（validation 10 场 · 210 回合）

| arm | FB −3s 命中 | ：killer | ：victim | 切换 | 提前离开 |
|---|---|---|---|---|---|
| `baseline` | 102/210 **48.6%** | 57 | 45 | 4619 | 11 |
| `p0_hardened` | 100/210 **47.6%** | 57 | 43 | **3700 (−20%)** | 22 |
| `closing_speed` | 102/210 **48.6%** | 57 | 45 | 4724 | 11 |
| `p0_cs` | 103/210 **49.0%** | 59 | 44 | 3783 | **23** |

噪声量级：210 回合下 ±3.4pp（1 SE）。

### 4.2 参考集（train 20 场 · 449 回合）

| arm | FB −3s 命中 | 切换 | 提前离开 |
|---|---|---|---|
| `baseline` | 185/449 **41.2%** | 8859 | 48 |
| `p0_hardened` | 182/449 **40.5%** | **7028 (−21%)** | 57 |
| `closing_speed` | 177/449 **39.4%** | 9082 | 43 |
| `p0_cs` | 180/449 **40.1%** | 7157 | 58 |

### 4.3 全部击杀 −3s 预滚

| arm | 开发集 | 参考集 |
|---|---|---|
| `baseline` | 701/1407 49.8% | 1432/2985 48.0% |
| `p0_hardened` | 685/1407 48.7% | 1402/2985 47.0% |
| `closing_speed` | 699/1407 49.7% | 1421/2985 47.6% |
| `p0_cs` | 695/1407 49.4% | 1404/2985 47.0% |

### 4.4 具体回合差集（相对 baseline，FB −3s）

**开发集**

- `p0_hardened` ＋9 / −11 → `+107140:R2 107157:R9 107157:R18 107158:R12 107158:R24 107160:R4 107160:R15 107175:R22 107215:R3` / `−107140:R14 107149:R3 107149:R9 107149:R21 107153:R5 107157:R6 107175:R14 107195:R5 107215:R12 107215:R16 107215:R20`
- `closing_speed` ＋2 / −2（中性）→ `+107140:R7 107175:R17` / `−107215:R9 107215:R19`
- `p0_cs` ＋16 / −15

**参考集**

- `p0_hardened` ＋16 / −19
- `closing_speed` ＋2 / **−10**
- `p0_cs` ＋22 / −27

---

## 5. 结论

1. **P0 硬化：切换 −20~21%（两个 split 一致，方向稳），但命中不升（开发集 −1.0pp、参考集 −0.7pp），且提前离开翻倍（11→22）。**
   → 净效果为**负**：镜头更"黏"，代价是命中后离开更快。

2. **closing_speed：开发集中性（48.6% → 48.6%，+2/−2），参考集 −1.8pp。**
   → 至少**不构成收益**，参考集上像轻微有害。

3. **组合 `p0_cs`：开发集 +1 回合（+0.5pp，远在 ±3.4pp 噪声内），但提前离开 11→23。**
   → **不显著**。

4. **按协议**（"收益不确定就明确写'尚未证实'，不强行开启默认行为"）：
   > 三个改动全部**尚未证实**，**均不开启默认**。本轮开发集上 `baseline` 不劣于任一改动。

5. **一个副产物发现**：开发集命中率（48.6%）系统性高于参考集（41.2%）——这批 validation 比赛本身更"可预测"，值得单列观察。

6. **一个口径事实**（与 casebook Deliverable C §8 一致）：命中里约 44% 是**命中 victim**（开发集 57 killer / 45 victim）。
   「POV ∈ {killer, victim}」这个布尔口径掺了水——官方导播在同一口径下 −3s 只有 1/5。本轮主指标继续沿用它以便与旧轮对比，但**不应单独作为观感结论**。

---

## 6. 复跑

```bash
# 1) 语料（30 张，冻结清单顺序；validation 优先另可重排）
cd $AGENTOB_CORPUS && python tools/real-mirage-corpus/hf_dl.py

# 2) 解析（等文件出现即解析，可边下边跑）
AGENTOB_CORPUS=$PWD PYTHONPATH=$REPO/src $VENV/bin/python tools/real-mirage-corpus/parse_v2.py
#    注意：需要 cwd 下有 sept-demos.json（test 5 张拿不到时放 []）

# 3) 四组独立时序对照（每场约 46 秒）
bash run_all_arms.sh     # 遍历 derived-v2/*/，逐场写 ab-run/decisions_<arm>.jsonl

# 4) 汇总（含 pov_role 拆分与按 split 分组）
cd $REPO && PYTHONPATH=src $VENV/bin/python tools/tree-b-attribution/ab_summarize.py \
  --root $AGENTOB_CORPUS/derived-v2 \
  --manifest $AGENTOB_CORPUS/hf-selection-v2.json --horizon 3
```

**改动都在 flag 后面**：`p0_hardened_units`（`rule_baseline.RuleBaselineConfig`）与
`eta_mode`（`state.meta["eta_mode"]`）。两者为空/None 时逐字复现旧行为（已实测：
`baseline` / `p0_hardened` 的切换数在改动前后完全相同）。

---

## 7. 已知限制（不要过度解读）

- **没有新留出验收**：test 5 张未获得，开发集本身就是选定方案的地方，所以本报告**不能**声称任何改动"在留出集上有效"。
- **参考集含训练数据**：train 20 场参与过 v4/v5，那边的数字偏乐观/偏保守都不可直接比。
- **主指标口径已证有缺陷**：见 §5.6。
- **`los` / `nav_distance` 仍为 `null`**：几何代理不等于接触时间（`docs/HANDOFF-real-mirage-v5.md` §5），
  R4 tick 21080 那类"几何很近但画面本来就空"的样本在本口径下仍可能被误记。
- **3 个 golden 测试在本地失败**（`test_contact_policy.py` / `test_contact_ranker.py`）：
  `git stash` 对照确认**改动前后相同**，属本地环境哈希差异，非本轮引入。

---

## 8. 下一步（按证据排序，不是愿望）

1. **scene 级画面读取**（`vod-eval-r1r6` §7 最高优先）：补 `visible_contact / occlusion / visual_tension`
   与叙事四段，才能把"空等"与"跟错人"分开——当前的 FB 口径分不出这两者。
2. **主指标拆分落地**：`pov_role`（killer/victim/other）+ `story_id` 写进例行汇总（本轮已在 `ab_summarize.py` 拆 killer/victim）。
3. **真实可见性**：用与 demo 同版本的 nav/BSP 替换 `los_proxy`（`HANDOFF` §6.3/§6.7 早已列为待办）。
4. 采访职业导播补 `dwell_reason`（为什么停在非事件对象上）——`vod-eval-r1r6` casebook B5 明确列为缺口。
