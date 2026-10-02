# viz/ — AgentOB 导播可视化

单文件页面：把引擎在 R1–R6 的每一拍镜头决策、真实点位与击杀回放成可感知的画面。
全部数据来自本机解析的真实 demo（`data/demos/liquid-vs-nrg-m2-mirage.dem`，SHA256 `d619e3c0…`），
页面内不做任何示意数据。

## 重跑

```bash
# 1. 官方对照臂：每回合的 Rule 决策（保留 current_pov / story 连续性 + 冻结守卫）
python -m agentob.r1_compare --derived data/derived/liquid-vs-nrg-m2-mirage \
  --jev-mode skip --rounds 1-6 --every-n-ticks 16 \
  --out-root data/derived/liquid-vs-nrg-m2-mirage --out-suffix viz-compare

# 2. 抽数据 + 内联成单个 HTML
python viz/extract_viz_data.py     # -> viz/data.json
python viz/build_viz.py            # -> viz/ob-director.html
```

`data.json` 与 `ob-director.html` 是生成物；`ob-director.template.html` 是页面本体。

## 雷达底图（Valve 资产，只在本机）

`viz/assets/de_mirage.png`（CS2 官方 radar，1024×1024）+ `viz/assets/de_mirage.txt`（该地图自己的
overview 文件，含 `pos_x -3230 / pos_y 1713 / scale 5.00`）。两者来自公开 dump
（`2mlml/cs2-radar-images`，与 `akiver/cs-demo-manager` 的 `static/images/maps/cs2/radars/de_mirage.png`
逐字节相同，sha256 `af139a92…`）。**属于 Valve 素材，不要提交到仓库**，也不要进任何公开发布物。

世界坐标 → 雷达像素：

```
px = (x - pos_x) / scale
py = (pos_y - y) / scale
```

`build_viz.py` 每次构建都会用 `de_mirage.txt` 自带的出生点/包点提示自校验（打印 Δ）：

| 锚点（来自仓库 zone schema） | 投影分数 | 文件提示 | Δ |
|---|---|---|---|
| t_spawn (1250, −150) | (0.875, 0.364) | TSpawn (0.87, 0.36) | +0.005, +0.004 |
| a_site (−289.3, −2173.2) | (0.574, 0.759) | bombA (0.54, 0.76) | +0.034, −0.001 |
| b_site (−2000.4, 374.6) | (0.240, 0.261) | bombB (0.23, 0.28) | +0.010, −0.019 |

独立佐证：demo 开场帧的 T 方 5 人落在 (873–905, 336–413)，即官方 TSpawn 提示附近；CT 方 5 人落在
(291–315, 703–738) ≈ (0.29, 0.70)，与 CTSpawn 提示 (0.28, 0.70) 吻合。

页面上的三个开关：雷达底图 / 粗区域（AABB 覆盖）/ 站位采样（整场真实站点云）。

## 投掷物（本地探索，数据层）

`parse_demo` 只解析 death/hurt/weapon_fire/round 事件，投掷物被压进 `weapon_fire`（本场 477 条投掷记录，
烟 145 / 闪 140 / 雷 69 / 火 123），导播候选事件里**没有投掷物**。但数据够：

```bash
python viz/parse_grenades.py   # demoparser2 parse_grenades + parse_events
# -> data/derived/liquid-vs-nrg-m2-mirage/grenades.parquet       (轨迹 2.38M 行)
# -> data/derived/liquid-vs-nrg-m2-mirage/grenade_events.parquet (生效 594 条)
```

- **飞行轨迹**：`*Projectile` 实体带 x/y/z/tick/owner（烟/闪/雷/火的飞行路径）。
- **生效状态**：`smokegrenade_detonate` / `flashbang_detonate` / `hegrenade_detonate` /
  `inferno_startburn` / `inferno_expire`，带坐标。
- **坑**：`CSmokeGrenade`/`CMolotovGrenade` 这类"持续实体"（烟云/火）在 `parse_grenades()` 里 **x/y/z 全是 null**，
  位置只能从 detonate/startburn 事件拿，不能从持续实体拿。

viz 的"投掷物"层：飞行点 + 拖尾（轨迹）、烟雾圈 / 火焰团（生效）、闪光/雷的爆环（一击），时间轴投掷标记，
可单独开关。烟/闪/雷/火分别用灰/白/红/橙。

