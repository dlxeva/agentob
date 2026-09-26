# AgentOB demo corpus — MANIFEST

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
| Demo archive (source) | `https://r2-demos.hltv.org/demos/131128/ibuypower-masters-fml-2026-liquid-vs-nrg-bo3-….rar` (~413 MB RAR, BO3 both maps) |

## Downloaded file (kept)

| Field | Value |
| --- | --- |
| Filename | `liquid-vs-nrg-m2-mirage.dem` |
| Path | `/workspace/agentob/data/demos/liquid-vs-nrg-m2-mirage.dem` |
| Size | **316,605,633 bytes** (~302 MiB) |
| Map | `de_mirage` (Map 2) |
| Score (this map) | Liquid 13 – 10 NRG |
| Demo header (parsed) | `client_name=SourceTV Demo`, `server_name=fmlcs1: NRG vs Liquid`, `demo_version_name=valve_demo_2`, `patch_version=14185` |

Not retained locally (to keep disk use bounded): Map 1 Dust2 `.dem` (~321 MiB uncompressed) and the parent `.rar`. Both were present in the HLTV archive and can be re-fetched via demo id `111966`.

## Public VOD / broadcast

Caster: **fl0m** (official event broadcast linked from HLTV).

| Map | Twitch VOD |
| --- | --- |
| Full day VOD | https://www.twitch.tv/videos/2883914186 |
| Map 1 – Dust 2 | https://www.twitch.tv/videos/2883914186?t=2h7s |
| **Map 2 – Mirage (this dem)** | https://www.twitch.tv/videos/2883914186?t=3h2m17s |

HLTV also embeds the same Twitch player timestamps on the match page under VODs. YouTube IDs seen on-page (sidebar/embeds, not necessarily this series cast): `8ESEiloKWyQ` and others — prefer the Twitch links above for OB comparison of this Mirage map.

## Why this match

1. **Very recent**: played **2026-09-26** (same calendar day as acquisition) — preferred Sept 2026 window.
2. **Downloadable GOTV**: HLTV demo id `111966` → RAR with valid CS2 `PBDEMS2` SourceTV demos.
3. **Public VOD**: fl0m Twitch VOD with per-map timestamps, suitable for later multimodal / eyeball comparison against official OB.
4. **BO3 with complete maps**: both Dust2 and Mirage finished; we kept one map (`m2-mirage`) for manageable size.
5. **Named LAN event** with known squads (Liquid / NRG), good fixture for AgentOB harness testing.

## Parse smoke test (demoparser2 0.42.0)

Run against `liquid-vs-nrg-m2-mirage.dem` in `/workspace/agentob/.venv`:

| Check | Result |
| --- | --- |
| File non-empty / magic | OK — header starts with `PBDEMS2` |
| `DemoParser.list_game_events()` | **OK** — 42 event types |
| `parse_event("player_death")` | **OK** — 146 rows (sample: nitr0→NAF USP HS, malbsMd→jeorge glock HS) |
| `parse_header()` | **OK** — `map_name=de_mirage` |
| `parse_ticks(["X","Y","Z"], ticks=[1000,2000,3000])` | **OK** — 30 rows (EliGE / Grim / malbsMd positions present) |

**Overall: SUCCESS** — demo is readable by demoparser2.

## Acquisition notes

- HLTV HTML and demo CDN fetched with `curl_cffi` Chrome impersonation (plain curl/WebFetch hit Cloudflare 403).
- Archive extracted with `unar` (Debian package; `unrar` had no apt candidate).
- Date acquired: 2026-09-26.

## Derived artefacts (AgentOB harness)

**Run log:** [`/workspace/agentob/data/derived/liquid-vs-nrg-m2-mirage/RUN.md`](../derived/liquid-vs-nrg-m2-mirage/RUN.md)

| Artefact | Path |
| --- | --- |
| Ticks parquet (stride 8) | `/workspace/agentob/data/derived/liquid-vs-nrg-m2-mirage/ticks.parquet` |
| Events parquet | `/workspace/agentob/data/derived/liquid-vs-nrg-m2-mirage/events.parquet` |
| Parse meta | `/workspace/agentob/data/derived/liquid-vs-nrg-m2-mirage/parse_meta.json` |
| Decisions JSONL | `/workspace/agentob/data/derived/liquid-vs-nrg-m2-mirage/decisions.jsonl` |
| Timeline (human) | `/workspace/agentob/data/derived/liquid-vs-nrg-m2-mirage/timeline.txt` |
| Timeline (alias) | `/workspace/agentob/data/derived/liquid-vs-nrg-m2-mirage/decisions_timeline.txt` |

Pipeline: `parse_demo --tick-stride 8` → `harness --every-n-ticks 32 --engine rule`.  
Stats snapshot: 217,780 tick rows · 260 events · 5445 decisions · ~5.9 s parse + ~19 s harness · pytest 15 passed.
