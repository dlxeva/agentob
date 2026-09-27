# AgentOB demo corpus — MANIFEST

本仓库的开发样本是 **Liquid vs NRG · Mirage（地图 2）**。`.dem` 约 302 MiB，超过 GitHub 普通 blob 的 100 MiB 上限，**不进 git 历史**，也不使用 Git LFS。文件以 **GitHub Release 资产** 发布。克隆仓库之后，下载到 `data/demos/`。`.gitignore` 继续忽略 `data/demos/*.dem`。

分析整条路径（解析 → parquet → Rule vs Jev → 评测 → 双视角 → 画面优先审片）见 [`docs/analysis-toolkit-v0.md`](../../docs/analysis-toolkit-v0.md)。

## 下载（首选：Release）

| 项 | 值 |
| --- | --- |
| Release | https://github.com/dlxeva/agentob/releases/tag/demo-liquid-nrg-m2-mirage-v0 |
| Tag | `demo-liquid-nrg-m2-mirage-v0` |
| 资产名 | `liquid-vs-nrg-m2-mirage.dem` |
| 直接下载 | https://github.com/dlxeva/agentob/releases/download/demo-liquid-nrg-m2-mirage-v0/liquid-vs-nrg-m2-mirage.dem |
| 放到 | `data/demos/liquid-vs-nrg-m2-mirage.dem` |
| 大小 | **316,605,633** 字节（约 302 MiB） |
| SHA256 | `d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f` |

SHA256 是该 Release 资产的 digest（撰写本文时 tag `demo-liquid-nrg-m2-mirage-v0` 上的 `liquid-vs-nrg-m2-mirage.dem`）。若资产被替换，以 Release 页面上的 digest 为准。

```bash
mkdir -p data/demos
curl -L -o data/demos/liquid-vs-nrg-m2-mirage.dem \
  https://github.com/dlxeva/agentob/releases/download/demo-liquid-nrg-m2-mirage-v0/liquid-vs-nrg-m2-mirage.dem

sha256sum data/demos/liquid-vs-nrg-m2-mirage.dem
# d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f  data/demos/liquid-vs-nrg-m2-mirage.dem

# 可选：用已登录的 gh
gh release download demo-liquid-nrg-m2-mirage-v0 \
  --repo dlxeva/agentob \
  --pattern liquid-vs-nrg-m2-mirage.dem \
  --dir data/demos
```

下载后不要 `git add` 这个文件。`data/demos/*.dem` 已被忽略。

## HLTV 回退

Release 不可用时，从 HLTV 重下同一场 GOTV，解出 Mirage，放到上面的路径，再用同一 SHA256 核对。

| 项 | 值 |
| --- | --- |
| HLTV match | https://www.hltv.org/matches/2398289/liquid-vs-nrg-ibuypower-masters-fml-2026 |
| HLTV demo id | `111966` |
| 压缩包 | demo id `111966` 对应的 RAR（约 413 MB，BO3 两张图都在里面） |
| 保留 | 只留 Mirage，命名为 `data/demos/liquid-vs-nrg-m2-mirage.dem` |
| 不保留 | Map 1 Dust2 `.dem`（未压缩约 321 MiB）和父级 `.rar` |

当时抓取笔记（2026-09-26）：HLTV 页面和 demo CDN 用 `curl_cffi` 的 Chrome 伪装才能过（普通 curl 会遇到 Cloudflare 403）。压缩包用 `unar` 解出。核对通过的条件是：大小 316,605,633 字节，SHA256 与上表一致，文件头为 `PBDEMS2`。

## 文件身份

| Field | Value |
| --- | --- |
| Filename | `liquid-vs-nrg-m2-mirage.dem` |
| Repo path (local only) | `data/demos/liquid-vs-nrg-m2-mirage.dem` |
| Size | **316,605,633 bytes** (~302 MiB) |
| Map | `de_mirage` (Map 2) |
| Score (this map) | Liquid 13 – 10 NRG |
| Demo header (parsed) | `client_name=SourceTV Demo`, `server_name=fmlcs1: NRG vs Liquid`, `demo_version_name=valve_demo_2`, `patch_version=14185` |

