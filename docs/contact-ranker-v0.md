# Contact ranker v0 (opt-in, OFF by default)

`--contact-ranker=distance|pair_gbdt_v3a` on `python -m agentob.harness` (parquet path).

| Value | Effect |
| --- | --- |
| `distance` (default) | Unchanged director. No lookback, no model import, byte-identical output (golden test `tests/test_contact_ranker.py::test_default_outputs_match_pre_ranker_golden`, generated at f94eb1e). |
| `pair_gbdt_v3a` | Approaching-contact pairs that already passed `CONTACT_DISTANCE` are ordered by the v3 variant (a) model score (GBDT, no damage features), then the existing (distance, ids) order, before the spatially distinct Top-K pick. Inside the approaching-contact unit `-score` replaces `selection_distance` in `_primary_sort_key`. P0 unit rank and `clear_p0` still come first. |

Unchanged with the flag on: K, `CONTACT_DISTANCE`, the expression filter, `CLEAR_P0_EXPRESSION`, RuleBaseline guards (DEAD_POV / INVALID_* / TIME_TRAVEL / MIN_DWELL / PING_PONG), Jev.

```bash
python -m agentob.harness --ticks …/ticks.parquet --events …/events.parquet --every-n-ticks 32 --engine rule \
  --contact-ranker pair_gbdt_v3a --contact-ranker-model /path/pair_gbdt_v3a.pkl -o out/
```

## Artifact

Not committed (pickle, 459,794 bytes, sha256 `da1b96bb…a158`). Rebuild from the v2 pair table with `scripts/export_contact_ranker_v3a.py` using **scikit-learn 1.9.1** (steps: `HANDOFF-real-mirage-v5.md` §4), or download the release asset linked from the handoff PR.
`load_contact_ranker` refuses to unpickle unless the file's sha256 equals `models/contact_ranker_pair_gbdt_v3a.card.json`.
A rebuild with a different scikit-learn may change bytes; then update the card deliberately.

## State source and causality

The director's `StateBuilder.at(T)` already provides positions, yaw/pitch, weapon, alive, `since_freeze_end` and `phase`.
It did **not** provide a fixed 32-tick history: `meta['prev_positions']` is the previous *sample* at whatever parse stride.
Minimal causal addition: `StateBuilder(lookback_ticks=32)` adds `meta['lookback_positions']` (alive x/y/z at exactly
frame − 32 ticks, always < T) and is enabled by the harness only when the ranker is on. With mixed per-player frame ticks or no exact
lookback frame the map is empty, so velocity features are "missing" (as offline) rather than computed over a wrong window.
The parse stride must divide 32 (the corpus uses 32; the Liquid–NRG docs recipe uses 8).

Features are copies of the offline definitions (the live module may not import the offline research modules);
`tests/test_contact_ranker.py` checks parity against the adapter + kernel + scorer matrix and the weapon buckets.
Not plumbed into `r1_compare` (Rule vs Jev) in v0.

Evidence: [`real-mirage-corpus/reports/report-real-mirage-v4.md`](real-mirage-corpus/reports/report-real-mirage-v4.md) (offline director metric, not watch quality).

## v5 research policies (opt-in, OFF by default): `--contact-policy`

Require `--contact-ranker pair_gbdt_v3a` (else exit 2). Without the flag nothing changes (golden test, and 16/16 local
val/test/dev inputs byte-identical to f94eb1e). The model score is mapped through a **train-only** isotonic calibration
(`models/contact_ranker_pair_gbdt_v3a.calibration.json`, fit on out-of-fold train scores by
`scripts/fit_contact_calibration_v5.py`; its `selected` field holds the train-selected thresholds).

| Value | Semantics change (what a reviewer must accept) |
| --- | --- |
| `off` (default) | none |
| `ladder` (A) | **Ladder order.** In `select_primary_event`, if the top item is `local_anchor` and every item sorted ahead of the best approaching-contact candidate is `local_anchor`, that contact is picked when calibrated p ≥ τ_A (reason `CONTACT_LADDER_OVER_ANCHOR`). It never outranks global clutch, defuse, execute handoff or plant, and Engagement Lock still wins later in the engine. |
| `margin` (B) | **Guard semantics.** When the chosen unit is approaching_contact with calibrated p ≥ τ_B, the soft guards (MIN_DWELL incl. its margin test, PING_PONG) are overridable like a clear P0 (`CONTACT_P0_OVERRIDE`, logged `overridden`). Hard guards (DEAD_POV, INVALID_POV, INVALID_TARGET, TIME_TRAVEL/stale) are evaluated first and are never overridable. |
| `ladder_margin` (C) | A + B. |

`--contact-ladder-tau` / `--contact-margin-tau` / `--contact-calibration` / `--contact-ranker-sha256` are research overrides
(the last one pins a non-card artifact, e.g. a train out-of-fold model). Tests: `tests/test_contact_policy.py`.
Evidence: [`real-mirage-corpus/reports/report-real-mirage-v5.md`](real-mirage-corpus/reports/report-real-mirage-v5.md) (no variant beat OFF on the pre-registered primary; offline metric only). Handoff: [`HANDOFF-real-mirage-v5.md`](HANDOFF-real-mirage-v5.md).
