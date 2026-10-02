# 逐击杀归因 v0 —— 换单元之后，一个结论扛住了，两个"双赢"没复现

> ⚠️ **口径已升级**：本文数字基于旧 `cover_pre`（混合语义），
> 已被 `docs/evaluation-contract-v1.md` 取代为四态口径。
> 数值本身仍可复现（`tools/judge/paired_stats.py`），但**引用时必须说明口径**。


前置：
- [`fb-attribution-v1.md`](fb-attribution-v1.md)（旧归因：每回合首杀，210/438 单元）
- [`per-kill-verdict-v0.md`](per-kill-verdict-v0.md)（逐击杀判决口径的定义）

工具：`tools/tree-b-attribution/attribute_kills.py`（复用 `attribute_fb_all.py` 的阶梯定义，一行不复制）

---

## 1. 为什么必须重跑

`attribute_fb_all.py` 只取**每回合第一次击杀**（`first.setdefault(r, ...)`），
30 场只有 210 + 438 个单元。同一批日志里有 **4,333 次击杀**。

而我们已经验证过：**换评估单元会翻转判决**（p0_hardened / p0_cs 从"尚未证实"
变成"明确更差"）。所以在拿旧归因的**各层占比**当下一步依据之前，必须重跑。

本工具 `--unit` 可选 `first_blood` / `all_kills`，**同一批日志并排跑**，
这样分布差异只可能来自单元。

## 2. 扛住的结论：A_miss 仍是最大损耗层

| split | 单元 | hit | **A_miss** | story_miss | view_miss | guard_block | timing_miss |
|---|---|---|---|---|---|---|---|
| validation | 首杀 210 | 48.6% | **36.7%** | 9.0% | 1.9% | 0.5% | 3.3% |
| validation | 全击杀 1,407 | 49.8% | **39.7%** | 5.5% | 0.9% | 0.4% | 3.6% |
| train | 首杀 438 | 42.2% | **48.2%** | 5.2% | 0.2% | 0.5% | 3.6% |
| train | 全击杀 2,958 | 48.4% | **41.5%** | 5.0% | 0.7% | 0.4% | 4.0% |

**四个配置里 A_miss 都是最大的损耗层**（聚类 SE 0.99–2.20pp）
→ **"漏拍发生在召回层"这个结论扛住了换单元。**

## 3. 没复现的结论：旧报告的"双赢"

### 3.1 关于 `rank28`（只松选择层）

旧报告 §3.4（validation 10 场、粗单元）称：

> `rank28`：命中 **+4**，**切换还降 5%** —— 第一次出现"命中升 + 抖动降"的双赢

**逐击杀口径（30 场 / 4,310 配对击杀）下：**

| 指标 | 差 | t |
|---|---|---|
| cover_t0 | **−0.32pp** | −0.59 |
| cover_pre | **−0.67pp** | −1.30 |
| any_in_win | **−0.58pp** | −1.08 |

**三个指标全为负，全部不显著。** 双赢没复现。
（留出集上同样是负：−1.20pp，t=−2.09，见 `per-kill-verdict-v0.md` §3.1）

### 3.2 关于 split 之间的噪声

| 口径 | validation | train | 差 |
|---|---|---|---|
| 首杀 A_miss | 36.7% | 48.2% | **11.5pp** |
| 全击杀 A_miss | 39.7% | 41.5% | **1.8pp** |

**粗单元在放大 split 间的差异。** 两个 split 在细单元下收敛到噪声以内。

## 4. 站住的新结果：`both`（两层同时放松）

`ab-cfg-{orig,none,rank28,both}` × 30 场 / 4,333 击杀，配对 4,310：

| 配置 | cover_t0 | cover_pre | any_in_win |
|---|---|---|---|
| `none`（只松召回）| **+0.65pp** (t=2.98) | +0.30pp (t=1.60) | +0.19pp (t=1.10) |
| `rank28`（只松选择）| −0.32pp (t=−0.59) | −0.67pp (t=−1.30) | −0.58pp (t=−1.08) |
| **`both`（两层同时）** | **+2.27pp (t=4.44)** | +0.63pp (t=1.42) | +0.65pp (t=1.63) |

Bonferroni 阈值（3 指标 × 3 组 = 9 次比较）t ≈ 2.39。

- **`both` 在 cover_t0 上 t=4.44，远远过线** —— 这是本线工作里第一次出现
  **统计上站住的正向改动**。
- `none` 单独用也显著（t=2.98），但只有 `both` 的 1/3。
- **`both > 各自单独`** → **旧报告"两道闸串联、单修一层会被另一层吃掉"的框架得到印证。**

### 4.1 但它买的不是"提前到场"

| 配置 | cover_pre（击杀前到场）| cover_t0（击杀当刻在场）| 差 |
|---|---|---|---|
| orig | 73.46% | 64.09% | −9.37pp |
| none | 73.76% | 64.74% | −9.02pp |
| rank28 | 72.79% | 63.77% | −9.02pp |
| **both** | **74.08%** | **66.35%** | **−7.73pp** |

- **`cover_pre` 只 +0.63pp（t=1.42，不显著）**，`cover_t0` +2.27pp（显著）。
- "从未到达"率 31.58% → **29.56%**（−2.02pp）。
- 配对 `arrive` 差 ≈ 0（更晚 50 / 更早 59 / 相同 2632）—— **不是到得更晚，是"更多到达"。**

> **读法：`both` 让镜头更常在击杀当刻/之后落到参与者上，减少完全错过；
> 但几乎没有提高"击杀前就到位"。提前量仍未解决。**

### 4.2 量级要诚实

旧报告称 `both` 命中 +8（**+3.8pp**）。新尺子下是 **+2.27pp**（且只在 cover_t0 上显著）。

**方向对，量级约为旧报告的 1/6，且不落在"提前量"这个更值钱的指标上。**

## 5. 结论与下一步

1. **A_miss 是最大损耗层 —— 稳**（换单元后四个配置全部成立）。
2. **"K 太小"早已被否证**；半径内丢候选 100% 由 `_spatially_distinct_pairs` 的两条去重规则造成。
3. **"两道闸串联"的框架 —— 稳**（`both > none`、`both > rank28`）。
4. **`both` 是现有最有效配置，但买的是"在场"不是"提前"**。
   → **下一个真问题是：怎么把 `cover_pre`（提前量）提上去。**
5. **所有旧报告里基于粗单元的"双赢"结论都要重新过一遍** —— `rank28` 已倒。

## 6. 复跑

```bash
cd /Volumes/ORICO/Projects/agentob
C=/Volumes/ORICO/Projects/agentob-corpus/derived-v2

# 单元对比（首杀 vs 全击杀）
.venv/bin/python tools/tree-b-attribution/attribute_kills.py --root $C \
  --manifest /Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json \
  --unit both --horizon 3

# 两层同时放松的三组判决
.venv/bin/python tools/judge/per_kill_audit.py --corpus $C \
  --arms "orig=ab-cfg-orig:baseline,none=ab-cfg-none:baseline,rank28=ab-cfg-rank28:baseline,both=ab-cfg-both:baseline" \
  --window 192 --out /tmp/perkill-cfg.json
```
