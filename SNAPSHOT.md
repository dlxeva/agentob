# Project Snapshot

**Updated:** 2026-10-03

> 新对话接手时**先读这个文件**。需要深入时再展开 FRAMING / DECISIONS / PROGRESS。

## Current Stage

第一轮实验闭环已跑完：**留出集验收完成，四个候选改动全部"尚未证实"，零改动（`orig`）胜出。**
项目刚完成整体迁移（内置盘 → 外置盘 ORICO）与 FLG 立项。

## Current Core Goal

把"镜头给谁"变成**带证据链的可复现判断**——并建立一套能识别自己是否在自欺的评测机制。

## Current Core Judgments

- **零改动仍是最优解。** `p0_hardened` / `closing_speed` / `p0_cs` / `rank28` 四个改动全部尚未证实，均保持默认 OFF。
- **开发集没有区分力。** 210 回合下 1 SE ≈ 3.4pp，看不穿 2pp 级收益。开发集上 +4 回合的改动，在 463 回合留出集上归零（McNemar p=0.902）。
- **主指标口径有缺陷。** FB −3s 的 `POV ∈ {killer, victim}` 布尔口径里约 44% 是 victim；官方导播同口径下 −3s 只有 1/5。继续沿用只为跨轮对比，不可单独作观感结论。
- **真瓶颈在候选召回与选择的串联**：dev hit 48.6% / A_miss 36.7% / story_miss 9.0%；A_miss 里 59.4% 是"1200 单位半径内没进 Top-K"（可修）。

## Confirmed

- 项目已迁移至 `/Volumes/ORICO/Projects/agentob{,-corpus}`，原内置盘副本移入隔离区
- FLG 治理层建在仓库内（**不走 Vault**，板子 2026-10-03 明示）
- 语料齐备：开发集 30 场（659 回合）+ 留出集 21 场（463 回合），全部解析完成
- 引擎可复现：从新位置跑 hltv106176 得 6743 决策 / 773 切换，与搬迁前逐字相同
- 测试基线：313 passed / 3 failed / 6 skipped（3 个 golden 失败是本地 Py3.11 vs CI Py3.13 环境差异，非本轮引入）
- 播放器可用：多 demo 单页、CT 左/T 右分侧、9 张主流地图、热图/站位、投掷物+图例、语音层、教练统计视图

## Unconfirmed

- **观感**：所有结论都是决策级（镜头给了谁），**没有任何观感证据**
- **画面可见性**：`los` / `nav_distance` 仍为 `null`，几何代理分不出"空等"与"跟错人"
- **留出集与开发集虽无队伍重叠，但同属 HLTV europe 分片**，可能共享风格偏置
- 播放器的语音层只有 1 场 FACEIT demo 可用（HLTV demo 默认不录语音）

## Current Risks

- **功效陷阱（最大）**：继续在 210 回合开发集上挑改动 = 挑噪声。**必须先扩开发集，或只追 ≥5pp 的效应量。**
- **主指标误导**：若继续用掺水的布尔口径做结论，会系统性高估效果
- **外置盘依赖**：代码与语料都在 ORICO。**盘未挂载时 `/Volumes/ORICO` 是空目录**——此时跑脚本会静默写到内置盘。重启/唤醒后先确认挂载
- `los_proxy` 是几何代理，R4 tick 21080 那类"几何很近但画面本来就空"的样本仍可能被误记

## Next Highest Priority Action

1. **扩开发集的功效**（要么扩到 ~463 回合，要么只追 ≥5pp 的改动）——不解决这个，后续所有开发集结论都不可信
2. **scene 级画面读取**：补 `visible_contact` / `occlusion` / `visual_tension`，把"空等"与"跟错人"分开
3. 真实可见性：用与 demo 同版本的 nav/BSP 替换 `los_proxy`

## 当前不做什么

- 不新增模型、不大规模重构 Tree A、不做完整故事架构、不上动态 margin
- 不声称观感提升（画面级读取完成前）
- 不做实时制播（边界是录播中的因果导播验证）
- 不用语音做导播决策
- **不在留出集上反复挑方案**

## 关联文档

- 目标与边界 → `FRAMING.md`
- 决策链 → `DECISIONS.md`
- 事件时间线 → `PROGRESS.md`
- 权威文件定义 → `ANCHORS.md`
- 完整历史账本 → `项目进展.md`（日常不读）
- 第一轮判决 → `docs/holdout-verdict-v0.md` · `docs/ab-closure-v0.md`

---

*Last Updated: 2026-10-03*
