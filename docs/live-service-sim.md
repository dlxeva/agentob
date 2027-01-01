# 延迟服务与播放脚本联调（模拟镜头）· 2027-01-01

Liquid–NRG Mirage（公开 Release 里的 demo，SHA256 d619e3c0…，已多次使用，不是盲测集），整场 5444 个采样点、146 次击杀。走真实的 TCP 服务、Rule、规划器和切镜确认逻辑。游戏时钟、镜头和 0.25 秒切镜延迟是模拟的，每 0.5 秒采样一次。没有运行 CS2。

| 模式 | 击杀时命中 | 动作全程 | 完全漏掉 | 回合内切镜 |
|---|---:|---:|---:|---:|
| nodelay | 74/146 | 59/146 | 43 | 399 |
| delayed（前瞻 10 秒） | 126/146 | 113/146 | 14 | 352 |

命中指模拟镜头上的选手是交战双方之一，不代表画面好看。两种模式的差距来自看到未来，不能当作预测能力。delayed 搭配 --horizon 0 与 nodelay 的镜头轨迹摘要一致，说明多到达的数据没有进入决策。

```
python tools/cs2/service_sim.py --derived <解析目录> --mode nodelay --out <新目录>
python tools/cs2/service_sim.py --derived <解析目录> --mode delayed --out <新目录>
```

这次用真实数据发现并修复：比赛开头缺选手快照时，发送端附带的内部标记会让服务拒收整条流。

待实机验证：Windows 上 --mode 的启停、正常播放速度、窗口焦点。实机对照用 `compare_stream_runs.py --h0 <nodelay 目录> --h20 <delayed 目录> --horizon 10`。该工具目前只接受 21 回合的校准场。
