# P0事件绑定修正与连续回放对照

2026-10-04。用户授权“那就做1和2”。**高优先级事件／目标错配已修正，同条件连续回放与独立验收已完成。** 本轮是研究接入修正；默认策略未更改，真实POV与真人验收未执行，D未完成。全程停用ZCode，直接执行。

## 修正内容

`FrozenValueEngine`默认采用研究策略`event_preserving`；`legacy_target_replace`只供旧接入回归与解释。引擎仍未注册为产品默认。

- 原Rule选择的`p0`、`clear_p0`、`contact_override`任一为真时，完整保留目标、score、unit、reasons及flags。模型提案另记，不再借用事件优先级换无关玩家。
- 普通换人须绑定本臂当前生成、有效期内的明确P1事件，unit只允许已有的early_round／initiative。玩家必须是primary或明确pov_option；participants不能补成可录POV。空／未知priority与unit、非有限分数、无支持来源均拒绝。
- primary用该事件score，alternate用该玩家自己的expression。普通候选不携带P0／override；模型分数仅排序，不与Rule heuristic做差。相同目标完整保留原选择。
- 守卫前保留实际当前镜头story；输出story绑定最终镜头，只在新建时commit。修正合法第0tick起点被重复commit重置的研究路径，共享默认代码保持原样。

## 同条件主比较：pid菜单

原同场3,902个决策T、146个原始死亡事件全部保留；新模型训练、阈值调整、事后标签入决策均未发生。死亡修正、守卫、独立相机历史与评测契约一致。旧结果通过当前同一评测器重算新增连续性字段，旧产物保留。

|方案|predict|pass_by|react|miss|切镜|来回跳镜|动作窗全程在参与者上|动作窗内提前离开事件|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|同存活状态Rule|44|59|6|37|434|24|70|3|
|旧冻结参考菜单|54|70|10|12|697|107|59|32|
|修正冻结参考菜单|45|58|6|37|434|25|70|3|
|旧自有菜单|41|81|10|14|650|75|59|27|
|修正自有菜单|44|59|6|37|434|24|70|3|

同菜单下模型导致的P0选择替换为0；切镜减少263／216次，来回跳镜减少82／51次，动作窗提前离开事件减少29／24个。与此同时miss由12／14升至37，旧错配带来的参与者命中不能保留为收益。该修正解决权限与语义错配，不代表整体捕获或观感已经变好。

修正冻结参考菜单有99个T采用普通事件绑定，仅1次绑定选择实际执行SWITCH；相对Rule只有7个T镜头不同。修正自有pid菜单没有普通目标替换，最终日志的目标／动作与Rule完全一致。后者的稳定来自窄菜单限制，不能称作学习策略已有效发挥作用。

## 完整候选菜单：单独的隔离诊断

为检查模型仍有真实选择空间，单独将menu_level设为既有engine档；模型、阈值、P0保护及事件支持过滤均相同。它改变了候选范围，不和旧pid结果混成同条件收益。

|方案|predict|pass_by|react|miss|切镜|来回跳镜|动作窗全程在参与者上|动作窗内提前离开事件|
|---|---:|---:|---:|---:|---:|---:|---:|---:|
|同存活状态Rule|44|59|6|37|434|24|70|3|
|修正完整参考菜单|46|58|5|37|465|24|69|3|
|修正完整自有菜单|46|58|5|37|465|24|69|3|

完整菜单两臂结果一致：386个T采用有来源的普通选择，69次被实际执行为SWITCH；相对Rule501个T镜头不同，117个T动作不同。69次是被执行的绑定选择，不能解释为净增加69次切镜；净增加31次。模型确实在参与选择。

相对同存活Rule，完整菜单predict仅46对44，动作窗全程在参与者上69对70，提前离开仍3个事件，miss仍37。当前单场结果不足以认定排序带来连续导播优势，不选择默认赢家。

## 死亡时点与计量边界

- 新增补充指标统计`[event_start, death)`内参与者停留tick、全程留镜及提前离开次数，死亡当刻切镜单列；不替换Evaluation Contract v1，不认证像素动作可见。
- 两种修正菜单的两臂及同存活Rule的死亡前1tick参与者在场数均为89；死亡当刻换镜均55，与同存活状态Rule相同。原未修存活状态baseline为89／9，不能将此差异归因于模型。
- 修正pid两臂252个T的最终镜头仍不同于原P0建议，完整菜单两臂284个T。这些全部来自原非clear P0被MIN_DWELL／SWITCH_COST等软守卫挡住；与模型替换P0选择分开，模型替换仍0。保留原guard行为是本轮控制条件。
- 全部研究／对照最终目标经原始死亡事件独立核对，无已知死亡目标。原Rule的41个已死亡目标T、旧日志和源码均留存。
- 事件分母146，单场描述性结果；多个事件动作窗可重叠。停留tick为决策日志carry-forward代理，未连续看真实画面，无显著性或泛化结论。

## 验收与来源

- 全仓476 passed／2 skipped／0 failed；本轮新增43项测试。覆盖P0完整保护、普通目标自身分数、明确P1来源、guard、实际story、0起点、未来尾部与死亡当刻分离。
- 独立回读两种菜单各4臂×3,902T、全部绑定来源、独立相机／story历史、相同死亡修正及代码／输入／输出SHA。
- 原baseline10字段严格复现；baseline和同存活Rule输出与上一轮逐字节相同。原25份默认源码、冻结模型／输入、原12例／35请求保持不变。
- 子代理只读复核：73相关测试通过；加载旧before源，对6份DU fixture比较新显式legacy，除新增trace外全部Decision字段一致。主代理负责完整运行和最终验收。

回执：[p0-event-binding-primary-acceptance.json](p0-event-binding-primary-acceptance.json)。结构化报告：[p0-event-binding-v1.json](p0-event-binding-v1.json)。前一轮：[continuous-policy-v0.md](continuous-policy-v0.md)。来源原话：`.flg/sessions/2026-10-04-p0-fix-raw.md`。

最终回放：`data/derived/continuous-frozen-policy-v3-p0/`及`continuous-frozen-policy-v3-p0-engine/`。评测在对应`-eval/`，旧同评测器结果在`continuous-frozen-policy-v1-eval-p0-final/`。开发中v2产物保留，当前依据为v3。源码前态、v2执行源、命令日志与独立验收脚本在`/Volumes/ORICO/Workspace/shared/agentob-p0-fix-20261004/`。

## 复现

使用新的输出目录：

```bash
.venv/bin/python tools/visual-eval/replay_frozen_policy.py \
  --frozen data/derived/algorithm-inputs-v0/frozen-ranking \
  --rule-decisions data/derived/algorithm-inputs-v0/rule/decisions_baseline.jsonl \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --selection-policy event_preserving --menu-level pid \
  --out data/derived/p0-event-replay-reproduce
.venv/bin/python tools/visual-eval/evaluate_frozen_policy.py \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --replay data/derived/p0-event-replay-reproduce \
  --out data/derived/p0-event-eval-reproduce
```

完整菜单诊断将menu-level改为engine，并使用另一组新目录。真实原生单例、35次录制和D画面验收待可用CS2机器入口；不向用户分派录制。
