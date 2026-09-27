# Eval metrics v0

English: agreement rate, `candidate = 0`, and `DEFAULT_KEEP = 0` are diagnostics, not quality. Baseline is frozen at `1c0256c`. R1–R6 are development samples. The current Jev question, after P0 event rank is fixed, is POV and timing — not multi-story competition. Tree A ceilings: `t_contact_s` is a distance proxy, `enemies_in_view` has no occlusion, and nearest-pair contact over-prunes.

中文要点同上，供对照 issue #7 的评测冻结。

## 这些数字不是质量

| 读数 | 它实际表示 | 它不表示 |
| --- | --- | --- |
| 一致率 | Rule 与 Jev 最终动作相同的 tick 比例 | 镜头更好 |
| candidate = 0 | 守卫前建议的人没有分叉，或 compare.md 没把分歧标进 candidate | 候选层已经正确 |
| DEFAULT_KEEP = 0 | 规则引擎没有落到「没有事件就留下」 | 空窗被讲对了 |

基线提交是 `1c0256c`。R1–R6 是开发样本（Liquid vs NRG Mirage 的本地 derived），不是冻结的测试集，也不要为了把这些诊断刷高去改阈值。

issue #7 的顺序：先把这把尺子修好。不调 OB 阈值、`CLEAR_P0`、接触半径或 editorial 旋钮。

## 当前 Jev 实验在问什么

P0 事件秩已经固定之后，这一轮只看 POV 和时机：同一事件上镜头站谁、切得早还是晚。还不是多故事竞争（两条故事同时抢表达权、再比完播）。

## Tree A 的天花板

代码里的三个近似，评测时要当成上限，不要当成真实可见性：

- `t_contact_s` 是距离代理：到最近敌人的距离除以跑速（`tree_a._contact_seconds`），不是视线接触，也不是交火开始。
- `enemies_in_view` 没有遮挡：距离在接触半径内且朝向对齐就算「在画面里」（`readability_features`），墙和烟都不挡。
- 最近一对接触会过度剪枝：`approaching_contact` 只留全场最近的一组 T–CT。更远但更该讲的接触不会进这个候选。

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
