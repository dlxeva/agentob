# 观战 GSI 数据适配器

该适配器在本机将**已对时的观战快照和独立事件增量**转换为 [live_sender 输入](live-stream-v1.md)。它不监听网络、操作客户端或读取比赛文件。输入契约依据项目已有的 `tools/cs2/phase2_probe.py`、`src/agentob/gsi_replay.py` 与 `src/agentob/engines/lookahead_input.py`。当前仅通过合成数据核对接口，仍需验证真实赛事源的字段覆盖、时钟与事件对齐精度。

## 上游必须提供的内容

适配器每行接收一个 UTF-8 JSON 对象，包含以下三个字段。

| 字段 | 约束 |
|---|---|
| tick | 外部可信比赛相对时钟，64 tick/s，从 0 开始每 32 tick 一次。每个快照必须只包含截至本次 tick 的数据。 |
| payload | 完整原生观战 GSI 对象，包含 provider.appid 等于 730、map.name、map.round 及 allplayers。 |
| events | 外部已验证的事件列表，按 tick 非降序排列。首帧只允许 tick 0，后续只允许 (上一帧, 本帧] 内的事件。无事件时传空列表。 |

仅有 GSI 时仍缺精确 tick 和事件流。程序不会使用接收时间、provider.timestamp、倒计时或模拟字段推算 tick，也不会从血量归零反推击杀。上游必须负责授权、来源验证、对时、暂停同步、补传、事件去重和顺序控制。即使快照中有血量变化，显式空列表仍按无事件处理。事件缺失会影响规划，不能用空列表代替未接入的事件源。

地图使用 `stream_maps.STREAM_MAPS` 白名单。map.round 原样保留，必须为非负整数，可从 0 开始。每次只能持平或加一。单条流仅支持一张地图和固定十人名单，换边允许，重开或换图时重新建立适配器实例和发送端。

allplayers 的键为十进制字符串 ID。每人必须有唯一 name、team（T 或 CT，各五人）、state.health（0 到 100 的整数）以及 position（三个逗号分隔的有限数字）。存活选手还需单位方向 forward。方向转换为 yaw 和 pitch，角度以度计。可选字段包括 state.armor、state.money 和唯一 active 武器。程序只输出当前快照，不插值生成历史位置。下游 StateBuilder 对未提供的可选属性使用其默认值。

事件使用 event_name、tick 及 user_name、attacker_name、assister_name。也可提供对应的 *_steamid，用已验证的当帧名单转换成名字。两种表示同时出现时必须一致。击杀和伤害需要受害者和攻击者，缺任一身份的世界伤害等情况需要上游处理。支持 normalize_event 识别的事件以及 round_freeze_end、round_officially_ended。保留可选字符串 weapon 和 site、非负整数 dmg_health、round_end 的 winner（CT 或 T）。按白名单重建数据，忽略鉴权对象、原始 ID 字段及未声明的标签。选手名仍会传给规划器，输出不视为匿名数据。

## 调用

每场建立一个 `SpectatorFeed()`，对每个合法对象调用 `accept(envelope)`。成功返回 tick、map_name、players 和 events，失败抛出 ValueError，允许修正后重交同一 tick。命令行入口为 `python -m agentob.spectator_feed`，从标准输入读取 JSONL，将标准输出接到 `python -m agentob.live_sender --match example-01 --port 18432`。命令行遇到错误立即退出，错误只报告行号和预期 tick。重启后需要从 tick 0 开始。

以下合成示例不连接任何服务。可在安装项目开发依赖的仓库根目录运行。

```python
from agentob.spectator_feed import SpectatorFeed
from agentob.rule_stream import RuleStream

players = {
    str(i + 1): dict(name=f"P{i}", team="CT" if i < 5 else "T",
                     state=dict(health=100), position=f"{i*100}, 0, 0", forward="1, 0, 0")
    for i in range(10)
}
payload = dict(provider=dict(appid=730), map=dict(name="de_mirage", round=0), allplayers=players)
packet = SpectatorFeed().accept(dict(tick=0, payload=payload, events=[]))
print(RuleStream().accept(packet))
```

回归测试命令为 `python -B -m pytest -q tests/test_spectator_feed.py`。

## 地图与离线对照

支持 de_mirage、de_dust2、de_inferno、de_nuke 的通用状态和镜头规划。适配器逐帧提供 map_name，RuleStream 用它建立比赛状态，接收端绑定首帧地图。监控显示最近建议所属地图。尚未处理专属区域、透视遮挡和 Nuke 上下层通路。合成测试只能证明字段传递与隔离。

对已按上述契约构造的数据，可将同样的 UTF-8 JSONL 送入 `python tools/cs2/spectator_benchmark.py` 的标准输入。结束时返回 Rule、H0、H10、H20 的 [Benchmark V2](benchmark-v2.md) 汇总。工具将完整的 Rule 轨迹存在内存中，仅向规划器释放各自获准的部分。评分使用同一套时钟和名册，纳入所有完整的半秒区间。最后一个快照只表明事件已收到该 tick，故 exclusive_end_tick 及其所在的最后一个未完成区间不计分，excluded_tail_kills 单列末点击杀数。换回合的 round_start 需与决策网格对齐。short_windows 单列末尾数据不足的步数。
