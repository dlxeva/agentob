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
