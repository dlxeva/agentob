# Liquid–NRG（IBP FML 2026，第 2 图 Mirage）真实转播验证结果

2026-12-19 在用户 Mac 上跑出（录像：fl0m 的 YouTube 存档；OCR：macOS Vision）。

| 文件 | 内容 |
| --- | --- |
| `calibration.json` | 每回合自动对齐偏移 |
| `qa-auto.json` | 自动对齐模式的质检报告（含 16 个人工核对点对比：中 12） |
| `qa-fixed.json` | 沿用手工偏移模式的质检报告，用作对照 |
| `samples.parquet` | 每 0.25 秒一个采样点的标签 |
| `segments.csv` | 拼好的镜头段 |

要点：11 个回合全部自动对齐；回合进行中 3617 个采样点 74.7% 读出名字，0.03% 认不出；被看的人死后 3 秒以上仍停留的比例为 0。
