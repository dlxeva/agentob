# Phase 2A：地图条件事件先验与批量 Demo 研究 v0

## 本轮决策

AgentOB 的长期目标保持为结构化实时数据驱动的专业 POV OB。新问题是：**在同一地图版本、相似区域关系、时间与武器条件下，历史比赛能否改善未来事件排序？**

PR #13 已提供运行时 Top-K 候选。这一 PR 新增隔离的离线学习实验，现有 `candidates.py`、Rule、Jev、P0 顺序及切镜护栏均保持不变。PR #10 的成对日志审计与本轮互不依赖。

把目标暂时称为“地图条件事件预测”。训练完整比赛世界模型、所有地图迁移、专业导播叙事达标，均需要后续证据。

## 当前交付与尚未交付

| 已实现 | 本轮边界 |
| --- | --- |
| 全部存活 T×CT 配对，最多 25 对 | 直接使用因果快照；没有把生产 Top-K 的剪枝套到训练样本 |
| 当前特征与未来标签分开生成 | `pair_features` 无未来输入；`make_sample` 独立读取同回合未来事件 |
| damage / kill 的 1、2、3、5 秒标签 | 目标是 pair 内任一方向伤害/击杀；不等同于全回合 first damage |
| 曝光次数含正例与负例；窗口不完整记 null | `events_complete` 必须来自上游逐事件解析验收，不能凭空置 true |
| 分层条件频率先验、低样本回退 | 所有层都要求独立比赛支持数；估计概率尚未校准 |
| 时间与比赛分组隔离、版本隔离、Recall@K 对照 | 不将样本行数当独立比赛数，不报告显著性 |
| CLI、合成冒烟、回归测试 | 合成例子只证明链路，真实效果仍待真实语料验证 |
| Mirage 粗区域适配器 v0（夹具表 / 本地已解析表） | 证明抽取→样本→distance vs map_prior Recall@K 能在 CI 跑通。不证明观赛质量 |

**尚未实现**：批量下载器、多场真实同版本 Mirage 的效果结论、地图热区可视化、LOS/烟雾/导航距离、持久化模型部署、跨事件 Jev Choice、真实千场训练与 VOD 审片。适配器与区域包的用法、已证明事项和下一道门槛见 [`map-event-prior-adapter-v0.md`](map-event-prior-adapter-v0.md)。

## 为什么热区图不能直接等于概率

一个位置出现 100 次击杀，单凭这个计数无法知道遇敌条件有多危险。它可能被访问了 100 次，也可能被访问了 10000 次。统计分母必须包含：相同条件实际出现过多少次，随后没有打起来的情况也要进入。

用固定采样步长（试点建议 0.5 秒）生成风险集合。所有存活敌对组合均保留，包括很远的狙击枪线和共享同一个防守者的多个组合。目标标签使用 `(T, T+H]`，同时排除跨回合事件。窗口跨越本回合结束或事件导出不完整时，整个快照所有 pair 的标签记 null，训练与评测均跳过。

0.5 秒、10 秒时间桶、最少 3 场支持均为起始实验参数，不代表已优化选择。初期适配器应使用固定 cadence；正负采样、不同采样频率、补采关键事件会改变曝光分布，必须单独设计权重与评测口径。

## 地图模型的三个组成部分

1. **静态几何**：区域、层高、通路、枪线。步行可达关系与可射击关系分开；远距离可直视不应被路径距离过滤。几何 LOS 与穿透射击也需要分别表示。
2. **历史条件经验**：区域对 × 回合阶段/时间 × 武器，对未来 H 秒事件的估计频率。特定战队、人设与完整战术库继续后置。
3. **当前动态状态**：朝向、相对运动、开镜/装填、烟闪火、局部人数和最近交火。历史危险枪线被烟遮住时，先验应接受实时证据修正。

共享学习代码与特征契约；地图数据、区域字典、历史表按 `map + map_revision + zone_schema` 版本化。当前 v0 的回退仅发生在同一地图版本内；跨图通用模型属于后续单独实验。

