# 比赛时钟控制与换场

[本机延迟导播服务](live-stream-v1.md) 在接收首个 tick 0 时启动时钟，按每秒 64 tick 计时。扣除显式暂停时间后，经过 30 秒才开始发布。每 32 tick 最多给出一条镜头建议。

## 发送控制

控制命令使用接收服务的 TCP 端口，只供可信本机的单一控制端使用。match 用于防止混场，无鉴权能力。下例假定服务已收到 example-01 的第一帧。

```powershell
python tools/cs2/live_control.py --port 18432 --match example-01 --seq 1 pause
python tools/cs2/live_control.py --port 18432 --match example-01 --seq 2 resume
python tools/cs2/live_control.py --port 18432 --match example-01 --seq 3 sample --tick 64
python tools/cs2/live_control.py --port 18432 --match example-01 --seq 4 restart --new-match example-02
```

- pause 立即冻结接收端发布时钟，包括预缓冲、等待补传期间。上游需要同时暂停比赛相对时间，避免把暂停期间的墙钟时间算进 tick。队列仍接收在途帧和补传帧，满时继续执行原有背压。普通网络断开不会自动暂停。
- resume 恢复计时，暂停期间不积累待补发的镜头。重复暂停或重复恢复不会多次扣减时间。
- sample 使用实际外部比赛相对 tick，上例 64 表示比赛开始后 1 秒。每次采样与接收端扣除暂停后的经过时间对比，不减 30 秒播出延迟。外部 tick 可持平，不能回退。漂移告警仅用于排查，也可能包含传输延迟、起始时刻偏差。采样不会自动校时或扩大前瞻范围。
- restart 保留接收进程、端口和前瞻配置，立即丢弃旧场缓冲、镜头规划状态与计时数据。每次换场或从头重开须使用进程内从未用过的新 match。先停止原 Sender，再用新 ID 启动新 Sender，从 tick 0 重新开始。旧 ID 发送的任何帧和控制均会被拒绝。

## 回执和时钟读数

控制与标准帧共享 JSONL 连接格式。示例原始消息为 `{"match":"example-01","control":"sample","seq":3,"tick":64}`。每场使用递增的非负整数 seq，可跳号。原样重试最新的非换场命令会返回原回执，不再通知监控端。旧序号、同号异内容及无效字段均返回 rejected，不变更状态。换场后旧命令失效，新场序号可从 0 开始。

pause、resume、sample 成功会收到 clock 回执，包含 control、seq 和以下时钟读数。用 Python 调用 `session.clock_state()` 可随时查看同一组读数。restart 成功回执为 ready，含新 match 和 horizon。接收服务的标准输出同步通知监控端，ready 行另含 port。

| 字段 | 含义 |
|---|---|
| match | 当前场次 ID |
| paused | 发布时钟是否冻结 |
| elapsed_tick | 本地经过的比赛 tick，首帧前为空 |
| drift_ticks | 最近一次外部 tick 减去采样时本地经过 tick，正值表示外部时钟领先。未采样时为空 |
| drift_warning | 最近一次偏差绝对值达到 32 tick 即告警。收到正常采样后清除 |

## 合成验证

```powershell
python -B -m pytest -q -p no:cacheprovider tests/test_live_clock.py tests/test_live_control.py tests/test_live_stream.py
```

测试使用虚拟时钟与本机回环连接，不依赖比赛文件或游戏。控制动作在接收端收到命令时生效，不负责暂停视频播放器、自动检测游戏停顿或跨进程保存状态。
