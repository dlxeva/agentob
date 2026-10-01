# Real Mirage v5: letting the contact score act (ladder A / soft-guard margin B / both C), flags OFF by default

## 0. Pre-registration (frozen before any director run that uses a v5 policy, on any split)

Written 2026-10-02 (Asia/Shanghai). Done before freezing: policy code behind flags (default OFF), unit tests, the golden
default-output test (unchanged file from cf37bb7, passes), and the train-only calibration
(`models/contact_ranker_pair_gbdt_v3a.calibration.json`, sha256 `5de01761…13e1` before the `selected` field is filled).
No director run with any policy, and no metric of any policy, had been computed.

**Base.** All variants use the v4 ranker (`--contact-ranker pair_gbdt_v3a`, artifact `da1b96bb…a158`) plus a policy:
- **A `--contact-policy ladder`**: when Rule/shared `select_primary_event` would pick a `local_anchor` and every unit sorted ahead of
  the top approaching-contact candidate is a local_anchor, the contact is picked instead iff its train-calibrated p ≥ τ_A.
  Never outranks global clutch, defuse, execute handoff, plant; Engagement Lock (applied later by the engine) still wins.
- **B `--contact-policy margin`**: when the chosen unit is approaching_contact and its calibrated p ≥ τ_B, the soft guards
  (MIN_DWELL, PING_PONG, and the switch margin, which in this code is only consulted inside the MIN_DWELL test) are overridable
  exactly like a clear P0 (logged, reason `CONTACT_P0_OVERRIDE`). Equivalently the required margin is scaled to 0 above τ_B and
  unchanged below. Hard guards (DEAD_POV, INVALID_POV, INVALID_TARGET, TIME_TRAVEL/stale) are evaluated first and never overridable.
- **C `--contact-policy ladder_margin`**: A and B together with τ_A, τ_B as selected for A and B (no separate tuning).
- **Primary candidate: B.** A and C are secondary.

**Calibration (train only).** 6 folds over the 18 train maps (by played_at, 3 consecutive maps per fold; every map is its own series).
Out-of-fold gbdt_full_nodmg scores (frozen v2 hyperparameters) → isotonic regression on OOF pair scores vs kill-in-3s labels
(Platt reported for comparison only). The isotonic map is applied to the full-train v4 model's scores at val/test time.
Calibration on validation is reported, never used.

**Threshold selection (train only, before any val/test policy run).**
- Grid: isotonic OOF p of the top ≤1200u pair per train fixed snapshot at its 50/75/90th percentiles =
  {0.0455, 0.1845, 0.3568}.
- Runs: train director runs on all 18 train maps. Each map uses its own out-of-fold model (sha-pinned) + the isotonic map.
  Same harness settings as below. Train OFF (default) is the side-effect reference.
- Feasible τ: on train vs train OFF, switches, ping-pong pairs, dwell violations and DEAD_POV ≤ +20% relative; dead-target not
  increased; DEFAULT_KEEP count not increased; post-plant clutch keep/total not decreased.
- Choice: maximize pooled train FB −3 s hits among feasible τ; ties → more train kill −3 s hits → higher τ. If none is feasible:
  the highest τ, flagged.
- Done separately for A and for B. The selected values are written to the calibration JSON `selected` field and that file is
  sha256-recorded before any val/test/Liquid–NRG policy run.

**Arms and inputs (val/test/dev).** `python -m agentob.harness --ticks … --events … --every-n-ticks 32 --engine rule --quiet`
on corpus v2 `derived-v2/*` (stride 32), validation (10 maps) and test (5 maps), plus Liquid–NRG `derived-v4/…-s8` (development).
- OFF = default (v4 OFF decisions; byte-identity to f94eb1e already shown; v5 code with flags off is re-run on all 16 inputs and
  must be byte-identical again, else invalid).
- R = v4 ranker only (v4 ON decisions).
- A, B, C as above.

**Metric.** Identical to v4 §0 (eval_preroll semantics; round = ticks.parquet round at latest frame ≤ death; FB = earliest
attributed death; deaths before first freeze_end excluded).

**Primary (single).** Test split (5 maps, 111 FB rounds), FB pre-roll −3 s, **B − OFF**, paired round-cluster percentile
bootstrap, 2000 resamples, `numpy.random.default_rng(0)`, 95% CI. Beats OFF iff CI lower > 0; harm iff CI upper < 0; else no
detectable change. Descriptive: discordant counts, exact sign test.

