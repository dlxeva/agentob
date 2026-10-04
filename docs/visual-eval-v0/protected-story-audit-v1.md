# engagement_lock 保护故事影子审计 v1

保持现有策略不改：全部唯一时点仍满足原engagement_lock条件，未发现可验证过期缺陷。128 tick名义寿命由原始接触事件滚动更新，当前候选valid_until并不延长它。未来击杀和普通参与者候选都不能证明被保护故事不合理；画面表达仍unknown。

只审计已冻结的engagement_lock时点，不切镜头、不重放完整引擎、不训练、不改策略。未来事件身份仅用于定位这批诊断记录；支持证据、存活与几何仅使用<=T输入。同tick原事件按现有输入合同纳入，不推断子tick顺序。符合规则不代表画面表达正确，另一条故事的视觉合理性保持unknown。

43条case×时点对应 40 个唯一决策tick、16 个未来事件定位标签、13 段描述性连续lock记录。这些不是独立样本。

## 可验证结果

```json
{
  "case_point_occurrences": 43,
  "unique_decision_ticks": 40,
  "unique_case_ids": 16,
  "selected_descriptive_lock_episodes": 13,
  "classification_unique_ticks": {
    "normal_rule_hold": 40
  },
  "latest_support_mechanisms_unique_ticks": {
    "own_fire_with_near_enemy": 34,
    "taken_hurt_with_near_enemy": 4,
    "own_past_kill": 2
  },
  "cross_round_support_points": 0,
  "independent_samples": false
}
```

## 保护寿命的实际含义

源码没有持久lock_until。每次决策重新检查当前POV存活和128 tick以内的原始事件，端点含128。当前玩家过去完成的kill直接支持；weapon_fire或以当前玩家为受伤者的player_hurt需要当前存活近敌距离≤1200。hurt的attacker不能当成这条条件的player_id。

最后支持事件+128只给出条件性名义到期；当前POV死亡、切镜或fire/hurt近敌条件消失可提前结束，新原始事件可刷新。普通候选valid_until不刷新保护寿命。已有故事的started_tick只表示镜头延续，不能当最后接触时间。

当前候选、冻结普通竞争POV、排名和feature逐点保留在JSON/HTML；另一条故事是否更有画面表达仍unknown。未来kill没有参与保护判定。

## 唯一时点索引

