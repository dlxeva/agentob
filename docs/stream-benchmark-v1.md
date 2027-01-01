# Mirage 流式导播基线 v1

## 研究问题

在同一批决策点、同一名册权限和同一规划器上，比较前瞻时间对交战覆盖的影响。样本为 Vitality 对 FURIA 第一图 Mirage，21 回合，143 次击杀。这场录像已用于开发，不是独立盲测集。结果不代表职业导播水平。

## 复现实验

Windows、Python 3.13，按项目说明安装可编辑包和 dev 依赖。已准备的目录包含 ticks.parquet、events.parquet、parse_meta.json，采样步幅 8，解析时钟 64 Hz，含 game_time 校验证据。输入摘要与 Rule 选人序列校验值见 tools/judge/vitality_mirage_rule_v1.json。命令使用新的输出目录。

```powershell
$dir = 'data/derived/cs2-phase2-inputs/vitality-vs-furia-m1-mirage'
.\.venv\Scripts\python.exe tools/cs2/stream_benchmark.py --derived $dir --out data/derived/benchmark/paired --delay 30
.\.venv\Scripts\python.exe tools/cs2/stream_benchmark.py --derived $dir --out data/derived/benchmark/starve --delay 0 --horizons 0 20
```

- 数据生产端保留完整解析表。Rule 子进程按顺序接收当前和前一个采样点的选手状态以及两次决策间新增事件。历史相机取上一次 Rule 选择，按回合重置。与完整 StateBuilder 按相同网格独立回算，5548 个目标一致。
- 每个前瞻窗口使用独立 Python 进程和有界队列，进程通过标准输入输出交换 JSON。子进程使用独立临时工作目录，拒绝 Python open 打开 dem、parquet、jsonl。没有设置操作系统级文件访问权限，不能保证防御恶意本机代码。
- 数据时间按播放时间推进，30 秒是模拟的播出缓冲。每帧间隔 32 tick。队列可重排、去重、等待缺包，只有连续到达的前缀可交付。窗口上限取到达进度与播出 tick 加允许前瞻的较小值。队列断档时停止发布。录像尾部自然缩窗，未编造事件。
- 规划器使用原有 TerminalSafeKnownDeathPlanner、live 权限、2 秒候选停留下限、默认权重。H0 是相同规划器的零前瞻控制组，独立列出原始 Rule。规划器不使用训练模型。H20 的配置扩展没有更改冻结算法。
- 离线每个时点都执行选择，不模拟命令失败或 GSI 确认。版本 1 评测契约按击杀者和受害者身份判断。击杀时覆盖要求击杀时刻镜头在二人之一；动作全程要求从动作起点到击杀都在其中之一，允许在两人间切换。miss 指整个搜索窗内都未进入。三者并非互补指标。

## 离线对照结果

| 组别 | 击杀时覆盖 /143 | 全程覆盖 /143 | miss /143 | 回合内切镜 |
|---|---:|---:|---:|---:|
| Rule | 89 | 74 | 31 | 489 |
| H0 | 88 | 68 | 34 | 448 |
| H5 | 132 | 125 | 4 | 358 |
| H10 | 132 | 127 | 4 | 357 |
| H20 | 132 | 127 | 4 | 357 |
| H30 | 132 | 127 | 4 | 357 |

H20 相对 H0 多覆盖 47 次、少覆盖 3 次，85 次都覆盖、8 次都漏掉。H20 与 H10 在 16 个采样点选择不同，汇总指标相同。H20 与 H30 轨迹相同。播出延迟设置为 0 时 H20 与 H0 的完整选人轨迹摘要一致。当前样本不能证明 20 秒优于 10 秒。

## 实机复测

在已校准的本机使用现有 2560×1440 HUD 数字模板。先退出 CS2，保持 Steam 已登录，F8 为空闲按键。以下命令逐次执行，每次单独启动离线游戏。保持 CS2 在前台并显示回放控制条。中途失焦会停止按键，若失焦导致清理未执行，须恢复 F8 并移走本次测试配置，详见 Windows 实机说明。