**Secondary (descriptive, no multiplicity correction; leads only).**
- A − OFF and C − OFF on the same primary metric.
- Each variant − R (policy effect on top of the ranker).
- FB −2 s and −1 s; kill pre-roll −3 s.
- Pooled validation+test.
- Validation alone.
- Liquid–NRG R1–R6 and all rounds (development, separate).
- Per-unit win counts (editorial winning_unit) at the FB −3 s decision and over all decisions, per arm.

**Side-effect limits (test, variant vs OFF; also shown for validation).**
- switches, ping-pong pairs (`metrics.ping_pong_rate`, 128 t), dwell violations (SWITCH < 192 t after the previous SWITCH with
  no hard code), DEAD_POV decisions: each ≤ +20% relative;
- camera-on-dead (target not alive at decision tick) must not increase;
- DEFAULT_KEEP count must not increase;
- post-plant clutch adherence (keep/total via `eval_metrics`) must not decrease.

A variant "passes" only if the primary-style CI lower > 0 on test AND all limits hold on test. Only B can be claimed as a
confirmatory win; A/C wins would be exploratory.

**Not done / not claimed.** No tuning on validation/test/Liquid–NRG. One run per arm. No Jev arm. Not watch quality.

---

## 1. Results (written after the runs; §0 above is byte-identical to `prereg-v5-frozen.md`, sha256 `1072f2cb…a796`)

**Status: no variant beats OFF on the pre-registered primary.** The primary is test FB −3 s, B − OFF:
Δ −0.009, 95% CI [−0.063, +0.036], i.e. no detectable change. On FB −3 s, B is identical to R (the v4 ranker alone) in all 319
val+test rounds. A and C cost about 2 pp of kill −3 s on test. All pre-registered side-effect limits hold on test and validation
for every variant. Offline director metric only; not watch quality.

### 1.1 Integrity / order of work
- Commit **`7246b229a4db40e43df7c8818c3a3d3ee4f9a30d`** on local branch `local/real-mirage-v0`, parent `cf37bb7`. Not pushed, no PR.
  Patch: `0001-v5-opt-in-contact-policies-ladder-margin-ladder_marg.patch` (sha256 `93a912fa…6235`).
- Golden default-output test files are unchanged vs cf37bb7 (`git diff cf37bb7 HEAD -- tests/fixtures tests/default_output_golden.py` is empty)
  and pass. Full pytest: **322 passed** (309 from v4 plus 13 new in `tests/test_contact_policy.py`).
- v5 code with flags off, re-run on all 16 val/test/dev inputs: **16/16 byte-identical** to v4 OFF and to f94eb1e (`v4/pre`).
  v5 code with ranker only (R) re-run on all 16 inputs: **16/16 byte-identical** to v4 ON.
- Order of work (all Asia/Shanghai):
  - Prereg frozen at 01:51, then the train runs.
  - Selection recorded in `v5/selection-v5.sha256` at 02:09 (calibration JSON `dd770652…ab86b`, `train_selection.json` `2952a620…42c5`).
  - Val/test/dev policy job list written at 02:10:03; outputs written from 02:10:18.
  - The committed calibration JSON is the same `dd770652…` file.

### 1.2 Calibration (train out-of-fold, 6 folds; isotonic used, Platt reported only)
| Set | Brier raw / iso / Platt | ECE (10 equal-count bins) raw / iso / Platt |
| --- | --- | --- |
| OOF all pairs (1,006,521) | 0.009843 / 0.009797 / 0.009850 | 0.000707 / 0.000016 / 0.000575 |
| OOF top gated pair per snapshot (45,284) | 0.07874 / 0.07842 / 0.07882 | 0.00754 / 0.00689 / 0.00763 |
| Validation, full-train model, top gated pair (28,419), report only | 0.07596 / 0.07548 / – | 0.00879 / 0.00882 / – |

The raw GBDT is already close to calibrated on the top pair. Isotonic mainly fixes the over-confident low-p tail on all pairs.
On validation it is neutral (ECE 0.0088 vs 0.0088). Top-pair validation bin 10: mean p 0.445 vs observed 0.465.

### 1.3 Threshold selection (train only; 18 maps, 362 FB rounds; each map scored by its out-of-fold model)
Train OFF: FB −3 s 154/362, kill −3 s 1174/2413.