|T / R|保护镜头|最后支持 / age|名义剩余tick|近敌3D距离|分类|
|---|---|---|---:|---:|---|
|[11000 / 2](http://127.0.0.1:8796/player/director.html?tick=11000&round=2)|NAF|own_fire_with_near_enemy @ 10930 / 70|58|348.86658110276363|normal_rule_hold|
|[11032 / 2](http://127.0.0.1:8796/player/director.html?tick=11032&round=2)|NAF|taken_hurt_with_near_enemy @ 11004 / 28|100|323.54172797701887|normal_rule_hold|
|[11051 / 2](http://127.0.0.1:8796/player/director.html?tick=11051&round=2)|NAF|taken_hurt_with_near_enemy @ 11004 / 47|81|289.85473212431793|normal_rule_hold|
|[11064 / 2](http://127.0.0.1:8796/player/director.html?tick=11064&round=2)|NAF|taken_hurt_with_near_enemy @ 11004 / 60|68|248.66149838724337|normal_rule_hold|
|[11096 / 2](http://127.0.0.1:8796/player/director.html?tick=11096&round=2)|NAF|own_fire_with_near_enemy @ 11082 / 14|114|197.42753414324602|normal_rule_hold|
|[11121 / 2](http://127.0.0.1:8796/player/director.html?tick=11121&round=2)|NAF|own_fire_with_near_enemy @ 11082 / 39|89|181.54130710688847|normal_rule_hold|
|[17544 / 3](http://127.0.0.1:8796/player/director.html?tick=17544&round=3)|Grim|own_fire_with_near_enemy @ 17539 / 5|123|744.2167589354656|normal_rule_hold|
|[17576 / 3](http://127.0.0.1:8796/player/director.html?tick=17576&round=3)|Grim|own_fire_with_near_enemy @ 17573 / 3|125|769.7799308198217|normal_rule_hold|
|[17608 / 3](http://127.0.0.1:8796/player/director.html?tick=17608&round=3)|Grim|own_fire_with_near_enemy @ 17604 / 4|124|758.1103014237264|normal_rule_hold|
|[17615 / 3](http://127.0.0.1:8796/player/director.html?tick=17615&round=3)|Grim|own_fire_with_near_enemy @ 17610 / 5|123|758.1103014237264|normal_rule_hold|
|[17616 / 3](http://127.0.0.1:8796/player/director.html?tick=17616&round=3)|Grim|own_fire_with_near_enemy @ 17616 / 0|128|756.9177451724021|normal_rule_hold|
|[17704 / 3](http://127.0.0.1:8796/player/director.html?tick=17704&round=3)|Grim|own_fire_with_near_enemy @ 17639 / 65|63|591.4739663271575|normal_rule_hold|
|[17736 / 3](http://127.0.0.1:8796/player/director.html?tick=17736&round=3)|Grim|own_fire_with_near_enemy @ 17639 / 97|31|563.2670032256767|normal_rule_hold|
|[17864 / 3](http://127.0.0.1:8796/player/director.html?tick=17864&round=3)|JT|own_fire_with_near_enemy @ 17862 / 2|126|220.34592405644392|normal_rule_hold|
|[17896 / 3](http://127.0.0.1:8796/player/director.html?tick=17896&round=3)|JT|own_fire_with_near_enemy @ 17894 / 2|126|216.42095084107004|normal_rule_hold|
|[17928 / 3](http://127.0.0.1:8796/player/director.html?tick=17928&round=3)|JT|own_fire_with_near_enemy @ 17927 / 1|127|153.87959245046466|normal_rule_hold|
|[17936 / 3](http://127.0.0.1:8796/player/director.html?tick=17936&round=3)|JT|own_fire_with_near_enemy @ 17936 / 0|128|592.4061892805217|normal_rule_hold|
|[22440 / 4](http://127.0.0.1:8796/player/director.html?tick=22440&round=4)|hallzerk|own_past_kill @ 22440 / 0|128|2019.7088041022491|normal_rule_hold|
|[22456 / 4](http://127.0.0.1:8796/player/director.html?tick=22456&round=4)|hallzerk|own_past_kill @ 22440 / 16|112|2002.756989809184|normal_rule_hold|
|[25800 / 5](http://127.0.0.1:8796/player/director.html?tick=25800&round=5)|malbsMd|own_fire_with_near_enemy @ 25693 / 107|21|1064.1405015209043|normal_rule_hold|
|[25837 / 5](http://127.0.0.1:8796/player/director.html?tick=25837&round=5)|jeorge|own_fire_with_near_enemy @ 25791 / 46|82|544.139709553554|normal_rule_hold|
|[25864 / 5](http://127.0.0.1:8796/player/director.html?tick=25864&round=5)|jeorge|own_fire_with_near_enemy @ 25791 / 73|55|443.0081627757051|normal_rule_hold|
|[25896 / 5](http://127.0.0.1:8796/player/director.html?tick=25896&round=5)|jeorge|own_fire_with_near_enemy @ 25791 / 105|23|406.8989572047322|normal_rule_hold|
|[30504 / 5](http://127.0.0.1:8796/player/director.html?tick=30504&round=5)|nitr0|own_fire_with_near_enemy @ 30491 / 13|115|560.1150681152961|normal_rule_hold|
|[44104 / 7](http://127.0.0.1:8796/player/director.html?tick=44104&round=7)|JT|own_fire_with_near_enemy @ 43976 / 128|0|385.6625251001255|normal_rule_hold|
|[44328 / 7](http://127.0.0.1:8796/player/director.html?tick=44328&round=7)|NAF|own_fire_with_near_enemy @ 44328 / 0|128|365.7332389433368|normal_rule_hold|
|[61192 / 9](http://127.0.0.1:8796/player/director.html?tick=61192&round=9)|NAF|taken_hurt_with_near_enemy @ 61192 / 0|128|498.2802725555486|normal_rule_hold|
|[61201 / 9](http://127.0.0.1:8796/player/director.html?tick=61201&round=9)|NAF|own_fire_with_near_enemy @ 61201 / 0|128|1035.6883340845427|normal_rule_hold|
|[105880 / 13](http://127.0.0.1:8796/player/director.html?tick=105880&round=13)|malbsMd|own_fire_with_near_enemy @ 105875 / 5|123|211.04845832620987|normal_rule_hold|
|[105912 / 13](http://127.0.0.1:8796/player/director.html?tick=105912&round=13)|malbsMd|own_fire_with_near_enemy @ 105875 / 37|91|204.00878749344375|normal_rule_hold|
|[105944 / 13](http://127.0.0.1:8796/player/director.html?tick=105944&round=13)|malbsMd|own_fire_with_near_enemy @ 105875 / 69|59|253.51299427527402|normal_rule_hold|
|[106040 / 13](http://127.0.0.1:8796/player/director.html?tick=106040&round=13)|malbsMd|own_fire_with_near_enemy @ 106025 / 15|113|364.3292931199095|normal_rule_hold|
|[106072 / 13](http://127.0.0.1:8796/player/director.html?tick=106072&round=13)|malbsMd|own_fire_with_near_enemy @ 106048 / 24|104|333.25491119620074|normal_rule_hold|
|[106104 / 13](http://127.0.0.1:8796/player/director.html?tick=106104&round=13)|malbsMd|own_fire_with_near_enemy @ 106048 / 56|72|255.89924397184092|normal_rule_hold|
|[106136 / 13](http://127.0.0.1:8796/player/director.html?tick=106136&round=13)|malbsMd|own_fire_with_near_enemy @ 106048 / 88|40|310.68582085956456|normal_rule_hold|
|[106168 / 13](http://127.0.0.1:8796/player/director.html?tick=106168&round=13)|malbsMd|own_fire_with_near_enemy @ 106048 / 120|8|286.1084596870661|normal_rule_hold|
|[122712 / 16](http://127.0.0.1:8796/player/director.html?tick=122712&round=16)|nitr0|own_fire_with_near_enemy @ 122707 / 5|123|733.182610106082|normal_rule_hold|
|[122744 / 16](http://127.0.0.1:8796/player/director.html?tick=122744&round=16)|nitr0|own_fire_with_near_enemy @ 122707 / 37|91|699.7305827116998|normal_rule_hold|
|[158888 / 21](http://127.0.0.1:8796/player/director.html?tick=158888&round=21)|EliGE|own_fire_with_near_enemy @ 158887 / 1|127|120.67848204972071|normal_rule_hold|
|[158920 / 21](http://127.0.0.1:8796/player/director.html?tick=158920&round=21)|EliGE|own_fire_with_near_enemy @ 158919 / 1|127|129.25204547722163|normal_rule_hold|

## 来源

所有实际读取输入与精确predicate/StateBuilder源码均检查SHA256/bytes，并在结束时复查。原诊断JSON以其manifest校验；原诊断中的其他UI来源不属于本次读取或执行范围。

|文件|bytes|SHA256|
|---|---:|---|
|/Volumes/ORICO/Projects/agentob/data/derived/policy-loss-diagnosis-v1/manifest.json|7490|9a2816308c6d9761af6b00750b31b149bb8262a44abdad2dcd1c1f1c3f50746f|
|/Volumes/ORICO/Projects/agentob/data/derived/continuous-frozen-policy-v3-p0-engine/manifest.json|10966|224d125a747a1811d74a5473622ad31dc71afcd7feea2fa0a2a406b45fe3e4d0|
|/Volumes/ORICO/Projects/agentob/tools/visual-eval/audit_protected_story.py|27383|585a1ef62b21beed7338428c5d196ec4a6276c8bceb9f46d33277f641bf77082|
|/Volumes/ORICO/Projects/agentob/tools/visual-eval/diagnose_policy_losses.py|48323|100c8a7717e685d0951a97791165d81d982e01288f6962e224fbf80bf1b4c2e7|
|/Volumes/ORICO/Projects/agentob/data/derived/policy-loss-diagnosis-v1/diagnosis.json|26810575|09254ed2dcce1435443c5e78e7c061fa72e6414896df6d6518ed69f00159c763|
|/Volumes/ORICO/Projects/agentob/tools/visual-eval/replay_frozen_policy.py|20571|526158929efb58ddc5d0680762a7ad96e2f71fe9076b10ea81406ae320b3d61a|
|/Volumes/ORICO/Projects/agentob/src/agentob/engines/frozen_value.py|12314|01fa86f6ba7b7724f897e51b88d10f117b2a0601922da092e035635529b70518|
|/Volumes/ORICO/Projects/agentob/src/agentob/engines/rule_baseline.py|16566|a715c56785f09a91ee1fdf0a6993e17b9db789eda10151f6f0b165bada7dab50|
|/Volumes/ORICO/Projects/agentob/src/agentob/candidates.py|54100|1641d1f43d4618b231447886dfd607165c5610122e0e830b4fd644de6272722e|
|/Volumes/ORICO/Projects/agentob/src/agentob/state_builder.py|19749|c05c7a9bbb085c0c76704c50b01bdba9cd10b11e5f8ea923df65c9f51eaea067|
|/Volumes/ORICO/Projects/agentob/src/agentob/r1_compare.py|39888|2e92f6e950e169a8a25f59a432d27f60133946979191ba173968fdc348993fae|
|/Volumes/ORICO/Projects/agentob/tools/tree-b-attribution/ab_runner.py|7400|009a6457c50d6889f998cc3b7deb04227f78cb27fee9b609322d7a9d8cc4acb6|
|/Volumes/ORICO/Projects/agentob/src/agentob/models.py|3684|da03bde3d877ac3f58df33be60679f37fa21f2a01735f0548179b1fe4ce0286c|
|/Volumes/ORICO/Projects/agentob/data/derived/liquid-vs-nrg-m2-mirage/ticks.parquet|1849608|24f420baef3d62ac3c7afde3fea8f36265936825da4a1a45ac729d5bee6c9656|
|/Volumes/ORICO/Projects/agentob/data/derived/liquid-vs-nrg-m2-mirage/events.parquet|44286|c1b42843bfe74b5c0277393313d44716de406255b6d910e6ee3e023149bf9afd|
|/Volumes/ORICO/Projects/agentob/data/derived/continuous-frozen-policy-v3-p0-engine/decisions_own_menu_guarded.jsonl|38665330|80f54b195fa6e95a3ae1099b16359d42ce442236943bfd3b4dd133c46a0bfa66|
|/Volumes/ORICO/Projects/agentob/data/derived/algorithm-inputs-v0/frozen-ranking/manifest.json|59087|df4c6c4148e4c907e88317f19fea979f29ec4e0dceb4f31512d17c3732b8c41c|
|/Volumes/ORICO/Projects/agentob/data/derived/liquid-vs-nrg-m2-mirage/parse_meta.json|1189|8997272f2024930605b3bd78ef53f68a639b50148e3f075614abe2af8f420409|
