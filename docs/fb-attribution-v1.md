# FB −3s 失败归因 v1（30 场 · 跨场）

日期 2026-10-02 · 数据：`derived-v2` 30 场（validation 10 = 210 回合 / train 20 = 438 回合）
决策：`ab_runner.py` baseline 组（stride 16，逐回合独立时序）
脚本：`tools/tree-b-attribution/attribute_fb_all.py`

---

## 1. 回答什么问题

需求 §11 的最终问题：**错误发生在世界预测 / 事件召回 / 事件排序 / POV 表达 / 切镜时机哪一层？**

分类沿损耗链顺序取第一个命中者（与单场 `attribute_fb.py` 一致）：

| 层 | 含义 |
|---|---|
| `A_miss` | 真实首杀那一对**没进该快照的 Top-K 接触候选集**（= 召回层） |
| `story_miss` | 进了候选，但胜出的不是那条接触故事（继续 `local_anchor` 等）= 排序层 |
| `view_miss` | 胜出的是接触故事，但 POV 不是 killer/victim = POV 表达层 |
| `guard_block` | 想切到真实 pair 却被 guard 拦下 |
| `timing_miss` | −3s 未中，但 −2s/−1s 已中 = 切得太晚 |
| `hit` | POV 就是 killer/victim |

---

## 2. 结果

### 开发集（validation · 210 回合）

| 层 | 数 | 占比 | 样例回合 |
|---|---:|---:|---|
| `hit` | 102 | **48.6%** | |
| **`A_miss`** | **77** | **36.7%** | 107140:R2 R3 R7 R8 R9 R13 R17 R18 … |
| `story_miss` | 19 | 9.0% | 107140:R6 R10 R16, 107149:R7, 107153:R11 R14 … |
| `view_miss` | 4 | 1.9% | 107157:R17, 107158:R7, 107160:R18, 107175:R4 |
| `guard_block` | 1 | 0.5% | 107175:R17 |
| `timing_miss` | 7 | 3.3% | 107140:R19, 107149:R14, 107153:R8, 107157:R15 … |

### 参考集（train · 438 回合）

| 层 | 数 | 占比 |
|---|---:|---:|
| `hit` | 185 | 42.2% |
| **`A_miss`** | **211** | **48.2%** |
| `story_miss` | 23 | 5.3% |
| `view_miss` | 1 | 0.2% |
| `guard_block` | 2 | 0.5% |
| `timing_miss` | 16 | 3.7% |

**两个 split 一致：`A_miss` 是最大损耗层，`view_miss` 与 `guard_block` 几乎可以忽略。**

→ 这**修正**了此前基于 1 场比赛的印象（当时 `story_miss` 占 17%，看起来"Tree B 选错故事"是主因）。
在 30 场上，**Tree B 的排序不是瓶颈**；瓶颈在**候选集里根本没有那一对**。

---

## 3. A_miss 能不能救

`A_miss` 里真实那对在 T−3s 的距离，按接触半径切开（`CONTACT_DISTANCE = 1200`）：

| | 数 | 占 A_miss |
|---|---:|---:|
| **≤ 1200，却没进 Top-K → 召回/截断造成，可修** | **171** | **59.4%** |
| > 1200（本就看不到）→ 世界预测的本质困难 | 116 | 40.3% |
| 当刻不在场 / 名称未匹配 | 1 | 0.3% |

**关键参数**：`DEFAULT_CANDIDATE_K = 3`（`src/agentob/candidates.py:52`）。

### 3.1 更正（当天实测否证）：**不是 K 太小**

初版把上面的"可修"归因为 `DEFAULT_CANDIDATE_K = 3`。**实测否证了这一点。**

在 validation 10 场上扫 `K = 3 / 5 / 8`（`--candidate-k`，只跑 baseline arm）：

> **三个 K 的归因分布完全相同**——hit 102 / A_miss 77 / story_miss 19 / view_miss 4 / guard_block 1 / timing_miss 7。

候选数分布也几乎不动（K=3 时最多 3 个候选；K=8 时只有 7 个决策出现第 4 个候选）。
**场上"空间上互不相同的战斗"本来就只有 1–3 处，K 从来不是限制。**

真正把真实那对丢掉的是 `_spatially_distinct_pairs`（`candidates.py:1184`）的两条去重规则：

- **(a) 共享参与者**——同一个玩家只能出现在一条候选边上；
- **(b) 中心点距离 < `LOCAL_ANCHOR_RADIUS`（700）**——两个中心点相近的对被视为同一场战斗。