| Config (τ = isotonic OOF top-pair quantile) | FB −3 s | kill −3 s | Limits vs train OFF |
| --- | --- | --- | --- |
| A p50 (0.0455) | 168 | 1158 | ping-pong +49% ✗ |
| A p75 (0.1845) | 159 | 1155 | ping-pong +38% ✗ |
| A p90 (0.3568) | 163 | 1167 | ping-pong +32% ✗ |
| B p50 | 162 | 1201 | ping-pong +55%, dwell +31% ✗ |
| B p75 | 162 | 1200 | ok (ping-pong +19.8%) |
| B p90 | 162 | 1205 | ok (switches +5.4%, ping-pong +7.0%, dwell +6.2%, DEAD_POV +5.3%) |

Selected: **τ_A = τ_B = 0.3567708333333333 (p90)**. A is **flagged**: no τ was feasible on train, so the highest τ was used, per the
prereg rule. B won the FB tie on kills. C uses both thresholds. The selection is written in the calibration JSON `selected` field.

### 1.4 Primary and secondary contrasts (paired round bootstrap, 2000 resamples, rng 0; Δ = arm − reference, in hit rate)
**Test (5 maps, 111 FB rounds, 747 kills)**

| Contrast | FB −3 s hits, Δ [95% CI], disc +/−, sign p | FB −2 s | FB −1 s | kill −3 s |
| --- | --- | --- | --- | --- |
| R − OFF | 47→46, −0.009 [−0.063, +0.036], 4/5, 1.00 | −0.009 [−0.054, +0.036] | +0.054 [−0.009, +0.117] | 379→375, −0.005 [−0.021, +0.011] |
| A − OFF | 47→46, −0.009 [−0.063, +0.045], 5/6, 1.00 | −0.018 [−0.072, +0.036] | +0.054 [−0.018, +0.126] | 379→363, **−0.021 [−0.041, −0.001]** |
| **B − OFF (primary)** | **47→46, −0.009 [−0.063, +0.036], 4/5, 1.00** | −0.009 [−0.054, +0.036] | +0.063 [0.000, +0.126] | 379→374, −0.007 [−0.023, +0.010] |
| C − OFF | 47→46, −0.009 [−0.063, +0.045], 5/6, 1.00 | −0.018 [−0.072, +0.036] | +0.063 [−0.009, +0.135] | 379→362, **−0.023 [−0.042, −0.003]** |
| A − R | 46→46, 0.000 [−0.027, +0.027], 1/1 | −0.009 [−0.027, 0.000] | 0.000 [−0.036, +0.036] | −0.016 [−0.028, −0.005] |
| B − R | 46→46, 0.000 [0, 0], 0/0 | 0.000 | +0.009 [0.000, +0.027] | −0.001 [−0.004, 0.000] |
| C − R | 46→46, 0.000 [−0.027, +0.027], 1/1 | −0.009 [−0.027, 0.000] | +0.009 [−0.027, +0.045] | −0.017 [−0.029, −0.007] |

**Validation (10 maps, 208 FB rounds, 1398 kills)**: R − OFF FB3 96→98, +0.010 [−0.029, +0.048]. A − OFF 96→101, +0.024
[−0.019, +0.067] (13/8, p 0.38). B − OFF 96→98, +0.010 [−0.029, +0.048]. C − OFF 96→101, +0.024 [−0.019, +0.067].
A − R and C − R: +0.014 [0.000, +0.034] (3/0). B − R: 0.000.
Kill −3 s: A −0.006 [−0.022, +0.008], B +0.004 [−0.007, +0.015], C −0.004 [−0.018, +0.011].

**Pooled val+test (319 FB rounds, 2145 kills)**

| vs OFF | FB −3 s | FB −2 s | FB −1 s | kill −3 s |
| --- | --- | --- | --- | --- |
| R | 143→144, +0.003 [−0.028, +0.038] | −0.003 [−0.031, +0.025] | 153→164, +0.034 [+0.003, +0.069] | 0.000 [−0.009, +0.009] |
| A | 143→147, +0.013 [−0.022, +0.047] | 0.000 [−0.034, +0.034] | 153→166, +0.041 [+0.003, +0.082] | −0.012 [−0.023, −0.000] |
| B | 143→144, +0.003 [−0.028, +0.038] | −0.003 [−0.031, +0.025] | 153→168, +0.047 [+0.013, +0.085] | 0.000 [−0.009, +0.009] |
| C | 143→147, +0.013 [−0.022, +0.047] | 0.000 [−0.034, +0.034] | 153→171, +0.056 [+0.016, +0.097] | −0.010 [−0.021, +0.001] |

