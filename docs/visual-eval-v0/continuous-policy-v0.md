# 连续策略受控回放与诊断采集输入

2026-10-04。**本机离线接入、全量回放、评测和诊断输入验收完成；自动原生采集、真实画面对照与 D 尚未完成。** 用户授权“把这些干完吧”，未向用户分派录制工作。

这轮明确了排名到连续导播的接入风险，并核实当前缺少可用 CS2 机器入口。不能把代码跑通、114 个案例输入或测试通过写成观感改善／D 完成。

后续接入修正及新对照见 [p0-event-binding-v1.md](p0-event-binding-v1.md)。本报告保留当轮旧接入结果与验收边界。

## 已完成的本机交付

- 新增研究引擎与回放 CLI，读取既有冻结 GBDT 排名，不训练、不读取事后标签进入决策、不注册为默认策略。
- 原 baseline 的全部 3,902 个决策 T，10 个字段逐项精确复现；三个研究／对照臂均保留同样 3,902 T，使用各自相机历史。
- 三臂：原 Rule 加同样 ≤T 死亡修正的 rule_liveness_control；冻结参考菜单的 frozen_menu_guarded；随自身历史重新生成菜单的 own_menu_guarded。
- 冻结参考菜单含基线历史，只能作为受控参照；own 菜单才是本臂候选历史。两者分开报告。
- 原默认源码指纹保持不变。全仓测试 **433 passed / 2 skipped / 0 failed**；新测试47项，覆盖因果边界、守卫／历史、真实输入契约、配对分母与死亡当刻边界。
- 独立原始死亡事件核对：研究／对照臂没有在决策T选中已知死亡目标；旧 baseline 有41个这类决策T，旧日志保留，没有静默修订原件。

## 同一场、146个事件的描述性结果

以下 acceptable 集合仅是 killer／victim 参与者代理，未验证动作可见。predict／pass_by 等使用原 Evaluation Contract v1 实现；没有单场显著性或泛化结论。

| 方案 | predict | pass_by | react | miss | SWITCH次数 |
|---|---:|---:|---:|---:|---:|
| baseline | 80 | 22 | 8 | 36 | 423 |
| rule_liveness_control | 44 | 59 | 6 | 37 | 434 |
| frozen_menu_guarded | 54 | 70 | 10 | 12 | 697 |
| own_menu_guarded | 41 | 81 | 10 | 14 | 650 |

研究臂的主要配对参考是同死亡修正的 Rule 对照。相对它，冻结参考菜单 predict 为54对44，自有菜单为41对44；两臂路过和切镜均更多。这个结果只诊断本次接入，不支持默认开启。

死亡修正影响了128个T的世界状态；不能把原 baseline 与模型之间的全部差距归因于排名。原 baseline 与死亡修正 Rule 在死亡前1tick的参与者在场数同为89，死亡当刻从 victim 切离目标事件的次数分别为3和38。提前到场计数下降的一部分来自峰值当刻切镜的边界，不等于观众未看到此前动作。

| 方案 | 死亡前1tick在参与者上 | 死亡当刻换镜 | 死亡当刻从victim切离事件双方 |
|---|---:|---:|---:|
| baseline | 89 | 9 | 3 |
| rule_liveness_control | 89 | 55 | 38 |
| frozen_menu_guarded | 92 | 70 | 25 |
| own_menu_guarded | 95 | 68 | 38 |

上述补充计数没有替代契约，没有修改事件锚点，也不证明真实可见性。契约 predict 由先进入及峰值在场判定，中途离开另计；不能把它概括为全程连续留镜。

## P0接入语义待验

研究臂只让冻结分数排序目标，守卫继续用原 Rule 启发式 score、事件 unit 和 P0 flags。没有将 GBDT 分数与0.5／0.75启发式分数直接相减，也没有调阈值追这场结果。

替换目标可能把另一人的优先级及软守卫绕过理由带给新目标，当前并未验明P0事件与新玩家的关系。逐unit偏离已落盘；因此这不是已验收的完整学习式制播策略。

