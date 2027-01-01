# Mirage 本机延迟导播数据通道

适用于可信的本机开发环境。接收进程可在换场时复用，每场使用新的发送进程。接收进程只监听 127.0.0.1 上的 TCP 端口，未做身份认证。match 用来防止串场。输出为选人建议，不发游戏命令，不控制实际视频延迟。需要 Python 3.11 以上及可编辑安装的项目和 dev 依赖。

## 无游戏验证

```powershell
.\.venv\Scripts\python.exe -B tools/cs2/live_stream_smoke.py
.\.venv\Scripts\python.exe -B -m pytest -q tests/test_live_stream.py tests/test_stream_lanes.py tests/test_jitter_benchmark.py tests/test_stream_playback.py
```

第一条命令运行约 35 秒，结束时自动关掉临时回环端口。在同一进程内实时生成两名虚构选手，调用 Rule 后通过 TCP 发送。故意扣住 tick 64，约 32.5 秒时重连并补传。预期依次看到 decision、hold、resumed 和后续 decision。恢复时 skipped 表示这次丢弃的过期建议数，具体数量取决于主机调度。测试中的补传由故障脚本主动安排。发送端自动重连由单独的丢确认测试覆盖。

## 两种播出模式（D-029）

| --mode | 播出延迟 | 默认前瞻 | 用途 |
|---|---:|---:|---|
| delayed（默认） | 30 秒 | 10 秒 | 有延迟推流的比赛 |
| nodelay | 0 秒 | 0 秒 | 本来就没有延迟的比赛，同时是对照组 |

`--horizon` 可以改前瞻，但不能超过播出延迟，否则拒绝启动。nodelay 没有缓冲，直接使用最新到达的帧，当前帧晚到一步（0.5 秒）以上才报 hold。

nodelay 可以加 `--picker kill_model` 换成只看过去的选人模型，命中更高、切镜更少，见[无延迟选人模型](kill-model/README.md)。发送端要加同样的参数。默认仍是规划器。

`--clock external` 时服务不自己计时，由播放端报告画面上的 tick，并附上实际观察到的镜头：

```json
{"match":"example-01","playout":96,"camera":"A","since":64}
```

playout 必须是 32 的倍数且只能前进。since 是当前镜头开始的 tick。返回 status 为 decision 的一行，含 target_player_id、cutoff、support 和 arrived。省略 camera 和 since 只推进时钟，返回 advanced。当前帧未到返回 hold，原样重发上一条会得到相同结果。服务按实际镜头规划，不假设自己的建议已经执行。

实机脚本用 `Watch-AgentOB.cmd --mode delayed` 或 `--mode nodelay` 走这条通路，服务由脚本自动启停，决策另存 service.jsonl。不带 --mode 时仍走原来的进程内规划器，便于复现旧结果。没有 CS2 时用 `python tools/cs2/service_sim.py --synthetic --mode nodelay --out <新目录>`，[模拟结果](live-service-sim.md)。

## 对接标准化数据

真实比赛的 CSTV 转播用[转播适配器](cstv-feed.md)接入，它会自动完成下面的转换。

先启动接收端。默认前瞻 10 秒，可显式指定 0、5、10、20、30 秒。省略端口时从 ready 行读取系统分配的端口。

```powershell
python -m agentob.live_stream --match example-01 --port 18432 --horizon 10
```

另一个进程将实时数据转换为下述 JSONL 并通过标准输入交给发送端。每行一个 UTF-8 对象，发送后立即刷新。接收端和发送端的标准输出都需要持续读取。

```powershell
python -m agentob.live_sender --match example-01 --port 18432
```

```json
{"tick":0,"players":[{"tick":0,"round":1,"player_id":"A","steamid":"1","team":"CT","x":100.0,"y":0.0,"z":0.0,"health":100},{"tick":0,"round":1,"player_id":"B","steamid":"2","team":"T","x":0.0,"y":0.0,"z":0.0,"health":100}],"events":[]}
```

- 输入使用比赛相对时钟，每秒 64 tick，从 0 开始每 32 tick 一帧。按顺序提供当前选手快照，可附加 tick 减 8 的位置样本。events 仅含上一帧之后至当前帧的事件，使用 event_name 和 tick，击杀事件使用 attacker_name 和 user_name。身份与 player_id 保持一致。上游需处理原始数据包的时间映射、排序和补齐。
- 发送端调用 RuleStream，位置数据留在发送端。线上帧包含 match、tick、round、live、target_player_id、events。每行最多 256 KiB。接收端允许首帧之后的乱序，最多缓存 128 个决策步。首帧必须为 0。
- 每帧返回 accepted、duplicate、retry 或 rejected，next_tick 为首个不连续点。已释放的旧帧按 tick 去重。自带发送端串行等待确认，网络错误会重连并重发同一帧，约 60 秒后超时。拒绝、状态丢失或不可恢复的序号不一致会终止。发送端和接收端均无跨进程重启的持久化恢复。
- 首帧收到时启动单调时钟，30 秒后开始发布，每半秒一次。连续数据不足会缩短前瞻，缺当前帧则 hold。补齐后丢弃错过的发布点，继续输出当前建议。决策中 support 不得越过 cutoff。时钟从首帧到达起算，尚未和外部播出时钟校准。可通过[时钟控制](live-clock.md)暂停、恢复、检查漂移和重开，暂停时上游也需要同步冻结比赛时间。
- 已支持[对时后的观战快照与外部事件转换](spectator-feed.md)。通过 map_name 或发送端 --map-name 指定地图，旧输入默认 de_mirage。尚未连接真实赛事源或实际画面确认。已通过[十人合成负载](live-load.md)与[本机监控](live-monitor.md)联调。真实比赛时钟、画面同步和实际切镜效果仍待验证。[镜头排序](ranking-pilot.md)与[叙事奖励](learned-story.md)均为离线实验。