对 validation 的 A_miss 样本（K=8 日志）按这两条拆分：

| 丢掉的原因 | 数 |
|---|---:|
| 命中规则 (a) 共享参与者 | 40 |
| 命中规则 (b) 中心点 < 700 | 49 |
| 两条都不命中（其它原因） | 0 |

**→ 在半径内却仍没进候选的那部分，全部由这两条去重造成。**

**修正后的结论：限流点是"同场次去重假设太强"（一个玩家只能有一条边、700 内算同一场），不是候选槽位数。**

已加开关 `candidate_dedup_mode`（`strict` 默认 = 逐字等价旧行为 / `allow_shared` 只留中心点去重 /
`none` 完全不去重），扫描结果见 §3.2。

### 3.2 去重模式实测（validation 10 场，只跑 baseline）

| 模式 | hit | A_miss | story_miss | view_miss | guard_block | timing_miss |
|---|---|---|---|---|---|---|
| `strict`（默认） | 102 **48.6%** | 77 **36.7%** | 19 9.0% | 4 | 1 | 7 |
| `allow_shared` | 102 48.6% | 76 36.2% | 19 | 4 | 1 | 8 |
| `none` | **99 47.1%** | **65 31.0%** | **25 11.9%** | **7** | 1 | **13** |

**`none` 把 A_miss 从 77 压到 65（−12 个，−5.7pp），但 hit 从 102 掉到 99。**
多出来的候选**没有变成命中**，而是流进了 `story_miss`（+6）、`view_miss`（+3）、`timing_miss`（+6）。

### 3.3 修正后的结论：瓶颈是**串联的两道闸**

1. **召回闸**：去重规则太强，真实那对进不了候选（12 个样本属于此类）；
2. **选择闸**：**候选里有了，Tree B 也不选它**——`story_miss` 从 19 升到 25 就是证据。

**只修一层不会提升命中**：修召回只是把问题从第 1 层推到第 2 层；
而此前只改 Tree B（P0 硬化 / `margin`）之所以无效，是因为第 1 层先把样本挡掉了。

→ 所以 §4 的"主瓶颈 = 候选集容量"应更正为：**瓶颈是（召回 ∩ 选择）串联，
单层改动会被另一层吃掉**。下一步要测的是**两层同时放松**，而不是再单修一层。

---

## 4. 结论与下一步

1. **主瓶颈是"召回 ∩ 选择"串联**（见 §3.3），不是任何单一层：
   - 只改 Tree B（P0 硬化 / `margin`）：无效，因为召回层先把样本挡掉了；
   - 只放松召回（去重 `none`）：`A_miss` −12，但 `hit` −3——问题被推到选择层。
   - `view_miss`（1.9%）与 `guard_block`（0.5%）始终很小，这两层确实不是瓶颈。
2. **下一步该测的是"两层同时放松"**：去重 `none`/`allow_shared` **加上**
   让接触故事更容易胜出（此前 v5-A 的 ladder 方向 / 或提高 contact 的相对优先级）。
   单独一次只动一层，已经两次被证明会被另一层吃掉。
3. **"远距离"路线另开**：40.3% 的 A_miss 在 `CONTACT_DISTANCE` 之外——要么扩大该半径（可测），
   要么承认它属于世界预测的本质困难，需要动作级特征（超出本轮范围）。
4. **`timing_miss`（3.3%/3.7%）不是主因**，且在 `none` 下升到 6.2%——说明放松召回会引入更多"切晚了"，
   它更像是召回放松的副作用，而不是独立病灶。

---

## 5. 复跑

```bash
# 归因（需要带 candidates 的决策日志；ab_runner 已输出该字段）
cd $REPO && PYTHONPATH=src $VENV/bin/python tools/tree-b-attribution/attribute_fb_all.py \
  --root $AGENTOB_CORPUS/derived-v2 \
  --manifest $AGENTOB_CORPUS/hf-selection-v2.json --horizon 3

# A_miss 拆解（按接触半径切开"可修 / 太远"）
$VENV/bin/python <split_amiss.py>     # 逻辑见本报告 §3
```

---

## 6. 限制

- `candidate_event_set` 是**Top-K 接触集**，因此 `A_miss` 的定义严格来说是"没进接触候选"，
  不等同于"Tree A 完全没感知到"（线路概率、intent 仍可能指向那里）。
- 玩家名称匹配用 `attacker_name`/`user_name` 对 `Player.name`/`id`，1 个样本未匹配。
- 本报告只跑 baseline 组；其他 arm 的归因分布未展开。
