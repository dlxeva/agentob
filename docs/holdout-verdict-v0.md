# 留出集验收判决 v0 —— `rank28` 未通过

日期 2026-10-03 · 边界：**录播中的因果导播验证**（所有决策只用 ≤T 信息；所有新增行为默认关闭）

前置报告：[`ab-closure-v0.md`](ab-closure-v0.md)（四组对照，开发集判决全部"尚未证实"）

---

## 1. 这轮要回答什么

协议 §3 的最后一步：**在开发集选定方案、冻结参数之后，用新留出比赛验收**，而不是在留出集上反复挑方案。

开发集上唯一在两个 split 都正向的改动是 `rank28`（`contact_rank_override = 2.8`，
即把 `approaching_contact` 的 P0 优先级从 5 压到 2.8，越过 `local_anchor` 的 3）。
本轮**只跑 `rank28` 与 `orig` 两档**，不做任何其它扫描。

---

## 2. 冻结条件

| 项 | 值 |
|---|---|
| 代码版本 | `2f326b3`（导播引擎代码；跑批期间新增的两个分析脚本 `0ae3aa7` 不改 `src/agentob/`）|
| 模型 | **本轮不参与 —— 见 §5.1 更正。** `models/pair_gbdt_v3a.pkl`（459,794 字节 · sha256 `da1b96bb8473723aee7a8b971368021b7b1b5f0605fd4c4d1d792dfde08aa158`）只是仓库内该文件的指纹记录；`ab_runner.py` 无 `--contact-ranker` 参数，全程未加载模型 |
| 留出集清单 | `hf-holdout-v2.json` · sha256 `84e86f2c886bb8200d59a40192a8d671be6accc8977b8fd12c25e6ab2faf249b` |
| 开发集清单 | `hf-selection-v2.json` · sha256 `d12c0c7d66cbe47328086b8eabb4695f51c408a65ebe15fac93a65daac02ebc3` |
| 配置旗标 | `p0_hardened_units=` 空 · `eta_mode=None` · `candidate_dedup_mode` 默认 · 仅 `contact_rank_override=2.8`（rank28 档）|
| 决策步长 | `--every-n-ticks 16` |

### 数据

| | |
|---|---|
| 留出集 | **21 场 / 463 回合（有首杀） / 3114 击杀** |
| patch | 14141 |
| 与开发集关系 | **无队伍重叠** |
| 地图 | 全部 `de_mirage` |
| 解析产物 | `/Volumes/ORICO/Projects/agentob-corpus/derived-v2/hltv*/`（21/21 场；`.dem` 与解析产物均经完整性复核达标）|
| 决策日志 | `derived-v2/hltv*/ab-holdout-{orig,rank28}/decisions_baseline.jsonl` |

**方法纪律**：每组从开局独立运行完整导播时序，各自维护 current POV / 停留历史 / 交战锁；
每个 tick 从同一只读 world 快照独立 decide。**未使用**旧决策记录上的动作替换口径。

---

## 3. 结果

### 3.1 主指标：FB −3s 命中（POV ∈ {killer, victim}）

| 档 | 命中 | ：killer | ：victim | 切换 | 提前离开 |
|---|---|---|---|---|---|
| `orig` | 203/463 **43.8%** | 105 | 98 | 9027 | **48** |
| `rank28` | 205/463 **44.3%** | 104 | 101 | **8641 (−4.3%)** | 57 (+18.8%) |

**差 = +0.43pp**（非配对 1 SE ≈ 3.3pp → **+0.13 SE**）

### 3.2 配对检验（McNemar，正确口径）

| | |
|---|---|
| 新增命中 | **34 回合** |
| 丢失命中 | **32 回合** |
| 净 | **+2 回合** |
| χ² (df=1) | **0.0152** |
| **p** | **≈ 0.902** |

→ **无显著差异。** 34 与 32 几乎完全对消。

### 3.3 全部击杀 −3s 预滚

| 档 | 命中 | 差 |
|---|---|---|
| `orig` | 1505/3114 **48.3%** | — |
| `rank28` | 1487/3114 **47.8%** | **−0.58pp** |

主指标之外的第二个口径上，`rank28` **反而略低**。

### 3.4 代价指标

- 切换 **9027 → 8641（−4.3%）**：镜头更"黏"一点
- 提前离开 **48 → 57（+18.8%）**：命中后离开更快

这与 `ab-closure-v0` 里 P0 硬化的失败模式**同型**（更黏 + 提前离开翻倍），
说明 `rank28` 并没有改变"黏 → 走"这个行为链条，只是把幅度调小了。

---

## 4. 结论

1. **`rank28` 在留出集上「尚未证实」。** 开发集上的 +4 回合（+1.9pp）**未复现**——
   留出集只有 +2 回合（+0.43pp），McNemar p = 0.902。
2. 按协议（"收益不确定就明确写'尚未证实'，不强行开启默认行为"）：
   **`rank28` 不开启默认，保持 OFF。**
3. 加上 `ab-closure-v0` 的判决，**目前所有候选改动全部为「尚未证实」**：
   `p0_hardened` / `closing_speed` / `p0_cs` / `rank28` —— **零改动（`orig`）仍是最优解**。

### 这轮闭环真正的产出

不是"找到一个改进"，而是**证明了筛选机制可用**：

