# Real Mirage v4: learned contact ranker (v3 variant (a)) wired into the director behind a flag

## 0. Pre-registration (frozen before any flag-on director run)

Written 2026-10-02 (Asia/Shanghai) after: the flag was implemented, the default-output golden test passed, and live-vs-offline
feature parity was checked on held-out snapshots (model-input parity only; no director metric). No flag-on harness run and no
First Blood evaluation of either arm had been computed when this section was frozen.

**Arms.** Both: `python -m agentob.harness --ticks … --events … --every-n-ticks 32 --engine rule --quiet`.
- OFF = default (no flag; `--contact-ranker distance`). Must be byte-identical (sha256 of decisions.jsonl) to the f94eb1e harness
  output on the same inputs; if not, the run is invalid.
- ON = `--contact-ranker pair_gbdt_v3a --contact-ranker-model /workspace/agentob-corpus/models/pair_gbdt_v3a.pkl`
  (artifact sha256 `da1b96bb8473723aee7a8b971368021b7b1b5f0605fd4c4d1d792dfde08aa158`, train split only, frozen v2 hyperparameters).
  ON changes only the order of approaching-contact pairs that already passed `CONTACT_DISTANCE`: pairs sorted by −p (ties: distance,
  ids) before the spatially-distinct Top-K pick, and `-p` replaces `selection_distance` as the within-unit key in `_primary_sort_key`
  (P0 unit rank and clear_p0 still come first). K, CONTACT_DISTANCE, expression filter, CLEAR_P0, RuleBaseline guards, Jev: unchanged.
- Inputs: corpus v2 `derived-v2/*` (stride 32) for validation (10 IEM Rio maps) and test (5 Sept FML maps); Liquid–NRG
  `derived-v4/liquid-vs-nrg-m2-mirage-s8` (docs recipe, `--tick-stride 8`), development only.

