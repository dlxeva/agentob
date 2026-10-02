"""Offline combined pair scorer: does map/zone context add on top of distance?

Research only. Never imported by the live director, Top-K, RuleBaseline, Jev,
CLEAR_P0 or any guard. Fits on TRAIN fixed-cadence samples only (event-anchor
rows are refused), then ranks every held-out snapshot's complete T x CT pair set.

Rankers (all fixed a priori; no hyper-parameter is tuned on held-out data):
  distance      nearest pair first (the existing baseline)
  map_prior     FrequencyPrior (map_event_prior v0 table)
  lr_distance   logistic regression on distance + log distance only
  lr_nozone     + |dz|, weapon classes, alive counts, time bucket, phase
  lr_full       + T zone, CT zone, zone pair (one-hot)
  gbdt_nozone   HistGradientBoosting on the lr_nozone fields
  gbdt_full     HistGradientBoosting adding T/CT zone as categoricals
Ties break by distance then ids, like the kernel. Snapshot-level fields (alive
counts, time, phase) cannot change an additive model's within-snapshot order;
they only move calibration. Probabilities are NOT calibrated claims.

Metrics: fixed_snapshot_pair_recall@1/3/5, event_anchored_pair_recall@1/3/5
(exact anchor query set), first-death pair rank at -H s per round, Brier vs
train base rate, and a bootstrap over (match, round) clusters for the
difference to distance. None of these is First Blood POV pre-roll or watch
quality. Needs scikit-learn (``pip install -e ".[research]"``).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Callable

from agentob.map_event_prior import (
    FrequencyPrior,
    _distance_key,
    _orders,
    is_event_anchor,
    validate_anchor_samples,
    validate_samples,
)

RANKERS = ("distance", "map_prior", "lr_distance", "lr_nozone", "lr_full", "gbdt_nozone", "gbdt_full")
KS = (1, 3, 5)
CATEGORICAL_NOZONE = ("t_weapon", "ct_weapon", "phase")
CATEGORICAL_ZONE = ("t_zone", "ct_zone", "zone_pair")


def _pair_rows(sample: dict[str, Any]) -> list[dict[str, Any]]:
    n_t, n_ct = len(sample["alive_t_ids"]), len(sample["alive_ct_ids"])
    rows = []
    for pair in sample["pairs"]:
        f = pair["features"]
        rows.append({
            "distance": f["distance_units"], "dz": f.get("dz_units"),
            "t_zone": f["t_zone"], "ct_zone": f["ct_zone"], "zone_pair": f"{f['t_zone']}|{f['ct_zone']}",
            "t_weapon": f["t_weapon"], "ct_weapon": f["ct_weapon"], "phase": f["phase"],
            "time_bucket": float(min(int(f["time_bucket"]), 15)) if f["time_bucket"].isdigit() else 0.0,
            "alive_t": float(n_t), "alive_ct": float(n_ct),
        })
    return rows


class _Encoder:
    """Train-only vocabularies and scaling. Unseen categories encode as all-zero."""

    def __init__(self, rows: list[dict[str, Any]], categorical: tuple[str, ...], numeric: tuple[str, ...]):
        import numpy as np

        self.categorical, self.numeric = categorical, numeric
        dists = [r["distance"] for r in rows if r["distance"] is not None]
        self.dist_fill = max(dists) if dists else 0.0
        self.vocab = {c: {v: i for i, v in enumerate(sorted({r[c] for r in rows}))} for c in categorical}
        raw = np.array([self._numeric(r) for r in rows], dtype=float)
        self.mean = raw.mean(axis=0)
        self.std = raw.std(axis=0)
        self.std[self.std == 0] = 1.0

    def _numeric(self, r: dict[str, Any]) -> list[float]:
        d = self.dist_fill if r["distance"] is None else r["distance"]
        values = {"distance_k": d / 1000.0, "log_distance": math.log1p(d),
                  "distance_missing": float(r["distance"] is None),
                  "dz": 0.0 if r["dz"] is None else r["dz"] / 100.0, "dz_missing": float(r["dz"] is None),
                  "alive_t": r["alive_t"], "alive_ct": r["alive_ct"], "time_bucket": r["time_bucket"]}
        return [values[name] for name in self.numeric]

    def sparse(self, rows: list[dict[str, Any]]) -> Any:
        import numpy as np
        from scipy import sparse

        num = (np.array([self._numeric(r) for r in rows], dtype=float) - self.mean) / self.std
        blocks = [sparse.csr_matrix(num)]
        for c in self.categorical:
            vocab = self.vocab[c]
            idx = [(i, vocab[r[c]]) for i, r in enumerate(rows) if r[c] in vocab]
            data = np.ones(len(idx))
            mat = sparse.csr_matrix((data, ([i for i, _ in idx], [j for _, j in idx])), shape=(len(rows), len(vocab)))
            blocks.append(mat)
        return sparse.hstack(blocks, format="csr")

    def dense_codes(self, rows: list[dict[str, Any]]) -> Any:
        import numpy as np

        num = np.array([self._numeric(r) for r in rows], dtype=float)
        codes = [[float(self.vocab[c].get(r[c], -1)) if r[c] in self.vocab[c] else np.nan for c in self.categorical]
                 for r in rows]
        return np.hstack([num, np.array(codes, dtype=float).reshape(len(rows), len(self.categorical))])


NUMERIC_DISTANCE = ("distance_k", "log_distance", "distance_missing")
NUMERIC_CONTEXT = NUMERIC_DISTANCE + ("dz", "dz_missing", "alive_t", "alive_ct", "time_bucket")


def fit_models(train: list[dict[str, Any]], *, seed: int = 0, include: tuple[str, ...] = RANKERS,
               min_matches: int = 3) -> dict[str, Callable[[dict[str, Any]], list[float]]]:
    """Return ranker name -> function(sample) -> per-pair scores (higher = more likely)."""
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.linear_model import LogisticRegression

    validate_samples(train)
    if any(s["split"] != "train" for s in train):
        raise ValueError("fit accepts train only")
    if any(is_event_anchor(s) for s in train):
        raise ValueError("event-anchor snapshots are a query set, not training exposures")
    labelled = [s for s in train if s["pairs"][0]["label"] is not None]
    if not labelled:
        raise ValueError("no fully observed training labels")
    rows = [r for s in labelled for r in _pair_rows(s)]
    y = np.array([p["label"] for s in labelled for p in s["pairs"]], dtype=int)
    if y.min() == y.max():
        raise ValueError("training labels need both classes")
    models: dict[str, Callable[[dict[str, Any]], list[float]]] = {}

    def neg_distance(sample: dict[str, Any]) -> list[float]:
        return [-(_distance_key(p)[0]) for p in sample["pairs"]]

    models["distance"] = neg_distance
    if "map_prior" in include:
        prior = FrequencyPrior(min_matches).fit(labelled)

        def map_prior(sample: dict[str, Any]) -> list[float] | None:
            preds = [prior.predict(sample, p) for p in sample["pairs"]]
            if any(q["probability_estimate"] is None for q in preds):
                return None  # kernel rule: whole snapshot falls back to distance
            return [q["probability_estimate"] for q in preds]

        models["map_prior"] = map_prior
    specs = {
        "lr_distance": ("lr", (), NUMERIC_DISTANCE),
        "lr_nozone": ("lr", CATEGORICAL_NOZONE, NUMERIC_CONTEXT),
        "lr_full": ("lr", CATEGORICAL_NOZONE + CATEGORICAL_ZONE, NUMERIC_CONTEXT),
        "gbdt_nozone": ("gbdt", CATEGORICAL_NOZONE, NUMERIC_CONTEXT),
        "gbdt_full": ("gbdt", CATEGORICAL_NOZONE + ("t_zone", "ct_zone"), NUMERIC_CONTEXT),
    }
    for name, (kind, cats, nums) in specs.items():
        if name not in include:
            continue
        enc = _Encoder(rows, cats, nums)
        if kind == "lr":
            model = LogisticRegression(C=1.0, max_iter=3000, solver="lbfgs")
            model.fit(enc.sparse(rows), y)

            def score(sample: dict[str, Any], enc: _Encoder = enc, model: Any = model) -> list[float]:
                return model.predict_proba(enc.sparse(_pair_rows(sample)))[:, 1].tolist()
        else:
            n_num = len(nums)
            mask = [False] * n_num + [True] * len(cats)
            model = HistGradientBoostingClassifier(
                max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=200,
                l2_regularization=1.0, early_stopping=False, random_state=seed,
                categorical_features=mask)
            model.fit(enc.dense_codes(rows), y)

            def score(sample: dict[str, Any], enc: _Encoder = enc, model: Any = model) -> list[float]:
                return model.predict_proba(enc.dense_codes(_pair_rows(sample)))[:, 1].tolist()
        models[name] = score
    models["_base_rate"] = lambda sample, p=float(y.mean()): [p] * len(sample["pairs"])  # type: ignore[misc]
    return models


def _order(sample: dict[str, Any], scores: list[float] | None) -> list[int]:
    pairs = sample["pairs"]
    distance = sorted(range(len(pairs)), key=lambda i: _distance_key(pairs[i]))
    if scores is None:
        return distance
    return sorted(range(len(pairs)), key=lambda i: (-scores[i], *_distance_key(pairs[i])))


def _scored(models: dict[str, Any], samples: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    """Per sample: ranking per ranker, plus probabilities for Brier where defined."""
    out: dict[int, dict[str, Any]] = {}
    for idx, sample in enumerate(samples):
        entry: dict[str, Any] = {"orders": {}, "probs": {}}
        for name in [r for r in RANKERS if r in models] + ["_base_rate"]:
            scores = models[name](sample)
            if name != "_base_rate":
                entry["orders"][name] = _order(sample, scores if name != "distance" else None)
            if name not in ("distance",) and scores is not None:
                entry["probs"][name] = scores
        out[idx] = entry
    return out


def _cluster(sample: dict[str, Any]) -> tuple[str, int]:
    return (sample["match_id"], sample["round"])


def evaluate(models: dict[str, Any], held_out: list[dict[str, Any]], anchors: list[dict[str, Any]] | None,
             events: list[dict[str, Any]] | None, *, horizon_s: int, target: str = "kill",
             bootstrap: int = 2000, seed: int = 0) -> dict[str, Any]:
    import numpy as np

    names = [r for r in RANKERS if r in models]
    fixed = [s for s in held_out if s["pairs"][0]["label"] is not None and s["target"] == target
             and s["horizon_s"] == horizon_s]
    # cluster -> ranker -> [hits@1, hits@3, hits@5], positives
    fx_hits: dict[tuple, dict[str, list[float]]] = defaultdict(lambda: {n: [0.0, 0.0, 0.0] for n in names + ["random"]})
    fx_pos: dict[tuple, int] = defaultdict(int)
    per_match: dict[str, dict[str, float]] = defaultdict(lambda: {n: 0.0 for n in names + ["random"]})
    per_match_pos: dict[str, int] = defaultdict(int)
    brier: dict[str, list[float]] = defaultdict(lambda: [0.0, 0])
    scored = _scored(models, fixed)
    for idx, sample in enumerate(fixed):
        labels = [p["label"] for p in sample["pairs"]]
        n_pos, n = sum(labels), len(labels)
        c = _cluster(sample)
        fx_pos[c] += n_pos
        per_match_pos[sample["match_id"]] += n_pos
        for name, order in scored[idx]["orders"].items():
            for j, k in enumerate(KS):
                hit = sum(labels[i] for i in order[:k])
                fx_hits[c][name][j] += hit
                if k == 3:
                    per_match[sample["match_id"]][name] += hit
        for j, k in enumerate(KS):
            fx_hits[c]["random"][j] += n_pos * min(k, n) / n
        per_match[sample["match_id"]]["random"] += n_pos * min(3, n) / n
        for name, probs in scored[idx]["probs"].items():
            for p, label in zip(probs, labels):
                brier[name][0] += (p - label) ** 2
                brier[name][1] += 1
    clusters = sorted(fx_pos)
    total_pos = sum(fx_pos.values())

    def fixed_recall(sel: list[tuple]) -> dict[str, list[float]]:
        pos = sum(fx_pos[c] for c in sel)
        return {n: [sum(fx_hits[c][n][j] for c in sel) / pos if pos else float("nan") for j in range(3)]
                for n in names + ["random"]}

    report: dict[str, Any] = {
        "fixed_snapshot_pair_recall": {
            "snapshots": len(fixed), "positive_pair_windows": total_pos, "rounds": len(clusters),
            "recall_at_k": {n: dict(zip(map(str, KS), v)) for n, v in fixed_recall(clusters).items()},
            "per_match_recall_at_3": {m: {n: (v[n] / per_match_pos[m] if per_match_pos[m] else None)
                                          for n in names + ["random"]} | {"positive_pair_windows": per_match_pos[m]}
                                      for m, v in sorted(per_match.items())},
            "brier": {n: brier[n][0] / brier[n][1] for n in brier if brier[n][1]},
            "brier_note": "_base_rate = constant train positive rate; map_prior Brier here is on snapshots it fully supports",
        }
    }
    an_rows: list[dict[str, Any]] = []
    if anchors is not None and events is not None:
        kind = "player_death" if target == "kill" else "player_hurt"
        q = {(s["match_id"], s["round"], s["tick"]): s for s in anchors
             if s["target"] == target and s["horizon_s"] == horizon_s}
        qs = list(q.values())
        q_scored = _scored(models, qs)
        q_index = {(s["match_id"], s["round"], s["tick"]): i for i, s in enumerate(qs)}
        rates = {s["match_id"]: s["tick_rate"] for s in anchors}
        counts = {"unaligned": 0, "censored": 0, "pair_absent": 0}
        for e in events:
            if e.get("type") != kind or e.get("match_id") not in rates:
                continue
            key = (e["match_id"], e["round"], e["tick"] - horizon_s * rates[e["match_id"]])
            if key not in q_index:
                counts["unaligned"] += 1
                continue
            s = qs[q_index[key]]
            if s["pairs"][0]["label"] is None:
                counts["censored"] += 1
                continue
            want = frozenset((e["attacker_id"], e["victim_id"]))
            found = [i for i, p in enumerate(s["pairs"]) if frozenset((p["t_id"], p["ct_id"])) == want]
            if len(found) != 1:
                counts["pair_absent"] += 1
                continue
            ranks = {n: q_scored[q_index[key]]["orders"][n].index(found[0]) + 1 for n in names}
            an_rows.append({"match_id": e["match_id"], "round": e["round"], "tick": e["tick"],
                            "n_pairs": len(s["pairs"]), "ranks": ranks})
        # first attributed death per round
        first: dict[tuple, dict[str, Any]] = {}
        for r in an_rows:
            c = (r["match_id"], r["round"])
            if c not in first or r["tick"] < first[c]["tick"]:
                first[c] = r
        all_events = defaultdict(list)
        for e in events:
            if e.get("type") == kind and e.get("match_id") in rates:
                all_events[(e["match_id"], e["round"])].append(e["tick"])
        fb_mismatch = sum(1 for c, r in first.items() if min(all_events[c]) != r["tick"])

        def an_recall(rows: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
            out = {n: {str(k): (sum(r["ranks"][n] <= k for r in rows) / len(rows)) if rows else float("nan")
                       for k in KS} for n in names}
            out["random"] = {str(k): (sum(min(k, r["n_pairs"]) / r["n_pairs"] for r in rows) / len(rows)) if rows else float("nan")
                             for k in KS}
            return out

        fb_rows = list(first.values())
        report["event_anchored_pair_recall"] = {
            "query_set": "exact_event_anchor_snapshots", "anchored_events": len(an_rows), **counts,
            "recall_at_k": an_recall(an_rows),
            "per_match_recall_at_3": {m: an_recall([r for r in an_rows if r["match_id"] == m])
                                      for m in sorted({r["match_id"] for r in an_rows})},
        }
        report["first_death_pair_at_minus_h"] = {
            "label": "pair ranking of each round's first attributed death at -H s; NOT First Blood POV pre-roll, NOT watch quality",
            "rounds": len(fb_rows), "first_death_not_anchorable": fb_mismatch,
            "top1": {n: sum(r["ranks"][n] <= 1 for r in fb_rows) for n in names},
            "top3": {n: sum(r["ranks"][n] <= 3 for r in fb_rows) for n in names},
            "random_expected_top3": sum(min(3, r["n_pairs"]) / r["n_pairs"] for r in fb_rows),
            "per_match_top3": {m: {n: sum(r["ranks"][n] <= 3 for r in fb_rows if r["match_id"] == m) for n in names}
                               | {"rounds": sum(1 for r in fb_rows if r["match_id"] == m)}
                               for m in sorted({r["match_id"] for r in fb_rows})},
        }
    # bootstrap over (match, round) clusters: difference vs distance
    if bootstrap > 0 and clusters:
        rng = np.random.default_rng(seed)
        an_by_c: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
        for r in an_rows:
            an_by_c[(r["match_id"], r["round"])].append(r)
        fb_by_c = {(r["match_id"], r["round"]): r for r in fb_rows} if an_rows else {}
        all_c = sorted(set(clusters) | set(an_by_c))
        diffs: dict[str, dict[str, list[float]]] = {n: {"fixed_r3": [], "anchored_r3": [], "first_death_top3": []}
                                                     for n in names if n != "distance"}
        for _ in range(bootstrap):
            pick = [all_c[i] for i in rng.integers(len(all_c), size=len(all_c))]
            pos = sum(fx_pos.get(c, 0) for c in pick)
            a_rows = [r for c in pick for r in an_by_c.get(c, [])]
            f_rows = [fb_by_c[c] for c in pick if c in fb_by_c]
            for n in diffs:
                if pos:
                    d = sum(fx_hits[c][n][1] - fx_hits[c]["distance"][1] for c in pick if c in fx_hits) / pos
                    diffs[n]["fixed_r3"].append(d)
                if a_rows:
                    diffs[n]["anchored_r3"].append(
                        sum((r["ranks"][n] <= 3) - (r["ranks"]["distance"] <= 3) for r in a_rows) / len(a_rows))
                if f_rows:
                    diffs[n]["first_death_top3"].append(
                        sum((r["ranks"][n] <= 3) - (r["ranks"]["distance"] <= 3) for r in f_rows))
        report["bootstrap_vs_distance"] = {
            "unit": "(match_id, round) clusters resampled with replacement", "reps": bootstrap, "seed": seed,
            "clusters": len(all_c),
            "ci95": {n: {m: ([float(np.quantile(v, 0.025)), float(np.quantile(v, 0.975))] if v else None)
                         for m, v in d.items()} for n, d in diffs.items()},
            "note": "first_death_top3 diff is a count over the resampled rounds; fixed/anchored are recall differences",
        }
    return report


def _load(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--samples", type=Path, required=True, help="Fixed-cadence sample JSONL (train + held-out)")
    parser.add_argument("--anchor-samples", type=Path, help="Exact event-anchor JSONL (adapter --anchor-out)")
    parser.add_argument("--events", type=Path, help="Duel JSONL (adapter --events-out)")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--eval-split", choices=("validation", "test"), default="validation")
    parser.add_argument("--horizon", type=int, default=3)
    parser.add_argument("--target", choices=("kill", "damage"), default="kill")
    parser.add_argument("--min-matches", type=int, default=3)
    parser.add_argument("--bootstrap", type=int, default=2000)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)
    try:
        if args.out.exists():
            raise ValueError("choose a new output path; inputs and old runs are never overwritten")
        if (args.anchor_samples is None) != (args.events is None):
            raise ValueError("--anchor-samples and --events go together")
        samples = _load(args.samples)
        validate_samples(samples)
        anchors = _load(args.anchor_samples) if args.anchor_samples else None
        events = _load(args.events) if args.events else None
        if anchors is not None:
            validate_anchor_samples(samples, anchors)
        train = [s for s in samples if s["split"] == "train" and s["target"] == args.target and s["horizon_s"] == args.horizon]
        held = [s for s in samples if s["split"] == args.eval_split]
        if not train or not held:
            raise ValueError("both train and held-out samples are required")
        from agentob.map_event_prior import _date

        if max(_date(s["played_at"]) for s in train) >= min(_date(s["played_at"]) for s in held):
            raise ValueError("training matches must precede held-out matches")
        models = fit_models(train, seed=args.seed, min_matches=args.min_matches)
        held_anchors = [s for s in anchors if s["split"] == args.eval_split] if anchors is not None else None
        report = evaluate(models, held, held_anchors, events, horizon_s=args.horizon, target=args.target,
                          bootstrap=args.bootstrap, seed=args.seed)
        report.update({
            "schema_version": 1, "eval_split": args.eval_split, "target": args.target, "horizon_s": args.horizon,
            "zone_schema": sorted({s["zone_schema"] for s in samples}),
            "train_matches": sorted({s["match_id"] for s in train}),
            "evaluation_matches": sorted({s["match_id"] for s in held}),
            "train_base_rate": models["_base_rate"](train[0])[0],
            "evidence_level": "offline_experiment_not_ob_quality",
            "calibrated": False,
            "input_sha256": hashlib.sha256(args.samples.read_bytes()).hexdigest(),
            "implementation_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        })
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, allow_nan=True)
        print(f"Wrote {args.out}")
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