- 开发集 210 回合上看起来两个 split 都 +4 的改动，在 **463 回合的独立留出集**上归零
  → **210 回合的 +4 落在噪声内（1 SE ≈ 3.4pp）是完全可以预期的**，开发集不具备区分 2pp 级收益的功效
- 这为后续任何改动建立了**验收门槛**：开发集上一个改动若只有 +2~4 回合量级的增益，
  **不足以进入留出集**，应先扩开发集或提高效应量

---

## 5. 复跑

```bash
# 1) 冻结检查（确认代码未漂移）
cd /Volumes/ORICO/Projects/agentob        # 迁移后路径（原 ~/Projects/agentob 已废）
git log --oneline -1                      # 期望 2f326b3 或其之后仅 0ae3aa7
#    注：模型 sha256 无需检查 —— 本轮未加载模型（见 §5.1）

# 2) 两档独立时序对照（21 场 × 2 档，约 15 分钟）
.venv/bin/python tools/tree-b-attribution/holdout_verify.py

# 3) 汇总出判决
.venv/bin/python tools/tree-b-attribution/holdout_summarize.py \
  --root /Volumes/ORICO/Projects/agentob-corpus/derived-v2
```

中间产物：`derived-v2/<match>/ab-holdout-{orig,rank28}/decisions_baseline.jsonl`
（`baseline` 是 runner 固定的 arm 名；档位由输出子目录区分）

---

## 5.1 更正（2026-10-03）：本轮的「模型」行不参与，且 venv 缺依赖

§2 原把 `models/pair_gbdt_v3a.pkl` 的 sha256 列为**冻结条件**，**这个表述是误导性的**。

**证据**：

- `ab_runner.py`（本轮唯一的 runner）**没有 `--contact-ranker` 参数**——实测传入即报
  `unrecognized arguments`。两档之间唯一的差异是 `--contact-rank 2.8`
  → 写入 `world.meta["contact_rank_override"]`
- 42 个产物目录（21 场 × 2 档）里**只有 `arms_summary.json` + `decisions_baseline.jsonl`**，
  没有任何模型产物或 ranker 元数据
- 对 `ab_runner.py` grep 模型相关标识（`contact-ranker` / `load_contact_ranker` /
  `pair_gbdt` / `models/`）→ **零命中**

因此模型**既不可能漂移，也不可能影响结果**，它不是被控制的输入。
文件与 sha256 本身无误（实测逐字相符）；问题在于**把它列入「冻结条件」会让人以为它是受控输入**。
按本项目"保留旧判断 + 修正依据"的体例，原行保留在 v0 中，此处更正。

**可复现性另测**：对 `hltv106791` 原样重跑得 `3183 决策`，
与产物中存档的 `n: 3183` **逐字一致**。

**由此暴露的一个后果（重要）**：`pair_gbdt_v3a` 这条路径**在当前 venv 里跑不起来**——
`scikit-learn` 只声明在 `pyproject.toml` 的 optional extras（`dev` / `research`）里，
**迁移后重建 venv 时未被安装**（核心依赖只有 `pydantic` / `polars`）。
故 v4/v5 的 learned contact ranker 实验**在当前 venv 中不可复跑**，
需先 `pip install scikit-learn`。

> 这条对下一步有直接影响：`docs/signal-combinations-v0.md` 里排第一的实验
> （用引擎级可见性替换/增强 `los_proxy` 这个 **ranker 特征**）
> **需要能跑 ranker**，而当前环境不具备。

---

## 6. 已知限制（不要过度解读）

- **单次验收，未做多次重采样**：463 回合下 1 SE ≈ 3.3pp，本轮只做了一次留出验收。
  `rank28` 落在 ±0.13 SE 内，既不能声称有效，也不能声称有害。
- **主指标口径本身已证有缺陷**（`ab-closure-v0` §5.6）：`POV ∈ {killer, victim}` 的布尔口径
  里约 44% 是命中 victim，官方导播同口径下 −3s 只有 1/5。**不应单独作为观感结论。**
- **未测观感**：本轮全部是决策级验证（镜头给了谁）。**不代表画面更好看。**
  要声称观感提升，需要 scene 级画面读取（`docs/ab-closure-v0.md` §8 第 1 项）。
- **`los` / `nav_distance` 仍为 `null`**：几何代理不等于接触时间。
- **3 个 golden 测试在本地失败**（`test_contact_policy.py` / `test_contact_ranker.py`）：
  与改动无关，属本地 Py3.11 vs CI Py3.13 环境差异（此前 `git stash` 对照已确认）。
- **留出集与开发集虽无队伍重叠，但同属 HLTV europe 分片**：可能共享地图/版本/风格偏置。

---

## 7. 下一步（按证据排序）

1. **扩开发集的功效**：210 回合分辨不了 2pp 级收益。要么把开发集扩大到与留出集同量级
   （463 回合约 21 场），要么只追效应量 ≥5pp 的改动。**在这之前不要再看开发集上的 +4。**
2. **scene 级画面读取**（`ab-closure-v0` §8 最高优先）：补 `visible_contact / occlusion /
   visual_tension`，把"空等"与"跟错人"分开——当前 FB 口径分不出这两者。
3. **主指标拆分落地**：`pov_role`（killer/victim/other）已在本轮汇总实现，下一步加 `story_id`。
4. **真实可见性**：用与 demo 同版本的 nav/BSP 替换 `los_proxy`。
