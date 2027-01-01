# Mirage 导播复核 · 2027-01-01

其他地图的 12 场对照见[换地图验证](cross-map-review.md)。

## 新增两场离线对照

两场均为本轮选定后首次跑分，没有调整 Rule 或规划器权重。按 64 tick/s、每 32 tick 决策、模拟播出延迟 30 秒重放。H 表示相对于播出时刻最多可看到的秒数。每格依次为击杀时命中数和动作全程命中数。命中只看选中的选手是否为交战双方之一，全程要求从动作开始到击杀一直满足条件。两项均为离线选人指标。

| Mirage | 击杀 | Rule | H0 | H5 | H10 | H20 | H30 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Rottweilers 对 Diamant M2 |152|102 / 75|91 / 66|139 / 127|139 / 129|139 / 129|139 / 129|
| Rare Atom 对 Last Bullet M1 |153|103 / 84|104 / 66|138 / 126|138 / 126|138 / 126|138 / 126|
| 新增合计 |305|205 / 159|195 / 132|277 / 253|277 / 255|277 / 255|277 / 255|
| 原校准场 Vitality 对 FURIA M1 |143|89 / 74|88 / 68|132 / 125|132 / 127|132 / 127|132 / 127|

新增比赛中，H20 相对 H0 多抓 90 次、漏掉 8 次，净增 82 次。H20 的 9525 个决策点里有 8147 个的规划数据延伸到 10 秒以外，最远 20 秒。H10、H20、H30 的选人轨迹逐点一致。校准场 H10 与 H20 有 16 个点选人不同，汇总两项命中数仍相同。有限样本支持优先实测 H10，尚不能确定最优延迟或断言多看 10 秒没有价值。

两份录像来自 blanchon/opencs2_dataset_demo 数据集，核对了 LFS SHA256 和解析后的时钟。新样本已用于评估，应记录为已见。原文件与原始回传保留在本地。

| 数据集路径 | SHA256 | 本地结果目录 |
|---|---|---|
| demos/shard-europe-e2593cb6/2392193/rottweilers-vs-diamant-m2-mirage.dem | 95f764aa60b0deab8b2ad3f212cc3a1cf3b0f2d544f14b64c564b71001a9c1d3 | rott01 |
| demos/shard-europe-0dd909b0/2392420/rare-atom-vs-last-bullet-m1-mirage.dem | 01ea9d1943467392ec481641f832858e74da5829b26cef571b1f8a0043333536 | rare03 |

Rare Atom 的 tick 0 和 128512 缺选手快照，第二处紧跟 tick 128511 的 round_start。显式开启 --allow-empty-boundary 后这两点所有组均输出空视角，回合号 0 为占位，不补未来帧。常规比赛中途缺帧仍报错。两场共 305 次击杀全部保留。

## 校准场实机差异

仅取两条 4 倍速实机轨迹的共同时间范围，排除末次击杀 177465。H20 在 142 次击杀中的离线命中 131 次，改用击杀前最近一次实机采样对应的发布时刻查离线轨迹为 130 次，实机已请求目标或当前视角为 130 次，实机已采样视角为 117 次。各步是汇总量，可能有得有失，不能按净差直接归因。

离线和实机都命中 114 次，仅离线命中 17 次，仅实机命中 3 次，两者都漏 8 次。17 次中 2 次在实机对应发布时刻离线选人也未命中，1 次在相同发布时刻选人不同，14 次有交战选手的切镜请求待确认。

在最近样本后 3 个 GSI 包内寻找唯一的受害者生命值从正数降到零的变化。14 次中，6 次目标视角先于死亡包出现，8 次与死亡同包。包内先后未知，回传时间也无法证明屏幕显示时间。后续包只用于诊断，主成绩保持 H0 77/142、H20 117/142。正常速度复测因失焦在第一回合中止，94 条记录仅用于检查时序字段。

### H0 命中而 H20 漏掉的五次

| 回合 | tick | 击杀 | H20 采样 | H20 请求或保持 | 复核 |
|---|---:|---|---|---|---|
|1|6280|yuurih → ZywOo|FalleN|FalleN|27 tick 后 FalleN 击杀 apEX|
|2|8932|ropz → YEKINDAR|flameZ|ropz|目标首次回传与死亡同包|
|10|78073|ropz → YEKINDAR|apEX|apEX|离线选 mezii，同样漏掉|
|11|84386|ZywOo → YEKINDAR|yuurih|flameZ|13 tick 后 flameZ 击杀 yuurih|
|21|174219|mezii → molodoy|yuurih|mezii|目标首次回传与死亡同包|

前后相邻的击杀只提供场景背景。下一轮要用正常速度连续记录收包、读钟、指令发出与实际画面，区分采样间隔、切镜执行和选人策略的影响。

## 本机复现

在仓库根目录使用已解析输入。每次离线基准需要新的输出目录。逐击杀核验依赖原校准场的完整 21 回合和本地原始日志。

```powershell
$env:PYTHONUTF8='1'; $py='.\.venv\Scripts\python.exe'; $dir='data/derived/cs2-phase2-inputs/vitality-vs-furia-m1-mirage'; & $py -B tools/cs2/diagnose_coverage.py --derived $dir --h0 data/derived/cs2-phase2-runs/show-20270101-200959 --h20 data/derived/cs2-phase2-runs/show-20270101-203937 --offline data/derived/benchmark/paired02 --output data/derived/benchmark/paired02/coverage.json
& $py -B tools/cs2/stream_benchmark.py --derived data/derived/cs2-phase2-inputs/rottweilers-vs-diamant-m2-mirage --out data/derived/benchmark/rott-repeat
& $py -B tools/cs2/stream_benchmark.py --derived data/derived/cs2-phase2-inputs/rare-atom-vs-last-bullet-m1-mirage --out data/derived/benchmark/rare-repeat --allow-empty-boundary
```