Dust2 中门远距离狙击对峙来自用户提出的设计案例。这里不写死真实坐标、不声称当前版本一定保留某条旧枪线。真实适配前需核对 Demo 地图构建与实际几何。合成测试的 `sniper→crossing` 没有冒充 Dust2 地图资产。

Awpy 的公开文档提供导航网格及可见性接口；实际接入应锁定与 Demo 一致的地图资产版本。导航网格不能代替射线遮挡，静态射线不能代替最终玩家可见画面：
- https://awpy.readthedocs.io/en/latest/examples/nav.html
- https://awpy.readthedocs.io/en/stable/visibility.html

## 数据契约

每份数据必须保留来源 URI、原始 Demo SHA-256、解析器版本、游戏/地图构建、采样步长、区域标注版本与时间范围。保存到原始语料 manifest；下载保持私仓权限，不携带 API key 进入日志/训练样本，不自动批量抓取尚未确认授权的来源。

`make_sample(context, snapshot, events, ...)` 的 context 必需字段：

```text
match_id          一张比赛地图的唯一标识
series_id         所属 BO 系列赛标识，用于跨图隔离
demo_sha256      原始字节哈希，禁止同一 Demo 换名冒充多场
map / map_revision / zone_schema
played_at         含时区时间
split             train / validation / test / development
source_kind       real / synthetic
```

快照字段：`tick / as_of_tick / round / round_elapsed_s / phase / players`。玩家为明确的 `id / team / alive`，可选 `x/y/z / zone_id / weapon_class`。缺失区域或武器写 unknown；缺失坐标产生 null 距离，但玩家组合仍保留。真实适配器优先使用 SteamID 作稳定 ID；侧别由当时状态决定。

规范事件：`round / tick / type / attacker_id / victim_id`；`player_hurt` 额外带正数 `damage`。它们是经过类型和归属校验的适配器产物。`weapon_fire` 单独没有明确受击对象，不能直接当 pair 交火真值；伤害也可能来自穿墙/道具，不能据此认定画面可见。

输出样本以一个 snapshot×target×horizon 为单位，附完整 `alive_t_ids / alive_ct_ids / pairs`。每个 pair 的 `features` 与 `label` 分开。学习特征限定为：区域对、武器类别、时间桶、阶段、距离。地图/版本/目标/H 属于模型域；选手姓名、比赛 ID、事后下包点、击杀者未来身份均不进入模型。

**适配器后续工作**：接现有 `StateBuilder.at(T)`，独立重建回合与事件归属；验证死亡 tick 和状态更新顺序；用 `parse_meta` 的真实成功/失败记录确认事件完整性。不能直接把旧解析器请求的 event_names 当成功证明。VOD 仅用于线下标注审核，不能注入运行时特征。

## v0 统计模型

按从粗到细的层次建表：

```text
同地图版本/目标/H 的总体曝光
→ 时间桶 + phase
→ 再加 T zone + CT zone
→ 再加 T weapon + CT weapon
```

某层支持足够独立比赛时，估计值为 `(positive_exposures + 1) / (all_exposures + 2)`。否则回退上一层。输出同时保留曝光次数、比赛数和回退层；同比赛的 1000 个相邻快照只能贡献一个独立比赛支持数。所有层均未满足支持数时，返回 unknown，整个快照退回距离排序。

这只是平滑条件频率。`calibrated=false`；未做可靠性曲线验证前，不把 0.7 解读为实际七成准确率，也不与 Jev Choice 的概率混用。不同 H 独立估计；本轮不声称形成经过联合校准的时间分布。

## 实验隔离与指标

同一原始 Demo、同场地图或同 BO 系列不得跨 split。训练比赛必须早于所选验证/测试比赛。所有转换中需要学习的参数只能从训练数据产生。参考：
https://scikit-learn.org/stable/common_pitfalls.html#data-leakage

