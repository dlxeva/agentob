# 外部参考：cs2-observer-toolkit 借鉴笔记 v0

2026-12-19。只读调研 [AlexNB01/cs2-observer-toolkit](https://github.com/AlexNB01/cs2-observer-toolkit)（提交 `8c5fbf7`，2026-09-13，v0.2.8）。本笔记只登记可借鉴点，**未实现、未改任何导播参数**。下文未经我们实机验证的内容均标为"待验证"。

## 许可证

MIT（Copyright (c) 2026 AlexNB01）。可改写复用，复制代码时保留版权与许可声明。例外：`packages/web/public/icons/` 下的武器／状态图标多半是 Valve 游戏素材，不在 MIT 覆盖范围内，不复制。

## 它是什么

Windows 桌面工具，TypeScript（Fastify 服务端 + React 管理面板 + Electron 打包），服务端约 2.8k 行，无测试。CS2 把 GSI 推送到本机后，它做三件事：

1. 每次推送给每个活着的选手算一个"值得看"分数，按迟滞规则用 `spec_player` 自动切人。
2. 定格时间播放 HLAE `mirv_campath` 镜头路径（导入后统一缩放到 8 秒）。
3. 生成 HLAE 的 `sync.cfg`，统一击杀栏、透视描边、轨迹、头顶信息和烟雾的 CT/T 配色。

没有面向观众的 HUD 叠层；网页只是管理面板。

## 可借鉴点（按对我们的价值排序）

### 1. 程序切人通道（补第二阶段"命令传输未实现"）

文件：`packages/server/src/observer/netconsole.ts`（95 行）。

- CS2 启动参数加 `-netconport <端口> -insecure`，本机 TCP 连该端口，写入一行文本即等同在控制台输入命令。
- 切人：`spec_player "选手名"`（去掉名字里的引号防注入）。按名字寻址，GSI 本就给了名字，因此不需要数字键与观战槽位的映射，也不依赖游戏窗口在前台。
- 懒连接：只在要发命令或查状态时连接，失败后 3 秒冷却，端口改了自动重连。
- 命令没发出去就不记为已切换，下一次推送重试——与我们"建议→确认"状态机的语义一致。
- 同一通道可发任意控制台命令（`spec_mode`、`exec`、`mirv_*`）。

对接方式设想：作为 `tools/cs2/phase2_probe.py` 的可选执行端，默认关闭；发出 `spec_player` 后用 GSI `player.steamid` 回传做确认，沿用现有 8 秒确认超时。

注意与待验证：
- `-insecure` 会关闭 VAC，仅限本地 demo／练习服。
- 该项目只在实时观战下使用过；**demo 回放中 `spec_player` 是否生效、GSI 是否随之回传新观战对象，待实机验证。**
- 它只写不读。netconsole 是双向文本流，能否读回 `demo_info` 等输出作为真实播放时钟，待验证（这关系到"真实播放时钟"门槛）。

### 2. GSI 段合并与回合阶段来源

文件：`packages/server/src/gsi/listener.ts`、`gsi/normalizer.ts`。

- 作者实测：CS2 只重发变化过的顶层段，`map`/`round` 可能连续很多次推送都缺席（例如下包倒计时期间）。处理方式是对 `map`、`round`、`player`、`allplayers`、`bomb`、`phase_countdowns` 逐段沿用上一次的值，不整体覆盖。
- 回合阶段优先读 `phase_countdowns.phase`，退回 `round.phase`；作者记录过 `map` 段长时间断供而 `phase_countdowns` 一直正常。
- 建议我们的 probe 状态汇总与实时状态读取采用同样的合并规则，并在覆盖率统计里区分"本次缺席"与"从未出现"。

### 3. 切换迟滞

文件：`packages/server/src/observer/auto-switch.ts`（102 行）。

- 新目标分数须比当前目标高出 `switchMarginScore`（默认 25）且距上次切换 ≥ `minDwellMs`（默认 2 秒）才切。
- 当前目标死亡时两道门槛都跳过，立即切走；"活着但没事"的目标仍走迟滞。
- 过场镜头期间用 `suppressAutoSwitchUntil` 暂停自动切换；外部强制切人后用 `setAutoSwitchTarget` 重置迟滞起点。

与我们 KEEP/SWITCH 和最短停留思路一致，可作为实时规则基线的一个对照实现；不改我们现有参数。

### 4. 只用实时 GSI 的事件推断与打分特征

文件：`packages/server/src/gsi/normalizer.ts`、`gsi/observer.ts`（754 行）。

事件推断（GSI 没有显式事件，只有快照差分）：
- 击杀：`match_stats.kills` 增加；受害者取同一次推送中生命值降到 0 的选手，优先配对敌方。同一推送内多杀时配对可能错。
- 爆头：`state.round_killhs` 增加。
- 开枪：当前武器 `ammo_clip` 减少。
- 下包中断：`bomb.state` 从 `planting` 回到 `carried`/`dropped`。

打分特征（默认值，作者手调，无数据评估）：

| 类别 | 内容 |
| --- | --- |
| 衰减事件分 | 击杀 100（爆头 +15）、多杀每杀 +25、5 秒内补枪 +30、残局击杀 +40 并每个存活敌人 +20；开枪 10，朝向敌人再 +15，上限 45 |
| 衰减速度 | 视野内有近处敌人时半衰期 12 秒，基线 5 秒，视野内无敌人 2.5 秒；12 秒档只在最近一次击杀／开枪后 6 秒内有效 |
| 即时情境分 | 残局 1000（+10/敌人）；有 T 存活时拆包期间所有 T 得 500；1200 单位内敌我对距离分（上限 10）；侧翼（面向敌人而敌人未面向自己，1000 单位内，上限 45）；3 人以上同向移动的抱团推进（T 带包 80，CT 回防 35）；CT 面向来袭抱团（上限 45） |
| 狙击修正 | 手持 AWP/SSG08 时上述距离统一放大到 2500 单位，否则狙击手击杀后会因"附近无敌人"被过快切走 |

用途：可作为实时规则特征候选，或拿来和职业导播切镜数据集做对照（例如这些特征在职业导播切镜前后的分布）。不直接采用其权重。

## 不建议照搬

- 权重全是手调经验值，无测试、无真实导播数据评估，弱于我们有数据支撑的路线。
- GSI cfg 用 `buffer 0`/`throttle 0`/`heartbeat 30` 且不设 auth token；我们 probe 的随机令牌与 0.1/0.1/1.0 配置保持不变，是否改节流参数需实测延迟后再定。
- 图标素材（见许可证一节）。

## 后续候选（未排期）

1. probe 增加可选 netconsole 执行端，实机验证 demo 回放中 `spec_player` 生效与 GSI 回传。
2. 实机尝试从 netconsole 读回 `demo_info` 输出，评估能否作为真实播放时钟。
3. probe 状态读取采用逐段合并与 `phase_countdowns.phase` 优先。