## Selected match

| Field | Value |
| --- | --- |
| Event | iBUYPOWER Masters FML 2026 (Las Vegas, NV, US) |
| Match | Liquid vs NRG |
| Date | 2026-09-26 (26th of September 2026) |
| Stage | Group A winners' match |
| Format | Best of 3 (LAN) |
| Result | **Liquid 2–0 NRG** |
| Maps | Dust2 **13–11** (NRG pick); Mirage **13–10** (Liquid pick); Nuke not played |
| Veto | 1. NRG removed Anubis · 2. Liquid removed Ancient · 3. NRG picked Dust2 · 4. Liquid picked Mirage · 5. NRG removed Inferno · 6. Liquid removed Cache · Dust2 leftover N/A (played as M1) |
| HLTV match | https://www.hltv.org/matches/2398289/liquid-vs-nrg-ibuypower-masters-fml-2026 |
| HLTV event | https://www.hltv.org/events/9187/ibuypower-masters-fml-2026 |
| HLTV demo id | `111966` |

## Public VOD / broadcast

Caster: **fl0m** (official event broadcast linked from HLTV).

| Map | Twitch VOD |
| --- | --- |
| Full day VOD | https://www.twitch.tv/videos/2883914186 |
| Map 1 – Dust 2 | https://www.twitch.tv/videos/2883914186?t=2h7s |
| **Map 2 – Mirage (this dem)** | https://www.twitch.tv/videos/2883914186?t=3h2m17s |

HLTV also embeds the same Twitch player timestamps on the match page under VODs. YouTube IDs seen on-page (sidebar/embeds, not necessarily this series cast): `8ESEiloKWyQ` and others — prefer the Twitch links above for OB comparison of this Mirage map.

## Why this match

1. **Very recent**: played **2026-09-26** — preferred Sept 2026 window.
2. **Downloadable GOTV**: HLTV demo id `111966` → RAR with valid CS2 `PBDEMS2` SourceTV demos. The Mirage file is also the Release asset above.
3. **Public VOD**: fl0m Twitch VOD with per-map timestamps, suitable for later multimodal / eyeball comparison against official OB.
4. **BO3 with complete maps**: both Dust2 and Mirage finished; we ship one map (`m2-mirage`).
5. **Named LAN event** with known squads (Liquid / NRG), the development fixture for the AgentOB harness.

## Parse smoke test (demoparser2 0.42.0)

Historical check against this file (2026-09-26). Re-run after download if you want to confirm the asset:

| Check | Result |
| --- | --- |
| File non-empty / magic | OK — header starts with `PBDEMS2` |
| `DemoParser.list_game_events()` | **OK** — 42 event types |
| `parse_event("player_death")` | **OK** — 146 rows (sample: nitr0→NAF USP HS, malbsMd→jeorge glock HS) |
| `parse_header()` | **OK** — `map_name=de_mirage` |
| `parse_ticks(["X","Y","Z"], ticks=[1000,2000,3000])` | **OK** — 30 rows (EliGE / Grim / malbsMd positions present) |

**Overall: SUCCESS** — demo is readable by demoparser2.

## Derived artefacts

解析产物在 `data/derived/liquid-vs-nrg-m2-mirage/`（gitignore：parquet、jsonl、对照目录都不进 git）。用 [`docs/analysis-toolkit-v0.md`](../../docs/analysis-toolkit-v0.md) 里的命令在本机再生，不要把 derived 树提交进来。

当时一次完整 Rule harness 的统计（stride 8 ticks，`--every-n-ticks 32`）：217,780 tick rows · 260 events · 5445 decisions · 约 5.9 s parse + 约 19 s harness。这些数字是那次运行的记录，不是仓库里的文件。
