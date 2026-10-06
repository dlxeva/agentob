# 六种子案例：原版／2秒候选的第一轮核对

2026-10-05。状态：源证据核对与Assistant初评，非新增人评、非整体金标。六原卡对应五个独立故事，READ-R2／DEF-R2是同一故事的两个维度。原话与原版本保留。

可打开的[36个故事候选](http://127.0.0.1:8796/data/derived/directing-standard-v1/casebook-worker-final/index.html)均已绑定demo SHA、回合、窗口、事件／画面／代码指纹。16个固定随机窗、15个事件或镜头线索窗与5个种子故事互不重叠。机械线索覆盖8类，BREAK／RESET／SPACE／SAVE有待解释的几何／存活线索，但尚不足以当成完整战术情境或质量判据。它们保留缺口；不凑满12类金标。

## 判据在本轮如何用

逐维采用六维协议的`accept/problem/unknown/not_applicable`，每项附对象、理由、来源与范围。User快闪方向可作为局部可读性约束；精确2秒、配合唯一交接点、固定攻防交替和最长等待均未确认。所有已有结局标`known_outcome`，不包装成未见结局的因果人评。2D全图辅助与主镜选人的表达分别判断。

| 案例 | 固定信息目标／可接受路径族 | 清晰失败边界 | 本轮结果和未判项 |
|---|---|---|---|
| READ-R1 | 让同一局部交战的参与者与上下文有可读时间；可持续在一方，也可做有理由的阶段交接 | 普通0.5秒切入后即离开，尤其立即回跳；User已明确拒绝此体验。死亡短镜另记 | 原版3936–3968给Brollan0.5秒，3968–4032给soulfly1秒，再回Brollan；两秒候选保持soulfly至4032。可读性按已确认方向改善。这个定位是相符的日志例，未确认User口述唯一指这段；完整动作／取舍仍待逐段观看 |
| READ-R2 | 同上，保留关键动作与最短可读停留的竞争关系 | 11984–12016与12016–12048两个普通0.5秒镜头 | 原版Brollan→soulfly→torzsi；两秒候选11984–12176持续Brollan，消除快闪。torzsi于12081击杀soulfly时，原版在torzsi上、候选在Brollan上，存在明确身份覆盖损失。可读性改善，动作捕获退化；不能合成“整体更好” |
| DEF-R2 | 交代进攻道具与防守承压／架枪关系；可用防守人、进攻人或可见关系的组合表达，不规定T／CT轮播 | 仅凭选中T、六秒长镜或未来赢家不能判错；必须证明缺失的防守信息及可替代镜头 | 两版本11408–11792都给Brollan，种子阶段没有变化。先前User需求仍未解决；防守目标／时机、遮挡和视野不能从身份日志推定。必要背景`unknown`，不能说2秒修好防守交代 |
| COOP-R4 | 至少连上投闪来源、投出动作和队友接敌三个信息单元。候选路径：Wicadia准备／投出→XANTARES执行；其他能表达同一协作关系的路径也可接受 | 只因后来击杀命中就说已经表达配合；若声称采用User接棒路径，须实际有准备／交接／执行阶段及合法信息支持 | 两版26768–26960都给Wicadia，26960–27241给Brollan，再给Spinx，未实现User提出的接棒。原版419.5秒2D图可见二CT相邻与Brollan关系；427.37秒图显示Spinx且已发生X击杀。全图帮助事后理解，不证明主镜已完整表达配合。接棒维度仍为候选问题 |
| WAIT-R5 | 长等待应有可说明的当刻期待、支持和退出条件；允许有效架枪，也允许比较另一条故事 | 不能只以38.5秒、没有击杀或未来落空判错；应指出期间何时期待失效、竞争镜头有什么已知价值 | 两版32088–34552都留Spinx38.5秒，未改变等待策略。窗口内有枪击、伤害和投掷，不能叫全段毫无事情。尾部一次0.5秒回切减少；主要等待的价值／退出`unknown`，不设任意最大镜长 |
| METRIC-R11 | 同源同分母下同时看标签、实际进入／离开和完整动作覆盖 | 单独react→predict不能推出过程改善；已有两臂51/131tick覆盖相同是固定反例 | 历史模型反例保留；新两秒候选轨迹已有变化，不能直接复制旧51/131当其成绩。原版／候选新的动作覆盖用本轮event明细重算，质量待判；指标解读规则可局部复用 |

## 全场辅助数值

以下来自`run_delayed_study.py`真实三场的完整reference运行。原版逐字段复现，每场同事件身份／起点与现有核验导出一致，输入指纹在运行前后核对。普通短镜以Assistant的2秒实验阈值计；镜头包含初始选人，死亡紧急短镜另列。

| 比赛 | 原版→2秒切镜 | 2秒内回跳 | miss代理 | 全程动作留镜 | 普通短镜 |
|---|---:|---:|---:|---:|---:|
| MOUZ–Aurora | 430→353 | 25→0 | 23→29 | 62→62 | 99→0 |
| Liquid–NRG | 434→360 | 24→0 | 37→39 | 70→71 | 115→0 |
| FURIA–Passion UA | 393→321 | 19→0 | 36→39 | 57→55 | 99→0 |

明确结论：该候选解决了普通短切／回跳的机械问题，有漏交战代价；它没有补上防守背景、投闪接棒或长等待解释。这三场是旧案例校准，不是独立盲测。不把三个比赛合并当成行业金标准，也不将更多留镜或更少miss自动理解为更好看。

可观看[原版／2秒MOUZ](http://127.0.0.1:8796/data/derived/delayed-directing-study-20261005/mouz-references-v1/review/director.html)、[Liquid](http://127.0.0.1:8796/data/derived/delayed-directing-study-20261005/liquid-references-v1/review/director.html)、[FURIA](http://127.0.0.1:8796/data/derived/delayed-directing-study-20261005/furia-references-v1/review/director.html)，均是独立版本。来源明细：`data/derived/directing-standard-v1/casebook-worker-initial/seed-evidence-v2.json`；v1机械证据因raw round为空过滤漏事件已被v2替代，不用于此结论。

## 延迟研究如何使用这些案例

先冻结窗口与权重，再按同一规划器比较0／5／10／30秒。用READ-R2检验“提前安排且留得住”能否同时减快闪、补动作，用COOP-R4检验支援与执行的关联，用WAIT-R5检验等待的取舍；各例都允许新增损失并保留未知。合法未来范围、同回合及末击杀同tick边界已经单独测试；这一步不把模型命中数字改成观看结论。

默认服务仍用原Rule；当前2秒阈值和延迟规划器均属研究候选。

执行续记：有限未来四档及防已知死亡快闪候选已运行。R2 live候选在局部片段以Spinx恰2秒→torzsi连接两次交战，但固定菜单候选会失去其中一次覆盖；R4准备／投闪→执行接棒和R5主要长等待仍未改善。详见[首轮实测](../research/delayed-directing-results-v1.md)，不据总miss下降改写这些案例判断。

后续过程v1续记：独立接棒目标在live五／十／三十秒已匹配R4 Wicadia准备／投闪→首个可发布决策交给XANTARES→持续执行的User路径，原版／旧控制保留。独立竞争偏好目标改变R5长等待、增加其他原始道具／枪击信息，但其观感取舍未裁决。它们是两个不同单因素，未合并或默认采纳；23条raw闪光助攻关联与3条非闪光助攻关联分开核验。见[过程实测](../research/delayed-process-results-v1.md)，不覆盖前轮判断。

## 六卡结构化参考 v2

主验发现旧`seed-review-v1`六卡的8类acceptability字段全空。新版本`data/derived/directing-standard-v1/seed-reference-v2/`已逐卡填写必要信息单元、允许路径族、阶段对象／时间或未知原因、交接连续性、时间容差及证据、失败边界、合理取舍、未判问题，并填齐六维四态判断及证据。六原卡仍对应五故事；READ-R2恢复其原窗11840–12192，链接与窗口一致，不借DEF合并起点11200重命名原卡。

主验135个唯一源／输出文件版本、六卡8节及六维字段完整、未来事实用途边界；旧卡和首次错误URL输出保留。`protocol_complete=true`只表示能逐项复查；`quality_annotation_complete=false`，没有新增真人评分、正常速度视觉评分或行业金标。来源取证与实际观看分开，无法判断项保存具体缺证。

R2的实际12081身份覆盖损失保留为局部过程问题；R4严格flash H5／H10／H30匹配User指定接棒，仅将该源路径关系标local_reference；WAIT仍没有最长停留秒数标准，METRIC旧51／131未迁移为新成绩。精确2秒、紧急例外、唯一正确对象和整体叙事质量未被假定。

入口：[六卡参考](http://127.0.0.1:8796/data/derived/directing-standard-v1/seed-reference-v2/index.md)。综合主验回执`data/derived/delayed-process-study-20261005/seed-and-window-diagnostics-v2-independent-audit.json`。

匿名表达比较入口另版：[MOUZ](http://127.0.0.1:8796/data/derived/directing-standard-v1/normal-speed-comparison-v2/mouz/director.html?blind=1&tick=3488)、[Liquid](http://127.0.0.1:8796/data/derived/directing-standard-v1/normal-speed-comparison-v2/liquid/director.html?blind=1&tick=74680)、[FURIA](http://127.0.0.1:8796/data/derived/directing-standard-v1/normal-speed-comparison-v2/furia/director.html?blind=1)。v2同时隐藏截至P的代理分、异常、近期选人和理由，保留当前目标与播放控制；三页源／输出62版本主验。正常速度UI回放验收单列，原卡取证中的`normal_speed_watch:not_performed`保留，未倒填真人观看或未知结局。
