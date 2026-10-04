# Hermes 官方素材上下文批次

状态：素材与机械关联验收通过（completed_with_codex_closeout）。Hermes 生成资产后达到20次工具调用上限，退出码1；Codex 补完文档/回执收尾并独立验收。更新于 2026-10-03。本批次只补齐官方参考素材的上下文，D 仍未完成。

## 来源与分工

User: 你有啥需要批量处理的让hermes处理

User: 我出门了，你自己处理吧，有问题通过dots通知我

Codex 负责案例范围、时间口径、画面判断和最终验收；Hermes eni 负责固定清单的剪辑、抽帧与机械校验。没有把原始会话发送到远程模型；独立任务只给有界工作指令及本地文件引用。实际 Hermes 模型由运行时报告为 deepseek-flash，未修改 profile 配置。

输入及指令：`/Volumes/ORICO/Workspace/shared/agentob-context-20261003/{job.json,task.md}`。
job SHA256：`58017d3e9f9b34ba8f42f523ddc783b0c595ff4454f2d85e8943e22e7f3e3e87`。

Hermes 工作目录：`/Volumes/ORICO/Workspace/eni/agentob-context-20261003`。大素材输出到其 `output/`，小回执与运行日志写共享目录。dispatch.json 记录 profile、独立会话启动参数和 PID；receipt.json 是执行回执，process-result.json 记录实际进程结束状态。发送或进程退出都不替代素材验收。

## 固定清单

原 12 个 case 保留身份，通过重叠关系合并为 8 个上下文组。两处首伤早于旧片段的 case 各补 2 秒前文；CL6 也补入前序首杀的上下文。按固定请求抽取 200 张原生帧，记录实际解码 PTS、来源与指纹。

| 组 | demo tick 区间 | 请求时长 |
|---|---:|---:|
| CTX01_R1 | 3051–4684 | 25.515625 s |
| CTX02_R2 | 9521–10353 | 13 s |
| CTX03_R2 | 10418–11563 | 17.890625 s |
| CTX04_R3 | 17295–18448 | 18.015625 s |
| CTX05_R4 | 20760–21592 | 13 s |
| CTX06_R4 | 21657–22701 | 16.3125 s |
| CTX07_R5 | 25348–26349 | 15.640625 s |
| CTX08_R6 | 35610–36442 | 13 s |

输入契约已独立只读复核。输出验收：7项来源指纹一致，8段累计解码7932帧；12 case唯一覆盖，200张PNG逐像素匹配对应解码帧，200个接触表图像格匹配对应PNG，21张表的52格补黑正确。最大抽帧时间误差0.008183秒，合规。主代理另查看2张接触表的24张采样帧，仅核看新增上下文；未新增评分或连续观看结论。

项目内回执：[hermes-context-receipt.json](hermes-context-receipt.json)；独立验收：[hermes-context-primary-review.json](hermes-context-primary-review.json)。本地回放：[8组上下文](http://127.0.0.1:8795/context-v1/index.html)，原review.html顶部也有入口。旧12片、v0意见和人工空白字段保留。

## 验收与证据边界

- 完整解码 8 段、回读全部输入/输出指纹，核对实际时长、1920×1080、帧率与音轨。
- 200 请求各对应一张真实帧；actual PTS 来自解码，不能复制 requested 值。接触表补黑不计入帧数。
- 官方素材对应 Liquid–NRG Mirage 的同一本地 demo；没有渲染 Rule/learned 替代 POV，没有视觉评分或真人验收。
- 8 组仍为挑选出的相关案例，不能当独立统计样本；首伤不等于首次可见。
- VOD 标定误差 ±0.4 秒。CTX04 的名义末尾距 demo round_end 仅 2 tick，实际画面可能包含回合结束；不能声称像素级完全处于回合内。
- 保留 v0、旧意见、人工空白字段；不改默认策略、确认集、正式决策或 CS2 机器。

## 离开后的跟进

原生 thread heartbeat 已保存，id 为 `agentob`，只在确需用户决定/补充信息时提醒，普通进度保持安静。当前批次完成且无待用户问题，已暂停自动重复检查。本聊天跟进设置成功；到用户 Your dot 对话或手机的具体投递路径尚未实证。
