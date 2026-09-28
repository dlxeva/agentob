# 对照输入完整性验收

本次修改延续 PR #8 的独立残局事实口径和 PR #9 的镜头时间线导出。导播策略、接触半径、P0 排序、Score/Noul 阈值均保持原样。

## 修复的问题

默认汇总命令现在先检查 `compare.md`、`decisions_rule.jsonl`、`decisions_jev.jsonl`。三个文件必须来自一套可配对的结果。仅缺其中一个文件、两侧日志只重叠一部分、重复 tick 或旧报告混入时，命令返回 2，拒绝生成新汇总。

检查内容包括：JSON 格式、唯一且递增的整数 tick、合法动作和 POV、日志文件与 engine 的对应关系、顶层动作与 `final_action` 一致、两侧时间轴完整对齐，以及日志已经记录的世界指纹、守卫配置、时间坐标一致。报告内的一致率会用最终动作和 POV 重新计算并核对。

没有世界指纹的旧日志允许通过格式验收，但收据必须注明“同世界输入尚未验证”。重复的回合参数会被拒绝，避免双重计数。

## 使用

原命令不变，先验收再调用原评测模块：

```bash
python scripts/summarize_round_compares.py \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --rounds 1,4 --suffix compare-v5 \
  --clutch-facts data/derived/liquid-vs-nrg-m2-mirage/clutch_facts.json \
  -o data/derived/liquid-vs-nrg-m2-mirage/NOTES-r1-r4.md
```

只检查输入，不计算指标、不调用 Jev：

```bash
python scripts/summarize_round_compares.py \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --rounds 1,4 --suffix compare-v5 \
  -o data/derived/liquid-vs-nrg-m2-mirage/NOTES-r1-r4.md \
  --audit-only
```

收据写入 `NOTES-r1-r4.input-audit.json`，包含三个输入文件的 SHA-256、检查状态、错误/缺口、报告声明的运行模式，以及原汇总命令的退出码。汇总期间文件被其他进程替换，也会将收据标记为失败并返回 2。

失败时原有 NOTES 和 metrics 文件可能仍在磁盘上。必须结合本次命令退出码与输入收据判断，旧文件不能作为本次成功结果。`--audit-only` 不更新 NOTES 或 metrics。

## 边界

`declared_mode` 来自生成端的 `compare.md`，属于运行模式声明。收据没有独立验证外部 API 调用确实发生，也没有验证 Demo 来源或导播质量。`mock`、`recorded`、`live` 分开保留；`skipped` 只允许空的 Jev 日志；`live-missing-key` 属于未完成运行。

全局残局事实的正确性、逐秒和时长加权覆盖、视频观看质量、实时控镜延迟均继续由对应实验验证。本次仅增加默认脚本入口的输入验收层；直接调用底层 `agentob.eval_metrics` 函数时，调用方仍需先验证输入。

## 测试

`tests/test_compare_integrity.py` 覆盖缺文件、空日志、重复/乱序/非法 tick、残缺交集、旧报告、元数据矛盾、错误运行模式、错误回合、并发改写、汇总失败和入口接线。测试不需要 Demo、parquet 或 Jev 密钥。

`.github/workflows/tests.yml` 在 PR 上运行全仓库 pytest，使用只读仓库权限，显式清空 `TYPESAFE_API_KEY`；没有 `pull_request_target`，也不会调用实况 Jev。
