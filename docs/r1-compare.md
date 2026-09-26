# Round-1 Rule vs Jev

对照的是同一条 Mirage 第一回合。验收口径：世界输入相同，初始镜头相同，之后各臂只跟自己的决策历史。

共享，在写上任一臂的镜头之前：

- `StateBuilder.at(T)`，只要 tick / 事件 ≤ T
- 这份快照上的自动树 A（`build_tree_a`）
- 同一份 `generate_candidates`
- 同一套守卫：`SWITCH_GUARD_VERSION`、最短停留 192 tick、乒乓窗口 128 tick

各管各的：`current_pov`、story、Jev watchlist。下一次镜头只来自该臂自己的最终动作。

`decisions_*.jsonl` 里 `suggested_action` 是守卫前的建议，`final_action` 是守卫放行后的动作。`compare.md` 把不一致标成：

| 层 | 什么时候 |
| --- | --- |
| state | 两边的世界快照、候选键或守卫阈值不一样。这里应是 0；不是 0 就是 harness 错了 |
| hold | 最短停留、乒乓、补枪窗或故事保持把一边的切镜拦住 |
| value | 守卫前建议的是同一个人，但分值或 Noul 门槛不同 |
| timing | 这一拍镜头不同，随后几拍汇合到同一个人 |
| candidate | 守卫前建议的人不同，而且没有汇合 |
| latency | 上面都解释不了，并且 Jev 这一拍的耗时超过决策步长 |

Jev 比 Rule 差也是有效结果。mock 和录像只证明链条，不是效果。

## 本机数据

Demo 和 derived parquet 不在 git 里。目录在的时候，对照会读：

`data/derived/liquid-vs-nrg-m2-mirage/ticks.parquet`  
`data/derived/liquid-vs-nrg-m2-mirage/events.parquet`

还没有的话，把 GOTV `.dem` 放在本机（不要提交），再解析：

```bash
python -m agentob.parse_demo data/demos/liquid-vs-nrg-m2-mirage.dem \
  -o data/derived/liquid-vs-nrg-m2-mirage \
  --tick-stride 8
```

树 A 只认 Mirage。`parse_meta.json` 里的 `map_name` 应为 `de_mirage`。

自动树 A 用 XY 上离已知锚点最近的线（B apps / mid / A palace-ramp），接触时钟是到最近敌人的距离除以 250。`has_smoke` 只看当前武器和 `inventory`；现有 tick 列没有收起的道具，所以没掏出来的烟会是 false。C4 看 `weapon_c4` 或仍被携带时的 `bomb.carrier_id`。先验是问题单里的地图常数，不是这一回合后来发生的事。

## 没有密钥

CI 和 `pytest` 不需要 `TYPESAFE_API_KEY`。

```bash
pytest -q
```

有 derived、只想把链条跑通（mock，不是效果报告）：

```bash
python -m agentob.r1_compare \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --jev-mode mock \
  -o data/derived/liquid-vs-nrg-m2-mirage/r1-compare
```

`--jev-mode auto`（默认）在没有密钥时跳过 Jev，仍然写出 Rule 的 `decisions_rule.jsonl`，`decisions_jev.jsonl` 为空，`compare.md` 标明没有发网络请求。

录像回放：JSONL 每行一个对象，带 `tick`、`probabilities`，可选 `scores` / `nouls` / `score` / `noul`。

```bash
python -m agentob.r1_compare \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --jev-mode recorded \
  --jev-recorded path/to/answers.jsonl \
  -o data/derived/liquid-vs-nrg-m2-mirage/r1-compare
```

## 实况效果报告

需要本机 derived，以及只放在环境里的密钥。先装可选依赖：

```bash
pip install -e ".[jev]"
```

然后：

```bash
TYPESAFE_API_KEY=... python -m agentob.r1_compare \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --jev-mode live \
  -o data/derived/liquid-vs-nrg-m2-mirage/r1-compare
```

每个决策 tick 一次 TypeSafe 请求。默认每 64 tick 一次，再加上该回合里的击杀和下包/拆包 tick。第一回合大约几十到一百多次调用。`--every-n-ticks` 可以放大步长。

输出：

- `decisions_rule.jsonl`
- `decisions_jev.jsonl`
- `compare.md`

`compare.md` 开头的 `identical world snapshots` 应为 yes。state 层应为 0。
