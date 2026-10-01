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
