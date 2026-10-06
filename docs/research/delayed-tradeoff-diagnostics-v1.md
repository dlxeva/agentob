# 延迟导播的多线、悬念与计算成本

2026-10-05。仅分析已冻结日志，原18组72轨与严格闪助攻6组24轨分开；不增加比赛，不调策略，不把重复配方算新增样本。主验224个唯一源／输出版本SHA及一个具体损失的逐tick镜头身份。

## 多线安排

先将动作窗重叠且共享参与者的事件合成故事，再比较同时发生、参与者互不相交的故事。三场唯一多线片段为MOUZ8、Liquid9、FURIA6，共23个片段／28个相关故事对。episode内pair仍相关，不能作为28个独立效果样本。

Liquid R3、tick17460–17616：control十秒在NAF交战给20tick，另一条线136tick；接棒十秒将156tick全部给另一条线，NAF事件完全没有动作覆盖。主验直接按每tick实际相机重算：control20，旧handoff0，严格flag新版0。新版本修掉3条关联反例后，这项真实取舍仍在。MOUZ R16亦出现改拍Wicadia那条线、放弃woxic那条线；丢失总数相同不表示丢的是同一故事。

各档具体覆盖、完全丢失与峰值未对准的eventIDs分别保存，允许两个合理故事之间存在选择。没有将偏向其中一路直接判为坏导播，也没有用少漏的净数隐藏另一条线的损失。

## 悬念

只确认P时两名存活者分属对立阵营、原死亡／存活状态一致、后续round_end明确支持胜者的真实1v1阶段；其余保留unknown或不属于1v1。可核对阶段仅MOUZ2、Liquid1、FURIA1，共4个。

这四阶段没有发现“失败方完全消失”的现象。Liquid唯一阶段H0开始给最终获胜Grim，5／10／30秒开始给最终失败Jorko；不能据此说未来信息必然泄露赢家。严格flag新接棒的1v1与多线诊断同原handoff，在这些窗口没有变化。样本少且已知结果，不证明悬念观感改善，也不证明普遍无剧透倾向。

## 实际耗时与部署边界

每个决策使用原日志实际`decide_wall_ms`，分别保存p50／p95／max和授权信息截止。请求5秒未来窗不等于计算花5秒。

旧72轨实际最大174.155167ms；严格flag24轨最大113.677959ms，发生于Liquid live十秒档。即使多数p95在几毫秒范围，也不能用它掩盖尖峰。墙钟耗时包含运行环境影响，未定位最大值原因；没有由这些记录推生产SLA。

没有实际直播输入延迟、播出缓冲、端到端延迟或超预算回退运行。当前实验仍是已录demo离线信息窗：未来信息收益可测，上线能保证几秒延迟仍未知。此项是部署前条件，不能用预计算播放器正常播放代替验证。

## 文件与可复查入口

- 原18组：`data/derived/delayed-process-study-20261005/tradeoff-diagnostics-v1/accepted-v2/`。
- 严格flag6组：`data/derived/delayed-process-study-20261005/tradeoff-diagnostics-verified-v2/accepted-v1/`，含与原control／handoff逐窗口对照。
- 主验：`tradeoff-diagnostics-independent-audit.json`；工具13个边界测试通过。

这三个诊断维度补充身份覆盖和配合路径，仍没有组成未经校准的总分。当前结论支持分别保留5秒短期交战候选、10秒配合候选和30秒对照，暂不把最长窗口设为产品默认。

## 空事件窗口统计修正 v2

验收发现冻结v1诊断器把合法`max_event_support_tick=null`记为窗口未知，并跳过该行的frame／cutoff检查。新`tools/visual-eval/audit_delayed_tradeoffs_v2.py`独立修正：已知空事件与字段缺失分开，空事件仍验证publish／horizon／cutoff／frame／planning；事件支持跨度保持null，不补成0。旧源码、回执和成绩保留。

对当前同一96轨比较旧／新计量：125,784行由误记unknown变为已知空事件，unknown=0，363,200行核心窗口边界全检查。MOUZ H5从2943行计量恢复到全部3958行，1015个空窗单列。每轨实际耗时分位数和max完全不变；24组多线与1v1对象和旧冻结输出完全一致。这是报告完整性修正，不算策略收益。

当前接受入口：`data/derived/delayed-process-study-20261005/tradeoff-diagnostics-window-v2/accepted-v1/`，原18组与严格6组分目录；`same-input-timing-repair-delta.json`逐轨记录修复，`freeze-receipt.json`保存35文件指纹。主验六卡及诊断共381个唯一源／输出版本，36.32万行计量计数核对通过；新工具16测试、旧工具13测试均通过。真实在线buffer、输入延迟和超预算回退仍未运行。
