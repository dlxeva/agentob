# Model card: pair_gbdt_v3a (contact ranker, opt-in)

- **What:** P(kill between this T–CT pair within the next 3 s | causal state at T). v3 variant (a) `gbdt_full_nodmg`.
- **Use:** ordering of approaching-contact pairs inside the director's Top-K set when `--contact-ranker pair_gbdt_v3a`. Default OFF.
- **Not:** a calibrated probability, a watch-quality score, or a replacement for CLEAR_P0 / guards.
- **Train:** corpus v2 train split only (18 Mirage maps, patch 14141; PGL Bucharest ×10, IEM Rio ×6, HLC Belgrade ×2), fixed 0.5 s snapshots, 1,006,521 labelled pair rows. Validation/test and Liquid–NRG never fitted.
- **Estimator:** scikit-learn 1.9.1 HistGradientBoostingClassifier(max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=200, l2_regularization=1.0, early_stopping=False, random_state=0), native categorical handling.
- **Features (26 numeric + 5 categorical):** distance (k-units, log1p, missing), closing speed, T/CT horizontal speed (32-tick lookback), T/CT yaw and pitch offsets to the other player, mutual facing < 30°, LOS proxy (mutual facing and < 1500 u), |dz|, alive counts, 10 s time bucket since freeze end (cap 15); weapon buckets, phase, train-fitted zones (`mirage-aabb-v0-trainfill-k16-v1-c14141tr18`). No damage/event history.
- **Offline evidence (v3, pair ranking, not director):** event-anchored R@3 at −3 s vs distance +0.062 [+0.037, +0.088] validation, +0.061 [+0.022, +0.098] test. Export parity: validation fixed-snapshot R@3 0.7992341356673961 (= v3 run).
- **Artifact:** `pair_gbdt_v3a.pkl`, sha256 `da1b96bb8473723aee7a8b971368021b7b1b5f0605fd4c4d1d792dfde08aa158`, 459,794 bytes, not committed. Machine-readable card: `contact_ranker_pair_gbdt_v3a.card.json`.
- **Known limits:** one map (Mirage), one patch family; zones are an AABB + k-means fill; foot positions (no eye height), no nav/LOS geometry; pickle tied to the scikit-learn version.