**Metric (repo First Blood Pre-roll, `eval_preroll` semantics).** For each round's first `player_death` with both attacker and victim
names: sample tick = death tick − s·64; POV = `target_player_id` of the latest decision at or before it; hit = POV is attacker or
victim (names). Round label = ticks.parquet `round` at the latest frame ≤ death tick (the director's own round); deaths before the
first `round_freeze_end` excluded. (The stock CLI labels rounds by `round_start` order, which is offset by warm-up starts on these
parses; its totals are reported alongside for completeness. Liquid–NRG R1–R6 first kills under the v4 rule equal the audit table.)

**Primary (single).** Test split, FB pre-roll at −3 s: Δ = hit-rate(ON) − hit-rate(OFF), paired over the same first-blood rounds
pooled across the 5 test maps. 95% CI: round-cluster percentile bootstrap, 2000 resamples of rounds with replacement,
`numpy.random.default_rng(0)`. Verdict: improvement if CI lower > 0; harm if CI upper < 0; otherwise no detectable change.
Descriptive alongside: discordant rounds (ON-only hits, OFF-only hits) and exact two-sided sign-test p.

**Secondary (descriptive, no multiplicity correction).** Same contrast on validation and on validation+test; −2 s and −1 s;
kill pre-roll (every kill) at −3/−2/−1 s with round-cluster bootstrap; Liquid–NRG R1–R6 counts (development, reported separately,
not used for any decision) and Liquid–NRG all rounds.

**Side effects (per arm, per split; Δ per round with the same bootstrap where stated).**
- switches = decisions with action SWITCH (Δ switches/round, CI);
- ping-pong = `metrics.ping_pong_rate(window_ticks=128).ping_pong_pairs`;
- dwell-guard violations = SWITCH decisions < 192 ticks after the previous SWITCH with no hard code (DEAD_POV, INVALID_POV,
  INVALID_TARGET) in reason_codes; plus count of decisions whose editorial `soft_overridden` is non-empty (CLEAR_P0 overrides);
- dead-POV = decisions with reason DEAD_POV (camera found on a dead player), and decisions whose target is not alive at that tick
  (must be 0);
- DEFAULT_KEEP rate; post-plant clutch adherence (`eval_metrics.facts_from_builder` + `postplant_clutch_report`, summed keep/total).

**PR-worthiness rule (fixed now).** (1) Flag-OFF infrastructure is PR-worthy only if OFF is byte-identical to f94eb1e on all 16
inputs, the golden test passes, and full pytest passes. (2) Recommending the flag ON by default needs: primary CI lower > 0 AND no
side-effect regression larger than +20% relative on test for ping-pong pairs, dwell-guard violations, or DEAD_POV count, AND zero
dead-target decisions. Anything else means: keep OFF by default.

**Not done / not claimed.** No tuning after seeing results; one run per arm. No Jev arm (no TYPESAFE_API_KEY). Not watch quality.

---

*(Everything below was written after the runs. Section 0 above is byte-identical to `prereg-v4-frozen.md`,
sha256 `37ce4469f3792f6bae9a3df10264b1974e48bcfe92e9b8fce0308544e453bc20`, frozen 2026-10-02 01:10 Asia/Shanghai, before any flag-on run.)*

## 1. What was built (local commit `cf37bb78c6f9acce35880b68f50f7fb549b4c5e0` on `local/real-mirage-v0`, parent f94eb1e)

| File | Role |
| --- | --- |
| `src/agentob/contact_ranker.py` (new) | Live features (copy of the offline v3 definitions; no offline-module import), sha256-pinned loader, registry. |
| `src/agentob/candidates.py` | With the ranker on: gated pairs sorted by −p before `_spatially_distinct_pairs`; `-contact_rank_score` replaces `selection_distance` in `_primary_sort_key` inside the contact unit. Default path untouched. |
| `src/agentob/state_builder.py` | Opt-in `lookback_ticks` → `meta['lookback_positions']` at exactly frame − 32 (< T). |
| `src/agentob/harness.py` | `--contact-ranker distance\|pair_gbdt_v3a` (default distance), `--contact-ranker-model PATH`. |
| `models/contact_ranker_pair_gbdt_v3a.{card.json,md}` | Model card; artifact sha256 `da1b96bb…a158` (459,794 B, **not committed**, at `/workspace/agentob-corpus/models/pair_gbdt_v3a.pkl`). |
| `scripts/export_contact_ranker_v3a.py` | Re-fit on train only and pickle. |
| `docs/contact-ranker-v0.md` | Usage, causality, state-source gap. |
| `tests/test_contact_ranker.py`, `tests/default_output_golden.py`, `tests/fixtures/default_output_golden/golden.json` | 47 tests (below). |

**State-source check.** `StateBuilder.at(T)` already gives positions, yaw/pitch, weapon, alive, `since_freeze_end`, phase. It did
**not** give a fixed 32-tick history (`prev_positions` = previous sample at parse stride: 8 ticks for Liquid–NRG, 32 for corpus v2).
Minimal causal addition: opt-in `lookback_ticks=32`, enabled only with the flag. Requires a parse stride dividing 32.
Not plumbed into `r1_compare` (no Jev arm possible anyway: no TYPESAFE_API_KEY).

**Parity.**
- Export: validation fixed-snapshot R@3 = 0.7992341356673961, identical to the v3 `gbdt_full_nodmg` value.
- Live vs offline table on real held-out data (60 random snapshots × 15 val/test maps, 14,977 pairs): max |feature diff|
  1.8e-15, 0 categorical mismatches, max |p diff| 0.0 (`v4/parity_live_vs_table.json`).
- Unit test: synthetic stream through adapter `_snapshot_at` + kernel `pair_features` + scorer `_matrix` vs live module; weapon
  buckets vs adapter on 36 names.

**Default unchanged.** (a) Golden (generated from f94eb1e before any src change): DU fixtures Rule/Passthrough decisions,
DU candidates, a seeded synthetic Mirage stream (362 Rule decisions, candidates, Tree A), Jev with the fake client on the committed
R1 Tree A fixture: all byte-identical after the change. (b) Real data: flag-OFF `decisions.jsonl` sha256 equals the f94eb1e
harness output on **all 16** inputs (Liquid–NRG + 10 validation + 5 test). (c) `eval_preroll --check-golden` exit 0.
**Full pytest: 309 passed** (262 before + 47 new).

## 2. Primary result (pre-registered): no detectable change

Test split, 5 Sept FML maps, 111 first-blood rounds, FB pre-roll −3 s:

| Arm | Hits | Rate |
| --- | ---: | ---: |
| OFF (distance) | 47/111 | 42.3% |
| ON (pair_gbdt_v3a) | 46/111 | 41.4% |
| **Δ ON − OFF** | | **−0.009 [−0.063, +0.036]** |

Discordant rounds: ON-only hits 4, OFF-only hits 5, sign test p = 1.00. Per the frozen rule, **no detectable change**.

## 3. Secondary (descriptive)

FB pre-roll (paired round bootstrap, 2000, seed 0):

| Split (rounds) | −3 s OFF→ON, Δ [CI] | −2 s | −1 s |
| --- | --- | --- | --- |
| test (111) | 47→46, −0.009 [−0.063, +0.036] | 47→46, −0.009 [−0.054, +0.036] | 46→52, +0.054 [−0.009, +0.117] |
| validation (208) | 96→98, +0.010 [−0.029, +0.048] | 102→102, 0.000 [−0.038, +0.038] | 107→112, +0.024 [−0.014, +0.067] |
| validation+test (319) | 143→144, +0.003 [−0.028, +0.038] | 149→148, −0.003 [−0.031, +0.025] | 153→164, +0.034 [+0.003, +0.069] |

Kill pre-roll (every kill, round-cluster bootstrap):

| Split (kills) | −3 s | −2 s | −1 s |
| --- | --- | --- | --- |
| test (747) | 379→375, −0.005 [−0.021, +0.011] | 400→405, +0.007 [−0.010, +0.024] | 424→440, +0.021 [+0.007, +0.038] |
| validation (1398) | 702→706, +0.003 [−0.008, +0.014] | 767→764, −0.002 [−0.012, +0.008] | 830→845, +0.011 [−0.001, +0.022] |
| validation+test (2145) | 1081→1081, 0.000 [−0.009, +0.009] | 1167→1169, +0.001 [−0.008, +0.010] | 1254→1285, +0.014 [+0.005, +0.024] |

The −1 s signals are secondary, uncorrected for the 18 secondary contrasts, and −1 s is mostly after contact has started. Read them as
hypothesis-generating only.

**Liquid–NRG (development, separate; not used for any decision).**
- R1–R6 FB OFF: −3 s 1/6, −2 s 3/6, −1 s 3/6. ON: 1/6, 3/6, 4/6 (only R4 −1 s changes: Jorko→EliGE).
- −3 s POVs (OFF = ON): Jorko, Jorko✓, Grim, malbsMd, Sonic, JT.
- The audit's **0/6** was the pre-Candidate-Set Rule (caaae788) on the audit snap grid. The current f94eb1e Rule, run with the docs
  recipe (stride 8, every 32), already gets R2 at −3 s. That is the OFF baseline here; it is not a ranker effect.
- All 23 rounds: FB −3 s 8→9; −2 s 10→11; −1 s 12→14. Kills −3 s 62→69/146.
- The stock `eval_preroll` CLI totals equal these per-map counts on every input.

## 4. Side effects (test, 111 rounds / 27,722 decisions per arm; validation in brackets)

| | OFF | ON | rel. |
| --- | ---: | ---: | ---: |
| switches | 2430 [5102] | 2548 [5366] | +4.9% [+5.2%] |
| switches/round Δ | | +1.06 [+0.60, +1.48] ([+1.24 [+0.87, +1.66]]) | |
| ping-pong pairs (128 t) | 114 [253] | 122 [268] | +7.0% [+5.9%] |
| dwell-guard violations (SWITCH <192 t after previous, no hard code) | 951 [2079] | 1011 [2155] | +6.3% [+3.7%] |
| CLEAR_P0 soft overrides | 550 [1284] | 604 [1359] | +9.8% [+5.8%] |
| DEAD_POV decisions | 228 [485] | 234 [505] | +2.6% [+4.1%] |
| target dead at decision tick | 0 [44] | 0 [44] | = |
| DEFAULT_KEEP | 619 [1221] | 619 [1221] | = |
| post-plant clutch adherence | 1577/1577 [1780/1780] | 1577/1577 [1780/1780] | = |

- **Switching.** The ranker makes the camera switch slightly more: about +1 switch/round, CI excludes 0. Ping-pong, dwell-guard
  violations and soft overrides rise about +4 to +10%, under the pre-registered +20% guardrail.
- **Dead targets.** The 44 validation dead-target decisions (in both arms) all fall in frames where no player is alive
  (end-of-demo / round-end frames; 88/88 checked). The guard keeps the camera with DEAD_POV because there is no live target. This
  is pre-existing and arm-independent.

## 5. Post-hoc diagnosis (NOT pre-registered): where the ranking gain goes

At the decision in force at FB −3 s (`v4/v4_diag.json`, `v4/v4_diag_ci.json`):
- **The ranker works inside the director.** The true FB pair is contact-set index 0:
  - test 24→38/111, Δ +0.126 [+0.045, +0.216];
  - validation 61→85/208, Δ +0.115 [+0.048, +0.183];
  - Liquid–NRG 4→10/23.

  The true pair is in the contact set at all: test 28→41, validation 80→98.
- **But approaching_contact is rarely the winning unit at that moment.** In 111 test rounds the winning unit was:
  - local_anchor 47;
  - approaching_contact 33;
  - engagement_lock 19–20;
  - early_round 10.

  Validation: local_anchor 99 vs approaching_contact 56 of 208. The unit ladder ranks local_anchor (3) above approaching_contact (5),
  and the learned order is never consulted when a higher unit wins.
- **And the camera mostly holds.** 95 (OFF) / 91 (ON) of 111 test −3 s decisions are KEEP. Dwell/hysteresis keeps an earlier POV
  even when the set's top pair changes.
- **Conclusion (post-hoc).** The v3 pair-ranking gain survives into the director's Top-K set but is mostly blocked downstream: unit
  precedence first, then KEEP/dwell. It does not reach the camera at −3 s.

## 6. Verdict

- **Primary: no detectable change** in First Blood Pre-roll −3 s on test (Δ −0.009 [−0.063, +0.036]). The offline pair-ranking gain
  does not, by this wiring alone, move the director's −3 s camera.
- **Infrastructure: meets the pre-registered flag-OFF bar.** Byte-identical default on fixtures and 16 real inputs, causal features
  with exact live/offline parity, 309 tests pass.
- **Default-ON: not recommended** (primary CI lower bound ≤ 0). Side effects are a small switch-rate increase within guardrails.
- Not claimed: watch quality, a Jev effect, generality beyond Mirage / these patches.

## 7. Recommended next step

1. **PR-worthiness for main.** The flag-OFF infrastructure (lookback opt-in, ranker module, golden default test) is reviewable as a
   small PR *if* the team wants the hook for follow-up work. It changes nothing by default.

   I would **not** open it as an "improves first-blood pre-roll" PR: the evidence says it does not. A reviewer should know:
   - the golden test pins sha256 of default outputs, so any intentional director change must regenerate it;
   - the artifact is a pickle tied to scikit-learn 1.9.1 and is not in git.
2. **Next experiment** (pre-register first). Test where the learned score is allowed to act, still OFF by default:
   - (i) let `contact_rank_score` compete with local_anchor when p exceeds a fixed, pre-chosen value; or
   - (ii) feed the score as the `candidate_bump` / switch margin for contact targets.

   Measure the same FB −3 s primary on test plus the side-effect guardrails. Any such change touches the unit ladder / guard
   inputs, so it needs explicit sign-off; I did not do it here.
3. Optional: plumb `--contact-ranker` into `r1_compare` once a Jev key exists, to see whether Jev's Choice over the reordered set
   behaves differently.

## 8. Files (local, not in git)

- Pre-registration: `prereg-v4-frozen.md`, `prereg-v4.sha256`.
- Runs: `v4/{pre,off,on}/<map>/decisions.jsonl` (pre = f94eb1e snapshot `v4/src-f94eb1e`), `v4/run_pre.sh`, `v4/run_arms.sh`.
- Evaluation: `v4/v4_eval.py`, `v4/fb_rounds.py`, `v4/per_map.json`, `v4/v4_results.json`, `v4/facts/*.pkl`.
- Parity and diagnostics: `v4/parity_live_vs_table.{py,json}`, `v4/v4_diag{,_ci}.{py,json}`.
- Liquid–NRG stride-8 parse: `derived-v4/liquid-vs-nrg-m2-mirage-s8/`.
- Artifact: `models/pair_gbdt_v3a.pkl`, `models/pair_gbdt_v3a.export.json`.
- Patch: `0001-local-opt-in-learned-contact-ranker-contact-ranker-p.patch`.
