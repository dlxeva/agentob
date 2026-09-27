# First Blood Pre-roll v0

English: the hard predictive metric for Tree A. Did the Rule camera already stand on the killer or the victim *before* the round's first `player_death`? `agree(Rule↔Jev)` stays a diagnostic (same final action), not a quality score. R1–R6 are development rounds. Do not retune `CLEAR_P0` or Jev thresholds to chase the 0/6.

中文：树 A 的硬预测指标。回合第一次 `player_death` 之前，Rule 镜头是否已经在击杀者或死者身上？`agree(Rule↔Jev)` 只说明两边最终动作是否相同，不是质量分。R1–R6 是开发回合。不要为了把 0/6 刷掉去拧 `CLEAR_P0` 或 Jev 阈值。

## Definition

For each round, take the first `player_death`. At 3s, 2s, and 1s before that tick (tick rate 64 unless a log says otherwise), read the Rule POV (`target_player_id` of the latest decision at or before the sample tick).

A hit is: POV is the killer or the victim. Anything else is a miss, including a teammate in the same fight.

| Lead | Question |
| --- | --- |
| −3s | Is Rule already on the first-blood pair? |
| −2s | Same, two seconds out |
| −1s | Same, one second out |

Kill pre-roll asks the same question for **every** kill, not only the first. Random-alive expected coverage is the audit's baseline for "pick a living player at random", not a second product score.

## R1–R6 baseline (audit, pre Candidate Set)

Source: [`oracle-raw-demo-r1-r6/`](oracle-raw-demo-r1-r6/README.md). Rule rerun from `caaae788`, no Jev call. 6 rounds, 47 kills.

### First Blood Pre-roll

| Round | First kill | −3s | −2s | −1s |
| --- | --- | --- | --- | --- |
| R1 | nitr0 → NAF | Jorko miss | Sonic miss | Sonic miss |
| R2 | Grim → Jorko | malbsMd miss | Jorko hit | Jorko hit |
| R3 | EliGE → nitr0 | Grim miss | Grim miss | Grim miss |
| R4 | EliGE → Grim | malbsMd miss | malbsMd miss | Jorko miss |
| R5 | malbsMd → hallzerk | Sonic miss | malbsMd hit | malbsMd hit |
| R6 | EliGE → jeorge | JT miss | jeorge hit | jeorge hit |

**−3s 0/6, −2s 3/6, −1s 3/6.** At three seconds before first blood, Rule is on neither player in every development round.

### Kill pre-roll (Rule vs random-alive)

| Lead | Rule exact POV | Random-alive expected |
| --- | ---: | ---: |
| −3s | 40.4% (19/47) | 31.3% |
| −2s | 48.9% (23/47) | 32.6% |
| −1s | 51.1% (24/47) | 34.3% |

Rule is above random. It still misses about half of exact kill POVs one second out. Relaxing the question to "POV is in any kill in the next 2 seconds" reached 68.1% vs 45.5% random in the same review; that number is context, not the hard metric.

### Nearest-pair ceiling (why Top-K exists)

Global nearest T–CT pair equals the true kill pair:

| Lead | Pair is global nearest | Nearest-pair POV is in the kill pair | Median rank of the true pair |
| --- | ---: | ---: | ---: |
| −5s | 14.9% | 29.8% | 4 |
| −3s | 27.7% | 48.9% | 3 |
| −2s | 36.2% | 44.7% | 3 |
| −1s | 42.6% | 48.9% | 3 |

Keeping only one nearest pair drops the true fight before Tree B can see it. Candidate Event Set v1 keeps up to K=3 spatially distinct pairs. Jev still chooses POVs for **one** primary event. Multi-event Choice is the next Tree B step, not this metric's implementation.

`distance / 250` (`t_contact_s`, now also `distance_time_proxy`) correlates with time-to-first-damage at about 0.416, MAE about 4.73s, on 96 one-second samples from freeze end to first enemy damage. It is a proximity proxy.

## R4 tick 21080 (do not threshold this away)

Named regression: `r4_tick_21080_naf_grim`.

At tick **21080** the global nearest pair was **NAF / Grim**, about **1094** units apart. `distance/250` said about **4.4s**. Rule switched to Grim on `approaching_contact`. The next real enemy damage was tick **21977**, about **14.0s** later (`(21977 − 21080) / 64`). That damage is also first blood: **EliGE → Grim**.

The camera found a player who mattered later, then left, and missed the actual first blood. Shortening `CONTACT_DISTANCE` under 1094, or nudging `CLEAR_P0_EXPRESSION`, would hide the row without teaching the model when contact happens. The fixture comment in `tests/test_candidate_set.py` exists so that "fix" fails review. LOS and nav distance stay null until a later pass.

## Evaluator

No `.dem` and no `TYPESAFE_API_KEY` for the golden check:

```bash
python -m agentob.eval_preroll --check-golden
# same entry point:
python scripts/eval_first_blood_preroll.py --check-golden
```

That reads:

- `docs/oracle-raw-demo-r1-r6/rule_kill_preroll_eval.csv`
- `docs/oracle-raw-demo-r1-r6/oracle_kill_precontact.csv`

and checks the tables above. A mismatch exits 1.

From a Rule `decisions.jsonl` plus `events.parquet` (or events json/jsonl), the same module scores whatever log you pass. Sample tick is `death_tick - seconds * tick_rate`. That grid is the harness grid, not the audit CSV's snap ticks, so a fresh log will not byte-match the CSV. Compare rates; do not overwrite the CSV to make a new Rule look like the baseline.

```bash
python -m agentob.eval_preroll \
  --decisions data/derived/liquid-vs-nrg-m2-mirage/decisions.jsonl \
  --events data/derived/liquid-vs-nrg-m2-mirage/events.parquet
```

Deaths need `player_death` plus attacker and victim names. Round comes from a `round` column or from `round_start` order. First blood is the earliest death in each round.

## Regenerate from the Release demo

Do not commit the demo or parquet.

```bash
mkdir -p data/demos data/derived
curl -L -o data/demos/liquid-vs-nrg-m2-mirage.dem \
  https://github.com/dlxeva/agentob/releases/download/demo-liquid-nrg-m2-mirage-v0/liquid-vs-nrg-m2-mirage.dem
echo 'd619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f  data/demos/liquid-vs-nrg-m2-mirage.dem' | sha256sum -c -

python -m agentob.parse_demo \
  data/demos/liquid-vs-nrg-m2-mirage.dem \
  -o data/derived/liquid-vs-nrg-m2-mirage \
  --tick-stride 8

python -m agentob.harness \
  --ticks data/derived/liquid-vs-nrg-m2-mirage/ticks.parquet \
  --events data/derived/liquid-vs-nrg-m2-mirage/events.parquet \
  --every-n-ticks 32 \
  --engine rule \
  --quiet \
  -o data/derived/liquid-vs-nrg-m2-mirage

python -m agentob.eval_preroll \
  --decisions data/derived/liquid-vs-nrg-m2-mirage/decisions.jsonl \
  --events data/derived/liquid-vs-nrg-m2-mirage/events.parquet
```

`parse_demo` now also requests `player_hurt` and `weapon_fire`. An old parquet without those columns still runs; activity flags stay false until you re-parse. Full path from demo to compare: [`analysis-toolkit-v0.md`](analysis-toolkit-v0.md).
