# player/ — AgentOB 网页播放器（工作1）

把整场 CS2 demo 渲染成 2D 战术板回放。分析台按回合复盘，支持多 demo、手动跟随与可选历史导播图层；连续自动导播使用下述独立导播页。

`viz/` 侧重 R1–R6 的引擎对照和指标；`player/` 侧重全场回放、统计、回合摘要，也可叠加已有导播决策。当前用2D底座核对镜头对象、交战位置、切镜时机与连续跟随，无需用户录制。

## 重跑

```bash
# 单场（最简）
python player/extract.py   # 读 derived/*.parquet + loadout.json -> player/data.json
python player/build.py     # 内联数据 + 雷达底图 -> player/index.html（单文件，双击即开）

# 当前实际使用的多 demo 构建（含回合摘要）
bash player/rebuild.sh
```

`rebuild.sh` 会：① 重新提取Liquid的播放器数据；② 为有解析产物的 demo 生成 `summary.json`（回合摘要）；③ 校验摘要与播放器来源一致，再把多个 demo 的数据与摘要内联进单文件。

分析台入口为 `http://127.0.0.1:8796/player/index.html`。2026-10-04修正记录见 [分析台核对与修正](../docs/playback-context-v1/analysis-desk-audit.md)：战绩只统计正式回合内的事件，结算后补杀仍保留在回放；ADR列是排除队伤、自伤和过量伤害的有效伤害代理，非官方ADR。开局装备按冻结结束快照计价。比分随回放位置累计，统计阵营随所选回合换边。旧FACEIT样本缺少原件及伤害口径校验，未知字段不补成数字。

**回合摘要**由 `tools/analysis-desk/build_summary.py` 产生，
与 `tools/analysis-desk/pick_key_rounds.py` **共用同一套打分逻辑**（直接 import，不复制），
避免两份实现漂移。播放器端只负责展示，不在前端重算。

> `faceit` 的常驻输入位于 `data/derived/player-inputs/faceit_player.json`，留在 ORICO，不进 Git。
> 原 scratch 文件已逐字节复制并回读核对，原件保留。可用 `FACEIT_JSON=/path/to/input.json` 覆盖默认路径。

数据源：`liquid-nrg` 来自 `data/derived/liquid-vs-nrg-m2-mirage/`（ticks/events/grenades/bomb/loadout），
由 `viz/parse_*.py` 解析产生。雷达底图复用 `viz/assets/`（Valve 资产，只本机用，不进仓库）。

## 能力

### 单画面自动导播（2026-10-04）

本地 demo 库已接入原始 `.dem` 自动处理：从已有文件列表选择 Mirage demo，系统校验地图与时间依据，解析、使用冻结模型推理、独立回放规则／模型、评测并构建单画面导播页。默认规则导播；模型保留实验身份。点播放后按预计算日志换人，2D镜头放大并跟随选手；支持回合自动接续、全图查看、暂停、全场拖动、回合定位与0.5–16倍速。

```bash
.venv/bin/python player/director_server.py --port 8798
```

打开 `http://127.0.0.1:8798/`。默认列出 `data/demos/` 和相邻 `agentob-corpus/hf/` 下已有文件；可搜索、处理、查看进度、失败后重试、完成后播放。服务仅绑定 `127.0.0.1`，通过列表生成的不透明ID选择文件。浏览器无需传入本机路径。

也可从终端处理单场或依次处理多场：

```bash
.venv/bin/python player/director_pipeline.py data/demos/liquid-vs-nrg-m2-mirage.dem
.venv/bin/python player/director_pipeline.py /path/to/first.dem /path/to/second.dem
```

缓存位于 `data/derived/director-library/`，按 demo SHA、源码、运行依赖、冻结模型与配置分目录。每阶段产物记录指纹，重试复用已校验产物；文件损坏会重建该阶段及后续阶段，失败尝试保留。处理期间源代码、demo或模型变化会阻止完成状态。身份、玩家、回合与共同事件分母从本场数据生成。线B真实 MOUZ–Aurora 接入与 Liquid–NRG 回归、来源与限制见 [自动接入交付记录](../docs/visual-eval-v0/director-pipeline-v1.md)。

当前自动接入要求 Mirage 和可测得的64 tick/s时间依据。新场世界轨迹含位置、方向、武器、死亡和回合，并自动提取烟、闪、雷、火、投掷轨迹、C4携带／掉落／安装／拆除／爆炸与开局装备。画面右下角“开局装备”可展开本回合冻结结束时的金钱、护甲、拆弹器与背包快照；这不是实时背包。烟火优先按同实体、同回合的消散事件结束，缺结束事件则使用明确标记的持续时间估计并限制在本回合。C4未知坐标不造点。新图层只进入显示数据，不参与既有选人；播放时按预计算日志执行。接入与验收见 [2D战局补全](../docs/playback-context-v1/acceptance.md)。