```powershell
.\Watch-AgentOB.cmd --speed 4 --horizon 0
.\Watch-AgentOB.cmd --speed 4 --horizon 20
.\.venv\Scripts\python.exe tools/cs2/compare_stream_runs.py --derived $dir --h0 <H0运行目录> --h20 <H20运行目录>
```

HUD 时钟独立于 GSI。读到当前播放进度后只处理该时点及之前已完成的 32 tick 网格，跳过的时点只补数据，不补发切镜。H0 实机使用零缓冲，H20 用 30 秒模拟缓冲。每次根据 GSI 观战身份更新镜头历史。选手死亡、镜头自行移动和确认成功分别记录。HUD 与 GSI 为异步采样，四倍速下一个采样间隔通常约为一秒录像时间。用最后可见的采样近似击杀时的观战对象，不能视为逐帧视频评测。自由视角恢复单独记录。

## 实机记录 · 2027-01-01

两组均以四倍速运行至 GSI gameover，覆盖从首回合解冻前到第 21 回合。H0 与 H20 的最后采样分别为 177463 和 177460。最后一次击杀发生在 177465，共同区间外 1 次，保留排除记录，不做外推。两组均以 HUD 取时，回放途中无需备用时钟。启动时仍使用控制台定位。H20 使用模拟数据到达进度，19 个采样点因流尾缩窗。

| 实机指标 | H0 | H20 |
|---|---:|---:|
| 观战采样 | 2721 | 2719 |
| 切镜请求 | 378 | 336 |
| 独立 GSI 确认 | 377 | 336 |
| 目标死亡撤销 | 1 | 0 |
| 未决请求 | 0 | 0 |
| 击杀时身份覆盖 | 77/142 | 117/142 |
| 动作全程身份覆盖 | 57/142 | 86/142 |

两组都覆盖 72 次，只有 H20 覆盖 45 次，只有 H0 覆盖 5 次，都未覆盖 20 次。净增加 40 次即 28.2 个百分点。这是单场校准、异步采样、假设两次采样间镜头保持的结果。该指标无法验证烟雾遮挡、视角朝向、短暂中间切换或实际观感。不能据此判定生产直播收益。

实机结束前，CS2 可能仍返回上一时刻的状态。首次 H20 整场尝试在末尾越过已解析数据范围，未纳入本表。修正后将本场默认停止点从 177490 提前至 177465，另允许末尾只核对已有切镜，禁止继续取新数据。H0 记录在这一修正前已从 GSI 正常退出，末次采样在两种停止点之前。此处使用的是两个成功完成的会话。过程故障不计为成功运行。

在校准主机用以下命令重建配对页。两次运行的原始数据含身份字段，仅保存在本机忽略目录。若 CS2 在结算界面未能解绑，启动器会在退出后尝试用 CS2 自身写回配置，这会短暂重新启动一次离线客户端。也可以使用 Watch-AgentOB.cmd --restore-binding 仅处理本工具的绑定。

```powershell
$env:PYTHONUTF8='1'; $py='.\.venv\Scripts\python.exe'; $dir='data/derived/cs2-phase2-inputs/vitality-vs-furia-m1-mirage'; & $py -B tools/cs2/paired_review.py --derived $dir --h0 data/derived/cs2-phase2-runs/show-20270101-200959 --h20 data/derived/cs2-phase2-runs/show-20270101-203937 --output data/derived/benchmark/paired02/mirage.html
```

[新增两场 Mirage 对照和五次漏镜复核](mirage-coverage-review.md)已完成。下一步验证正常播放速度和实际网络抖动。另一项独立验收是接入真实数据源，控制真实播出延迟并实施操作系统级输入隔离。暂不修改 Rule 权重。
