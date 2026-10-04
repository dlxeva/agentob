# 冻结模型 miss 逐时点诊断 v1

当前单场 146 个事件：Rule 与模型各 miss 37；共同 miss 36。模型 predict 新增 2、丢失 0，净变化 2。

Single frozen demo; retrospective participant-membership diagnosis, not visible action, generalized improvement, human acceptance, or D completion. Future event identity/state selects cases only; every decision feature and known-death overlay is at or before that decision tick. No policy changes.

每条记录来自冻结日志，使用真实 ordinary_choice 检查当前事件绑定，未重新评分。GBDT 值只排序，guard 的 margin 使用原事件启发式分数。死亡原事件 <=T 覆盖稀疏存活快照；同 tick 不推断子 tick 顺序。

搜索窗为 [death−384, death)，动作窗为 [event_start, death)，死亡当刻单列。carry-in 只取窗开始前的同回合镜头，不把之前的候选延长至窗内。下面计数可重叠，只表示机制出现；候选支持、存活/feature/menu资格、保护许可、最终镜头和真实可见性是不同层。

|标记（事件数）|6秒死亡前搜索|实际动作窗|死亡当刻|
|---|---:|---:|---:|
|menu_seen|37|25|37|
|ordinary_support_seen|32|22|10|
|qualified_before_protection_seen|33|23|10|
|qualified_unprotected_seen|3|0|1|
|qualified_protected_same_tick_seen|32|23|9|
|ordinary_supported_protected_same_tick_seen|31|22|9|
|learned_selected_participant_seen|0|0|1|
|proposal_participant_seen|32|24|14|
|desired_participant_seen|4|2|1|
|final_participant_seen|0|0|0|
|desired_participant_guard_blocked_seen|4|2|1|
|missing_or_nonfinite_feature_seen|0|0|5|
|unknown_menu_seen|0|0|0|
|known_dead_participant_seen|0|0|37|

## 三个具体诊断问题

- 参与者的排序落后仍是可定位的机制：6秒死亡前只有 3 例出现未保护资格（liquid-vs-nrg-m2-mirage:21977:Grim, liquid-vs-nrg-m2-mirage:22478:JT, liquid-vs-nrg-m2-mirage:167866:JT），均未被 learned_selected 选中；这些时刻都在实际动作开始前。32例普通支持不能当作同数量可替换：实际动作窗普通支持 22 例，未保护资格 0 例，死亡行另列支持 10 例。
- 实际动作窗的同tick保护覆盖：23 例具备存活/feature/menu与普通绑定或原Rule目标资格时受保护，保护点原unit计数为 {'local_anchor': 11, 'engagement_lock': 43, 'approaching_contact': 24}（按时点、非独立事件）。其中普通事件支持 22 例。需要核对被保护故事的当刻表达证据；未来击杀标签不能证明保护错误，也不能直接放开P0。
- 已选desired仍被guard挡住：6秒窗 4 例，动作窗 2 例（liquid-vs-nrg-m2-mirage:122781:Jorko, liquid-vs-nrg-m2-mirage:167866:JT），记录的阻断为SWITCH_COST/MIN_DWELL/SOFT_BLOCKED_P0；动作窗示例当前启发式分数均0.75，而desired约0.26—0.39。GBDT只负责排序，没有进入这个guard分差；仅改排名不会消除这层阻断。

## 一个隔离诊断建议

优先建议保护窗口诊断，唯一因素聚焦 engagement_lock 最后接触证据年龄/剩余保护寿命：在冻结同历史的受保护时点核对 <=T 原始接触事件与当前候选证据，区分仍在续接的原故事与证据已陈旧的延续；保留其余P0、menu、guard与全部历史，不切镜头、不直接缩短保护、不用未来y选目标。当前被保护故事合理性保持unknown，43个engagement_lock时点也不是43个独立事件。low-margin abstain适合后续隔离检验额外切镜，当前动作窗未保护资格为0，尚无它能改善这些miss的证据。本报告仅提出建议，未执行这项诊断或policy实验。

## miss 身份与 predict 变动

Rule 独有 miss：liquid-vs-nrg-m2-mirage:121122:Grim
模型独有 miss：liquid-vs-nrg-m2-mirage:150030:Sonic
predict 新增：liquid-vs-nrg-m2-mirage:75451:Sonic, liquid-vs-nrg-m2-mirage:149915:JT
predict 丢失：

## 37 例索引

播放器源码支持 `?tick=&round=`，以下链接在本地产物已由源码核对；未做浏览器打开验证。播放器不支持 hash 定位。JSON 保留完整逐点 ranking/features、两臂日志行号、候选与保护/guard 证据。

