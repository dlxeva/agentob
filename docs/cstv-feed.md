# CSTV 转播接入延迟导播服务

CSTV 网络转播就是观众在游戏里用 `playcast` 看比赛的那一路。适配器读取它的最新片段，转成服务需要的半秒快照和事件。它只发 HTTP GET，不操作游戏。为什么先接这一路，见[数据来源对比](cs2-data-sources.md)。

**目前只用 demo 模拟的转播验证过，没有连过真实 CS2 服务器。** 连接他人的转播前，先确认主办方允许程序读取。

## 组成

| 部分 | 作用 |
|---|---|
| `tools/cs2/cstv/tap` | Go 程序，解析转播，每 32 tick 输出一行 JSON。解析库为 demoinfocs-golang v6.0.0-rc.3 |
| `src/agentob/cstv_feed.py` | 启动 tap，核对连续性，交给现有 `Sender` 和 Rule |
| `tools/cs2/cstv/replay` | 把 demo 当作直播放出来，只用于测试 |

## 使用

需要 Go 1.27 以上。先编译，再分别启动服务和适配器：

```
cd tools/cs2/cstv && go build -o bin/ ./tap ./replay && cd -
python -m agentob.live_stream --match m1 --port 18432 --mode delayed --horizon 10
python -m agentob.cstv_feed --url <playcast 地址> --match m1 --port 18432 --tap tools/cs2/cstv/bin/tap
```

没有服务器时，用 replay 提供地址。它在第一行输出 `url`，约 27 秒后可以加入：

```
tools/cs2/cstv/bin/replay -demo data/demos/liquid-vs-nrg-m2-mirage.dem -from 46000
```

- **对照组**：同一路转播，服务改用 `--horizon 0`。
- **选人模型**：服务用 `--horizon 0 --picker kill_model` 时，适配器也要加 `--picker kill_model`。默认不启用。
- **没有延迟的比赛**：不要用这一路。转播按 3 秒一段发送，数据天生晚 1 至 3 秒。

## 行为

- tick 从本段开头算起，`segment` 行的 `base` 加上 tick 就是服务器 tick。
- 中途加入时等到下一回合开始才输出，避免缺少本回合之前的下包和击杀。
- 热身不输出。回合数没有增加（刀局后重开、恢复备份）时开始新的一段，服务以 `m1#2` 这样的新名字重启，还没播出的旧建议会丢弃。
- 片段晚到时每 0.25 秒重试，默认 30 秒没有新片段就结束。
- 教练不计入选手。地图限于 `stream_maps.STREAM_MAPS`。换图需要重新启动。

## 模拟验证 · 2027-01-01

Liquid–NRG Mirage，公开 demo，已多次使用，不是盲测集。

| 检查 | 结果 |
|---|---|
| 整场选手行，与 demoparser2 离线解析比较 | 108,830 行的位置、朝向、血量、护甲、金钱、存活、回合全部一致 |
| 整场规划器事件 | 离线的 3,720 条全部一致，另多出 5 条开始拆包 |
| Rule 选人 | 5439/5442 步一致 |
| delayed，前瞻 10 秒，模拟镜头 | 击杀命中 126/146，动作全程 113/146，与离线解析相同 |
| nodelay，模拟镜头 | 74/146 和 59/146，与离线解析相同 |
| delayed 搭配前瞻 0 秒 | 镜头轨迹与 nodelay 相同 |
| 中途加入（两处，并扣住一个片段） | 从下一回合起与整场读取逐条一致 |
| 实时速度，片段正常 | 数据到手中位 1.8 秒，最慢 3.3 秒 |
| 实时速度，一个片段晚到 5 秒 | 最慢 8.2 秒，30 秒延迟下没有停顿或跳步 |

武器显示名和闪光时长的口径与 demoparser2 不同，现有 Rule 和规划器不使用它们。3 步 Rule 差异出现在同一时刻，原因未查。

## 中途加入曾漏事件的原因

最早的模拟漏了 1 次下包和几次开枪，武器名也有缺失。原因在模拟切片：demo 的完整快照只重复上次之后变化过的数据表，而转播的 `/full` 必须自带全部数据表。补齐后解析库不需要任何改动。真实服务器自己生成 `/full`，仍需实测确认。

## 待真实服务器确认

1. 真实 `/full` 和片段能否直接解析，`weapon_fire` 等原始事件是否齐全。
2. `tv_delay` 与片段到达时间的关系。
3. CS2 客户端用 `playcast` 时画面上的 tick，与 `base` 换算后是否对齐。
