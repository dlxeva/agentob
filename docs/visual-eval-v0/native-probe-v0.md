# 原生双 POV 最小试录请求

2026-10-03。**输入已准备并核对，尚未在CS2执行。** 用户报告机器存在，当前不愿打开使用；系统、连接方式、客户端版本和demo兼容性仍未知。现有项目没有已验证的自动唤醒、CS2控制或原生多POV录制入口。

2026-10-04用户约束（D-023）：**“我不可能额外去录制”。本请求归Agent接线与自动执行，不向用户分派额外录制工作。** 当前自动采集能力未验证，不把请求当成已录制。

机器可用后，由Agent先验证一例回放与身份，再考虑批量。入口未接线期间，先复核现有官方VOD；[12个算法案例的现成素材时间码](existing-vod-case-map.md)已对应，官方未播视角保持unknown。

## 这一例录什么

| 项目 | 试录请求 |
|---|---|
| 本地demo | liquid-vs-nrg-m2-mirage.dem，现有316,605,633字节文件 |
| demo SHA256 | d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f |
| demo记录的地图 / patch | de_mirage / 14185；不等于目标机器当前版本 |
| case | FB_R2_9841_Grim |
| 固定视角 | Grim / Jorko，各录同一窗口；仅为采集接线试验，不是Rule/learned对照 |
| 起止tick | 9521～10353，64Hz名义窗口13秒 |
| Grim SteamID | 76561198191236195 |
| Jorko SteamID | 76561198178386506 |
| 首次双方伤害锚点 | tick9755，名义片内3.65625s |
| 击杀锚点 | tick9841，名义片内5s |
| 请求画质 | 1920×1080、60fps，有游戏音轨则保留；实际属性需回读 |

SteamID与玩家名已从本地ticks核对；实际客户端观战选择器编号尚未映射。首次伤害不等于首次可见。此处没有提供未经验证的控制命令，也没有把请求配置当成已采集属性。

## 收到什么才算这一例通过

两份视频都要确认demo指纹与玩家身份、同一tick窗口和可重复定位的伤害/击杀锚点。回执记录真实客户端/地图版本、帧率、音轨、起止tick、锚点帧PTS、同步偏差与输出SHA256。demo无法回放时保留失败并停止，不偷偷换素材。

[机器可读试录请求](/Volumes/ORICO/Projects/agentob/docs/visual-eval-v0/native-probe-v0.json) 含两条待执行任务和回执字段。本次仅读取已有原料生成请求，没有复制大demo或连接其他机器。

生成工具：[build_native_probe.py](/Volumes/ORICO/Projects/agentob/tools/visual-eval/build_native_probe.py)。输入指纹、唯一玩家身份、窗口起点存活状态与JSON回读验证均通过。后续重建用新的输出路径，保留当前请求：

```bash
.venv/bin/python tools/visual-eval/build_native_probe.py --out /path/to/new-probe.json
```

原生回放试录通过后，才能接实际Rule逐tick序列和冻结learned预测；旧的稀疏Rule读数、为空的learned_pov都不能冒充这些输入。
