# AgentOB Raw Demo Oracle Review — Liquid vs NRG Mirage R1–R6

## Scope
- Source: GitHub Release `demo-liquid-nrg-m2-mirage-v0`
- Raw demo: `liquid-vs-nrg-m2-mirage.dem`
- Verified SHA-256: `d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f`
- Map: `de_mirage`
- Analysis rounds: R1–R6
- Tick sampling: every 8 ticks
- Extra events parsed for oracle review: `weapon_fire`, `player_hurt`, `player_death`, bomb/round events
- Current Rule baseline rerun from repository main baseline `caaae788` (no Jev call)

## Raw parse
- Tick/player rows: 217,780
- Events: 3,768
- Tick range: 8–174,224
- R1–R6 kills: 47

## 1. Rule has predictive signal, but is not yet close to a top POV OB

For every kill in R1–R6, inspect the Rule POV 1/2/3 seconds before the kill. A hit means the camera is already on either the killer or victim.

| Horizon before kill | Rule exact POV coverage | Random-alive expected coverage |
|---|---:|---:|
| 3 s | 40.4% | 31.3% |
| 2 s | 48.9% | 32.6% |
| 1 s | 51.1% | 34.3% |

If the criterion is relaxed to “the current POV participates in *any* kill in the next 2 seconds”, Rule reaches **68.1%**, versus a random-alive expectation of **45.5%**.

Interpretation: the system is learning/encoding useful spatial-event signal. The gap over random is real. The current camera still misses about half of the exact kill POVs one second before the kill.

## 2. First-blood preparation is the clearest weakness

First kill of each round:

| Round | First kill | -3s Rule POV | -2s Rule POV | -1s Rule POV | Exact POV ready before kill? |
|---|---|---|---|---|---|
| R1 | nitr0 → NAF | Jorko | Sonic | Sonic | No |
| R2 | Grim → Jorko | malbsMd | Jorko | Jorko | Yes, from -2s |
| R3 | EliGE → nitr0 | Grim | Grim | Grim | No |
| R4 | EliGE → Grim | malbsMd | malbsMd | Jorko | No |
| R5 | malbsMd → hallzerk | Sonic | malbsMd | malbsMd | Yes, from -2s |
| R6 | EliGE → jeorge | JT | jeorge | jeorge | Yes, from -2s |

At **3 seconds before first blood, Rule is on neither killer nor victim in all 6 rounds**. At 2 seconds and 1 second it reaches 3/6.

This is directly relevant to the project goal of entering a valuable fight before it happens.

## 3. Global nearest-pair pruning is a structural bottleneck

Reimplemented the current `approaching_contact` idea from the raw tick state: select the globally nearest T–CT pair, then choose the more readable POV from that pair.

For the 47 kills:

| Horizon | Actual killer-victim pair is global nearest pair | Nearest-pair selected POV belongs to eventual kill pair |
|---|---:|---:|
| 5 s | 14.9% | 29.8% |
| 3 s | 27.7% | 48.9% |
| 2 s | 36.2% | 44.7% |
| 1 s | 42.6% | 48.9% |

Median rank of the eventual killer-victim pair among all cross-team distance pairs is about **3rd** at 1–3 seconds before the kill.

Therefore, keeping only one global nearest pair removes many events before Tree B/Jev can judge them. This confirms the need for **multiple spatially distinct Candidate Events**, rather than a single nearest-pair candidate.

## 4. `t_contact_s = nearest enemy distance / 250` is not calibrated enough to mean contact time

Using one-second samples from freeze end until the first enemy damage in R1–R6:

- samples: 96
- correlation between proxy and actual time-to-first-damage: **0.416**
- MAE: **4.73 s**
- mean bias (actual - predicted): **+2.28 s**
- R4 MAE: **9.99 s**

The proxy contains useful proximity signal, but should be treated as `distance_time_proxy`, not a literal prediction of engagement time.

### R4 failure case
At tick **21080**:
- nearest pair: NAF / Grim
- distance: ~1094 units
- distance/250 proxy: ~4.4 s
- Rule switches to Grim on `approaching_contact`
- actual next enemy damage: tick **21977**, about **14.0 s later**
- that first damage is also first blood: **EliGE → Grim**

The system briefly identifies a player who later becomes important, but the trigger is premature and the story cannot be held for 14 seconds without producing empty viewing time. It subsequently leaves the POV and misses the actual first blood.

This is a clean example of why geometry alone cannot determine contact timing. Relative velocity, reachable path, LOS/occlusion and map topology matter.

## 5. Multi-story competition is real in this demo

Across R1–R6:
- 47 total kills
- **34 kills** occur inside 15 multi-kill clusters where adjacent kills are no more than 2 seconds apart
- **7 of the 15 clusters have no repeated participant at all**

Examples include R1 with two unrelated kills 1.02 seconds apart, and another two unrelated kills 0.73 seconds apart.

This directly supports the AgentOB framing: a single main camera cannot simply “capture every kill”. The system needs event competition / editorial value, and later replay/delay can recover secondary events.

## 6. Current Decision Units on kill-adjacent samples

At 1 second before each of 47 kills:

| Winning unit | Samples | Exact killer/victim POV | POV participates in any kill in next 2s |
|---|---:|---:|---:|
| engagement_lock | 21 | 42.9% | 57.1% |
| approaching_contact | 10 | 40.0% | 70.0% |
| global_clutch | 9 | 100% | 100% |
| local_anchor | 6 | 33.3% | 66.7% |
| initiative | 1 | 0% | 0% |

`global_clutch` is robust, as expected. The uncertainty is concentrated in predictive contact / engagement / anchor selection.

## 7. First actual enemy damage

Rule is on one of the two players involved in the first enemy-damage event only in **R6** at one second before contact. R1–R5 are elsewhere.

This metric is intentionally secondary: first damage may be chip damage and need not be the best editorial event. It still demonstrates that the current early-round world model is not reliably predicting the first actual contact.

## Overall judgment

**Direction: valid. Current stage: proof of useful signal, not proof of professional-OB quality.**

The raw demo shows measurable lift over random POV selection. It also reveals that the dominant error is upstream:

1. Tree A/contact timing is too geometry-heavy.
2. Candidate generation prunes to one global nearest pair too early.
3. Early-round / initiative rules do not reliably identify first-blood POV several seconds in advance.
4. P0/Engagement Lock can preserve a locally active story while a higher-value simultaneous story happens elsewhere.

The next research step should focus on Candidate Event generation and world-state prediction before expanding Jev authority or tuning Jev thresholds.

## Recommended next experiment

For each tick, generate top-K **spatially distinct** event candidates (e.g. K=3), each with:
- participants / area
- relative velocity / closing speed
- path-aware distance or map-topology distance
- facing / LOS proxy
- recent gunfire / damage / utility
- local numerical pressure
- expected event horizon

Then let Tree B rank these competing events and select the POV. Evaluate on previously unseen rounds with:
- first-blood POV coverage at 1/2/3s lead
- any-high-value-event coverage within next 2/3s
- empty-wait duration
- early-cut rate
- switch rate / dwell
- narrative continuity

Do not tune against R1–R6 further; treat them as development rounds.