Pooled vs R: A FB3 +0.009 [−0.003, +0.025], kill3 −0.012 [−0.019, −0.004]. B FB1 +0.013 [+0.003, +0.025], kill3 0.000.
C FB1 +0.022 [−0.003, +0.050], kill3 −0.010 [−0.018, −0.003].

**Liquid–NRG (development only, 23 FB rounds)**: every arm FB3 8→9 vs OFF (+0.043 [0, +0.130]). Every policy arm equals R on FB −3 s.
Kill3 62→69/146 for R, A, B and C. R1–R6 (6 rounds): FB3 1→1 for every arm.

### 1.5 Side effects (totals, variant vs OFF; limits from §0)
| Split / arm | switches | ping-pong pairs | dwell viol. | DEAD_POV | camera-on-dead | DEFAULT_KEEP | clutch keep/total | ladder lifts | P0 overrides | limits |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| test OFF | 2430 | 114 | 951 | 228 | 0 | 619 | 1577/1577 | 0 | 0 | – |
| test R | 2548 (+4.9%) | 122 (+7.0%) | 1011 (+6.3%) | 234 (+2.6%) | 0 | 619 | 1577/1577 | 0 | 0 | ok |
| test A | 2598 (+6.9%) | 131 (+14.9%) | 1041 (+9.5%) | 239 (+4.8%) | 0 | 619 | 1577/1577 | 380 | 0 | ok |
| test B | 2559 (+5.3%) | 121 (+6.1%) | 1025 (+7.8%) | 236 (+3.5%) | 0 | 619 | 1577/1577 | 0 | 15 | ok |
| test C | 2609 (+7.4%) | 130 (+14.0%) | 1055 (+10.9%) | 241 (+5.7%) | 0 | 619 | 1577/1577 | 377 | 15 | ok |
| val OFF | 5102 | 253 | 2079 | 485 | 44 | 1221 | 1780/1780 | 0 | 0 | – |
| val R | 5366 (+5.2%) | 268 (+5.9%) | 2155 (+3.7%) | 505 (+4.1%) | 44 | 1221 | 1780/1780 | 0 | 0 | ok |
| val A | 5484 (+7.5%) | 298 (+17.8%) | 2263 (+8.9%) | 500 (+3.1%) | 44 | 1220 | 1780/1780 | 807 | 0 | ok |
| val B | 5392 (+5.7%) | 270 (+6.7%) | 2193 (+5.5%) | 508 (+4.7%) | 44 | 1221 | 1780/1780 | 0 | 36 | ok |
| val C | 5516 (+8.1%) | 299 (+18.2%) | 2311 (+11.2%) | 503 (+3.7%) | 44 | 1220 | 1780/1780 | 804 | 53 | ok |

Switches per round, test: OFF 21.89. R +1.06 [0.60, 1.48], A +1.51 [0.95, 2.06], B +1.16 [0.69, 1.60], C +1.61 [1.04, 2.16].
Liquid–NRG: every limit holds for every arm. Its ping-pong is 20–24 vs 22, and DEAD_POV is +4.8% to +11.9%.
Hard guards: no DEAD_POV, INVALID_* or TIME_TRAVEL decision is ever overridden (unit-tested). Camera-on-dead is unchanged in every split.
On validation, A's ping-pong (+17.8%) and C's (+18.2%) are close to the +20% limit. On train, A failed that limit at every τ.

### 1.6 Per-unit win counts (editorial `winning_unit`)
At the FB −3 s decision, test (111):
- OFF: local_anchor 47, approaching_contact 33, engagement_lock 19, early_round 10, initiative 1, plant 1.
- R and B: local_anchor 47, approaching_contact 33, engagement_lock 20, early_round 10, plant 1.
- A and C: local_anchor 45, approaching_contact 34, engagement_lock 21, early_round 10, plant 1.

At the FB −3 s decision, val+test (319):
- OFF: local_anchor 146, approaching_contact 89, engagement_lock 61.
- R: local_anchor 145, approaching_contact 89, engagement_lock 63.
- B: local_anchor 145, approaching_contact 89, engagement_lock 63.
- A: local_anchor 135, approaching_contact 97, engagement_lock 65.
- C: local_anchor 135, approaching_contact 97, engagement_lock 65.