|事件|回合|动作窗|6秒支持/未保护资格|动作支持/未保护资格|到播放器|
|---|---:|---|---|---|---|
|liquid-vs-nrg-m2-mirage:3628:NAF|1|[3618,3628)|True/False|False/False|[tick 3628](http://127.0.0.1:8796/player/director.html?tick=3628&round=1)|
|liquid-vs-nrg-m2-mirage:3693:jeorge|1|[3599,3693)|True/False|True/False|[tick 3693](http://127.0.0.1:8796/player/director.html?tick=3693&round=1)|
|liquid-vs-nrg-m2-mirage:4486:hallzerk|1|[4486,4486)|True/False|False/False|[tick 4486](http://127.0.0.1:8796/player/director.html?tick=4486&round=1)|
|liquid-vs-nrg-m2-mirage:10879:hallzerk|2|[10873,10879)|True/False|False/False|[tick 10879](http://127.0.0.1:8796/player/director.html?tick=10879&round=2)|
|liquid-vs-nrg-m2-mirage:11121:EliGE|2|[10991,11121)|True/False|True/False|[tick 11121](http://127.0.0.1:8796/player/director.html?tick=11121&round=2)|
|liquid-vs-nrg-m2-mirage:11125:Sonic|2|[10991,11125)|True/False|True/False|[tick 11125](http://127.0.0.1:8796/player/director.html?tick=11125&round=2)|
|liquid-vs-nrg-m2-mirage:17615:nitr0|3|[17425,17615)|True/False|True/False|[tick 17615](http://127.0.0.1:8796/player/director.html?tick=17615&round=3)|
|liquid-vs-nrg-m2-mirage:17630:EliGE|3|[17615,17630)|True/False|True/False|[tick 17630](http://127.0.0.1:8796/player/director.html?tick=17630&round=3)|
|liquid-vs-nrg-m2-mirage:17739:Jorko|3|[17688,17739)|True/False|True/False|[tick 17739](http://127.0.0.1:8796/player/director.html?tick=17739&round=3)|
|liquid-vs-nrg-m2-mirage:17957:jeorge|3|[17799,17957)|True/False|True/False|[tick 17957](http://127.0.0.1:8796/player/director.html?tick=17957&round=3)|
|liquid-vs-nrg-m2-mirage:21977:Grim|4|[21974,21977)|True/True|False/False|[tick 21977](http://127.0.0.1:8796/player/director.html?tick=21977&round=4)|
|liquid-vs-nrg-m2-mirage:22189:EliGE|4|[22006,22189)|True/False|True/False|[tick 22189](http://127.0.0.1:8796/player/director.html?tick=22189&round=4)|
|liquid-vs-nrg-m2-mirage:22478:JT|4|[22291,22478)|True/True|True/False|[tick 22478](http://127.0.0.1:8796/player/director.html?tick=22478&round=4)|
|liquid-vs-nrg-m2-mirage:25904:EliGE|5|[25786,25904)|True/False|True/False|[tick 25904](http://127.0.0.1:8796/player/director.html?tick=25904&round=5)|
|liquid-vs-nrg-m2-mirage:30536:malbsMd|5|[30455,30536)|True/False|True/False|[tick 30536](http://127.0.0.1:8796/player/director.html?tick=30536&round=5)|
|liquid-vs-nrg-m2-mirage:36107:hallzerk|6|[36035,36107)|True/False|True/False|[tick 36107](http://127.0.0.1:8796/player/director.html?tick=36107&round=6)|
|liquid-vs-nrg-m2-mirage:44264:EliGE|7|[44100,44264)|True/False|True/False|[tick 44264](http://127.0.0.1:8796/player/director.html?tick=44264&round=7)|
|liquid-vs-nrg-m2-mirage:44339:jeorge|7|[44230,44339)|True/False|True/False|[tick 44339](http://127.0.0.1:8796/player/director.html?tick=44339&round=7)|
|liquid-vs-nrg-m2-mirage:46602:JT|7|[46571,46602)|False/False|False/False|[tick 46602](http://127.0.0.1:8796/player/director.html?tick=46602&round=7)|
|liquid-vs-nrg-m2-mirage:59954:Sonic|9|[59948,59954)|True/False|False/False|[tick 59954](http://127.0.0.1:8796/player/director.html?tick=59954&round=9)|
|liquid-vs-nrg-m2-mirage:61215:hallzerk|9|[61176,61215)|True/False|True/False|[tick 61215](http://127.0.0.1:8796/player/director.html?tick=61215&round=9)|
|liquid-vs-nrg-m2-mirage:105959:JT|13|[105866,105959)|True/False|True/False|[tick 105959](http://127.0.0.1:8796/player/director.html?tick=105959&round=13)|
|liquid-vs-nrg-m2-mirage:106182:Grim|13|[106028,106182)|True/False|True/False|[tick 106182](http://127.0.0.1:8796/player/director.html?tick=106182&round=13)|
|liquid-vs-nrg-m2-mirage:117327:nitr0|15|[117316,117327)|True/False|False/False|[tick 117327](http://127.0.0.1:8796/player/director.html?tick=117327&round=15)|
|liquid-vs-nrg-m2-mirage:122762:hallzerk|16|[122611,122762)|True/False|True/False|[tick 122762](http://127.0.0.1:8796/player/director.html?tick=122762&round=16)|
|liquid-vs-nrg-m2-mirage:122781:Jorko|16|[122611,122781)|False/False|False/False|[tick 122781](http://127.0.0.1:8796/player/director.html?tick=122781&round=16)|
|liquid-vs-nrg-m2-mirage:134141:malbsMd|18|[134122,134141)|True/False|False/False|[tick 134141](http://127.0.0.1:8796/player/director.html?tick=134141&round=18)|
|liquid-vs-nrg-m2-mirage:136358:Jorko|18|[136358,136358)|True/False|False/False|[tick 136358](http://127.0.0.1:8796/player/director.html?tick=136358&round=18)|
|liquid-vs-nrg-m2-mirage:146928:NAF|19|[146898,146928)|False/False|False/False|[tick 146928](http://127.0.0.1:8796/player/director.html?tick=146928&round=19)|
|liquid-vs-nrg-m2-mirage:150030:Sonic|20|[150025,150030)|True/False|False/False|[tick 150030](http://127.0.0.1:8796/player/director.html?tick=150030&round=20)|
|liquid-vs-nrg-m2-mirage:152321:Grim|20|[152321,152321)|False/False|False/False|[tick 152321](http://127.0.0.1:8796/player/director.html?tick=152321&round=20)|
|liquid-vs-nrg-m2-mirage:158963:nitr0|21|[158872,158963)|True/False|True/False|[tick 158963](http://127.0.0.1:8796/player/director.html?tick=158963&round=21)|
|liquid-vs-nrg-m2-mirage:159568:JT|21|[159545,159568)|True/False|True/False|[tick 159568](http://127.0.0.1:8796/player/director.html?tick=159568&round=21)|
|liquid-vs-nrg-m2-mirage:159599:hallzerk|21|[159525,159599)|True/False|True/False|[tick 159599](http://127.0.0.1:8796/player/director.html?tick=159599&round=21)|
|liquid-vs-nrg-m2-mirage:166247:EliGE|22|[166247,166247)|False/False|False/False|[tick 166247](http://127.0.0.1:8796/player/director.html?tick=166247&round=22)|
|liquid-vs-nrg-m2-mirage:167866:JT|22|[167768,167866)|True/True|True/False|[tick 167866](http://127.0.0.1:8796/player/director.html?tick=167866&round=22)|
|liquid-vs-nrg-m2-mirage:173514:Sonic|23|[173514,173514)|True/False|False/False|[tick 173514](http://127.0.0.1:8796/player/director.html?tick=173514&round=23)|

## 来源

所有实际读取输入、精确候选逻辑与冻结模型内容均检查 SHA256/bytes，运行末再次检查未发生漂移。训练/validation/holdout 数据未读取，模型只校验文件指纹，没有加载或推理。

|文件|bytes|SHA256|
|---|---:|---|
|/Volumes/ORICO/Projects/agentob/data/derived/continuous-frozen-policy-v3-p0-engine/manifest.json|10966|224d125a747a1811d74a5473622ad31dc71afcd7feea2fa0a2a406b45fe3e4d0|
|/Volumes/ORICO/Projects/agentob/data/derived/player-comparison-v0/comparison.json|4541071|142bcce9f57f023b8284df3111de97d67e7970dbb8bca273ffb2074c7184ee6b|
|/Volumes/ORICO/Projects/agentob/data/derived/continuous-frozen-policy-v3-p0-engine-eval/summary.json|14736|6966b4ed9a6c104f34cf4731fa64a2500cc1c6774981b443f4ed00a2b5be514e|
|/Volumes/ORICO/Projects/agentob/data/derived/continuous-frozen-policy-v3-p0-engine-eval/events.csv|183256|c2162f45e6542cf912cc053be28f599bc0b062c4ebb79d20b74e88d73c131c77|
|/Volumes/ORICO/Projects/agentob/tools/visual-eval/replay_frozen_policy.py|20571|526158929efb58ddc5d0680762a7ad96e2f71fe9076b10ea81406ae320b3d61a|
|/Volumes/ORICO/Projects/agentob/src/agentob/engines/frozen_value.py|12314|01fa86f6ba7b7724f897e51b88d10f117b2a0601922da092e035635529b70518|
|/Volumes/ORICO/Projects/agentob/src/agentob/engines/rule_baseline.py|16566|a715c56785f09a91ee1fdf0a6993e17b9db789eda10151f6f0b165bada7dab50|
|/Volumes/ORICO/Projects/agentob/src/agentob/candidates.py|54100|1641d1f43d4618b231447886dfd607165c5610122e0e830b4fd644de6272722e|
|/Volumes/ORICO/Projects/agentob/src/agentob/state_builder.py|19749|c05c7a9bbb085c0c76704c50b01bdba9cd10b11e5f8ea923df65c9f51eaea067|
|/Volumes/ORICO/Projects/agentob/src/agentob/r1_compare.py|39888|2e92f6e950e169a8a25f59a432d27f60133946979191ba173968fdc348993fae|
|/Volumes/ORICO/Projects/agentob/tools/tree-b-attribution/ab_runner.py|7400|009a6457c50d6889f998cc3b7deb04227f78cb27fee9b609322d7a9d8cc4acb6|
|/Volumes/ORICO/Projects/agentob/tools/judge/event_window.py|9054|a719e8ccf45f8c82bed5c880bdebec03f2d38c423675ebca153bbcf26cdfb811|
|/Volumes/ORICO/Projects/agentob/tools/visual-eval/evaluate_frozen_policy.py|13535|5cffe31a92125bc3109ac357c0700cee7b81e6c88719a0702c52c58fcaf6595b|
|/Volumes/ORICO/Projects/agentob/data/derived/algorithm-inputs-v0/frozen-ranking/manifest.json|59087|df4c6c4148e4c907e88317f19fea979f29ec4e0dceb4f31512d17c3732b8c41c|
|/Volumes/ORICO/Projects/agentob/data/demos/liquid-vs-nrg-m2-mirage.dem|316605633|d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f|
|/Volumes/ORICO/Projects/agentob/data/derived/liquid-vs-nrg-m2-mirage/parse_meta.json|1189|8997272f2024930605b3bd78ef53f68a639b50148e3f075614abe2af8f420409|
|/Volumes/ORICO/Projects/agentob/data/derived/algorithm-inputs-v0/rule/manifest.json|7785|68ef676e8cc51473edd3f6f6cad4058eadfe09e7e3a1c4739bbb7cf502a2f16f|
|/Volumes/ORICO/Projects/agentob/src/agentob/models.py|3684|da03bde3d877ac3f58df33be60679f37fa21f2a01735f0548179b1fe4ce0286c|
|/Volumes/ORICO/Projects/agentob/data/derived/continuous-frozen-policy-v3-p0-engine/decisions_own_menu_guarded.jsonl|38665330|80f54b195fa6e95a3ae1099b16359d42ce442236943bfd3b4dd133c46a0bfa66|
|/Volumes/ORICO/Projects/agentob/data/derived/continuous-frozen-policy-v3-p0-engine/decisions_rule_liveness_control.jsonl|30608505|3dbb788d2ff63c77baa24f5338233643c34d597c014b5f1de3bdc91570c9aada|
|/Volumes/ORICO/Projects/agentob/data/derived/algorithm-inputs-v0/frozen-ranking/predictions.jsonl|6475755|8b38bcad3f5b86b2a3afb6698226ad86ff0d3b1c8ea182f0504ecbfb78d46996|
|/Volumes/ORICO/Projects/agentob/data/derived/algorithm-inputs-v0/frozen-ranking/features.parquet|969914|cb056e3dc077080bcf86d9c8f177b4db026a92685c1b874e6bdc7d7a42cf3836|
|/Volumes/ORICO/Projects/agentob/data/derived/algorithm-inputs-v0/frozen-ranking/model.joblib|109106|b57ef56ddfd37bf00b5d8d40cefcfee23264c3bd7097000faa08bbb3570e4064|
|/Volumes/ORICO/Projects/agentob/data/derived/liquid-vs-nrg-m2-mirage/ticks.parquet|1849608|24f420baef3d62ac3c7afde3fea8f36265936825da4a1a45ac729d5bee6c9656|
|/Volumes/ORICO/Projects/agentob/data/derived/liquid-vs-nrg-m2-mirage/events.parquet|44286|c1b42843bfe74b5c0277393313d44716de406255b6d910e6ee3e023149bf9afd|
|/Volumes/ORICO/Projects/agentob/player/director.template.html|21266|473fe340b3fda3827ebccc6d550edb34c5f758e1211b855eecb5e96b5278c09e|
|/Volumes/ORICO/Projects/agentob/tools/visual-eval/diagnose_policy_losses.py|48323|100c8a7717e685d0951a97791165d81d982e01288f6962e224fbf80bf1b4c2e7|
