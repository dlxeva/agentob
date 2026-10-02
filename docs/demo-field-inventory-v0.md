# .dem 字段清查 v0 —— 到底哪些数据能服务「理解这场比赛的世界」

样本：`g2-vs-sinners-m3-mirage.dem` · 采样 1172 tick × 10 人 = 11720 行 · step=128

> 复跑：`python tools/field-inventory/scan_fields.py <demo.dem> -o <out.json> --step 128`，
> 再 `python tools/field-inventory/make_report.py <out.json> -o docs/demo-field-inventory-v0.md`

## 0. 总账

| | |
|---|---|
| 游戏网络架构里的字段（`list_updated_fields()`） | **973** |
| **真实存在于本 demo** | **743** |
| 其中「有列但值恒定」= 无信息 | **367** |
| **真正带信息** | **376** |

### 两个必须分开的概念（实测教训）

1. **列存在 ≠ 有数据。** 近一半字段的列虽然在，但整场取值恒定，等于没有信息。
2. **裸名 vs 限定路径 vs 友好名，三种写法都能用，但不能混。**
   - `m_angEyeAngles` ❌ / `CCSPlayerPawn.m_angEyeAngles` ✅ / `yaw` ✅
   - **未命中的字段会被静默丢弃**，返回的 DataFrame 里直接没有那一列，**不报错**。

## 1. 分层总览

| 认知层 | 字段数 | 有值 | 说明 |
|---|---|---|---|
| **感知·可见性** | 10 | 7 | **对项目最关键的一层**：引擎自己算的可见性，可替代几何代理 `los_proxy`。 |
| **执行·枪法移动** | 45 | 30 | 射击/移动质量。本项目**从未使用**这一层。 |
| **输入·按键** | 12 | 8 | 玩家输入层（按键掩码、蹲跳、地面）。`buttons` 是瞬时按住状态，不是事件。 |
| **经济·装备** | 33 | 29 | 经济原始数值，比本项目自建的 pistol/full/force/eco 分类更准。 |
| **世界·回合** | 155 | 75 | 回合级世界状态（存活人数、连败、下包、比分、超时）。 |
| **物理·位置** | 100 | 62 | 位置/朝向/血量/武器 + 死亡瞬间几何。 |
| **身份·玩家** | 27 | 10 | steamid / 名字 / 段位 / 音乐盒等身份与账号信息。 |
| **其它·未分类** | 157 | 90 | 未归入上述层的字段，需人工判读。 |
| **渲染·装饰** | 204 | 65 | 纯客户端渲染/动画/装饰。**与因果判断无关**，是清单里最大的噪音来源。 |

## 感知·可见性

**对项目最关键的一层**：引擎自己算的可见性，可替代几何代理 `los_proxy`。

