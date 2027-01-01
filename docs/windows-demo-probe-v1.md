# Windows 离线 Demo 实机记录

2027-01-01，CS2 build 25218825，Vitality–FURIA Mirage 第一回合。原始日志、配置和解析结果只保留在本机。默认 Rule，未训练或调整权重。

## 复测条件

仅限离线 Demo。启动前检查 F8 空闲、备份已有配置。按 cs2-phase2-test-kit-v1.md 启动本机探测器并安装新生成的 GSI 配置。使用 Python 3.13 与项目 dev 依赖。解析目录必须含 ticks.parquet、events.parquet 和 parse_meta.json，需具备 raw_demo 指纹和经 game_time 校准的 tick_rate_evidence。此次按 player/director_pipeline.py 的 parse 阶段生成，采样间隔 8 tick。

在 game/csgo/cfg 下新建专用 agentob_probe_local.cfg，内容如下。另建空的 agentob_step_local.cfg 专供脚本覆盖。只在本机 Steam 单次启动参数中使用 -insecure -condebug +exec agentob_probe_local.cfg。不要用于联网游戏。

```text
bind F8 "exec agentob_step_local"
playdemo "vitality-vs-furia-m1-mirage.dem"
```

进入第一人称，控制台执行 demo_pause，关闭控制台。使用全新 console.log 或检查本次启动记录和文件名。脚本需要 CS2 保持前台，使用延迟启动后切回游戏。接收器保持运行，端口 8799，默认起点 1250，终点 6400。使用新的输出文件名。

```powershell
Start-Sleep -Seconds 5
.\.venv\Scripts\python.exe tools/cs2/windows_demo_probe.py --pid (Get-Process cs2).Id --derived data/derived/cs2-phase2-inputs/vitality-vs-furia-m1-mirage --out data/derived/live-test.jsonl
```

本机接收器本次运行的包号从 1 开始，审计时使用同一份 gsi.jsonl。可用 tools/cs2/audit_probe.py 日志路径 --derived 解析目录 检查观察到的切换总数，包含手动切换和游戏自动切换。脚本遇到失焦或时钟异常即退出，异常退出时游戏可能仍在播放。结束后执行 unbind F8，恢复原配置，关闭接收器，移走本次专用配置。

## 证据与限制

- demo_info 只给总长度。前跳 4000 和后跳 1800 时，日志分别报告游戏 tick 50814 和 48614。偏移 46814 与解析表一致，每次启动都重新核验。跳转后暂停日志可能相差 1 tick，禁止直接把该暂停值当作跳转目标。
- 约每 0.5 秒通过 F8 执行一次 demo_pause 和 demo_resume，要求两条日志 tick 一致且暂停持续 0 tick。该方式会主动干预回放，可能影响流畅度。运行途中请勿手动暂停或跳转。进度来源是控制台，GSI 用于镜头确认。两种采样非原子同步。
- 命令按无歧义的选手名发出，确认按后续 GSI 包的 SteamID 验证。十人名单相同无法独立证明录像身份，须同时检查本地文件和控制台。仅验证单场首回合，不代表整场稳定性或镜头质量。

## 本次结果

首跑在终点最后一条请求回传前退出。修正后，第二次从 tick 1286 采样到 6377，覆盖解冻 1398 至回合结束 6371。160 条记录中 KEEP 94 次，切镜请求 33 次，按后续独立 GSI 包逐条确认 33 次，无未决请求。相邻确认间隔中位数 1.75 秒，32 个间隔中 16 个短于 2 秒。切镜频率需另做观感评测。两次均为同一回合，未做跨场验证。