Liquid–NRG 这份已反复分析的 Demo 整图都作为 development。程序以其 SHA-256 阻止进入 train/validation/test。R1–R6 继续承担回归与可视化病例，不能再称为未见测试集；另取比赛并在调参前冻结。

CLI 目前输出：同样完整 pair 集合上的 distance vs map prior Recall@1/3/5、逐比赛 Recall@3、正例 pair-window 数、含负例的支持域 Brier 分数及覆盖数、回退分布、被截断快照数。Brier 必须伴随支持覆盖，不能用只覆盖少数容易样本的分数作胜利结论。

**两种 Recall 必须分开**：
- 现有 47 次击杀分析是“每个真实击杀前 H 秒，真实击杀对是否在 Top-K”。
- 本 CLI 是“固定快照未来 H 秒所有正例 pair，被 Top-K 覆盖多少”。同一个击杀可出现在多个重叠窗口。

所以前面讨论的 55.3% 不能直接填成本 CLI 的历史基线。后续需要独立 event-anchored 评测，重跑两个排序器并使用完全相同的时间点、pair 池、排除条件和分母。快照聚合与独立事件聚合分别报告。

适配器路径里的 `event_anchored_pair_recall` 只在「事件 tick − H」正好有一帧样本时计一次。它仍不是 First Blood −3s，也不是那 47 次击杀的历史基线。没有 `--events` 时，报告仍只有固定快照 Recall。

学习概率和导播价值继续分离。候选召回变好只证明事件预测改善；专业 OB 质量仍需要后续 POV 回放与盲评。官方 VOD 仅显示主镜实际播出的画面，未播 POV 要通过 Demo 重渲染取得，缺少画面时写 unknown。

## 直接运行

```bash
pip install -e ".[dev]"
python scripts/smoke_map_event_prior.py --out-dir /tmp/agentob-prior-smoke-new
python -m pytest -q tests/test_map_event_prior.py

# 适配器已经产出规范样本时：
python -m agentob.map_event_prior \
  --samples /path/to/samples.jsonl \
  --eval-split validation --min-matches 3 \
  --out /path/to/new-experiment.json

# 可选：同一份报告里另附 event-anchored Recall（不替换上面的固定快照指标）
python -m agentob.map_event_prior \
  --samples /path/to/samples.jsonl \
  --events /path/to/events.jsonl \
  --eval-split validation --min-matches 3 \
  --out /path/to/new-experiment.json
```

Mirage 夹具与本地 demo 表的命令见 [`map-event-prior-adapter-v0.md`](map-event-prior-adapter-v0.md)。

合成冒烟用三个独立训练场景和一个验证场景，说明“远处 crossing 可凭历史模式排到近处 shelter 前”。它是构造出来的管线测试，没有真实战绩意义。CLI 记录输入与实验模块 SHA-256，拒绝覆盖源数据或已有结果。

## 下一批工作与阶段门槛

- **语料与地图适配**：适配器 v0 已能吃夹具或本地 tick/event 表，并标实验性 Mirage 粗区域。下一门槛是多场真实同版本 Mirage（Liquid–NRG 仍只能是 development），以及 nav/LOS。本轮 Recall 不是观赛提升。200/1000 场属于预算候选，实际数量由独立场次数、区域曝光与长枪/经济局覆盖决定。
- **学习与证伪**：比较距离、几何/运动、历史先验、混合四个分支；改动一次只改变一个来源。报告逐场增益、校准、罕见条件和无事件窗口，不用仅六回合下结论。
- **导播接入**：先把先验输出挂为可解释辅助信号，在完整候选集上研究 event→POV；Jev 单独实验跨事件排序，再评估连续控镜。概率变准与看起来更好分别验收。
- **视觉评测**：R4/R1/R5 优先，其他回合做共同错误抽检。专家/多模态评价须附画面与不同意见，禁止单凭规则符合度自证。

本轮完成标准是新方向进入可运行、可审查的实验内核。批量语料、地图资产与效果提升都作为独立验收项，尚未完成的部分不得写进进度成果。
