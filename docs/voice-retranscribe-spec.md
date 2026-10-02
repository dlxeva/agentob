# 需求：换模型重跑语音转写（交接文档）

> 状态：可执行　日期：2026-10-02　项目：AgentOB
> 前置成果：语音链路已打通（见 `docs/voice-in-demos-v0.md` §六）

## 1. 目标

用**更大的 whisper 模型**重跑同一批音频，**减少转写幻觉**，其余流程不动。

当前用 `ggml-base`（141 MB），产出 1024 条原始转写、过滤后 162 条，
仍有固定句幻觉（`I can go to the window.` / `I'm going to be a bit more careful.`
在静音处循环）。目标：**幻觉显著减少，有效条目增加**。

## 2. 现成资产（无需重跑的部分）

| 路径 | 内容 | 说明 |
| --- | --- | --- |
| `~/.hermes/cache/scratch/faceit/sample.bin` | BPSC 容器（12.6 MB） | 源数据 |
| `~/.hermes/cache/scratch/faceit/tl/*.timeline.wav` | **10 条时间轴 wav** | **每条 1663 秒 / 53 MB / 16 kHz 单声道，已按 tick 插静音** |
| `~/.hermes/cache/scratch/faceit/tl/segments.json` | **852 段客观元数据** | 每段 `{player, startTick, endTick, sec, dur, pkts}`，**不依赖 whisper** |
| `/Volumes/ORICO/Projects/agentob/tools/bpsc_voice.py` | BPSC → 逐玩家 wav | 参考实现（偏移公式） |
| `/Volumes/ORICO/Projects/agentob/tools/voice_timeline.py` | BPSC → 时间轴 wav | **已完成，不必重跑**（除非要改采样率） |
| `/Volumes/ORICO/Projects/agentob/tools/voice_align.py` | SRT → 回合/击杀对齐 + 幻觉过滤 | **重跑后直接复用** |

**关键**：`*.timeline.wav` 的时间轴**就是比赛时间轴**（按 startTick 插的静音），
所以 whisper 吐出的时间戳可以直接换算成 tick，不需要额外对时。

## 3. 要做的四步

### 3.1 下载更大模型

```bash
mkdir -p ~/.cache/whisper-models
# 二选一（medium 在速度/质量上折中，large-v3 最好但慢 3–4 倍）
curl -L -o ~/.cache/whisper-models/ggml-medium.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-medium.bin
# 或
curl -L -o ~/.cache/whisper-models/ggml-large-v3.bin \
  https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3.bin
```

### 3.2 重跑转写（10 个文件）

```bash
cd ~/.hermes/cache/scratch/faceit
M=~/.cache/whisper-models/ggml-medium.bin      # 换成实际路径

# 先备份旧的 base 结果
mkdir -p tl_base && cp tl/*.srt tl_base/ 2>/dev/null

n=0
for f in tl/*.timeline.wav; do
  b="${f%.wav}"
  whisper-cli -m "$M" -l auto -f "$f" -osrt -of "$b" >/dev/null 2>&1 &
  n=$((n+1)); [ $((n % 4)) -eq 0 ] && wait     # 并发 4；大模型别开太多
done
wait
ls tl/*.srt | wc -l          # 期望 10
```

> 语言：本局是**俄语 + 英语混说**，用 `-l auto`。若幻觉仍多，可试 `-l ru`
> 与 `-l en` 各跑一遍取优；`--prompt` 可塞入 CS 术语提升准确率，例：
> `--prompt "Counter-Strike 2 team comms: mid, A site, B site, rotate, flash, smoke, molly, eco, defuse"`

### 3.3 重新对齐

```bash
cd /Volumes/ORICO/Projects/agentob
.venv/bin/python tools/voice_align.py \
  ~/.hermes/cache/scratch/faceit/sample.bin \
  ~/.hermes/cache/scratch/faceit/tl \
  ~/.hermes/cache/scratch/faceit/aligned.json
```

### 3.4 与基线对比

```bash
# 条目数 / 丢弃数 / 回合覆盖 / 击杀关联数
.venv/bin/python - <<'EOF'
import json, collections
a = json.load(open('/Users/hu/.hermes/cache/scratch/faceit/aligned.json'))
print('条目', len(a))
print('按回合', sorted(collections.Counter(i['round'] for i in a).items()))
print('带击杀关联', sum(1 for i in a if i['near_kill']))
EOF
```

## 4. 验收标准

| 指标 | base 基线 | medium/large 期望 |
| --- | --- | --- |
| 原始转写条目 | 1024 | — |
| 过滤后有效条目 | **162** | **明显更多**（幻觉少→被段校验丢掉的少） |
| 回合覆盖 | R1–R13（全覆盖） | 保持全覆盖 |
| 击杀 ±4s 关联 | 63 | ≥63 |
| **固定句幻觉** | 多（`I can go to the window.` 等） | **显著减少** |

**人工抽检**：随机取 R5–R8 各 3 条，听 `tl/voice_<player>.timeline.wav` 对应时间点，
确认文本与实际相符。**"谁在何时说了多久"这一层无需校验**（来自 Opus 包长度表，客观）。

## 5. 已知坑

- **别用 `voice_timeline.py` 重跑**（除非要改采样率）——它已经把 10 条 wav 生成好了。
- **并发别开太大**：medium/large 显存/内存占用高，4 并发足够；base 时用的 5 并发会 OOM 或拖慢。
- **`[BLANK_AUDIO]` / `[Mas]` / `[M]` / `Редактор субтитров…`** 是 whisper 的标记与幻觉，
  `voice_align.py` 已过滤，**不要手动删**。
- **`-l auto` 在俄英混说上会跳**；如果质量不稳，按玩家分语言重跑更准（本局 b1t/YEKINDAR/
  threex1/-GODlike--- 偏俄语，其余偏英语）。
- 时间轴 wav 共 **530 MB**，注意磁盘（外置盘 `/Volumes/ORICO` 有 1.8 T 余量）。