| 字段（短名） | 完整路径 | 非空 | 唯一值 | 样本 |
|---|---|---|---|---|
| `m_bSpottedByMask` | CCSPlayerPawn.m_bSpottedByMask | 100% | 数组 | [] |
| `m_qDeathEyeAngles` | CCSPlayerPawn.m_qDeathEyeAngles | 100% | 数组 | [0.0, -90.0, 0.0] / [-2.5625, 58.4375, 0.0] / [0.0, 0.0, 0.0] |
| `m_vLookTargetPosition` | CCSPlayerPawn.m_vLookTargetPosition | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_flFlashDuration` | CCSPlayerPawn.m_flFlashDuration | 100% | 116 | 0.0 |
| `m_flFlashMaxAlpha` | CCSPlayerPawn.m_flFlashMaxAlpha | 100% | 2 | 0.0 / 255.0 |
| `m_bSpotted` | CCSPlayerPawn.m_bSpotted | 100% | 2 | False |
| `m_vLookTargetPosition` | Weapon.m_vLookTargetPosition | 81% | 数组 | [0.0, 0.0, 0.0] |

## 执行·枪法移动

射击/移动质量。本项目**从未使用**这一层。

| 字段（短名） | 完整路径 | 非空 | 唯一值 | 样本 |
|---|---|---|---|---|
| `m_flNextAttack` | CCSPlayerPawn.CCSPlayer_WeaponServices.m_flNextAttack | 100% | 3537 | 730.3125 / 731.75 / 731.5458374023438 |
| `m_flFallVelocity` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flFallVelocity | 100% | 328 | 0.0 |
| `m_flStamina` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flStamina | 100% | 12 | 0.0 |
| `m_nLastLandedTick` | CCSPlayerPawn.CCSPlayer_MovementServices.m_nLastLandedTick | 100% | 932 | 82494 / 90792 / 0 |
| `m_flLastLandedFrac` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flLastLandedFrac | 100% | 49 | 0.7656250596046448 / 0.515625 / 0.0 |
| `m_flLastLandedVelocityX` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flLastLandedVelocityX | 100% | 867 | 0.015625 / 202.390625 / 0.0 |
| `m_flLastLandedVelocityY` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flLastLandedVelocityY | 100% | 867 | -134.515625 / 29.515625 / 0.0 |
| `m_flLastLandedVelocityZ` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flLastLandedVelocityZ | 100% | 718 | -281.921875 / -318.859375 / 0.0 |
| `m_nLastJumpTick` | CCSPlayerPawn.CCSPlayer_MovementServices.m_nLastJumpTick | 100% | 792 | 82402 / 90546 / 2047 |
| `m_flLastJumpFrac` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flLastJumpFrac | 100% | 64 | 0.2968750298023224 / 0.7812500596046448 / 0.0 |
| `m_flLastJumpVelocityZ` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flLastJumpVelocityZ | 100% | 58 | 298.8683776855469 / 0.0 |
| `m_flLastDuckTime` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flLastDuckTime | 100% | 1084 | 641.7099609375 / 722.991943359375 / 0.0 |
| `m_totalHitsOnServer` | CCSPlayerPawn.CCSPlayer_BulletServices.m_totalHitsOnServer | 100% | 9 | 0 |
| `m_iShotsFired` | CCSPlayerPawn.m_iShotsFired | 100% | 18 | 0 |
| `m_flVelocityModifier` | CCSPlayerPawn.m_flVelocityModifier | 100% | 170 | 1.0 |
| `m_bWaitForNoAttack` | CCSPlayerPawn.m_bWaitForNoAttack | 100% | 2 | False / True |
| `m_iClip1` | Weapon.m_iClip1 | 81% | 35 | 20.0 / 12.0 / 13.0 |
| `m_iWeaponGameplayAnimState` | Weapon.m_iWeaponGameplayAnimState | 81% | 15 | 11.0 / 1000.0 / 50.0 |
| `m_flWeaponGameplayAnimStateTimestamp` | Weapon.m_flWeaponGameplayAnimStateTimestamp | 81% | 4809 | 730.3125 / 730.75 / 730.8125 |
| `m_weaponMode` | Weapon.m_weaponMode | 81% | 2 | 0.0 / 1.0 |
| `m_fAccuracyPenalty` | Weapon.m_fAccuracyPenalty | 81% | 900 | 0.00559999980032444 / 0.004900000058114529 / 0.0 |
| `m_flRecoilIndex` | Weapon.m_flRecoilIndex | 81% | 135 | 0.0 |
| `m_bBurstMode` | Weapon.m_bBurstMode | 81% | 2 | False |
| `m_bInReload` | Weapon.m_bInReload | 81% | 2 | False |
| `m_bSilencerOn` | Weapon.m_bSilencerOn | 81% | 2 | False / True |
| `m_flTimeSilencerSwitchComplete` | Weapon.m_flTimeSilencerSwitchComplete | 81% | 657 | 0.0 / 772.421875 / 774.765625 |
| `m_nextPrevOwnerUseTime` | Weapon.m_nextPrevOwnerUseTime | 81% | 120 | 0.0 / 744.359375 / 748.96875 |
| `m_iIronSightMode` | Weapon.m_iIronSightMode | 81% | 2 | 0.0 / 2.0 |
| `m_pReserveAmmo` | Weapon.m_pReserveAmmo | 81% | 4 | 0.0 / 1.0 |
| `m_zoomLevel` | Weapon.m_zoomLevel | 38% | 3 | 0.0 |

## 输入·按键

玩家输入层（按键掩码、蹲跳、地面）。`buttons` 是瞬时按住状态，不是事件。

| 字段（短名） | 完整路径 | 非空 | 唯一值 | 样本 |
|---|---|---|---|---|
| `m_fFlags` | CCSPlayerPawn.m_fFlags | 100% | 8 | 65665 |
| `m_hGroundEntity` | CCSPlayerPawn.m_hGroundEntity | 100% | 8 | 16384 |
| `m_bDuckOverride` | CCSPlayerPawn.CCSPlayer_MovementServices.m_bDuckOverride | 100% | 2 | False |
| `m_bDesiresDuck` | CCSPlayerPawn.CCSPlayer_MovementServices.m_bDesiresDuck | 100% | 2 | False |
| `m_nButtonDownMaskPrev` | CCSPlayerPawn.CCSPlayer_MovementServices.m_nButtonDownMaskPrev | 100% | 147 | 0 / 8 / 8589934592 |
| `m_bJumpApexPending` | CCSPlayerPawn.CCSPlayer_MovementServices.m_bJumpApexPending | 100% | 2 | False |
| `m_bDucked` | CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucked | 100% | 2 | False |
| `m_bDucking` | CCSPlayerPawn.CCSPlayer_MovementServices.m_bDucking | 100% | 2 | False |

## 经济·装备

经济原始数值，比本项目自建的 pistol/full/force/eco 分类更准。

| 字段（短名） | 完整路径 | 非空 | 唯一值 | 样本 |
|---|---|---|---|---|
| `m_iAccount` | CCSPlayerController.CCSPlayerController_InGameMoneyServices.m_iAccount | 100% | 178 | 800 / 150 / 500 |
| `m_iStartAccount` | CCSPlayerController.CCSPlayerController_InGameMoneyServices.m_iStartAccount | 100% | 96 | 800 |
| `m_iTotalCashSpent` | CCSPlayerController.CCSPlayerController_InGameMoneyServices.m_iTotalCashSpent | 100% | 276 | 0 / 650 / 300 |
| `m_iCashSpentThisRound` | CCSPlayerController.CCSPlayerController_InGameMoneyServices.m_iCashSpentThisRound | 100% | 83 | 0 / 650 / 300 |
| `m_iLiveTime` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iLiveTime | 100% | 161 | 0 |
| `m_iObjective` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iObjective | 100% | 4 | 0 |
| `m_iUtilityDamage` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iUtilityDamage | 100% | 20 | 0 |
| `m_iEnemiesFlashed` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iEnemiesFlashed | 100% | 16 | 0 |
| `m_iEquipmentValue` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iEquipmentValue | 100% | 166 | 0 |
| `m_iKillReward` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iKillReward | 100% | 27 | 0 |
| `m_iCashEarned` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iCashEarned | 100% | 293 | 0 / 200 |
| `m_iLiveTime` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iLiveTime | 100% | 59 | 0 |
| `m_iObjective` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iObjective | 100% | 2 | 0 |
| `m_iUtilityDamage` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iUtilityDamage | 100% | 15 | 0 |
| `m_iEnemiesFlashed` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iEnemiesFlashed | 100% | 6 | 0 |
| `m_iEquipmentValue` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iEquipmentValue | 100% | 63 | 0 |
| `m_iMoneySaved` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iMoneySaved | 100% | 67 | 0 |
| `m_iKillReward` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iKillReward | 100% | 6 | 0 |
| `m_iCashEarned` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iCashEarned | 100% | 126 | 0 / 200 |
| `m_iPawnArmor` | CCSPlayerController.m_iPawnArmor | 100% | 35 | 0 / 100 |
| `m_bPawnHasHelmet` | CCSPlayerController.m_bPawnHasHelmet | 100% | 2 | False |
| `m_bHasHelmet` | CCSPlayerPawn.CCSPlayer_ItemServices.m_bHasHelmet | 100% | 2 | False |
| `m_iAccountID` | CCSPlayerPawn.m_iAccountID | 100% | 10 | 389955370 / 92860917 / 107737265 |
| `m_unCurrentEquipmentValue` | CCSPlayerPawn.m_unCurrentEquipmentValue | 100% | 103 | 200 / 850 / 300 |
| `m_unRoundStartEquipmentValue` | CCSPlayerPawn.m_unRoundStartEquipmentValue | 100% | 31 | 200 |
| `m_unFreezetimeEndEquipmentValue` | CCSPlayerPawn.m_unFreezetimeEndEquipmentValue | 100% | 67 | 0 / 200 |
| `m_nPrevArmor` | CCSPlayerPawn.CCSPlayer_BuyServices.SellbackPurchaseEntry_t.m_nPrevArmor | 98% | 6 | 0.0 / -1.0 |
| `m_bPrevHelmet` | CCSPlayerPawn.CCSPlayer_BuyServices.SellbackPurchaseEntry_t.m_bPrevHelmet | 98% | 2 | False |
| `m_iAccountID` | Weapon.m_iAccountID | 81% | 12 | 389955370.0 / 92860917.0 / 107737265.0 |

## 世界·回合

回合级世界状态（存活人数、连败、下包、比分、超时）。

| 字段（短名） | 完整路径 | 非空 | 唯一值 | 样本 |
|---|---|---|---|---|
| `m_vMinimapMaxs` | CCSGameRulesProxy.CCSGameRules.m_vMinimapMaxs | 100% | 数组 | [1524.1195068359375, 1136.90673828 |
| `m_vMinimapMins` | CCSGameRulesProxy.CCSGameRules.m_vMinimapMins | 100% | 数组 | [-2824.0, -2842.0, -313.5267944335 |
| `m_bFreezePeriod` | CCSGameRulesProxy.CCSGameRules.m_bFreezePeriod | 100% | 2 | True |
| `m_bCTTimeOutActive` | CCSGameRulesProxy.CCSGameRules.m_bCTTimeOutActive | 100% | 2 | False |
| `m_flTerroristTimeOutRemaining` | CCSGameRulesProxy.CCSGameRules.m_flTerroristTimeOutRemaining | 100% | 2 | 30.0 |
| `m_flCTTimeOutRemaining` | CCSGameRulesProxy.CCSGameRules.m_flCTTimeOutRemaining | 100% | 32 | 30.0 |
| `m_nTerroristTimeOuts` | CCSGameRulesProxy.CCSGameRules.m_nTerroristTimeOuts | 100% | 2 | 3 |
| `m_nCTTimeOuts` | CCSGameRulesProxy.CCSGameRules.m_nCTTimeOuts | 100% | 2 | 3 |
| `m_bMatchWaitingForResume` | CCSGameRulesProxy.CCSGameRules.m_bMatchWaitingForResume | 100% | 2 | False / True |
| `m_fMatchStartTime` | CCSGameRulesProxy.CCSGameRules.m_fMatchStartTime | 100% | 2 | 730.328125 / 732.28125 |
| `m_fRoundStartTime` | CCSGameRulesProxy.CCSGameRules.m_fRoundStartTime | 100% | 194 | 750.3125 / 752.265625 / 754.921875 |
| `m_flRestartRoundTime` | CCSGameRulesProxy.CCSGameRules.m_flRestartRoundTime | 100% | 18 | 0.0 |
| `m_flGameStartTime` | CCSGameRulesProxy.CCSGameRules.m_flGameStartTime | 100% | 2 | 730.3125 / 732.265625 |
| `m_timeUntilNextPhaseStarts` | CCSGameRulesProxy.CCSGameRules.m_timeUntilNextPhaseStarts | 100% | 11 | 0.0 |
| `m_gamePhase` | CCSGameRulesProxy.CCSGameRules.m_gamePhase | 100% | 3 | 2 |
| `m_totalRoundsPlayed` | CCSGameRulesProxy.CCSGameRules.m_totalRoundsPlayed | 100% | 18 | 0 |
| `m_nRoundsPlayedThisPhase` | CCSGameRulesProxy.CCSGameRules.m_nRoundsPlayedThisPhase | 100% | 12 | 0 |
| `m_bBombPlanted` | CCSGameRulesProxy.CCSGameRules.m_bBombPlanted | 100% | 2 | False |
| `m_bBombDropped` | CCSGameRulesProxy.CCSGameRules.m_bBombDropped | 100% | 2 | False |
| `m_iRoundWinStatus` | CCSGameRulesProxy.CCSGameRules.m_iRoundWinStatus | 100% | 3 | 0 |
| `m_eRoundWinReason` | CCSGameRulesProxy.CCSGameRules.m_eRoundWinReason | 100% | 4 | 0 |
| `m_iMatchStats_RoundResults` | CCSGameRulesProxy.CCSGameRules.m_iMatchStats_RoundResults | 100% | 4 | 0 |
| `m_iMatchStats_PlayersAlive_CT` | CCSGameRulesProxy.CCSGameRules.m_iMatchStats_PlayersAlive_CT | 100% | 7 | 63 |
| `m_iMatchStats_PlayersAlive_T` | CCSGameRulesProxy.CCSGameRules.m_iMatchStats_PlayersAlive_T | 100% | 6 | 63 |
| `m_iNumConsecutiveCTLoses` | CCSGameRulesProxy.CCSGameRules.m_iNumConsecutiveCTLoses | 100% | 7 | 1 |
| `m_iNumConsecutiveTerroristLoses` | CCSGameRulesProxy.CCSGameRules.m_iNumConsecutiveTerroristLoses | 100% | 4 | 1 |
| `m_iRoundEndWinnerTeam` | CCSGameRulesProxy.CCSGameRules.m_iRoundEndWinnerTeam | 100% | 3 | 1 |
| `m_eRoundEndReason` | CCSGameRulesProxy.CCSGameRules.m_eRoundEndReason | 100% | 4 | 16 |
| `m_bRoundEndShowTimerDefend` | CCSGameRulesProxy.CCSGameRules.m_bRoundEndShowTimerDefend | 100% | 2 | False |
| `m_iRoundEndTimerTime` | CCSGameRulesProxy.CCSGameRules.m_iRoundEndTimerTime | 100% | 14 | 0 |
| `m_sRoundEndFunFactToken` | CCSGameRulesProxy.CCSGameRules.m_sRoundEndFunFactToken | 100% | 15 | '' |
| `m_iRoundEndFunFactPlayerSlot` | CCSGameRulesProxy.CCSGameRules.m_iRoundEndFunFactPlayerSlot | 100% | 9 | 1 |
| `m_iRoundEndFunFactData1` | CCSGameRulesProxy.CCSGameRules.m_iRoundEndFunFactData1 | 100% | 11 | 0 |
| `m_sRoundEndMessage` | CCSGameRulesProxy.CCSGameRules.m_sRoundEndMessage | 100% | 4 | '#SFUI_Notice_Game_Commencing' |
| `m_iRoundEndPlayerCount` | CCSGameRulesProxy.CCSGameRules.m_iRoundEndPlayerCount | 100% | 4 | 1 |
| `m_bRoundEndNoMusic` | CCSGameRulesProxy.CCSGameRules.m_bRoundEndNoMusic | 100% | 2 | False |
| `m_nRoundEndCount` | CCSGameRulesProxy.CCSGameRules.m_nRoundEndCount | 100% | 18 | 1 |
| `m_iRoundStartRoundNumber` | CCSGameRulesProxy.CCSGameRules.m_iRoundStartRoundNumber | 100% | 18 | 0 |
| `m_nRoundStartCount` | CCSGameRulesProxy.CCSGameRules.m_nRoundStartCount | 100% | 19 | 3 / 4 |
| `m_iTeamNum` | CCSPlayerController.m_iTeamNum | 100% | 2 | 2 / 3 |
| `m_iKills` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iKills | 100% | 17 | 0 |
| `m_iDeaths` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iDeaths | 100% | 15 | 0 |
| `m_iAssists` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iAssists | 100% | 6 | 0 |
| `m_iHeadShotKills` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iHeadShotKills | 100% | 9 | 0 |
| `m_iDamage` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iDamage | 100% | 119 | 0 |
| `m_iKills` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iKills | 100% | 4 | 0 |
| `m_iDeaths` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iDeaths | 100% | 2 | 0 |
| `m_iAssists` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iAssists | 100% | 3 | 0 |
| `m_iHeadShotKills` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iHeadShotKills | 100% | 4 | 0 |
| `m_iDamage` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.CSPerRoundStats_t.m_iDamage | 100% | 93 | 0 |
| `m_iEnemy3Ks` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iEnemy3Ks | 100% | 2 | 0 |
| `m_iNumRoundKills` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iNumRoundKills | 100% | 4 | 0 |
| `m_iNumRoundKillsHeadshots` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_iNumRoundKillsHeadshots | 100% | 4 | 0 |
| `m_flTotalRoundDamageDealt` | CCSPlayerController.CCSPlayerController_ActionTrackingServices.m_flTotalRoundDamageDealt | 100% | 109 | 0.0 |
| `m_iPendingTeamNum` | CCSPlayerController.m_iPendingTeamNum | 100% | 2 | 2 / 3 |
| `m_iPawnLifetimeStart` | CCSPlayerController.m_iPawnLifetimeStart | 100% | 20 | 730 / 732 |
| `m_iPawnLifetimeEnd` | CCSPlayerController.m_iPawnLifetimeEnd | 100% | 98 | -1 |
| `m_iScore` | CCSPlayerController.m_iScore | 100% | 38 | 0 |
| `m_recentKillQueue` | CCSPlayerController.m_recentKillQueue | 100% | 4 | 0 / 2 / 1 |
| `m_nKillCount` | CCSPlayerController.m_nKillCount | 100% | 4 | 0 |
| `m_bMvpNoMusic` | CCSPlayerController.m_bMvpNoMusic | 100% | 2 | False |
| `m_eMvpReason` | CCSPlayerController.m_eMvpReason | 100% | 4 | 0 |
| `m_iMVPs` | CCSPlayerController.m_iMVPs | 100% | 6 | 0 |
| `m_iTeamNum` | CCSPlayerPawn.m_iTeamNum | 100% | 2 | 2 / 3 |
| `m_iTeamNum` | CCSTeam.m_iTeamNum | 100% | 2 | 2 / 3 |
| `m_aPlayers` | CCSTeam.m_aPlayers | 100% | 2 | 3981321 / 10846221 |
| `m_aPawns` | CCSTeam.m_aPawns | 100% | 12 | 10010650 / 5767303 |
| `m_iScore` | CCSTeam.m_iScore | 100% | 11 | 0 |
| `m_szTeamname` | CCSTeam.m_szTeamname | 100% | 2 | 'TERRORIST' / 'CT' |
| `m_scoreFirstHalf` | CCSTeam.m_scoreFirstHalf | 100% | 8 | 0 |
| `m_scoreSecondHalf` | CCSTeam.m_scoreSecondHalf | 100% | 6 | 0 |
| `m_szClanTeamname` | CCSTeam.m_szClanTeamname | 100% | 2 | 'SINNERS' / 'G2 Esports' |
| `m_iTeamNum` | Weapon.m_iTeamNum | 81% | 2 | 2.0 / 3.0 |
| `m_iOriginalTeamNumber` | Weapon.m_iOriginalTeamNumber | 81% | 2 | 2.0 / 3.0 |
| `m_iMostRecentTeamNumber` | Weapon.m_iMostRecentTeamNumber | 81% | 2 | 2.0 / 3.0 |

## 物理·位置

位置/朝向/血量/武器 + 死亡瞬间几何。

| 字段（短名） | 完整路径 | 非空 | 唯一值 | 样本 |
|---|---|---|---|---|
| `m_vecBaseVelocity` | CCSPlayerPawn.m_vecBaseVelocity | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_vRagdollServerOrigin` | CCSPlayerPawn.m_vRagdollServerOrigin | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_vRagdollDamagePosition` | CCSPlayerPawn.m_vRagdollDamagePosition | 100% | 数组 | [1133.37939453125, -997.0789794921 / [598.8842163085938, -1519.70495605 / [0.0, 0.0, 0.0] |
| `m_vRagdollDamageForce` | CCSPlayerPawn.m_vRagdollDamageForce | 100% | 数组 | [27230.13671875, 15229.705078125,  / [4674.4345703125, 5357.49951171875 / [0.0, 0.0, 0.0] |
| `m_angEyeAngles` | CCSPlayerPawn.m_angEyeAngles | 100% | 数组 | [0.0, -90.0, 0.0] / [0.9613037109375, -60.848121643066 / [0.0, 36.00013732910156, 0.0] |
| `m_vecBaseVelocity` | CCSPlayerController.m_vecBaseVelocity | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_unMusicID` | CCSPlayerController.CCSPlayerController_InventoryServices.m_unMusicID | 100% | 3 | 1 / 70 / 93 |
| `unItemDefIdx` | CCSPlayerController.CCSPlayerController_InventoryServices.ServerAuthoritativeWeaponSlot_t.unItemDefIdx | 100% | 4 | 10 / 16 / 40 |
| `m_iPawnHealth` | CCSPlayerController.m_iPawnHealth | 100% | 67 | 100 |
| `m_iHealth` | CCSPlayerPawn.m_iHealth | 100% | 69 | 100 |
| `m_lifeState` | CCSPlayerPawn.m_lifeState | 100% | 3 | 0 |
| `m_bClientSideRagdoll` | CCSPlayerPawn.m_bClientSideRagdoll | 100% | 2 | False |
| `m_bRagdollClientSide` | CCSPlayerPawn.m_bRagdollClientSide | 100% | 2 | False |
| `m_hActiveWeapon` | CCSPlayerPawn.CCSPlayer_WeaponServices.m_hActiveWeapon | 100% | 668 | 6504667 / 7520368 / 16597099 |
| `m_bBlockInspectUntilNextGraphUpdate` | CCSPlayerPawn.CCSPlayer_WeaponServices.m_bBlockInspectUntilNextGraphUpdate | 100% | 2 | False / True |
| `m_hLastWeapon` | CCSPlayerPawn.CCSPlayer_WeaponServices.m_hLastWeapon | 100% | 669 | 458838 / 3604596 / 8601711 |
| `m_flDeathTime` | CCSPlayerPawn.m_flDeathTime | 100% | 115 | 680.7108154296875 / 725.03125 / 0.0 |
| `m_flTimeOfLastInjury` | CCSPlayerPawn.m_flTimeOfLastInjury | 100% | 212 | 0.0 |
| `m_nRagdollDamageBone` | CCSPlayerPawn.m_nRagdollDamageBone | 100% | 12 | 6 / 0 / 4 |
| `m_szRagdollDamageWeaponName` | CCSPlayerPawn.m_szRagdollDamageWeaponName | 100% | 19 | 'ak47' / 'hegrenade' / '' |
| `m_bRagdollDamageHeadshot` | CCSPlayerPawn.m_bRagdollDamageHeadshot | 100% | 2 | True / False |
| `m_iInventoryPosition` | CCSPlayerPawn.m_iInventoryPosition | 100% | 9 | 57 / 256 / 13 |
| `m_flHitHeading` | CCSPlayerPawn.m_flHitHeading | 100% | 207 | 0.0 |
| `m_nHitBodyPart` | CCSPlayerPawn.m_nHitBodyPart | 100% | 9 | 0 |
| `m_bKilledByHeadshot` | CCSPlayerPawn.m_bKilledByHeadshot | 100% | 2 | False |
| `m_vecX` | CCSPlayerPawn.m_vecX | 100% | 3689 | 0.0 |
| `m_vecY` | CCSPlayerPawn.m_vecY | 100% | 3756 | 0.0 |
| `m_vecZ` | CCSPlayerPawn.m_vecZ | 100% | 3018 | 63.9927978515625 / 63.5555419921875 / 61.1968994140625 |
| `m_vecForce` | Weapon.m_vecForce | 81% | 数组 | [0.0, 0.0, 0.0] |
| `m_vecMaxs` | Weapon.m_vecMaxs | 81% | 数组 | [6.492284774780273, 0.550000309944 / [19.78089141845703, 0.967208147048 / [9.237476348876953, 0.550000250339 |
| `m_vecMins` | Weapon.m_vecMins | 81% | 数组 | [-1.558833360671997, -0.5500003099 / [1.310678482055664, -0.96720826625 / [1.6500468254089355, -0.5500002503 |
| `m_hOwnerEntity` | Weapon.m_hOwnerEntity | 81% | 10 | 10010650.0 / 3604513.0 / 12828756.0 |
| `m_MoveCollide` | Weapon.m_MoveCollide | 81% | 2 | 0.0 / 1.0 |
| `m_nSubclassID` | Weapon.m_nSubclassID | 81% | 29 | 3742522097.0 / 2343690088.0 / 1721431921.0 |
| `m_flCreateTime` | Weapon.m_flCreateTime | 81% | 438 | 730.3125 / 732.265625 / 742.859375 |
| `m_usSolidFlags` | Weapon.m_usSolidFlags | 81% | 2 | 2.0 / 3.0 |
| `m_hOuter` | Weapon.m_hOuter | 81% | 667 | 6504667.0 / 7520368.0 / 16597099.0 |
| `m_iItemDefinitionIndex` | Weapon.m_iItemDefinitionIndex | 81% | 29 | 4.0 / 61.0 / 32.0 |
| `m_iItemIDHigh` | Weapon.m_iItemIDHigh | 81% | 10 | 6.0 / 11.0 / 10.0 |
| `m_iItemIDLow` | Weapon.m_iItemIDLow | 81% | 83 | 3129730855.0 / 3416096232.0 / 2452013163.0 |
| `m_iInventoryPosition` | Weapon.m_iInventoryPosition | 81% | 57 | 21.0 / 257.0 / 66.0 |
| `m_szCustomName` | Weapon.m_szCustomName | 81% | 23 | '' / 'YUAN' / '挣脱昔日枷锁，今日方知我是我' |
| `m_OriginalOwnerXuidLow` | Weapon.m_OriginalOwnerXuidLow | 81% | 11 | 389955370.0 / 92860917.0 / 107737265.0 |
| `m_OriginalOwnerXuidHigh` | Weapon.m_OriginalOwnerXuidHigh | 81% | 2 | 17825793.0 |
| `m_flInspectCancelCompleteTime` | Weapon.m_flInspectCancelCompleteTime | 81% | 49 | 0.0 / 793.0343627929688 / 795.0343627929688 |
| `m_bInspectPending` | Weapon.m_bInspectPending | 81% | 2 | False / True |
| `m_bInspectShouldLoop` | Weapon.m_bInspectShouldLoop | 81% | 2 | False / True |
| `m_flDroppedAtTime` | Weapon.m_flDroppedAtTime | 81% | 120 | 0.0 / 742.859375 / 747.46875 |
| `m_bDroppedNearBuyZone` | Weapon.m_bDroppedNearBuyZone | 81% | 2 | False / True |
| `m_hPrevOwner` | Weapon.m_hPrevOwner | 81% | 11 | 16777215.0 / 13697121.0 / 10010650.0 |
| `m_nDropTick` | Weapon.m_nDropTick | 81% | 120 | 0.0 / 95086.0 / 95676.0 |
| `m_bWasActiveWeaponWhenDropped` | Weapon.m_bWasActiveWeaponWhenDropped | 81% | 2 | False / True |
| `m_fLastShotTime` | Weapon.m_fLastShotTime | 81% | 624 | 0.0 |
| `m_flWatTickOffset` | Weapon.m_flWatTickOffset | 81% | 493 | 0.0 |
| `m_nNextPrimaryAttackTick` | Weapon.m_nNextPrimaryAttackTick | 81% | 3823 | 93608.0 / 93664.0 / 93636.0 |
| `m_flNextPrimaryAttackTickRatio` | Weapon.m_flNextPrimaryAttackTickRatio | 81% | 283 | 0.0 / 0.9333114624023438 |
| `m_nNextSecondaryAttackTick` | Weapon.m_nNextSecondaryAttackTick | 81% | 3878 | 93608.0 / 93664.0 / 93636.0 |
| `m_flNextSecondaryAttackTickRatio` | Weapon.m_flNextSecondaryAttackTickRatio | 81% | 328 | 0.0 / 0.9333114624023438 |
| `m_iAttributeDefinitionIndex` | Weapon.CEconItemAttribute.m_iAttributeDefinitionIndex | 70% | 14 | 81.0 / 125.0 / 8.0 |
| `m_flInitialValue` | Weapon.CEconItemAttribute.m_flInitialValue | 70% | 73 | 6.686996271758027e-42 / 6.954644278444067e-42 / 5.184804318001823e-44 |
| `m_flSimulationTime` | Weapon.m_flSimulationTime | 13% | 124 | 1587.300048828125 / 1594.800048828125 / 1660.033447265625 |
| `m_hSwitchToWeaponAfterThrow` | Grenade.m_hSwitchToWeaponAfterThrow | 8% | 4 | 16777215.0 / 10715166.0 |

## 身份·玩家

steamid / 名字 / 段位 / 音乐盒等身份与账号信息。

| 字段（短名） | 完整路径 | 非空 | 唯一值 | 样本 |
|---|---|---|---|---|
| `m_iszPlayerName` | CCSPlayerController.m_iszPlayerName | 100% | 10 | 'MoDo' / 'NertZ' / 'HeavyGod' |
| `m_steamID` | CCSPlayerController.m_steamID | 100% | 10 | 76561198350221098 / 76561198053126645 / 76561198068002993 |
| `m_rank` | CCSPlayerController.CCSPlayerController_InventoryServices.m_rank | 100% | 9 | 996 / 4977 / 6132 |
| `m_nPersonaDataPublicLevel` | CCSPlayerController.CCSPlayerController_InventoryServices.m_nPersonaDataPublicLevel | 100% | 9 | 11 / 6 / 30 |
| `m_nPersonaDataPublicCommendsLeader` | CCSPlayerController.CCSPlayerController_InventoryServices.m_nPersonaDataPublicCommendsLeader | 100% | 9 | 121 / 92 / 126 |
| `m_nPersonaDataPublicCommendsTeacher` | CCSPlayerController.CCSPlayerController_InventoryServices.m_nPersonaDataPublicCommendsTeacher | 100% | 10 | 116 / 97 / 129 |
| `m_nPersonaDataPublicCommendsFriendly` | CCSPlayerController.CCSPlayerController_InventoryServices.m_nPersonaDataPublicCommendsFriendly | 100% | 9 | 113 / 98 / 131 |
| `m_iCompTeammateColor` | CCSPlayerController.m_iCompTeammateColor | 100% | 5 | 'orange' / 'blue' / 'purple' |
| `m_iMusicKitID` | CCSPlayerController.m_iMusicKitID | 100% | 3 | 0 |
| `m_iPlayerState` | CCSPlayerPawn.m_iPlayerState | 100% | 3 | 0 |

## 其它·未分类

未归入上述层的字段，需人工判读。

| 字段（短名） | 完整路径 | 非空 | 唯一值 | 样本 |
|---|---|---|---|---|
| `dirPrimary` | CCSPlayerPawn.dirPrimary | 100% | 数组 | [1.0, 0.0, 0.0] |
| `origin` | CCSPlayerPawn.origin | 100% | 数组 | [5208.0, -968.0, 44.5] |
| `m_aimPunchAngleVel` | CCSPlayerPawn.m_aimPunchAngleVel | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_aimPunchAngle` | CCSPlayerPawn.m_aimPunchAngle | 100% | 数组 | [0.0, 0.0, 0.0] |
| `localSound` | CCSPlayerPawn.CCSPlayer_CameraServices.localSound | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_vecForce` | CCSPlayerPawn.m_vecForce | 100% | 数组 | [27230.13671875, 15229.705078125,  / [5026.52734375, 5761.04296875, -20 / [0.0, 0.0, 0.0] |
| `m_vecMaxs` | CCSPlayerPawn.m_vecMaxs | 100% | 数组 | [16.0, 16.0, 72.0] |
| `m_vecMins` | CCSPlayerPawn.m_vecMins | 100% | 数组 | [-16.0, -16.0, 0.0] |
| `m_vHeadConstraintOffset` | CCSPlayerPawn.m_vHeadConstraintOffset | 100% | 数组 | [0.0, 0.0, 0.0] / [-3.5250550354248844e-06, 1.458047 / [-1.9073485191256623e-06, -1.13686 |
| `m_thirdPersonHeading` | CCSPlayerPawn.m_thirdPersonHeading | 100% | 数组 | [0.0, -90.0, 0.0] / [0.0, -60.99987030029297, 0.0] / [0.0, 36.00013732910156, 0.0] |
| `m_flSimulationTime` | CCSPlayerController.m_flSimulationTime | 100% | 10 | 1232.3333740234375 / 1361.4000244140625 / 1391.10009765625 |
| `m_nTickBase` | CCSPlayerController.m_nTickBase | 100% | 1172 | 46779 / 46907 / 47035 |
| `m_flCreateTime` | CCSPlayerController.m_flCreateTime | 100% | 10 | 577.65625 / 638.15625 / 652.078125 |
| `m_hPawn` | CCSPlayerController.m_hPawn | 100% | 20 | 10010650 / 3604513 / 12828756 |
| `m_iPing` | CCSPlayerController.m_iPing | 100% | 3 | 0 |
| `m_szCrosshairCodes` | CCSPlayerController.m_szCrosshairCodes | 100% | 10 | 'CSGO-MU78b-dFvpU-JHGBa-RvwaP-xXxT / 'CSGO-wAD3c-ykt5L-zvZ98-vBisR-6sWP / 'CSGO-OOryw-xrvao-XhU4x-CMbAk-OPD3 |
| `m_hPlayerPawn` | CCSPlayerController.m_hPlayerPawn | 100% | 10 | 10010650 / 3604513 / 12828756 |
| `m_hObserverPawn` | CCSPlayerController.m_hObserverPawn | 100% | 10 | 6275093 / 5931040 / 3096659 |
| `m_bPawnIsAlive` | CCSPlayerController.m_bPawnIsAlive | 100% | 2 | True |
| `m_nPawnCharacterDefIndex` | CCSPlayerController.m_nPawnCharacterDefIndex | 100% | 2 | 5036 / 5037 |
| `m_hOriginalControllerOfCurrentPawn` | CCSPlayerController.m_hOriginalControllerOfCurrentPawn | 100% | 10 | 3981321 / 294922 / 2342923 |
| `m_bPawnHasDefuser` | CCSPlayerController.m_bPawnHasDefuser | 100% | 2 | False |
| `m_flSlopeDropOffset` | CCSPlayerPawn.m_flSlopeDropOffset | 100% | 2700 | 0.0071563720703125 / 0.444488525390625 / 2.8031005859375 |
| `m_flSlopeDropHeight` | CCSPlayerPawn.m_flSlopeDropHeight | 100% | 3562 | -164.8509063720703 / -267.9132385253906 / -266.7718505859375 |
| `m_nGroundBodyIndex` | CCSPlayerPawn.m_nGroundBodyIndex | 100% | 2 | -2 |
| `m_MoveType` | CCSPlayerPawn.m_MoveType | 100% | 3 | 2 |
| `m_flCreateTime` | CCSPlayerPawn.m_flCreateTime | 100% | 10 | 582.5625 / 639.40625 / 653.46875 |
| `m_nCollisionFunctionMask` | CCSPlayerPawn.m_nCollisionFunctionMask | 100% | 2 | 55 |
| `m_nEnablePhysics` | CCSPlayerPawn.m_nEnablePhysics | 100% | 2 | 3 |
| `m_nForceBone` | CCSPlayerPawn.m_nForceBone | 100% | 17 | 6 / 0 / 4 |
| `m_bHasDefuser` | CCSPlayerPawn.CCSPlayer_ItemServices.m_bHasDefuser | 100% | 2 | False |
| `m_iFOV` | CCSPlayerPawn.CCSPlayer_CameraServices.m_iFOV | 100% | 5 | 0 |
| `m_iFOVStart` | CCSPlayerPawn.CCSPlayer_CameraServices.m_iFOVStart | 100% | 6 | 90 / 0 |
| `m_flFOVTime` | CCSPlayerPawn.CCSPlayer_CameraServices.m_flFOVTime | 100% | 216 | 0.0 / 645.09375 / 644.296875 |
| `m_hZoomOwner` | CCSPlayerPawn.CCSPlayer_CameraServices.m_hZoomOwner | 100% | 10 | 16777215 |
| `soundscapeEntityListIndex` | CCSPlayerPawn.CCSPlayer_CameraServices.soundscapeEntityListIndex | 100% | 86 | 38 / 12 |
| `soundEventHash` | CCSPlayerPawn.CCSPlayer_CameraServices.soundEventHash | 100% | 18 | 1547697879 / 1362290628 |
| `m_flFOVRate` | CCSPlayerPawn.CCSPlayer_CameraServices.m_flFOVRate | 100% | 3 | 0.0 |
| `m_nLadderSurfacePropIndex` | CCSPlayerPawn.CCSPlayer_MovementServices.m_nLadderSurfacePropIndex | 100% | 3 | -1 |
| `m_flDuckAmount` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckAmount | 100% | 205 | 0.0 |
| `m_flDuckSpeed` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckSpeed | 100% | 750 | 8.0 |
| `m_flDuckOffset` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flDuckOffset | 100% | 205 | -0.0 / 0.0 |
| `m_fStashGrenadeParameterWhen` | CCSPlayerPawn.CCSPlayer_MovementServices.m_fStashGrenadeParameterWhen | 100% | 47 | 0.0 |
| `m_flOffsetTickCompleteTime` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flOffsetTickCompleteTime | 100% | 3411 | 657.234375 / 727.109375 / 0.0 |
| `m_flOffsetTickStashedSpeed` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flOffsetTickStashedSpeed | 100% | 4718 | 0.0 / 214.98638916015625 / 44.82152557373047 |
| `m_nLastActualJumpPressTick` | CCSPlayerPawn.CCSPlayer_MovementServices.m_nLastActualJumpPressTick | 100% | 802 | 82408 / 93068 / 2047 |
| `m_flLastActualJumpPressFrac` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flLastActualJumpPressFrac | 100% | 64 | 0.2812500298023224 / 0.515625 / 0.0 |
| `m_nLastUsableJumpPressTick` | CCSPlayerPawn.CCSPlayer_MovementServices.m_nLastUsableJumpPressTick | 100% | 11 | 2047 |
| `m_flLastUsableJumpPressFrac` | CCSPlayerPawn.CCSPlayer_MovementServices.m_flLastUsableJumpPressFrac | 100% | 64 | 0.2968750298023224 / 0.515625 / 0.0 |
| `m_nGameCodeHasMovedPlayerAfterCommand` | CCSPlayerPawn.CCSPlayer_MovementServices.m_nGameCodeHasMovedPlayerAfterCommand | 100% | 190 | 9391 / 5754 / 4858 |
| `m_hController` | CCSPlayerPawn.m_hController | 100% | 11 | 3981321 / 294922 / 2342923 |
| `m_hDefaultController` | CCSPlayerPawn.m_hDefaultController | 100% | 10 | 3981321 / 294922 / 2342923 |
| `m_hPlayerPing` | CCSPlayerPawn.CCSPlayer_PingServices.m_hPlayerPing | 100% | 19 | 16777215 / 12878024 |
| `m_bHasMovedSinceSpawn` | CCSPlayerPawn.m_bHasMovedSinceSpawn | 100% | 2 | False |
| `m_hOriginalController` | CCSPlayerPawn.m_hOriginalController | 100% | 10 | 3981321 / 294922 / 2342923 |
| `m_szLastPlaceName` | CCSPlayerPawn.m_szLastPlaceName | 100% | 24 | 'TSpawn' / 'CTSpawn' |
| `m_bInBuyZone` | CCSPlayerPawn.m_bInBuyZone | 100% | 2 | True |
| `m_bInBombZone` | CCSPlayerPawn.m_bInBombZone | 100% | 2 | False |
| `m_aimPunchTickBase` | CCSPlayerPawn.m_aimPunchTickBase | 100% | 1285 | 0 |
| `m_aimPunchTickFraction` | CCSPlayerPawn.m_aimPunchTickFraction | 100% | 403 | 0.0 |
| `m_bIsBuyMenuOpen` | CCSPlayerPawn.m_bIsBuyMenuOpen | 100% | 2 | False / True |
| `m_iItemDefinitionIndex` | CCSPlayerPawn.m_iItemDefinitionIndex | 100% | 4 | 5030 / 5034 / 0 |
| `m_iItemIDHigh` | CCSPlayerPawn.m_iItemIDHigh | 100% | 5 | 11 / 6 / 7 |
| `m_iItemIDLow` | CCSPlayerPawn.m_iItemIDLow | 100% | 10 | 2263162016 / 3332571491 / 3330641568 |
| `m_bInitialized` | CCSPlayerPawn.m_bInitialized | 100% | 2 | True / False |
| `m_bLeftHanded` | CCSPlayerPawn.m_bLeftHanded | 100% | 2 | False / True |
| `m_fSwitchedHandednessTime` | CCSPlayerPawn.m_fSwitchedHandednessTime | 100% | 344 | 0.0 / 740.78125 / 742.921875 |
| `m_bIsWalking` | CCSPlayerPawn.m_bIsWalking | 100% | 2 | False |
| `m_nLastKillerIndex` | CCSPlayerPawn.m_nLastKillerIndex | 100% | 11 | 66 / 1004 / 1 |
| `m_bIsScoped` | CCSPlayerPawn.m_bIsScoped | 100% | 2 | False |
| `m_bResumeZoom` | CCSPlayerPawn.m_bResumeZoom | 100% | 2 | False |
| `m_flEmitSoundTime` | CCSPlayerPawn.m_flEmitSoundTime | 100% | 3036 | 730.3125 / 732.265625 / 736.0625 |
| `m_nWhichBombZone` | CCSPlayerPawn.m_nWhichBombZone | 100% | 3 | 0 |
| `m_ArmorValue` | CCSPlayerPawn.m_ArmorValue | 100% | 34 | 0 / 100 |
| `m_fMolotovDamageTime` | CCSPlayerPawn.m_fMolotovDamageTime | 100% | 16 | 0.0 |
| `m_flFlinchStack` | CCSPlayerPawn.m_flFlinchStack | 100% | 161 | 1.0 |
| `qAngle` | CCSPlayerPawn.ViewAngleServerChange_t.qAngle | 100% | 数组 | [0.0, -90.0, 0.0] / [0.0, -60.99987030029297, 0.0] / [0.0, 36.00013732910156, 0.0] |
| `nIndex` | CCSPlayerPawn.ViewAngleServerChange_t.nIndex | 100% | 180 | 128.0 / 116.0 / 118.0 |
| `m_flInitialValue` | CCSPlayerPawn.CEconItemAttribute.m_flInitialValue | 90% | 9 | 0.5750117897987366 / 0.17088568210601807 / 0.36443644762039185 |
| `m_bRedraw` | Grenade.m_bRedraw | 8% | 2 | False / True |
| `m_bIsHeldByPlayer` | Grenade.m_bIsHeldByPlayer | 8% | 2 | True / False |
| `m_bPinPulled` | Grenade.m_bPinPulled | 8% | 2 | False / True |
| `m_bJumpThrow` | Grenade.m_bJumpThrow | 8% | 2 | False / True |
| `m_fThrowTime` | Grenade.m_fThrowTime | 8% | 25 | 0.0 / 956.9779052734375 / 964.9281005859375 |
| `m_flThrowStrength` | Grenade.m_flThrowStrength | 8% | 6 | 0.0 / 1.0 / 0.5 |
| `m_fDropTime` | Grenade.m_fDropTime | 8% | 6 | 0.0 / 1152.609375 |
| `m_fPinPullTime` | Grenade.m_fPinPullTime | 8% | 131 | 0.0 / 868.0849609375 / 870.09375 |
| `m_bJustPulledPin` | Grenade.m_bJustPulledPin | 8% | 2 | False / True |
| `m_nNextHoldTick` | Grenade.m_nNextHoldTick | 8% | 183 | 0.0 / 111222.0 / 111478.0 |
| `m_flNextHoldFrac` | Grenade.m_flNextHoldFrac | 8% | 44 | 0.0 / 0.4375 / 0.859375 |

## 渲染·装饰

纯客户端渲染/动画/装饰。**与因果判断无关**，是清单里最大的噪音来源。

| 字段（短名） | 完整路径 | 非空 | 唯一值 | 样本 |
|---|---|---|---|---|
| `m_vecCsViewPunchAngle` | CCSPlayerPawn.CCSPlayer_CameraServices.m_vecCsViewPunchAngle | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_vCapsuleCenter2` | CCSPlayerPawn.m_vCapsuleCenter2 | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_vCapsuleCenter1` | CCSPlayerPawn.m_vCapsuleCenter1 | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_vecSpecifiedSurroundingMaxs` | CCSPlayerPawn.m_vecSpecifiedSurroundingMaxs | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_vecSpecifiedSurroundingMins` | CCSPlayerPawn.m_vecSpecifiedSurroundingMins | 100% | 数组 | [0.0, 0.0, 0.0] |
| `m_angRotation` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_angRotation | 100% | 数组 | [0.0, -90.0, 0.0] / [0.0, -60.99987030029297, 0.0] / [0.0, 36.00013732910156, 0.0] |
| `m_cellX` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_cellX | 100% | 5 | 34 / 28 |
| `m_cellY` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_cellY | 100% | 4 | 30 / 28 / 32 |
| `m_cellZ` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_cellZ | 100% | 2 | 30 |
| `m_vecX` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_vecX | 100% | 5667 | 112.0 / 392.0 / 272.0 |
| `m_vecY` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_vecY | 100% | 5664 | 768.0 / 72.0 / 248.0 |
| `m_vecZ` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_vecZ | 100% | 2700 | 859.1634521484375 / 756.5416870117188 / 760.03125 |
| `m_flSeqStartTime` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_flSeqStartTime | 100% | 10 | 582.5625 / 639.40625 / 653.46875 |
| `m_hModel` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_hModel | 100% | 2 | 13181005211767972979 / 10254416614829638596 |
| `m_MeshGroupMask` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_MeshGroupMask | 100% | 5 | 6 / 14 / 5 |
| `m_nBodyGroupChoices` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_nBodyGroupChoices | 100% | 2 | 1 / 0 |
| `m_vecSecondarySkeletons` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_vecSecondarySkeletons | 100% | 668 | 6504667 / 7520368 / 16597099 |
| `m_PredBoolVariables` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_PredBoolVariables | 100% | 471 | 14848 / 15008 / 14880 |
| `m_PredByteVariables` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_PredByteVariables | 100% | 256 | 40 / 14 / 2 |
| `m_PredIntVariables` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_PredIntVariables | 100% | 16 | 0 / 1 / 4 |
| `m_PredFloatVariables` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_PredFloatVariables | 100% | 6710 | 730.328125 / 729.9375 / 730.421875 |
| `m_OwnerOnlyPredNetBoolVariables` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_OwnerOnlyPredNetBoolVariables | 100% | 46 | 0 / 1610612736 / 805830656 |
| `m_OwnerOnlyPredNetIntVariables` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_OwnerOnlyPredNetIntVariables | 100% | 35 | 20 / 12 / 13 |
| `m_OwnerOnlyPredNetFloatVariables` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_OwnerOnlyPredNetFloatVariables | 100% | 316 | -1.0 |
| `m_nOwnerOnlyBoolVariablesCount` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_nOwnerOnlyBoolVariablesCount | 100% | 2 | 38 / 37 |
| `m_nRandomSeedOffset` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_nRandomSeedOffset | 100% | 10 | -631732087 / -63714707 / 194569508 |
| `m_flLastTeleportTime` | CCSPlayerPawn.CBodyComponentBaseAnimGraph.m_flLastTeleportTime | 100% | 19 | 730.3125 / 732.265625 |
| `m_ubInterpolationFrame` | CCSPlayerPawn.m_ubInterpolationFrame | 100% | 4 | 2 / 0 / 1 |
| `m_nInteractsAs` | CCSPlayerPawn.m_nInteractsAs | 100% | 2 | 393216 |
| `m_nInteractsWith` | CCSPlayerPawn.m_nInteractsWith | 100% | 2 | 2895889 |
| `m_nInteractsExclude` | CCSPlayerPawn.m_nInteractsExclude | 100% | 2 | 512 |
| `m_nEntityId` | CCSPlayerPawn.m_nEntityId | 100% | 10 | 1362198554 / 4201512993 / 25657428 |
| `m_nHierarchyId` | CCSPlayerPawn.m_nHierarchyId | 100% | 10 | 26 / 33 / 84 |
| `m_networkAnimTiming` | CCSPlayerPawn.CCSPlayer_WeaponServices.m_networkAnimTiming | 100% | 256 | 0 / 132 / 171 |
| `m_nCsViewPunchAngleTick` | CCSPlayerPawn.CCSPlayer_CameraServices.m_nCsViewPunchAngleTick | 100% | 884 | 0 |
| `m_flCsViewPunchAngleTickRatio` | CCSPlayerPawn.CCSPlayer_CameraServices.m_flCsViewPunchAngleTickRatio | 100% | 373 | 0.0 |
| `m_PostProcessingVolumes` | CCSPlayerPawn.CCSPlayer_CameraServices.m_PostProcessingVolumes | 100% | 19 | 9404575 / 1049008 |
| `m_iEntityQuality` | CCSPlayerPawn.m_iEntityQuality | 100% | 2 | 3 / -1 |
| `m_iEntityLevel` | CCSPlayerPawn.m_iEntityLevel | 100% | 2 | 1 / 0 |
| `m_flViewmodelOffsetX` | CCSPlayerPawn.m_flViewmodelOffsetX | 100% | 2 | 2.5 / 1.5 |
| `m_flViewmodelOffsetY` | CCSPlayerPawn.m_flViewmodelOffsetY | 100% | 2 | 0.0 / 2.0 |
| `m_flViewmodelOffsetZ` | CCSPlayerPawn.m_flViewmodelOffsetZ | 100% | 2 | -1.5 / -2.0 |
| `m_flViewmodelFOV` | CCSPlayerPawn.m_flViewmodelFOV | 100% | 2 | 68.0 / 65.0 |
| `m_vCapsuleCenter2` | Weapon.m_vCapsuleCenter2 | 81% | 数组 | [0.0, 0.0, 0.0] |
| `m_vCapsuleCenter1` | Weapon.m_vCapsuleCenter1 | 81% | 数组 | [0.0, 0.0, 0.0] |
| `m_vecSpecifiedSurroundingMaxs` | Weapon.m_vecSpecifiedSurroundingMaxs | 81% | 数组 | [0.0, 0.0, 0.0] |
| `m_vecSpecifiedSurroundingMins` | Weapon.m_vecSpecifiedSurroundingMins | 81% | 数组 | [0.0, 0.0, 0.0] |
| `m_angRotation` | Weapon.CBodyComponentBaseAnimGraph.m_angRotation | 81% | 数组 | [0.0, 0.0, 0.0] |
| `m_flAnimTime` | Weapon.m_flAnimTime | 81% | 4781 | 1558.0001220703125 / 1558.9334716796875 / 1559.0667724609375 |
| `m_hParent` | Weapon.CBodyComponentBaseAnimGraph.m_hParent | 81% | 10 | 10010650.0 / 3604513.0 / 12828756.0 |
| `m_hSequence` | Weapon.CBodyComponentBaseAnimGraph.m_hSequence | 81% | 3 | 1.0 / 2.0 |
| `m_flSeqStartTime` | Weapon.CBodyComponentBaseAnimGraph.m_flSeqStartTime | 81% | 4809 | 730.3125 / 730.75 / 730.8125 |
| `m_hModel` | Weapon.CBodyComponentBaseAnimGraph.m_hModel | 81% | 29 | 6.843037394593267e+17 / 1.7091342652682189e+19 / 1.6726595978095333e+19 |
| `m_MeshGroupMask` | Weapon.CBodyComponentBaseAnimGraph.m_MeshGroupMask | 81% | 4 | 2.0 / 1.8446744073709552e+19 / 1.0 |
| `m_nBodyGroupChoices` | Weapon.CBodyComponentBaseAnimGraph.m_nBodyGroupChoices | 81% | 2 | 1.0 / 0.0 |
| `m_materialGroup` | Weapon.CBodyComponentBaseAnimGraph.m_materialGroup | 81% | 3 | 0.0 / 456450671.0 |
| `m_nRandomSeedOffset` | Weapon.CBodyComponentBaseAnimGraph.m_nRandomSeedOffset | 81% | 657 | -77170062.0 / 134129497.0 / 998632552.0 |
| `m_ubInterpolationFrame` | Weapon.m_ubInterpolationFrame | 81% | 4 | 0.0 / 1.0 |
| `m_nInteractsWith` | Weapon.m_nInteractsWith | 81% | 2 | 798721.0 / 798737.0 |
| `m_nEntityId` | Weapon.m_nEntityId | 81% | 667 | 3402006747.0 / 3873800304.0 / 2247786603.0 |
| `m_nOwnerId` | Weapon.m_nOwnerId | 81% | 10 | 1362198554.0 / 4201512993.0 / 25657428.0 |
| `m_nHierarchyId` | Weapon.m_nHierarchyId | 81% | 10 | 26.0 / 33.0 / 84.0 |
| `m_iEntityQuality` | Weapon.m_iEntityQuality | 81% | 5 | 9.0 / 4.0 / 3.0 |
| `m_nNextThinkTick` | Weapon.m_nNextThinkTick | 81% | 90 | 1.0 / 93560.0 / 93836.0 |
| `m_bThrowAnimating` | Grenade.m_bThrowAnimating | 8% | 2 | False / True |

## 附：有列但值恒定（等于没信息）

共 **367** 个。仅列前 30 个示例（多数集中在 `Weapon.CBodyComponentBaseAnimGraph.*` / `CCSPlayerPawn.CBodyComponentBaseAnimGraph.*` 这类渲染/动画管线字段）。

```
Weapon.CBodyComponentBaseAnimGraph.m_cellX
Weapon.CBodyComponentBaseAnimGraph.m_cellY
Weapon.CBodyComponentBaseAnimGraph.m_cellZ
Weapon.CBodyComponentBaseAnimGraph.m_vecX
Weapon.CBodyComponentBaseAnimGraph.m_vecY
Weapon.CBodyComponentBaseAnimGraph.m_vecZ
Weapon.CBodyComponentBaseAnimGraph.m_flScale
Weapon.CBodyComponentBaseAnimGraph.m_flSeqFixedCycle
Weapon.CBodyComponentBaseAnimGraph.m_nAnimLoopMode
Weapon.CBodyComponentBaseAnimGraph.m_flPlaybackRate
Weapon.CBodyComponentBaseAnimGraph.m_name
Weapon.CBodyComponentBaseAnimGraph.m_hierarchyAttachName
Weapon.CBodyComponentBaseAnimGraph.m_bClientClothCreationSuppressed
Weapon.CBodyComponentBaseAnimGraph.m_nIdealMotionType
Weapon.CBodyComponentBaseAnimGraph.m_bIsAnimationEnabled
Weapon.CBodyComponentBaseAnimGraph.m_bUseParentRenderBounds
Weapon.CBodyComponentBaseAnimGraph.m_nHitboxSet
Weapon.CBodyComponentBaseAnimGraph.m_nAnimationAlgorithm
Weapon.CBodyComponentBaseAnimGraph.m_nSecondarySkeletonMasterCount
Weapon.CBodyComponentBaseAnimGraph.m_hGraphDefinitionAG2
Weapon.CBodyComponentBaseAnimGraph.m_nSerializePoseRecipeSizeAG2
Weapon.CBodyComponentBaseAnimGraph.m_nSerializePoseRecipeVersionAG2
Weapon.CBodyComponentBaseAnimGraph.m_nServerGraphInstanceIteration
Weapon.CBodyComponentBaseAnimGraph.m_nServerSerializationContextIteration
Weapon.CBodyComponentBaseAnimGraph.m_primaryGraphId
Weapon.CBodyComponentBaseAnimGraph.m_nBoolVariablesCount
Weapon.CBodyComponentBaseAnimGraph.m_nOwnerOnlyBoolVariablesCount
Weapon.CBodyComponentBaseAnimGraph.m_flLastTeleportTime
Weapon.CBodyComponentBaseAnimGraph.m_nOutsideWorld
Weapon.CEntityIdentity.m_nameStringableIndex
```

---

## 怎样解读这份清单

- **要看因果**（导播/决策）：只用「感知」「输入」「世界」层，且必须确认 ≤T 可见。
- **要看观感/表现**：加「执行」「物理」层。
- **「渲染·装饰」整层与判断无关**，是清单里最大的噪音（204 个字段里只有 65 个有值，且多为实体渲染参数）。
- **「其它·未分类」需要人工判读**——工具只按名字关键字分层，不代表语义已确认。
