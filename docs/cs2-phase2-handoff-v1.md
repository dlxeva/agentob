# 换电脑接手第二阶段测试

2026-10-07。测试对象：MOUZ–Aurora，Mirage，`mouz-vs-aurora-m2-mirage.dem`。

## demo与录像怎么处理

`.dem`保存比赛回放数据，CS2读取后生成游戏画面。第二阶段直接播放这份demo，不要求转MP4或另录选手视角。官方录像是参考素材，当前接口探测不需要。若以后需要展示导播结果，再对CS2实际运行画面做屏幕录制；单次MP4只保存当时展示的镜头，无法充当可任意切人的demo输入。

原始demo、对应解析表和测试工具放在本地搬运包 `data/derived/cs2-phase2-prep-20261007/agentob-cs2-phase2-transfer-v1.zip`。包内 `media/` 为demo，`parsed/` 为≤T供给层的原始解析表，`tools/cs2/` 为测试工具。包内带SHA256文件清单。大文件保持Git忽略，不上传仓库。

## 不搬大文件：在新电脑下载同一份demo

公开来源是 Hugging Face 的 `blanchon/cs2_dataset_demo`，仓库来源清单对应HLTV demo ID **107140**、比赛ID **2393230**。2026-10-07已实测以下原始下载地址HTTP 200，Content-Length为489370641字节。

- [文件页面](https://huggingface.co/datasets/blanchon/cs2_dataset_demo/blob/main/demos/shard-europe-54251ae7/2393230/mouz-vs-aurora-m2-mirage.dem)
- [直接下载.dem](https://huggingface.co/datasets/blanchon/cs2_dataset_demo/resolve/main/demos/shard-europe-54251ae7/2393230/mouz-vs-aurora-m2-mirage.dem?download=true)

浏览器打开直链保存即可；若用PowerShell，在已经克隆的仓库根目录执行：

```powershell
$demoDir = "data/derived/cs2-phase2-inputs/media"
New-Item -ItemType Directory -Force -Path $demoDir | Out-Null
$url = "https://huggingface.co/datasets/blanchon/cs2_dataset_demo/resolve/main/demos/shard-europe-54251ae7/2393230/mouz-vs-aurora-m2-mirage.dem?download=true"
$demoFile = "$demoDir/mouz-vs-aurora-m2-mirage.dem"
curl.exe --fail --location --retry 3 --output "$demoFile.part" "$url"
if ($LASTEXITCODE -ne 0) { throw "下载失败，请重试；不要播放.part文件" }
$expected = "ae3591f4c56d2f78d82d88aa4920409fc936277785097163029ea303354adfc6"
$actual = (Get-FileHash "$demoFile.part" -Algorithm SHA256).Hash.ToLowerInvariant()
if ($actual -ne $expected) { throw "SHA256不匹配，停止使用该文件" }
if (Test-Path $demoFile) { throw "目标demo已存在，先核对已有文件，保留下载的.part" }
Move-Item "$demoFile.part" $demoFile
```

目标demo大小 **489370641字节（约489MB）**；SHA256必须为：

```text
ae3591f4c56d2f78d82d88aa4920409fc936277785097163029ea303354adfc6
```

如果历史数据集名无法访问，可尝试[当前同路径入口](https://huggingface.co/datasets/blanchon/opencs2_dataset_demo/resolve/main/demos/shard-europe-54251ae7/2393230/mouz-vs-aurora-m2-mirage.dem?download=true)，本次也返回HTTP 200与同样文件大小；仍须通过上述SHA校验，不能仅凭大小或文件名认定为同一份数据。公开文件无需使用我们本地密钥；下载遇到网页验证或网络错误时保留错误，或直接使用搬运包。

**仅做第一轮GSI/时钟接口探测：仓库源码＋下载的demo即可，不必搬解析表。** 若继续单步Rule联调，需要搬运包中的 `parsed/`，放入 `data/derived/cs2-phase2-inputs/parsed/` 并替换命令的 `--derived` 路径。公开demo下载不会自动带上我们生成的解析表；普通重新解析输出还缺读取器要求的 `tick_rate_evidence`，需按现有校准流程补齐后再联调。

## 另一台Windows电脑

1. 通过移动盘或自己的文件传输渠道带走搬运包，解压到例如 `D:\AgentOB-phase2`。包内已经带本次源码，第一轮可直接用；安装Python 3.11或更新版本。
2. 双击 `tools\cs2\start_probe.cmd`；按[测试说明](cs2-phase2-test-kit-v1.md)把生成cfg安装到CS2的 `game/csgo/cfg/` 后重启游戏。不要把包内demo目录和cfg目录混用。
3. 用CS2的demo播放方式打开 `media\mouz-vs-aurora-m2-mirage.dem`。先确认游戏能正常播放，再测试本机 `http://127.0.0.1:8799` 的状态回传。旧demo与当前游戏版本是否兼容仍要实测；无法播放时保留错误文本。
4. 按测试说明检查手动切人、暂停与跳转，保存日志，不需录制。首轮验收目标是接口事实；当前尚不能连续自动接手。
5. 若继续单步联调，安装依赖后执行：

```bat
.venv\Scripts\python tools/cs2/causal_step.py --derived parsed --out data/derived/cs2-phase2-runs/run-实际编号/decisions.jsonl
```

`run-实际编号`使用探测终端显示的目录，不能原样照抄。联调仍需真实tick人工输入和游戏手动切人，因果决策实时计算；全表只留读取层，完整切镜时间线不作输入。

## 另一台电脑上的AI如何接手

若要开发与同步，克隆私人仓库，并切到 `codex/organize-workspace-20261005`；准备提交为 `2c4445242d9f8cb79716668129a53350f18b6e1e`。将搬运包里的 `media/` 和 `parsed/` 放入仓库忽略目录 `data/derived/cs2-phase2-inputs/`，后续路径据此替换。不要迁移Mac的 `.venv`；在新电脑重新安装依赖。`.dem`及解析表不在Git；demo可按上节下载，解析表可从搬运包取出。

可直接把下面提示交给那台电脑的AI：

> 接手AgentOB第二阶段CS2 demo实机测试。先读SNAPSHOT.md、docs/cs2-integration-plan-v1.md、docs/cs2-phase2-test-kit-v1.md和docs/cs2-phase2-handoff-v1.md。先按交接文档下载MOUZ–Aurora Mirage demo并核对SHA；接口探测不需要解析表，单步决策联调再准备对应解析表；先检查实际CS2版本、输入文件SHA、Python环境与GSI状态。先验收观战对象回传，再探测真实播放tick及暂停/倍速/跳转，最后验证程序切人控制通道和目标确认。当前只有GSI探测与人工tick单步联调，不能假定netcon、槽位数字键或demo_info输出已验证。默认Rule，Jev暂停，不训练模型、不调导播权重。AI只可见截至当前tick的事实，禁止预计算全场镜头时间线来冒充实时导播；相机历史只在目标实际回传后提交。数据过期、指令未确认或进度异常时停止推进。保存日志与失败原因，明确哪些仅模拟通过、哪些已实机通过。不得把demo、解析表、cfg认证令牌、日志或依赖缓存提交到Git。

接手后待补：原生进度适配与程序执行桥。两项通过后，才连续跑一个回合，再扩大整场。Git上传完成与CS2实机验收分别报告。