原 Liquid–NRG 专用已验收页面仍可单独重建：

```bash
.venv/bin/python player/build_director.py
.venv/bin/python -m http.server 8796 --bind 127.0.0.1
```

打开 `http://127.0.0.1:8796/player/director.html`。输入为 `data/derived/player-comparison-v1/` 中的同源世界轨迹及策略日志；生成文件不进Git，构建指纹现在写入输出目录的 `director-build-receipt.json`。回合间无轨迹的间隙自动跳过。实现与原页面验证见 [自动导播播放器](../docs/visual-eval-v0/director-player-v0.md)。

侧栏提供截至播放位置／整场的漏交战、死亡前未对准、乒乓、提前离开与切镜次数；异常可定位回看。击杀相关结果在对应死亡发生后计入，不参与选人。另有同场职业导播6次首杀的局部参照，全场人类漏交战／乒乓和真人质量分仍缺。口径与559 passed／2 skipped验收见 [结果侧栏](../docs/visual-eval-v0/director-results-v0.md)。

### 同步策略对照（2026-10-04）

`comparison.html` 复用同一雷达底座，左右由一个时钟驱动。可切“同pid修正前后”或“同存活状态Rule与完整菜单模型”，播放23回合、选择四个关键片段、定位分歧／事件／跳镜／提前离开记录。页面内AI观察与统计分开，2D仍不能确认第一人称动作可见性。

```bash
.venv/bin/python player/prepare_comparison.py --out data/derived/player-comparison-new
.venv/bin/python player/build_comparison.py --input data/derived/player-comparison-new --review docs/visual-eval-v0/player-comparison-v1.json
.venv/bin/python -m http.server 8796 --bind 127.0.0.1
```

打开 `http://127.0.0.1:8796/player/comparison.html`。导出目录必须全新；最终验收输入为 `data/derived/player-comparison-v1/`。详见 [对照及AI观察](../docs/visual-eval-v0/player-comparison-v1.md)。生成文件不进Git。

- 全场 23 回合：雷达 + 时间轴 + 回合 tab 导航（1–9 数字键 / `[` `]` 上下回合）
- **语音字幕**：按 tick 展示队内沟通转写，可切 CT / T / 全部；目前仅 FACEIT demo 有数据，**尚无音轨播放**。
- 自由视角 + 手动跟随：点击雷达玩家 = 白圈 + 朝向锥跟随，再点一次/点空白取消
- 全事件渲染：投掷物（轨迹/烟雾/火/闪/雷）、C4（携带/掉落/安装/爆炸）、击杀 feed、装备栏（冻结时间弹出）
- 比分栏（冻结倒计时 → 进行中）、击杀卡片（爆头/穿墙/穿烟/距离/助攻）
- **经济局着色**：每回合按 buy state 分 pistol / eco / force / semi / full，回合 tab 与比分栏显示
- **回合摘要（分析台首页）**：右栏「回合摘要 · 这场发生了什么」——每回合一行
  （胜方 / 理由标签 / 关键人物 / 一句话 / 分值），可切「全部回合 / 只看关键」，点击跳到该回合。
  数据由 `tools/analysis-desk/build_summary.py` 预生成并内联（见「重跑」），前端只展示不重算。

## 经济局分类（计划识别提案的第一步验证）

`classify_economy.py` 用 freeze_end 快照（`loadout.json` 的 inventory + armor + balance）+ 固定武器价格表，
按可机械规则给每队打经济类型标签，产出 `economy.json`（extract 内联进播放器）。

判据（v0 启发式，阈值待预注册冻结）：

- **pistol**：双方都无长枪（半场手枪局，R1 / R13）
- **full**：长枪 ≥4 且护甲 ≥4
- **force**：有长枪但没买满且余额 <$1500；或买甲+手枪强起（无长枪但护甲 ≥3）
- **eco**：无长枪且护甲 <3（纯省攒钱）
- **semi**：其余

23 回合结果符合职业经济逻辑（手枪局→赢方 full/输方 force→连败 eco→攒够翻盘→后期双方 full）。
这是 `docs/proposals/round-plan-recognition-v0.md` 和 `weapon-economy-context-v0.md` 共同的地基（按经济局分组）。

## 已知边界

- 单文件大小随内联 demo 和底图增长，当前多 demo 产物约 8.8 MB；更大语料可考虑数据分离。
- C4 中局携带者依赖 bomb_pickup/dropped 事件（会漏 pickup），冻结期用 inventory 校准。
- 底图是 Valve 雷达素材，不进仓库、不进公开发布物。
