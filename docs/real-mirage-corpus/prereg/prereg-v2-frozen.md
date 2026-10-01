# 真实 Mirage 语料 v2：更多数据 + 运动/视角特征（预注册在先）

## 0. 预注册（PRE-REGISTRATION）——在下载/解析新 validation 数据之前写定

冻结时间：2026-10-02 00:13 Asia/Shanghai。写定时还没有下载任何新 demo；新数据的结果一个都没看过。冻结时本节的 SHA-256 记在 `prereg-v2.sha256`。

**数据来源与选择规则（冻结）**
- HLTV 仍被 Cloudflare 挡住，见第 1 节。替代来源是 Hugging Face 上的公开数据集 `blanchon/cs2_dataset_demo`：不需要登录（ungated），是 HLTV `/download/demo` 的镜像，元数据里带 `patch_version`。它的元数据只覆盖 patch **14141**（2026-03-23 到 04-20），**没有** 14185。
- 选择规则：`map_name == de_mirage`、`stars >= 1`，按 `match_date` 排序后取**最新的 30 张图**。series_id 用 HLTV match_id，match_id 用 hltv_demo_id 加地图名，sha256 是解出的 .dem 字节的哈希。
- split 按时间：最早 20 张为 **train**，最晚 10 张为 **validation**。上一轮的 5 场（2026-09，patch 14184/14185）**整体改作 test**：跨 patch、时间更晚，只用来报告，不参与拟合，也不参与选模型。Liquid–NRG 仍然只作 development。
- 排除规则在看标签之前定好：解析失败、event_parse 回执不完整、或 round 数与元数据 `rounds_played` 不一致的 demo 剔除，并在报告里列出。剔除之后不补选。
- 几何：Mirage 在 14141 到 14185 之间，按第三方整理的补丁说明，只有 2026-09-22 的 "Reinforced the scaffolding by Balcony on A site"，此外还有 04-29 的阴影渲染修复。这些说法我没有在地图资产层面核实过。所以 14141 与 14185 只能算"近似同几何"，Sept test 必须单独报告。

**任务与特征（冻结）**
- 任务是 kill，H=3s，cadence 0.5s（32 tick）；事件锚点取精确的 `event_tick − 192`。
- 区域：v0 AABB 加上 v1 训练集补区（K=16，z×2，q=0.99）。补区只用新的 train 20 张重新拟合。
- 运动/视角特征（只用 T 时刻及之前的状态，lookback 32 tick）：
  - 接近速度 closing_speed（u/s，正数表示在靠近）；
  - 双方速度 t_speed、ct_speed；
  - 双方 yaw 偏差 t_yaw_off、ct_yaw_off（0–180°，0 表示正对对方）；
  - 双方 pitch 偏差 t_pitch_off、ct_pitch_off（°）；
  - mutual_facing_30：双方 yaw 偏差都小于 30°；
  - los_proxy：mutual_facing_30 且距离 < 1500；
  - since_pair_damage_s：本回合内这一对之间最近一次伤害距今的秒数；
  - since_t_damage_s、since_ct_damage_s：本回合内该玩家最近一次参与伤害（打人或被打）距今的秒数。
  - 时间类特征上限 30s；本回合内没有发生过时置为缺失，并加缺失指示。
- 排序器（超参与 v1 相同，不调）：
  - distance：直接按距离排；
  - lr_distance：距离 + log 距离；
  - lr_move / gbdt_move：距离 + 运动/视角；
  - lr_zone / gbdt_zone：距离 + 区域；
  - lr_nozone / gbdt_nozone：full 去掉区域；
  - lr_full / gbdt_full：距离 + 运动/视角 + 区域 + 武器 + dz + 快照级字段（存活人数、时间桶、phase）。

**主指标（primary，只有一个）**
- validation 上的**精确锚点 R@3：gbdt_full − distance**，95% bootstrap CI。重抽样单位是 (match_id, round) 簇，2000 次，seed 0。
- 判定标准：CI 下界 > 0 才算"上下文在 distance 之上有增益"；否则结论是"没有可靠证据"。

**次要指标（secondary，只描述不判定，多重比较）**
1. 首杀 pair 在 −3s 进 Top-3 的计数：gbdt_full − distance，带 CI。
2. 区域对比（zones vs no zones）：gbdt_full − gbdt_nozone 的精确锚点 R@3，带 CI；LR 版本 lr_full − lr_nozone 一并列出。
3. 其余排序器的精确锚点 R@1/3、固定快照 R@1/3/5、Brier（与 train 正例率常数基线对比）、逐场数字。
4. 同一组冻结模型在 Sept **test**（5 场）上的同样指标，算跨 patch 转移，不改变主结论。