| 臂 | 模型选人偏离原P0目标的T | 下包unit偏离 | 拆包unit偏离 | 残局unit偏离 |
|---|---:|---:|---:|---:|
| frozen_menu_guarded | 821 | 103 | 8 | 65 |
| own_menu_guarded | 653 | 98 | 8 | 57 |

## Hermes扩展输入与主编排验收

沿用原选择法，每类请求30例，共请求120，实际114：gain30／loss24／same_pick30／menu_change30，loss缺6，未替补凑数。

114个不同锚点／近邻交战组，覆盖21个回合；205个固定POV任务＋114个Rule真实序列任务，共319任务／372角色映射。原12例／35任务完整保留。

Hermes eni（实际 deepseek-flash）运行生成工具exit0并留下回执；Hermes CLI退出1；退出原因未作确认。早期verify-report存在错误的同case合并角色判定，留作历史；Codex独立按(case,role,job)验证372个组合、13来源SHA、身份／窗口／原始死亡边界及3,264条Rule序列记录，输入验收通过。完整会话与日志在shared工作目录。

项目内可持续输入：[visual-diagnostic-expansion-v0](/Volumes/ORICO/Projects/agentob/data/derived/visual-diagnostic-expansion-v0). 这114例仍是单demo事后诊断，没有完成画面高价值资格确认，也未补齐空等／早退等全部评测分层；不能当独立confirmation set。

## 自动采集当前实际缺口

- 本机macOS arm64，没有Steam／CS2运行入口；SSH主机配置缺失，Tailscale为NeedsLogin，无在线peer。
- 已通过computer-use读取已有UU远程UI，只列本机Mac与iPhone，显示无法连接服务器、错误2003；没有发现CS2主机。未提取、输出或使用凭据值，未改变网络设置。
- 已询问CS2机器系统与现成远程入口，回答待到。缺的是机器入口信息，不是用户录制。未连接远程机器、安装客户端、下载游戏、付费或新录屏。
- 接入可用机器后由Agent先执行既有13秒双POV探针，核对版本／身份／同步／真实回执，再跑原35请求与后续批次。实际替代POV、连续观看、盲评／人工判断及100–200真实高价值片段仍未完成。

## 复跑与证据

每次输出使用全新目录；无需重训模型。四臂结果与峰值边界检查由以下两步复现。

~~~bash
.venv/bin/python tools/visual-eval/replay_frozen_policy.py \
  --frozen data/derived/algorithm-inputs-v0/frozen-ranking \
  --rule-decisions data/derived/algorithm-inputs-v0/rule/decisions_baseline.jsonl \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --out <全新回放目录> --menu-level pid

.venv/bin/python tools/visual-eval/evaluate_frozen_policy.py \
  --derived data/derived/liquid-vs-nrg-m2-mirage \
  --replay <回放目录> --out <全新评测目录>
~~~

- [回放manifest](/Volumes/ORICO/Projects/agentob/data/derived/continuous-frozen-policy-v1/manifest.json)、[最终评测summary](/Volumes/ORICO/Projects/agentob/data/derived/continuous-frozen-policy-v1-eval-final/summary.json)、[逐事件CSV](/Volumes/ORICO/Projects/agentob/data/derived/continuous-frozen-policy-v1-eval-final/events.csv)。
- [连续回放独立验收](continuous-policy-primary-acceptance.json)、[114例输入独立验收](diagnostic-expansion-primary-acceptance.json)、[实际采集入口核查](native-runtime-audit.json)。
- [本轮完整结构化记录](continuous-policy-v0.json)、[shared过程证据](/Volumes/ORICO/Workspace/shared/agentob-policy-and-capture-20261004)。

后续优先项为候选：验证可用CS2入口；完成真实对照；在事件/P0目标语义一致的接入方案上验证连续策略。不将本轮AI判断升格为新的默认策略决策。