All decisions, val+test (83,477):

| Unit | OFF | A | B | C |
| --- | --- | --- | --- | --- |
| approaching_contact | 14,438 | 15,454 | 14,307 | 15,419 |
| local_anchor | 14,080 | 12,737 | 14,004 | 12,725 |
| engagement_lock | 8,035 | 8,409 | 8,261 | 8,456 |

global_clutch is 7,272 and defuse is 523 in every arm.

### 1.7 Interpretation (descriptive)
- **B barely acts.** It fires on 15 of 27,722 test decisions and 36 of 55,755 validation decisions. An override needs an
  approaching-contact choice with p ≥ 0.357 that a soft guard is blocking, and that is rare. B changed no FB −3 s outcome in any split.
  Its only gain over R is FB −1 s: +1 test round and +3 validation rounds. Pooled vs R that is +0.013 [+0.003, +0.025], a secondary lead only.
- **A acts often but does not convert.** It makes 380 ladder lifts on test and 807 on validation. At FB −3 s on val+test it moves
  local_anchor 146→135 and approaching_contact 89→97, but FB −3 s gains only +4 rounds pooled (CI includes 0; test 0). It loses kill −3 s coverage:
  test −0.021 [−0.041, −0.001], pooled −0.012 [−0.023, 0.000]. It also adds the most ping-pong (+15% to +18%; it failed the train limit).
- C ≈ A + B's few overrides. It has the best pooled FB −1 s (+0.056 [+0.016, +0.097]), but the kill cost is the same as A's.
- The FB −1 s gains are mostly the v4 ranker itself (R pooled +0.034 [+0.003, +0.069]). FB −1 s is later than the target pre-roll and is not the primary.

### 1.8 Verdict
- **Primary (B − OFF, test FB −3 s): no detectable change** (CI [−0.063, +0.036]). B does **not** pass.
- A and C do not pass either: test CI lower bound < 0. Their limits hold on test, but there is a significant kill −3 s cost.
- No variant beats OFF.

### 1.9 Recommendation
- **Do not enable any policy, and do not tune further on these splits.** Doing so would be fitting the test set.
  Re-tuning thresholds after seeing val/test would break this preregistration.
- **A flag-off PR to main: low value, not recommended now.** If the user still wants the code on main for future experiments,
  it is safe with the flag off (golden plus 16/16 identity). The user would need to review:
  1. **Ladder semantics (A).** A model probability can reorder the shared `select_primary_event` ladder: approaching_contact can now outrank local_anchor. This is a new, data-driven exception to a hand-ordered ladder.
  2. **Guard semantics (B).** A model probability now grants clear-P0-equivalent soft-guard override (MIN_DWELL incl. margin, PING_PONG). This is new override provenance beside `CLEAR_P0_EXPRESSION`.
  3. The research-only flags `--contact-ranker-sha256`, `--contact-*-tau` and `--contact-calibration`. They could be dropped for a main PR.
  4. A committed calibration JSON tied to a non-committed artifact sha.
- A better next step than more thresholds: the FB −3 s misses are mostly decided by which unit is on screen 3 s early, local_anchor
  in particular. A target that predicts "first contact within 3–5 s" for the *anchor* unit, or a pre-roll-aware commitment
  rule, would address that directly. Any such change needs its own preregistration and fresh holdout data, since this test split has now been used twice (v4, v5).

### 1.10 Files
Repo (commit `7246b22`):
- `src/agentob/{contact_ranker,candidates,harness}.py` and `src/agentob/engines/rule_baseline.py`
- `models/contact_ranker_pair_gbdt_v3a.calibration.json`
- `scripts/fit_contact_calibration_v5.py`
- `tests/test_contact_policy.py`
- `docs/contact-ranker-v0.md` (v5 section)

Local only (`/workspace/agentob-corpus/`):
- `prereg-v5-frozen.md`
- `v5/train/*` (train runs), `v5/train_selection.json`, `v5/selection-v5.sha256`
- `v5/eval/{off,R,A,B,C}/<map>/decisions.jsonl`
- `v5/v5_results.json` (sha256 `947afe70…7247`)
- `v5/{v5_eval,final_eval,select_train,summarize}.py`
- `models/v5/pair_gbdt_v3a_fold{0..5}.pkl` (OOF fold models, not committed)
- the patch

Not done: no Jev arm, one run per arm, no watch-quality claim, nothing pushed.
