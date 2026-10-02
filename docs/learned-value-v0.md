# Learned Value Baseline v0 —— C 交付：这活儿是可学的

日期：2026-10-03
工具：`tools/oracle/learned_value.py`
来源：PR #18 §6（`docs/next-stage-high-value-shot-capture-v0.md`）
前置：`docs/oracle-viewing-value-v0.md`（B 交付：上限在哪）

---

## 1. 回答什么问题

> **只用 ≤T 的信息，未来镜头价值可不可预测？**

PR #18 §6 明确：第一版**不上复杂模型、不上 LLM**，先用最便宜的模型验证"这是一个可学问题"。

---

## 2. 三条硬纪律（都是踩过的坑换来的）

| # | 纪律 | 为什么 |
|---|---|---|
| 1 | **只用 ≤T 特征** | 因果纪律。特征全部来自 `tick <= T` 的快照与事件 |
| 2 | **标签来自 Oracle（可看未来），但永不进特征** | 答案只用于判卷，不许塞进考场 |
| 3 | **必须超过「距离基线」，不只是超过随机** | 项目此前的 GBDT（`pair_gbdt_v3a.pkl`）失败**不是模型不行**，是它在重算规则已经算过的距离排序。B 交付已量出距离基线已抓 37–40% |
| 4 | **场上 10 人一起排名**，不是我给的候选里选一个 | 那正是题面污染那件事 |

### 特征（16 个，全部 ≤T）

`d_nearest_enemy` `d_nearest_mate` `n_enemy_alive` `n_mate_alive` `hp` `armor`
`n_enemy_within_500` `n_enemy_within_1000` `yaw_off_nearest_enemy` `speed`
`t_since_fire` `t_since_dmg_dealt` `t_since_dmg_taken` `t_since_kill`
`round_time_s` `is_alive_ratio`

### 标签

`y = OracleValue(T, p, H)`（与 B 交付同一套权重，保持可比）

---

## 3. 结果（30 场 · 官方 split train 20 / validation 10 · 227,568 行）

**已抓可达空间** = `(选中者价值 − 随机) / (Oracle − 随机)`

| H | distance（及格线）| rule（现有）| LR | **GBDT** | GBDT−distance | GBDT−rule |
|---|---|---|---|---|---|---|
| 1s | 39.9% | 45.8% | 52.1% | **67.1%** | **+27.2pp** | **+21.3pp** |
| 2s | 40.7% | 44.5% | 54.8% | **60.1%** | **+19.4pp** | **+15.6pp** |
| 3s | 39.7% | 43.6% | 53.9% | **56.2%** | **+16.5pp** | **+12.6pp** |
| 5s | 38.2% | 41.1% | 51.7% | **54.1%** | **+15.9pp** | **+13.0pp** |

**命中第一**（选中的是不是上帝视角第一名）：

| H | distance | rule | GBDT |
|---|---|---|---|
| 1s | 53.8% | 57.1% | **69.5%** |
| 3s | 51.7% | 54.1% | **62.2%** |

### 配对检验（同场同时点 · 按场次聚类稳健 SE）

| H | 对比 | 差值 | 聚类SE | **t** | 赢 | 输 |
|---|---|---|---|---|---|---|
| 1s | **gbdt vs rule** | +0.134 | 0.008 | **16.28** | 271 | 91 |
| 1s | **gbdt vs distance** | +0.174 | 0.014 | **12.36** | 302 | 89 |
| 1s | lr vs rule | +0.040 | 0.015 | 2.65 | 188 | 139 |
| 3s | gbdt vs distance | +0.120 | 0.014 | **8.86** | 470 | 236 |
| 3s | gbdt vs rule | +0.094 | 0.012 | **8.17** | 437 | 196 |
| 3s | lr vs distance | +0.103 | 0.015 | 7.10 | 393 | 249 |
| 3s | lr vs rule | +0.077 | 0.009 | 8.55 | 383 | 232 |

**Bonferroni 阈值（2 模型 × 2 对照 = 4 次比较）`|t| > 2.50` —— 全部远远超过。**
而且**翻转计数一边倒**（271 赢 / 91 输），不是对称换手。

---

## 4. 结论

> **这活儿是可学的，而且只用 ≤T 信息就够了。**

1. **一个 16 个特征的 GBDT，在"未来 1 秒谁会卷进事"上拿到 67.1% 的可达空间**，
   而**现有 Rule 只有 45.8%**，**距离基线 39.9%**。
2. **优势随 H 变长而缩小**（1s: +21.3pp → 5s: +13.0pp）
   → **越近越可学**；远期需要的信息当前特征里没有。这条与 B 交付"Rule 更擅长此刻"呼应。
3. **线性模型也赢**（LR 52–55%），说明信号是**线性的、粗糙的**，
   不依赖树的复杂交互 —— 这也解释了为什么规则写不出来：**规则写的是"事件边界"，模型学的是"接近程度"这个连续量。**
4. **它与项目此前 GBDT 的失败不矛盾，恰好互为解释**：
   旧 GBDT 预测"哪对接触更该排前面"（= 重算距离）；本模型预测"未来谁会卷进事"（**距离给不出的量**）。
   **同一种模型，换个目标，一个失败一个成功。**

---

## 5. 必须写明的边界

1. **这是排名结果，不是导播结果。** 模型只知道"该看谁"，**完全没算切镜代价**
   （PR #18 §9：完整 KEEP / SWITCH policy 不在本阶段）。
   **不能声称"镜头变好了"。**
2. **validation 集，不是确认集。** 按 PR #18 §14：这批数据已被反复用于发现/挑方案，
   已属 development data。**要做确认性声明，需要新的 Confirmation Set。**
3. **标签是 Oracle v0 的价值定义**（权重 1.0/1.0/0.25 任意未校准，未含多杀簇/残局加成）。
   **模型学的是"Oracle 认为有价值"，不是"观众觉得好看"。**
4. **不能从这个结果推出"规则没用"。** Rule 还有本指标没有的东西（叙事、停留、抖动控制）。

---

## 6. 复跑

```bash
cd /Volumes/ORICO/Projects/agentob
C=/Volumes/ORICO/Projects/agentob-corpus/derived-v2
for H in 1 2 3 5; do
  .venv/bin/python tools/oracle/learned_value.py --root $C \
    --subdir ab-cfg-orig --arm baseline \
    --split /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json \
    --horizon $H --stride 4 --model both --out /tmp/learned-h$H.json
done
```

---

## 7. 下一步

**D. Visual Eval Set v0** —— 把"数字变好"和"画面变好"接起来（100–200 个高价值片段）。

**以及本阶段成功标准里还欠的**（`FRAMING.md` §Success Criteria）：

| # | 标准 | 状态 |
|---|---|---|
| 1 | Oracle 与 Rule 之间存在明确空间 | ✅ B 交付 |
| 2 | 只看过去信息的 learned baseline 能明显逼近 Oracle | ✅ 本交付 |
| 3 | 高价值事件 Top-1/Top-2 提前命中优于 Rule | ✅ 本交付（排名层面）|
| 4 | 提升没有靠大量空等 / 乱切换换来 | ⏳ **未验**（需要 policy 层）|
| 5 | Visual Eval Set 上能看到与指标一致的改善 | ⏳ D 交付 |
| 6 | 冻结后在新的 confirmation set 上保持方向 | ⏳ 需要新数据 |
