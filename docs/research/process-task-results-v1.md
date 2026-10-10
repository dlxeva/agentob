# 因果过程与镜头任务实验 v1

2026-10-11。用户授权：用R2防守、R4配合、Spinx等待三个案例补过程与镜头任务，检查是否改善。**已实现和验证；三个案例未改善，不替换默认Rule。**

## 实现与边界

独立 `ProcessTaskEngine` 用当前/过去状态识别防守背景、投闪后交接、等待时竞争过程，记录参与者、证据时刻、目标、待展示/展示中/完成/过期/失效、实际展示量和阻止原因。两秒是本轮固定实验阈值，并非经人评确认的金标准。坐标近邻不证明穿墙可见、战术意图或最终助攻。

H=0输入先截断到≤T；标签只在评测中使用。全局观察已发生的投闪，不要求先看着投闪者。实际2D选人同tick确认，累计真实执行后的区间，不把提出切换计成执行。案例名和tick仅用于导航，策略不硬编码选手/回合。

三臂：原版Rule回退、Rule＋共同2秒下限对照、过程任务＋同一下限候选。原版逐选择复现冻结来源。重要事件、死亡恢复、残局/拆包/下包保护保留；结果仅适用于这些权限下的任务机制。参数预注册后固定，未按结果扫参。

## 两场整场对照

|比赛/版本|漏镜|完整动作留镜|动作覆盖tick|切镜|普通不足2秒镜头|
|---|---:|---:|---:|---:|---:|
|MOUZ原版|23|62|5695|430|99|
|MOUZ共同下限|29|61|5432|351|0|
|MOUZ过程任务|29|61|5432|352|0|
|Liquid原版|37|70|6988|434|115|
|Liquid共同下限|39|72|6960|353|0|
|Liquid过程任务|39|72|6960|353|0|

MOUZ127个事件、21回合；Liquid146个、23回合。任务相对共同下限对照没有增加动作覆盖、完整留镜，也没有减少漏镜；MOUZ多1次切镜，11个决策点选人不同；Liquid选人完全一致。两场此前均已使用，不能称盲测或跨地图泛化。

下限效果另算：普通短镜合计214→0，但漏镜60→68；死亡等紧急恢复仍可产生短镜。这是体验与覆盖的取舍，不是全面胜出或已采纳默认。窗口裁剪出的短片段不等于完整镜头快闪。

## 三个案例

- **R2防守，tick11408–12192：**11472建立补soulfly防守背景的任务，11728过期，实际展示0。原有approaching_contact/engagement_lock保护挡住请求；11568的xertioN投闪后交接假设又被未完成任务占用挡住。候选与共同下限镜头一致，没有补齐CT背景。原版两个0.5秒切片被下限压掉，但其中CT短曝光也消失，不能称防守交代改善。
- **R4配合，tick26688–27392：**27088依据已发生的Wicadia投闪（27083）建立交接XANTARES任务，27280过期，实际展示0。识别潜在受益者，但approaching_contact仍保护Brollan；27241死亡后恢复到Spinx。这里不是旧任务阻挡，仍未拍出“投闪→拉出”的交接。三臂本窗口同为Spinx→Wicadia→Brollan→Spinx。
- **Spinx等待，tick32088–34552：**三臂仍连续留Spinx38.5秒。直到34328出现本版条件支持的竞争过程，才建立XANTARES替代任务；窗口内展示0，原有优先级继续保护Spinx。此前无本版进展只能标未知，不能事后断言等待无价值。

状态层让原因可审计，不能自动改变选人权限。本轮没有证明ontology方法无效，也没证明放开保护一定有效。后续候选是区分必须保护的事实与普通接近交战、处理任务抢占/到期；这轮没有继续修改优先级或调参。

## 验证与证据

全仓1241 passed、2 skipped、2旧xfail。独立重建实际相机区间，检查819个事件臂覆盖、5378条任务曝光，零违规；源指纹跑前/跑后相同，未来证据检查通过。浏览器核对任务侧栏、案例跳转和原版回退，默认Rule源未改。

这证明实现及身份/时间代理自洽，不等于真人质量认可、第一人称可见性或CS2执行验收。持械快照可能有采样延迟；完整未来轨迹和助攻标签不作为决策输入。

## 复现与版本

```bash
.venv/bin/python tools/visual-eval/run_process_task_study_v1.py --matches mouz,liquid --out data/derived/process-task-study-20261011-v2
.venv/bin/python tools/visual-eval/audit_process_task_study_v1.py data/derived/process-task-study-20261011-v2/mouz
.venv/bin/python tools/visual-eval/audit_process_task_study_v1.py data/derived/process-task-study-20261011-v2/liquid
.venv/bin/python player/build_process_task_review_v1.py data/derived/process-task-study-20261011-v2
.venv/bin/python -m http.server 8801 --bind 127.0.0.1 --directory data/derived/process-task-study-20261011-v2
```

依赖本地已有解析，不随Git上传。最终目录v2；首次v1是实际相机同tick确认和全局投闪信号接线修正前的诊断，已废止结论用途，保留回退而不混读。修正不是收益，不改变预注册阈值。

协议：[process-task-prereg-v1.md](process-task-prereg-v1.md)。小型指标与SHA：[metrics.csv](process-task-v1/metrics.csv)、[evidence-index.json](process-task-v1/evidence-index.json)。逐决策/事件/任务审计与素材在本地ignored派生目录，不上传大素材、密钥或模型。
