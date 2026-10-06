# 通用离线延迟研究入口 v1

2026-10-05。`player/delayed_pipeline.py`接受本地demo或已完成cache，生成原版Rule、2秒候选和同规划器0／5／10／30秒轨道。当前只验Mirage、64 tick/s；这是离线研究接入，真实播出缓冲尚未实现，默认服务仍是Rule。

## 用法

在仓库根运行，输出须为不存在的新目录：

```sh
.venv/bin/python player/delayed_pipeline.py --demo /absolute/path/match.dem --scope live --out data/derived/my-delay-study
.venv/bin/python player/delayed_pipeline.py --cache /absolute/path/completed-cache --scope menu --out data/derived/my-menu-study
```

两种输入互斥。`--demo`先跑原六阶段底座；`--cache`核对完整来源、时钟、世界关联、存活覆盖及回合复活冲突。研究采用终场安全、防已知死亡短镜的独立adapter；普通镜头2秒仍是候选参数。处理失败只留诊断attempt，最终研究页在成功后原子发布；不覆盖旧结果。

## 本轮实跑与验收

MOUZ从489MB原demo重新经过六阶段，FURIA复用完成cache；两条入口都输出六轨及源／源码／产物SHA回执。主验逐轨核对当刻目标、时间网格、合法未来截止与旧同源控制实际选择一致，原Rule实际选择也一致。独立回执为`data/derived/delayed-process-study-20261005/generic-pipeline-independent-audit.json`。

相关51项测试通过，全仓976 passed／2 skipped／2 strict xfailed。两项xfail刻意保留旧版终場反例；新adapter14项测试通过，包含独立穷举与正常输入等价验证。

入口：[MOUZ demo接入](http://127.0.0.1:8796/data/derived/delayed-process-study-20261005/generic-mouz-demo-live-v1/director.html)、[FURIA cache接入](http://127.0.0.1:8796/data/derived/delayed-process-study-20261005/generic-furia-live-v1/director.html)。初始选择原Rule，切到研究档才使用有限未来。`?blind=1`匿名化显示，不能视为加密隔离；观看数据删除了未来理由和过程审计字段。

发布目录是本地研究产物，不能单独搬走当作完整可复现包。必须保留回执中的隐藏`attempt_directory`、原demo及cache。该工具尚未接入8798的默认导入按钮；也不证明所有地图或任意坏输入均可播放。

## 严格闪助攻候选接入 v2

通用CLI与严格flash适配器按两步组成真实原demo路径，输出均用新目录：

```sh
.venv/bin/python player/delayed_pipeline.py --demo /absolute/path/match.dem --scope live --out data/derived/new-demo-delay-base
.venv/bin/python tools/visual-eval/run_verified_handoff_probe.py --base data/derived/new-demo-delay-base --out data/derived/new-demo-verified-flash-v2
```

已对本轮真实MOUZ六阶段输出执行第二步；独立核83源／输出版本、15,832行，动作与旧同demo严格候选一致，浏览器R4目标／相机一致。结果入口为[new demo严格flash候选](http://127.0.0.1:8796/data/derived/delayed-process-study-20261005/generic-mouz-verified-handoff-v2/review/director.html?tick=27096)。仍默认原Rule，在“策略”选择未来档。该过程profile只为raw明确`assistedflash=true`增加接棒关联奖励；基础kernel／原奖励与守卫保持，详见[结果](verified-flash-handoff-results-v2.md)。

这两步没有更改8798服务默认导入按钮。研究CLI已接真实demo，生产默认策略的采纳条件仍未满足。
