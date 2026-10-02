# player/ — AgentOB 网页播放器（工作1）

把整场 CS2 demo 渲染成 2D 战术板回放，独立于导播引擎。这是「工作1」的原型：全场 23 回合连续回放，
无导播决策，镜头由用户手动跟随。

与 `viz/`（导播研究台）的区别：viz 是 R1–R6 + r1_compare 引擎决策 + 硬指标，服务「工作2」验证；
player 是全场 + 纯事件回放，服务「工作1」产品。

## 重跑

```bash
# 单场（最简）
python player/extract.py   # 读 derived/*.parquet + loadout.json -> player/data.json
python player/build.py     # 内联数据 + 雷达底图 -> player/index.html（单文件，双击即开）

# 当前实际使用的多 demo 构建（含回合摘要）
bash player/rebuild.sh
```

`rebuild.sh` 会：① 为有解析产物的 demo 生成 `summary.json`（回合摘要）
② 把多个 demo 的数据 + 摘要内联进单文件。

**回合摘要**由 `tools/analysis-desk/build_summary.py` 产生，
与 `tools/analysis-desk/pick_key_rounds.py` **共用同一套打分逻辑**（直接 import，不复制），
避免两份实现漂移。播放器端只负责展示，不在前端重算。

> ⚠️ `faceit` 那场的数据 json 目前放在 `~/.hermes/cache/scratch/faceit/`（临时目录，**闲置 24h 会被清理**）。
> 重建前先确认它还在，否则把路径改成常驻位置。

数据源：`liquid-nrg` 来自 `data/derived/liquid-vs-nrg-m2-mirage/`（ticks/events/grenades/bomb/loadout），
由 `viz/parse_*.py` 解析产生。雷达底图复用 `viz/assets/`（Valve 资产，只本机用，不进仓库）。

## 能力

- 全场 23 回合：雷达 + 时间轴 + 回合 tab 导航（1–9 数字键 / `[` `]` 上下回合）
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

- 单文件 ~3.7 MB（全场数据内联），本地双击加载快；未来数据分离（fetch）可支持更大 demo。
- C4 中局携带者依赖 bomb_pickup/dropped 事件（会漏 pickup），冻结期用 inventory 校准。
- 底图是 Valve 雷达素材，不进仓库、不进公开发布物。
