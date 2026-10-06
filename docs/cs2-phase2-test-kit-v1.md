# 第二阶段实机测试包 v1

2026-10-07。已经实现：本机GSI探测、因果单步Rule联调、镜头确认后提交历史、结果收集。尚待实机验证：CS2 demo是否发送所需GSI字段、真实播放tick接口、程序化切人通道。**当前包还不能连续自动接手CS2。** 默认Rule与Jev暂停保持。

demo和对应解析表可用单独搬运包带走，见[换电脑接手说明](cs2-phase2-handoff-v1.md)。源码包不含这些大文件。

## 晚点换电脑后的第一轮：约五分钟接口探测

默认准备Windows入口，另一台电脑上的Python核心同样可用。接收器必须运行在**安装CS2的那台电脑**；这里的127.0.0.1指该电脑。只需Python 3.11或更新版本，第一轮不用安装AgentOB依赖，不用录视频。

1. 解压测试包，双击 `tools/cs2/start_probe.cmd`，保持终端打开。记下终端显示的本次 `data/derived/cs2-phase2-runs/run-...` 目录。
2. 将该目录新生成的 `gamestate_integration_agentob.cfg` 复制到CS2安装目录的 `game/csgo/cfg/`。可从Steam的游戏本地文件入口定位。若已有同名配置，先保留原件；本次使用新配置。配置包含本机随机认证令牌，请勿发到聊天或仓库。
3. 启动或重启CS2，在游戏中播放我们用的同一份Mirage demo。浏览器打开 `http://127.0.0.1:8799`。观察接收数量、当前选手、SteamID、全体选手字段覆盖是否更新。游戏尚未发送数据时页面为等待状态。
4. 用游戏现有观战操作手动切两名选手，检查页面当前选手是否跟着变化。记下是否一致。身份回传通过仍不等于程序命令执行通过。
5. 暂停、恢复、前跳、后跳各做一次。如果游戏控制台支持 `demo_info`，保存显示内容到本次目录的 `console-clock.txt`。该命令输出能否提供可靠tick仍待确认；未知命令也如实记录。**provider timestamp与phase倒计时均没有验证为demo tick，禁止替代真实进度。**

在 `notes.txt` 写：系统、CS2版本、demo文件名、是否收到数据、两次切人是否回传、暂停/跳转现象即可。游戏不发数据时先确认配置路径、重启和接收器是否仍运行；不需要反复观看整场。

退出：Ctrl+C停止接收器。移走本次安装的cfg即可撤回探测；若替换了旧配置，恢复原件。探测器只监听本机，不发游戏指令。

## 把结果带回来

接收器已对JSONL中的auth递归去除。停止接收后，在包根目录终端运行（替换实际run目录）：

```bat
py -3 tools/cs2/collect_result.py data/derived/cs2-phase2-runs/run-实际编号 --out data/derived/cs2-phase2-results.zip
```

结果包仅包含指定的 `gsi.jsonl`、可选 `decisions.jsonl`、`console-clock.txt` 和 `notes.txt`；不带生成cfg。文本备注请只写测试内容，不粘贴密钥。GSI数据包含选手SteamID等测试事实，按私人项目资料处理。不需要额外录制。

## 可选：单步因果决策联调

这一步需同一demo的本地解析表以及**人工读取的真实tick**；首轮无需做。它用于验收数据隔离与回传机制，人工输tick不作为第二阶段连续自动接手的完成依据。

```bat
py -3 -m venv .venv
.venv\Scripts\python -m pip install -e ".[demo]"
.venv\Scripts\python tools/cs2/causal_step.py --derived 本地解析表目录 --out data/derived/cs2-phase2-runs/run-实际编号/decisions.jsonl
```

解析目录需有 `parse_meta.json`、`ticks.parquet`、`events.parquet`，限当前Mirage与64 tick/s时钟口径；元数据必须带 `tick_rate=64` 和至少三个 `tick_rate_evidence.samples` 游戏时间点，读取器会重算验证。请核对解析输入与游戏播放同一demo；工具当前只核对地图和身份，未实现demo指纹自动匹配。包内不附demo或解析数据。64 tick/s映射仍需本机实测校准，倍速由真实tick驱动。

输入tick后，读取层先截断≤T的所有表，再构建状态，当场调用Rule。建议目标显示为选手姓名与SteamID，使用游戏现有观战操作手动切换，再输入当前真实tick检查回传。工具不猜数字键与观战槽位的映射。

输入 `pause` 暂停；跳转后输入 `jump T` 重建相机历史；换demo须退出重新启动。等待确认超过8秒、GSI超过3秒未更新、身份无法映射时停止推进。短时跨进程时间差取本机monotonic时钟；暂停时GSI可能停发，恢复后等新状态。仅接收地图与SteamID还无法自动识别一份demo已换成另一份。

## 接下来如何达到完整第二阶段

| 门槛 | 当前证据 | 后续动作 |
| --- | --- | --- |
| GSI实际demo状态与观战对象 | 接收器和模拟HTTP测试通过；游戏未测 | 本次五分钟探测 |
| 真实播放时钟 | 手工tick输入；自动接口未实现 | 用实机输出确定tick、暂停、倍速、跳转适配 |
| 当场决策且隔离未来 | 前缀截断与未来扰动测试通过 | 接真实时钟持续调度；保留因果日志 |
| 程序切人和确认 | 建议/确认状态机通过；命令传输未实现 | 验证本机控制接口、稳定身份映射和失败处理 |
| 游戏内整回合与异常测试 | 未验收 | 时钟与执行通道通过后逐回合扩大 |

没有修改导播权重、最短停留参数或训练模型。接口验收与导播质量分开记账。
