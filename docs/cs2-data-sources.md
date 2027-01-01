# CS2 真实比赛数据来源对比 · 2027-01-01

延迟导播服务每半秒需要一份快照：比赛 tick、十名选手的位置、血量和朝向，再加这半秒内的击杀、伤害、开枪、投掷和下包事件。

## 结论

先接 CSTV 网络转播（服务器参数 `tv_broadcast`，观众用 `playcast` 观看）。查过的来源里，只有它同时带精确 tick、击杀事件和十人位置，又不需要签商业合同。

- **有延迟的比赛**：直接读转播的最新片段。参考中转程序默认让观众从 8 个片段之前看起，约晚 24 秒，导播大约能提前 16 至 19 秒知道结果，够前瞻 10 秒使用。
- **对照组**：同一路转播，前瞻设为 0。
- **真正没有延迟的比赛**：转播数据会晚几秒，赶不上画面。需要观战机的 GSI 提供位置和血量，再由服务器插件实时发出带 tick 的击杀事件。

## 来源

延迟和权限来自各方公开资料，除模拟转播外都没有实测。

| 来源 | 有什么 | 缺什么 | 延迟 | 需要的权限 |
|---|---|---|---|---|
| 自办或合作赛事的 CSTV 转播 | tick、位置、事件 | 基本齐全 | `tv_delay` 再加几秒 | 服务器管理员改[配置](https://github.com/rpkaul/cs2-playcast-cstv-plus)，一台中转机 |
| [FACEIT Playcast](https://support.faceit.com/hc/en-us/articles/17050697184668) | 按同一协议推断同上 | 未实测 | 观众端为 CSTV 延迟加 24 秒 | 主办方进入 FACEIT 白名单 |
| Major 社区 Playcast | 按同一协议推断同上 | 只在赛事期间开放 | [科隆](https://pro.eslgaming.com/tour/?p=102796)、[布达佩斯](https://starladder.com/news/starladder-budapest-major-2025-official-community-broadcast-guidelines)、[新加坡](https://pley.gg/cs2/pgl-ban-all-sponsors-from-singapore-major-community-streams/)均为 180 秒 | 限非商业，规则没提程序读取 |
| 观战机的 GSI | 位置、血量、武器、回合阶段 | tick、击杀事件 | 跟随观战机画面 | 一个观战位 |
| 服务器插件，如 [MatchZy](https://github.com/shobhit-pathak/MatchZy) | 击杀等事件 | 位置、tick | 实时推送 | 服务器管理员安装 |
| [GRID](https://grid.gg/data/games/counter-strike-2/) | 击杀、位置、经济 | 公开页没写 tick | 自称 P95 低于 200 毫秒 | 商业合同 |
| [PandaScore](https://developers.pandascore.co/docs/data-sample-csgo) | 击杀、血量、武器 | 位置、tick | 快照每 2 秒一次 | 付费套餐 |

PandaScore 没有位置数据，不适合选镜头。

## 使用前要确认

- 社区转播规则只谈直播，没说能否用程序读取数据。正式使用前先问主办方。
- 无延迟数据涉及比赛公平，只能在主办方控制的环境里使用。

协议资料：[Valve 开发者百科](https://developer.valvesoftware.com/wiki/Counter-Strike:_Global_Offensive_Broadcast)（内容为 CS:GO 时期）、[demoinfocs 转播示例](https://github.com/markus-wa/demoinfocs-golang/tree/main/examples/broadcasts)。适配器用法和模拟验证见 [CSTV 转播接入](cstv-feed.md)。
