# 真实 Mirage v3：+0.068 有多少是"已经在交火"？以及一个 POV 预滚代理

## 0. 预注册附录（PRE-REGISTRATION ADDENDUM）——在任何消融、分层、POV 代理结果算出之前写定

冻结时间：2026-10-02 00:48 Asia/Shanghai。本节冻结时的 sha256 记在 `prereg-v3.sha256`。

**已经看过的**：v2 的全部结果（gbdt_full 等模型在 validation 和 test 上的数字）。**还没看过的**：下面所有消融、分层和代理指标。数据、split、超参与 v2 完全相同（18 train / 10 validation / 5 test，HistGBDT 200 轮，学习率 0.05，15 叶，叶内至少 200 样本，l2 1.0，seed 0）。没有新数据，也不调参。

**消融（只改特征列，超参冻结）**
- (a) **gbdt_full_nodmg**：gbdt_full 去掉 since_pair_damage_s、since_t_damage_s、since_ct_damage_s 及它们的缺失指示。
- (b) **gbdt_full_kin**：在 (a) 的基础上，再去掉 mutual_facing_30、los_proxy、t_yaw_off、ct_yaw_off 及缺失指示。保留 closing_speed、t_speed、ct_speed、t_pitch_off、ct_pitch_off，以及距离、区域、武器、dz 和快照级字段。

**分层**（按真实击杀 pair 在锚点 T = 击杀 − 3s 时刻的状态，只用 tick ≤ T 的 player_hurt）
- **hot**：击杀者或受害者任一人在 [T−5s, T] 内参与过伤害（打人或被打）。
- **cold**：两人在 [T−10s, T] 内都没有参与过伤害（包括本回合根本没有过伤害）。
- **warm**：其余情况，即最近一次伤害在 5–10s 之间。
- 另报 **pair_hot5**：这两人之间在 [T−5s, T] 内互相造成过伤害。

**指标（主问题）**
- 每一层分别报：精确锚点 R@3，以及各变体减 distance 的差值。95% CI 用 (match, round) bootstrap，2000 次，seed 0，与 v2 同一套重抽样。
- 首杀 pair 在 −3s 进 Top-3 的计数，按变体报，并按层报。
- validation 和 test 分开报。

**桥接变体的选择规则（事先定好）**
- 在 {gbdt_full, (a), (b)} 中，选 **validation cold 层锚点 R@3 最高**的一个；差距 < 0.005 视为平局，平局选特征更少的。
- 规则用到了 validation，所以 validation 上的代理数字带有选择偏差；**test 是确认集**。

**POV 预滚代理（只是代理，不是 Tree B 或 Rule 导播的指标）**
- 对每回合首杀的 −3s 锚点快照，按排序器取：
  - **P_top1pair**：Top-1 pair 的两名选手里，有首杀击杀者或受害者。
  - **P_top3union**：Top-3 pair 涉及的所有选手（最多 6 人）里，有首杀击杀者或受害者。同时报告 union 的平均人数。
  - **P_single**：只能切一个 POV 时选的那名选手，是不是击杀者或受害者。选法：在 Top-3 pair 中出现次数最多的选手；平局时优先 Top-1 pair 里的选手，再优先 T 方，再按 id。
  - P_single_killer：同上，但只算击杀者。
- 随机基线：
  - P_top1pair 用解析式 (n_T + n_CT − 1)/(n_T·n_CT)。
  - P_top3union 枚举所有 3 个 pair 的组合，取精确期望。
  - P_single 用 2/(n_T + n_CT)。
- 用桥接变体与 distance 比较，CI 用按回合簇的 bootstrap。validation、test 和二者合并分别报。
