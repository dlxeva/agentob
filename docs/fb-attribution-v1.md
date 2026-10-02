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
候选集只有 **3 个**接触对；场上若有更多对同时接近，真实那对会被截断在 Top-3 之外。

**所以 59.4% 的 A_miss 不是"看不见"，而是"看见了没排进来"**——这是一个**候选集容量**问题，
不是 Tree A 的预测能力问题。

---

## 4. 结论与下一步

1. **主瓶颈 = 候选集容量（K=3），不是 Tree B 的排序、也不是 POV 表达。**
   - `view_miss` 1.9%/0.2%、`guard_block` 0.5% → 此前几轮围绕 Tree B 的改动打错了层。
2. **可测的具体改动：把 `DEFAULT_CANDIDATE_K` 从 3 提高**（3 → 5 / 8），
   观察 `A_miss` 是否下降、命中是否上升、切换代价是否恶化。
   - 这与"P0 硬化""closing_speed"的差别在于：它们是**决策层**改动，这是**召回层**改动，
     而召回层正是证据指出的瓶颈。
3. **仍需单独的"远距离"路线**：40.3% 的 A_miss 在半径外——这部分要么扩大 `CONTACT_DISTANCE`
   （同样可测），要么承认它属于"世界预测的本质困难"，需要动作级特征（超出本轮范围）。
4. **`timing_miss`（3.3%/3.7%）不是主因**，但也可测（它对应 MIN_DWELL 方向，此前已试，
   在决策层无效——与"瓶颈不在这层"一致）。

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
