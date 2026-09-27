# Eval metrics v0

English: agreement rate, `candidate = 0`, and `DEFAULT_KEEP = 0` are diagnostics, not quality. The hard predictive metric is First Blood Pre-roll ([`first-blood-preroll-v0.md`](first-blood-preroll-v0.md)): R1–R6 baseline **−3s 0/6, −2s 3/6, −1s 3/6**. Priority is the Tree A Candidate Event Set (Top-K spatially distinct contacts). Jev stays on one primary event; multi-event Choice is next. Do not retune `CLEAR_P0` or Jev thresholds against these development rounds. `t_contact_s` is the `distance_time_proxy` alias (distance/250), `enemies_in_view` has no occlusion, and a single global nearest pair is no longer the only contact candidate.

中文：一致率、`candidate = 0`、`DEFAULT_KEEP = 0` 是诊断，不是质量。硬指标是 First Blood Pre-roll，R1–R6 基线 **−3s 0/6、−2s 3/6、−1s 3/6**。优先做树 A 的 Candidate Event Set。Jev 仍看一个主事件；多事件 Choice 是下一步。不要为这些开发回合去拧 `CLEAR_P0` 或 Jev 阈值。

## 这些数字不是质量

| 读数 | 它实际表示 | 它不表示 |
| --- | --- | --- |
| 一致率 | Rule 与 Jev 最终动作相同的 tick 比例 | 镜头更好 |
| candidate = 0 | 守卫前建议的人没有分叉，或 compare.md 没把分歧标进 candidate | 候选层已经正确 |
| DEFAULT_KEEP = 0 | 规则引擎没有落到「没有事件就留下」 | 空窗被讲对了 |

基线提交是 `1c0256c`。R1–R6 是开发样本（Liquid vs NRG Mirage 的本地 derived），不是冻结的测试集，也不要为了把这些诊断刷高去改阈值。

issue #7 的顺序：先把这把尺子修好。不调 OB 阈值、`CLEAR_P0`、接触半径或 editorial 旋钮。

## 当前实验在问什么

硬问题是 First Blood Pre-roll，不是 `agree(Rule↔Jev)`。树 A 先交出一组空间上分开的候选事件；Rule 在这组里选一个主接触。Jev 仍只对**一个**主事件做 Choice（POV 与时机）。多事件竞争（两条故事同时进 Choice）是下一步的树 B，这一轮不声称已经做到。

## Tree A 的天花板

代码里的近似，评测时要当成上限，不要当成真实可见性：

- `distance_time_proxy`（别名 `t_contact_s`）是距离代理：到最近敌人的距离除以 250（`tree_a._contact_seconds`）。R1–R6 上它和时间到第一次受伤的相关大约 0.416，MAE 大约 4.73 秒。不是视线接触，也不是交火开始。
- `enemies_in_view` 没有遮挡：距离在接触半径内且朝向对齐就算「在画面里」（`readability_features`），墙和烟都不挡。LOS / nav 字段先留空。
- 接触候选是一组，不是全场最近的一对：`approaching_contact` 最多 K=3，且要求空间上不是同一场打斗。审计里 −1s 时最近一对等于真击杀对的比例大约 42.6%，真击杀对的中位名次大约 3。Jev 还不会在这三个事件之间做 Choice。

## post-plant clutch 怎么算

全局 1vX 与 `global_clutch_player` 同一条定义：一方恰好 1 人存活，另一方至少 2 人。单人方是那一个存活的人。

计分只问：决策 tick 落在下包之后的 1vX 上时，`target_player_id` 是不是这个单人方。

不会用来认人的东西：

- Rule / Jev 的 reason code（包括 `CLUTCH`）
- 下包后出现最多的 POV

| 情况 | 记法 |
| --- | --- |
| 没有事实来源 | `unknown`（不是 0/0） |
| 扫过时间线，没有下包，或下包后没有全局 1vX | `N/A` |
| 有 1vX，但决策 tick 对不上 | `unknown` |
| 对得上 | `singleton keep/total` |

compare 目录、`compare.md` 或决策 jsonl 缺失时，一致率和分层计数也是 unknown / error，不补 0，笔记里也不写实况对照已经成功。

## 再生 clutch 事实

本机有 derived 时再跑。`.dem` 从 Release 下到 `data/demos/`（[`../data/demos/MANIFEST.md`](../data/demos/MANIFEST.md)）。不要把 demo / parquet 提交进 git。R1/R4 的对应命令在 [`analysis-toolkit-v0.md`](analysis-toolkit-v0.md)。R1–R6：

```bash
python scripts/summarize_round_compares.py \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --rounds 1-6 --suffix compare-v2 \
  --emit-clutch-facts data/derived/liquid-vs-nrg-m2-mirage/clutch_facts.json \
  -o data/derived/liquid-vs-nrg-m2-mirage/NOTES-r1-r6.md
```

脚本会读 `ticks.parquet` 与 `events.parquet`，在每个采样 tick（含决策 tick）上调用 `StateBuilder.at`，再用 `global_clutch_player` 认单人方。下包 tick 来自该回合里的 `bomb_planted`。

没有 parquet 的 CI 把这份小 JSON 传回去：

```bash
python scripts/summarize_round_compares.py \
  --derived path/to/compare-root \
  --clutch-facts clutch_facts.json \
  --rounds 1 \
  -o /tmp/NOTES.md
```

`clutch_facts.json` 形状：

```json
{
  "version": 1,
  "rounds": {
    "1": {
      "scanned": true,
      "plant_known": true,
      "plant_tick": 4822,
      "windows": [
        {
          "start_tick": 5100,
          "end_tick": 6400,
          "singleton_id": "nitr0",
          "ct_alive": 1,
          "t_alive": 3
        }
      ]
    }
  }
}
```

`windows: []` 且 `scanned: true`、`plant_known: true`、`plant_tick: null` 表示没有下包（N/A）。不要省略 `windows` 来表示「没有 1vX」——省略会被当成 unknown。

也可以在 `points` 里给出逐 tick 的单人方（`null` 表示这个 tick 已观察、但不是全局 1vX）。有 `points` 时 POV 检查以它为准。

## Jev 贡献账本

同一脚本从现有 `decisions_*.jsonl` 计数，不改策略：

- 多选项 Choice：`meta.model_distributions.probabilities` 里至少两个真实 POV
- raw 不同：Jev `meta.model_distributions.choice` 对比 Rule `meta.suggested_action.target`（都在切换守卫之前；Rule 侧没有单独的「模型选择」）
- 最终 POV 不同：两边 `target_player_id`

如果日志没有 `model_distributions.choice`，raw 比较改用 `suggested_action.target`，并在账本里写明这是 editorial 之后、切换守卫之前，不是原始 Choice。没有概率字段时，多选项计数为 unknown，不记 0。Jev jsonl 为空（跳过实况）时整本账为 unknown。

## 可看的双视角

尺子只回答诊断数字。同一回合的 Rule / Jev 要按镜头段审，不只看 tick 表。优先 R1 或 R6，再加 R4。见 [`watchable-dual-pov-v0.md`](watchable-dual-pov-v0.md)。那条路径不改阈值。
