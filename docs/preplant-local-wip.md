# Pre-plant Event→POV 本地 WIP

> **评测冻结（issue #7）：** 一致率、candidate=0、DEFAULT_KEEP=0 只是诊断，不是质量。基线是 `1c0256c`；R1–R6 是开发样本。不要为这些数字再调阈值、`CLEAR_P0`、接触半径或 editorial 旋钮。口径见 [`eval-metrics-v0.md`](eval-metrics-v0.md)。

详见对照笔记：

`data/derived/liquid-vs-nrg-m2-mirage/NOTES-r1-r6.md`（v5）与 `r{N}-compare-v5/NOTES.md`

## 已落地（未提交）

1. `approaching_contact` 升为带 POV 选项的 P0（秩低于 clutch/anchor/plant）。
2. `CONTACT_DISTANCE` 1000→1200；弱接触过滤（expression<0.20 且 proximity<0.20 不发）。
3. P1 `initiative`（rank 7）：下包前跟 T 推进尖端 / carrier；`clear_p0=False`。
4. **P1 `early_round`（rank 6，v5）**：共享 Candidate；entry/mid_controller prior，否则跟 tip；单 POV 绑定 Rule+Jev Choice。early_round 仍压 initiative（测试锁定）。
5. Jev Score/Noul：相对 Score + 更低绝对 floor；P0 更低 Noul 门槛。
6. `CLEAR_P0_EXPRESSION` 0.45→0.40。
7. R4 一致率 43%→74%；R1/R2/R6→100%；DEFAULT_KEEP=0；R1 Grim / R6 nitr0 clutch 保留。

工作区未提交、未 push。v2–v4 目录保留。