## C4 状态与击杀信息

- **C4 状态**：`bomb_pickup` / `bomb_dropped` / `bomb_planted` / `bomb_defused` / `bomb_exploded` 事件重建
  状态机（携带 / 掉落 / 已安装 / 拆除 / 爆炸）。`python viz/parse_bomb.py` 解析 pickup/dropped 落盘
  `bomb_carrier_events.parquet`；planted/defused/exploded 用 `events.parquet`。
  - **坑**：demoparser2 0.42.0 的 `parse_ticks` 没有 C4 携带字段（请求 `c4` 被静默忽略），bomb 事件也不带
    x/y/z——安装/掉落位置用"事件 tick 时该玩家站位"近似（装包就发生在 planter 脚下，够准）。
  - **已知近似**：`bomb_pickup` 事件不完整（本场只 63 次，而掉落后到装包之间可能漏 pickup），所以"携带者"
    偶发显示为"掉落"；planted/exploded/defused 三个观赛关键态是精确的。要精确携带者得换更高版 demoparser2
    或走 C4 实体的 owner 追踪。
- **击杀信息**：player_death 全字段已抽（headshot / penetrated 穿墙 / thrusmoke 穿烟 / attackerblind 盲狙 /
  noscope 无镜 / distance / dmg_health / assister 助攻），画成 CS2 风格的右上角 kill feed + 击杀瞬间卡片标签。

## 冻结时间装备栏

`python viz/parse_loadout.py` 用 demoparser2 的 `inventory` 字段（冻结结束时刻每玩家完整装备列表）+ balance/armor/defuser，
落盘 `loadout.json`。页面在冻结时间（tick < `round_freeze_end`）底部弹出装备栏：每人一张卡（金钱 / 护甲 / 拆弹器 /
主武器·副武器·道具，刀被过滤），离开购买区自动收起。顶部比分栏同时显示"冻结 · 买枪 · 倒计时"→"进行中"。

`inventory` 里带 `C4 Explosive` 的那个玩家 = 本回合带包人；冻结期 C4 徽章用它校准（比 `bomb_pickup` 事件更准，
后者会漏 pickup）。

## 开源社区的平面渲染（参考）

`akiver/cs-demo-manager`（开源 Electron 应用）有一个完整的 2D viewer，正是这类"平面渲染"的成熟实现：
`src/ui/match/viewer-2d/` 下有 `use-draw-bombs`（炸弹图标 + planted/exploded 指示器）、`use-draw-deaths`
（击杀 X 标记）、`kills-feed`（击杀列表）、`use-draw-grenades` / `use-draw-infernos`（投掷物）、
`get-grenade-color`、`use-draw-players` / `use-draw-shots`（玩家/枪线）、`use-draw-map-radar`（雷达）。
它用 SVG 炸弹图标 + Canvas，表达方式（C4 三态、击杀 feed、投掷物配色）可作参考；本页的 C4/击杀/投掷物渲染
就是照这个思路自绘的（未复用它的代码/图标，避免许可证纠缠）。

导播语义（把投掷物接进 candidates.py / tree_a）是引擎改动，涉及因果边界（投掷轨迹 ≤T 可见，但"烟遮住视野"是
预测），需要重新预注册——暂不碰，先用 viz 看投掷物长什么样再决定。

## 口径注意

- 切镜时间线取自 **`r1_compare` 对照臂**，不是 `harness --engine rule`。plain harness 不携带
  story 连续性，`EARLY_ROUND_T_BIAS` 会在一秒内连跳多个 T 选手（Jorko→NAF→EliGE→JT，48 tick 三次开关），
  那个画面不代表冻结基线 `1c0256c` 的实际行为。
- 首杀表（−3/−2/−1s = 0 / 3 / 3）与 issue #12 记录一致；−1s 覆盖率一致。
  覆盖率在 −3s / −2s 各差 1–2 个采样点（47 次击杀的小样本，切镜卡在窗口边界上），页面里已标注。
- 地图是仓库自带的粗区域 AABB（`mirage-coarse-aabb-v0`），不是 navmesh、不含视线遮挡；
  朝向锥只是 yaw 提示。
