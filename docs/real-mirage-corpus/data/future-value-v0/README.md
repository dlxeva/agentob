# Future-value v0 稳定归档

2026-10-03 将最终 `/tmp/three2-h1.json` / `three2-h3.json` 逐字节归档为 `engine-reach-h1.json` / `engine-reach-h3.json`。修复前 `/tmp/three-h*.json` 未归档为有效结果。

归档时核对：同一批时点、oracle/random 分母唯一、三层集合真包含、无空选择时点、阶梯合计等于 n；并回读比对 SHA256。H1=1232，H3=2618 个有信号且名单已知的 validation 时点。

`manifest.json` 记录来源、split SHA256、归档时代码 SHA256 与配置。原生成 commit 未在输出中保存，因此保持 unknown；本次归档不声称重新训练或重新验收。后续复跑从同一配置输出新版本，保留本批结果。

指标是归一化 future-value ranking。数据属于 development data，不能作为连续导播或观感改善的确认性证据。
