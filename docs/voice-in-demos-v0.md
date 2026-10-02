# Demo 里的语音：能不能拿到？（v0 实测）

日期：2026-10-02　项目：AgentOB　状态：已验证 + 部分二手信息

## 结论

**技术上可以（demo 格式原生支持），但我们手上这 37 场一条都没有。**

## 一、已验证（本机实测）

1. `demoparser2` 0.42.0 有 `parse_voice()`，类型签名：
   ```python
   class VoiceData(TypedDict):
       tick: int
       steamid: int
       bytes: bytes        # 带 wav 头，可直接写文件播放
   def parse_voice(self) -> List[VoiceData]: ...
   ```
2. 本机 **37 场全部返回 0 条**（HF `blanchon/opencs2_dataset_demo`，HLTV 赛事 Mirage，含 30 场主语料 + 留出集）。
3. **973 个可解析字段**里，与语音相关的只有 `CCSPlayerPawn.m_bHasFemaleVoice`（性别标记）——
   **没有"谁正在说话"的状态位**。所以即使不要音频，也拿不到"沟通活跃度"。

## 二、为什么没有（社区证据）

CS2/CS:GO 的 demo **默认不录语音**。要录进去需要**服务器侧**开关：

- `tv_relayvoice 1` —— SourceTV 把语音转发进 demo
- 插件（如 `b0ink/CS2-FixDemoVoiceChat` 改 SourceTV 的 voice flags）

社区原话（检索所得，非逐条复核）：

| 来源 | 说法 |
| --- | --- |
| Steam 讨论（CS2 版） | "Voice chat is not recorded unfortunately." |
| Reddit r/GlobalOffensive | "GOTV can record voice directly into the demos using tv_relayvoice = 1." |
| FASTCUP | "Voice recording is now available on demo in CS2 on FASTCUP!"（需在控制台开命令） |
| AlliedModders | "Faceit does it somehow. When I open a CS2 faceit demo, by default it does not play the voice comms." |

→ **HLTV 公开下载的 demo 默认没有**；FACEIT / FASTCUP 等开了的平台可能有（二手指向，未实测）。

## 三、对项目的意义

- **模式 2（教练 / 分析师）**：语音是金矿。"这波为什么打 A""谁在指挥""道具为什么这时候出手"——
  这些现有帧数据答不了，语音能答。
- **模式 1（自动导播）**：**没用，而且不该用**。真实 OB 导播听的是**解说**，不是战队频道；
  队内语音在实时制播里拿不到。所以语音**不进**导播决策链。
- **替代方案**：若只想近似"沟通强度"，只能用**可观测行为代理**（道具同时出手、转点同步、
  突然停步/回头），并在文档里说清**这是行为代理，不是语音**。

## 五、实测补充（同日）：**找到了一份含语音的 demo**

**上一版"拿不到"的结论范围太窄**——只测了 HLTV 的 37 场。FACEIT 的 demo
**确实含语音**，而且有**公开可下载的样本**。

### 证据

```
下载  https://cstools.io/samples/faceit-mirage-1-2c40d55c.bin.gz   (7.4MB gz → 12.6MB)
格式  BPSC（cstools 私有容器）= 12 字节头 + 201KB JSON + 12.4MB 二进制
```

- JSON 的 `"voice"` 数组 **852 条**：`{playerIdx, startTick, endTick, packetCount, byteLen}`
- 音频合计 **6,187,133 字节**；二进制区尾部 6,224,174 起正好是音频区
  （起点 + 长度 = 文件尾，完全吻合）；密度 99.6% → 高熵压缩
- 6.19MB / 1661s ≈ **30 kbps** → **Opus 量级**

这是一场**职业选手的 FACEIT 局**：
`team_Magnojezzz` vs `team_b1t`，选手 b1t、YEKINDAR、donk666、HeavyGod、ToM223、
threex1、seximanjak、-GODlike---、Magnojezzz、Goofiacz。

**谁说话多（语音段数）**：b1t **217**、HeavyGod 144、Goofiacz 142、ToM223 113、
threex1 66、seximanjak 55、YEKINDAR 46、-GODlike--- 37、Magnojezzz 17、donk666 **15**

另有 **15 条文字聊天**，含俄语原话：`povezlo vam y nas tehnicheskie nepoladki`、
`.TAC`、`ДУРКА`、`new meta 4v4`、`ahaahahha`。

### 还差的一步

`BPSC` 里的音频是**裸 Opus、无容器头**，且"每包"长度不固定
（byteLen/packetCount = 64.8 / 69.5 / 66.9）→ 按固定长度切分解几包就断，
`libopus` 能解但边界不对。要拿到可听音频，**最干净的路径是原始 FACEIT dem**：
`demoparser2.parse_voice()` 直接返回带 wav 头的 bytes（本仓 `tools/voice_export.py` 已备好）。
需要一场 FACEIT 比赛的 demo（match room → Watch Demo，需登录）。

## 六、已打通：转写 + 时间线对齐（同日）

**链路**：`BPSC 语音 → voice_timeline.py（按 tick 插静音，时间轴 = 比赛时间）
→ whisper -osrt → voice_align.py（秒×tickRate → 回合 → 最近击杀）`

**关键：用`segments.json`（852 段的精确 tick）做双重校验**
1. whisper 条目必须与"该玩家真实说话的段"重叠 —— 否则是静音处的幻觉 → 丢弃
2. 用段的 `startTick` 校正 whisper 的时间戳（实测偏差可达 3 秒）

**三重幻觉过滤**：whisper 标记（`[BLANK_AUDIO]`/`[Mas]`/`[M]`）、
俄语字幕幻觉黑名单（`Редактор субтитров` 等）、同玩家同文本 10 秒内重复。

**实测 faceit-mirage-1-2c40d55c**：原始 1024 条 → **162 条**（丢弃 323 条幻觉/空转），
覆盖 **R1–R13 全部 13 回合**，**63 条落在击杀 ±4 秒内**。

样例（回合 / 时间 / 说话人 / 内容 / 邻近击杀）::

    R1  127.3s  Goofiacz   "Fire, fire."                            <<< 击杀 -0.2s
    R1  122.5s  Goofiacz   "It's outside, inside and trap."         <<< 击杀 -0.4s
    R1  103.4s  YEKINDAR   "I'm going to flash out, push the theater."
    R2  173.9s  Goofiacz   "I can play B then."
    R2  196.9s  Goofiacz   "Thomas will go short and you will play B."

### 两层数据，可靠性不同（重要）

| 层 | 来源 | 可靠性 |
| --- | --- | --- |
| **谁在何时说了多久** | 包长度表（客观） | **100% 可靠** |
| **说了什么**（文本） | whisper base 转写 | 有少量幻觉，需人工校验 |

客观层示例：b1t 217 段 / 212.2s，donk666 15 段 / 29.7s，全场 852 段 / 1018.6s。
**"说了什么"仍有残留幻觉**（`I can go to the window` 等固定句在静音上循环），
换更大模型（medium/large）或人工复核可改善。

## 七、下一步（如果要语音）

1. 找一份 FACEIT / FASTCUP 公开 demo，`parse_voice()` 实测——**先验证二手说法**再投入。
2. 自搭 GOTV 服务器录一场（`tv_relayvoice 1` / 插件），确认 demo 真含语音。
3. 有了音频后还要 **wav → 转写（whisper）→ 战术意图标注** 整条链路，成本远高于现有帧数据。
