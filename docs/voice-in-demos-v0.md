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

## 四、下一步（如果要语音）

1. 找一份 FACEIT / FASTCUP 公开 demo，`parse_voice()` 实测——**先验证二手说法**再投入。
2. 自搭 GOTV 服务器录一场（`tv_relayvoice 1` / 插件），确认 demo 真含语音。
3. 有了音频后还要 **wav → 转写（whisper）→ 战术意图标注** 整条链路，成本远高于现有帧数据。
