# 连续导播验证语料与来源清单 v1

2026-10-04。只读盘点；未读取本轮留出策略结果或未来标签。原dem、名单、解析文件均保持原件。

## 当前可接线的三场验证 demo

选场规则：验证名单中已完整存在并解析的场次，按数字 hltv_demo_id 升序取前三。未按分数、收益或事件标签选场。

- 第二demo开发接线：**hltv107140**，MOUZ–Aurora。
  - 原件：`/Volumes/ORICO/Projects/agentob-corpus/hf/blanchon/demos/shard-europe-54251ae7/2393230/mouz-vs-aurora-m2-mirage.dem`
  - derived：`/Volumes/ORICO/Projects/agentob-corpus/derived-v2/hltv107140`
  - 原件 SHA256：`ae3591f4c56d2f78d82d88aa4920409fc936277785097163029ea303354adfc6`
- 机制先验验证：**hltv107149**，RED Canids–Spirit。
  - 原件：`/Volumes/ORICO/Projects/agentob-corpus/hf/blanchon/demos/shard-europe-5457b143/2393232/red-canids-vs-spirit-m1-mirage.dem`
  - derived：`/Volumes/ORICO/Projects/agentob-corpus/derived-v2/hltv107149`
  - 原件 SHA256：`2b93aab77fedfd7f3b70a70c08d107af05f0e9fccb23d41dd2ee45d591aee22b`
- 机制先验验证：**hltv107153**，B8–Aurora。
  - 原件：`/Volumes/ORICO/Projects/agentob-corpus/hf/blanchon/demos/shard-europe-5457b143/2393234/b8-vs-aurora-m1-mirage.dem`
  - derived：`/Volumes/ORICO/Projects/agentob-corpus/derived-v2/hltv107153`
  - 原件 SHA256：`83276b829bd0dc52d36e0ba4beb056b5e23e44161f60384fbf82f191bbb51644`

## 名单与就绪情况

|集合|名单数|原dem存在|已解析|本轮用途|
|---|---:|---:|---:|---|
|historical_holdout_v2|21|21|21|全部21冻结后一次版本确认；历史已使用|
|train|20|20|20|冻结模型训练，排除验证用途|
|unavailable_development_additions_v3|21|0|0|扩开发名单，素材缺失|
|unavailable_holdout_v3|21|0|0|独立候选名单，素材缺失|
|validation|10|10|10|开发接线及机制预验|

## 历史用途与确认边界

20个训练ID以当前 frozen-ranking/manifest.json 的 training_inputs 为准，逐一核原dem/ticks/events/parse_meta指纹；与live split名单一致。旧接触模型报告曾剔除2场，不能将其18场描述套在当前20场玩家模型。

holdout-v2 的21场每场均已有历史 ab-holdout-orig / ab-holdout-rank28 规则实验目录。本轮保留全部21，在验证阶段完成后冻结源码、模型、配置与评测口径，再跑一次。该集合支持版本复现／确认；不能称未使用的新留出或跨队伍独立泛化。

holdout-v3 是另一份21场名单，无split字段；原件与解析全部缺失。dl_v3.py描述其为新留出，但脚本存在不代表下载完成。本清单不下载、不替换本轮21场、不宣称v3内容不重叠。

## 完整ID

- train：hltv106860, hltv106867, hltv106887, hltv106890, hltv106891, hltv106916, hltv106924, hltv106925, hltv106930, hltv106948, hltv106990, hltv107009, hltv107018, hltv107044, hltv107115, hltv107116, hltv107117, hltv107133, hltv107137, hltv107138
- validation：hltv107140, hltv107149, hltv107153, hltv107157, hltv107158, hltv107159, hltv107160, hltv107175, hltv107195, hltv107215
- 本轮冻结后确认（历史holdout-v2）：hltv106176, hltv106422, hltv106440, hltv106441, hltv106521, hltv106559, hltv106585, hltv106613, hltv106620, hltv106646, hltv106649, hltv106674, hltv106694, hltv106724, hltv106741, hltv106791, hltv106808, hltv106812, hltv106819, hltv106844, hltv106856
- unavailable holdout-v3：hltv106078, hltv106116, hltv106119, hltv106242, hltv106326, hltv106339, hltv106383, hltv106415, hltv106451, hltv106497, hltv106517, hltv106630, hltv106735, hltv106760, hltv106787, hltv106800, hltv106961, hltv107037, hltv107055, hltv107100, hltv107207

## 重叠与来源核验

- historical_holdout_v2 / train：ID重叠 []，match_id重叠 []，原件SHA重叠 []；内容状态 verified_all_present。队伍名称重叠：Astralis, B8, FUT, FaZe, Inner Circle, MIBR。
- historical_holdout_v2 / validation：ID重叠 []，match_id重叠 []，原件SHA重叠 []；内容状态 verified_all_present。队伍名称重叠：B8, G2。
- train / validation：ID重叠 []，match_id重叠 []，原件SHA重叠 []；内容状态 verified_all_present。队伍名称重叠：Aurora, B8, FURIA, Falcons, MOUZ, Natus Vincere, Spirit。

当前 Liquid–NRG 原件SHA：`d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`。与已存在51场raw SHA重复：[]；名单同文件名：[]。Liquid仍为已多次使用的开发场，不计入本轮21场。

parse_meta 的地图均按实值记录。已有51场 nominal tick_rate64 来自明确anchor配置，tick_stride32仅为采样步长；不等于32 tick比赛。原parse_meta未保存原dem SHA，当前关联证据是声明路径、现存原件SHA与解析文件SHA；不能追认原解析字节为已密码学验真。

队伍、赛事与选手相关性：SHA及match_id不重复不保证统计独立；精确队名重叠已列，别名与阵容重叠未另外识别。

## 来源指纹与完整机器清单

完整每场原件路径、SHA、解析文件SHA、历史目录、缺口及跨集合核验见 `continuous-validation-cohort-v1.json`。

- hf-selection-v2.json：`/Volumes/ORICO/Projects/agentob-corpus/hf-selection-v2.json`；SHA256 `d12c0c7d66cbe47328086b8eabb4695f51c408a65ebe15fac93a65daac02ebc3`。
- hf-holdout-v2.json：`/Volumes/ORICO/Projects/agentob-corpus/hf-holdout-v2.json`；SHA256 `84e86f2c886bb8200d59a40192a8d671be6accc8977b8fd12c25e6ab2faf249b`。
- hf-holdout-v3.json：`/Volumes/ORICO/Projects/agentob-corpus/hf-holdout-v3.json`；SHA256 `3ee18f32fd8fcf3f828300453a7c93a3b1602a22a51413e1fbae86b6c3cf8369`。
- hf-devadd-v3.json：`/Volumes/ORICO/Projects/agentob-corpus/hf-devadd-v3.json`；SHA256 `6ad1268bb1abf625fd0654bd81eae6ca8ed17185b4bc09397e58ec0b1c4e24aa`。
- frozen_ranking_manifest：`/Volumes/ORICO/Projects/agentob/data/derived/algorithm-inputs-v0/frozen-ranking/manifest.json`；SHA256 `df4c6c4148e4c907e88317f19fea979f29ec4e0dceb4f31512d17c3732b8c41c`。

核验回读通过：51场listed bytes／地图Mirage／nominal64／声明源路径，20训练场冻结指纹，21历史规则实验目录与三组内容不重复全部核实。冻结模型 SHA256：`b57ef56ddfd37bf00b5d8d40cefcfee23264c3bd7097000faa08bbb3570e4064`。本轮未新增目录；每场来源清单已嵌入JSON。
