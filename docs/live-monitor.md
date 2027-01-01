# 本机导播监控

监控端接收 [延迟导播服务](live-stream-v1.md) 的标准输出。它只展示导播建议和时间信息，不发游戏指令，也不确认观众看到的画面。无需额外 Python 包、网络资源或浏览器插件。

## 启动

在仓库根目录运行。下面为 PowerShell 命令，假定项目已按开发模式安装。导播服务的 TCP 端口为 18432，监控页面使用另一个随机 HTTP 端口。

```powershell
$env:PYTHONUTF8 = '1'
.\.venv\Scripts\python.exe -B -m agentob.live_stream --match example-01 --port 18432 --horizon 10 | .\.venv\Scripts\python.exe -B tools/cs2/live_monitor.py
```

按终端输出的 Monitor 地址访问页面，再把发送端接到 18432。监控程序不会自动打开浏览器。可在 live_monitor.py 后加 `--port 18433` 指定固定的空闲 HTTP 端口。页面和数据只接受 127.0.0.1 的对应 Host。建议仅在可信的本机环境使用，其他本机进程也可以访问，不提供用户认证。

如果只想检查界面，可以直接输入两条合成消息。

```powershell
@(
  '{"status":"ready","match":"synthetic","horizon":10}'
  '{"status":"decision","tick":64,"round":1,"target_player_id":"A","cutoff":704,"support":544,"short_window":false,"skipped":0}'
) | .\.venv\Scripts\python.exe -B tools/cs2/live_monitor.py
```

输入结束后页面保留最后一次快照并明确提示结束。用 Ctrl+C 退出。正式使用时关闭管道末端可能使上游写入失败，建议整条管道一起停止。

## 读数

- 每 0.5 秒刷新一次，趋势图从左到右显示最近 120 条建议或等待记录，每条等宽。统计数字覆盖本场全部记录，下一次 ready 会清空之前的比赛。
- 可用前瞻按 (cutoff − tick) / 64 计算，规划使用按 (support − tick) / 64 计算。橙色表示窗口短于配置，红色表示缺当前帧。H0 的完整窗口是零秒。
- 连续 hold 算一次停顿。等待补帧时不会把上一次建议当作新选人。跳过数为服务报告的过期发布点总数。只看异常及恢复会保留停顿、恢复、短窗口和跳过的记录。
- 时钟偏差是最近一次外部采样与服务计时的差值，单位为 tick。没有样本时显示横线。暂停状态来自 clock 消息。两秒内没有新决策时提示数据未更新，该提示本身不判定网络故障。
- GET /snapshot 只返回页面所需字段。记录只存在内存中，单行上限 64 KiB。非法 JSON、字段格式不符和超长行计入无效输入，原文不会出现在接口中。
