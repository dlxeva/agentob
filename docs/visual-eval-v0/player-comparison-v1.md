# 本地播放器同步对照与AI画面初审 v1

2026-10-04。用户授权：“我们用我们的播放底座就能验证吧”“那开始吧”。原话与实施范围保存在 `.flg/sessions/2026-10-04-player-comparison-raw.md`。

已交付本地双栏2D回放，复用现有播放器的雷达、真实位置、朝向、击杀与道具。共享一个时钟，支持播放／暂停、0.5–4倍速、23回合、拖动和逐tick键盘时间轴、分歧点／事件时刻，以及切镜、来回跳镜、动作期间离开的记录定位。分析台未改。

入口：<http://127.0.0.1:8796/player/comparison.html>。页面可按案例ID深链，例如 `#repair-gain-r3-t17616`。这是两个本地HTML文件，应通过同源HTTP服务打开。

## 数据与对照

同一场 `liquid-vs-nrg-m2-mirage`，demo SHA256 `d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`。四轨各3,902个相同决策tick，共同146个事件。原播放器10,889帧、762,230个玩家字段与源ticks关联一致，146个击杀身份与源事件一致，十名玩家SteamID唯一映射。旧代码用历史before副本核对；源输入、冻结模型、日志与评测SHA均核实。

- 修正前后：旧自身pid菜单接入与修正后自身pid菜单。同菜单比较，右侧与同存活状态Rule相同。
- 与Rule比较：同存活状态Rule与完整引擎候选菜单修正版。单独展示，不将候选扩展算成同pid修错收益。

冻结期尚无本回合决策时显示覆盖外，避免继承上一回合镜头。死亡状态按原始击杀tick叠加，轨迹仍沿用底座插值；嵌入视图不展示比赛最终比分或旧首杀命中标签。道具装饰复用既有提取数据，本轮未重新验证其全部事件。

## 四段观察

事后按既有predict类别及镜头分歧选择，保留前情与结果；没有用画面反馈重新训练或改评分。完整菜单model_loss类别为0，保留缺项，没有制造负例。

| 片段 | 数据结果 | AI在2D采样里的观察 |
|---|---|---|
| R3，tick 17140–18000 | 修正前后切镜记录14→1；pass_by→predict | 旧接入多次跨玩家切换，修正版留在Grim，到交火之后才转JT。明确减少了该段选人跳动；原生动作可见性未验证。 |
| R2，tick 9392–10225 | 切镜8→4；predict→pass_by | 旧接入提前转给击杀者Grim；修正版留在受害者Jorko直到死亡。受害者视角也可能表达受击，代理标签不能直接判观感胜负。 |
| R11，tick 75000–75835 | 切镜6→6；react→predict | 模型早先看过Sonic又离开；交火开始时两侧都在hallzerk，后来都看malbsMd。动作期间参与者覆盖均51/131 tick。代理提前命中增加，这段交火覆盖没有增加。 |
| R8，tick 51289–52006 | 切镜5→4；predict→predict | 击杀前后同看JT，差异发生在后续推进；结束时Rule看JT、模型看malbsMd。不能用这个击杀的同一命中标签评价后续选人。 |

AI意见已独立写入 [JSON](player-comparison-v1.json) 并显示于页面，不修改原评测／案例，真人字段空白。当前证据支持修错后的选人变化已可查看与定位，尚不支持完整菜单模型更好看或默认启用。

## 观察方法与验收

四窗口均在浏览器以1倍速从起点播放到终点，共约50.7秒比赛时间；播放期间的主时钟每次绘制核对两侧tick、回合和策略，四次均无应用校验失败，终点独立读取两个iframe一致。保存35张播放中截图并检查全部四张接触表，另核看暂停分歧／事件锚点。请求采样等待750ms，截图开销使实际间隔约2秒，以保存的wall_time为准。

这是**连续播放加采样视觉检查**。AI没有逐帧连续视觉观察；快速换镜可能落在采样间隔内。播放中metadata在截图前读取，不能作为像素精确tick；像素时刻以截图里的时钟为准，暂停锚点则可精确关联。没有听音、盲评、真人观感评分或第一人称渲染。2D的红圈／朝向锥表达策略选择，不代表原生相机中的构图、遮挡、可见动作或摄影机切换。

浏览器完成模式切换、R1／R23、速度、播放暂停、前后2秒、拖动、Home／End／逐tick键盘、四案例、分歧／事件定位、三种记录导航及同源嵌入检查；普通播放器另外构建并验证播放暂停。全仓 **505 passed / 2 skipped / 0 failed**。无需用户额外录制，原生与D的完整验收仍开放。

证据保存于 `/Volumes/ORICO/Workspace/shared/agentob-player-comparison-20261004/`；最终输入及build-receipt在 `data/derived/player-comparison-v1/`。v0是首稿，v1增加冻结源grid钉住与旧trace兼容；四例窗口、镜头／动作／unit序列、POV变化及评测摘要与已播放v0一致，独立回读核对通过。

## 重建

```bash
# 输出目录必须全新，导出器拒绝覆盖来源
.venv/bin/python player/prepare_comparison.py --out data/derived/player-comparison-new
.venv/bin/python player/build_comparison.py --input data/derived/player-comparison-new --review docs/visual-eval-v0/player-comparison-v1.json
.venv/bin/python -m http.server 8796 --bind 127.0.0.1
```

生成的HTML与大型JSON留在本地；未提交、推送或发布。默认策略、冻结模型／阈值、原12例／35采集请求均保留。
