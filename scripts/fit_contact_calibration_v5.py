"""Train-only calibration and out-of-fold (OOF) fold models for the v5 contact policies.

Offline only. All fitting uses the v2 TRAIN split (18 maps, 18 series):
- 6 folds = train maps sorted by played_at, 3 consecutive maps per fold (grouped by series).
- For each fold: refit gbdt_full_nodmg (frozen v2 hyperparameters, random_state 0) on the other
  5 folds, predict the held-out fold -> OOF scores; pickle the fold model in the live artifact
  format (for OOF director runs on train maps only).
- Isotonic regression (and Platt, report only) on OOF scores vs labels of train fixed snapshots.
- Threshold grid = isotonic-calibrated OOF probability of the top CONTACT_DISTANCE-gated pair per
  train fixed snapshot, at its 50th / 75th / 90th percentiles.
Validation calibration of the full-train model is computed for the report only (never used to choose
anything).

    PYTHONPATH=src python scripts/fit_contact_calibration_v5.py --table runs-v2/pairs-v2.parquet \
        --zone-fill runs-v2/zone-fill-v2.json --full-model models/pair_gbdt_v3a.pkl \
        --fold-dir models/v5 --out models/contact_ranker_pair_gbdt_v3a.calibration.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import sys
from pathlib import Path

GATE = 1200.0
N_FOLDS = 6


def _reliability(p, y, bins=10):
    import numpy as np

    order = np.argsort(p)
    chunks = np.array_split(order, bins)
    rows = []
    ece = 0.0
    for c in chunks:
        if len(c) == 0:
            continue
        mp, my = float(p[c].mean()), float(y[c].mean())
        rows.append({"n": int(len(c)), "mean_p": mp, "obs_rate": my})
        ece += len(c) / len(p) * abs(mp - my)
    return rows, float(ece)


def _top_rel(df, p, y, bins=10):
    """Reliability of the top gated pair per snapshot (the probability the policies read)."""
    import numpy as np
    import polars as pl

    d = df.select("snap", "distance_units").with_columns(pl.Series("p", p), pl.Series("y", y))
    d = d.filter(pl.col("distance_units") <= GATE).sort(["snap", "p"], descending=[False, True])
    top = d.group_by("snap", maintain_order=True).first()
    tp, ty = top["p"].to_numpy(), top["y"].to_numpy().astype(float)
    rows, ece = _reliability(tp, ty, bins)
    return {"snapshots": int(len(tp)), "brier": float(np.mean((tp - ty) ** 2)), "ece": ece, "bins": rows,
            "quantiles": {q: float(np.quantile(tp, q / 100)) for q in (50, 75, 90, 95, 99)}}


def main(argv: list[str] | None = None) -> int:
    import numpy as np
    import polars as pl
    import sklearn
    from sklearn.isotonic import IsotonicRegression
    from sklearn.linear_model import LogisticRegression

    from agentob import pair_scorer_v2 as ps

    ap = argparse.ArgumentParser()
    ap.add_argument("--table", type=Path, required=True)
    ap.add_argument("--zone-fill", type=Path, required=True)
    ap.add_argument("--full-model", type=Path, required=True)
    ap.add_argument("--fold-dir", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)

    df = pl.read_parquet(args.table).filter((pl.col("target") == "kill") & (pl.col("horizon_s") == 3))
    train = df.filter((pl.col("split") == "train") & (pl.col("sample_kind") == "fixed") & pl.col("label").is_not_null())
    order = train.select("match_id", "played_at").unique().sort("played_at")["match_id"].to_list()
    fold_of = {m: i // (len(order) // N_FOLDS) for i, m in enumerate(order)}
    train = train.with_columns(pl.col("match_id").replace_strict(fold_of).alias("fold"))
    kind, numeric, cats = ps.VARIANTS["gbdt_full_nodmg"]
    fill = json.loads(args.zone_fill.read_text(encoding="utf-8"))
    oof = np.full(train.height, np.nan)
    folds = []
    args.fold_dir.mkdir(parents=True, exist_ok=True)
    for k in range(N_FOLDS):
        fit = train.filter(pl.col("fold") != k)
        y = fit["label"].to_numpy().astype(int)
        dist_fill = float(fit["distance_units"].drop_nulls().max())
        model = ps._Variant(kind, numeric, cats, 0).fit(fit, y, dist_fill)
        mask = (train["fold"] == k).to_numpy()
        oof[mask] = model.predict(train.filter(pl.col("fold") == k))
        payload = {
            "name": "pair_gbdt_v3a", "format_version": 1, "model": model.model, "numeric": list(numeric),
            "categorical": list(cats), "vocab": model.vocab, "dist_fill": dist_fill,
            "move_scale": {c: list(ps.MOVE_SCALE[c]) for c in ps.MOVE_COLUMNS if c not in ps.DAMAGE_COLUMNS},
            "time_bucket_cap": 15, "lookback_ticks": 32, "zone_fill": fill,
            "train_matches": sorted(fit["match_id"].unique().to_list()), "train_pair_rows": fit.height,
            "sklearn_version": sklearn.__version__, "oof_fold": k,
        }
        path = args.fold_dir / f"pair_gbdt_v3a_fold{k}.pkl"
        path.write_bytes(pickle.dumps(payload, protocol=5))
        held = sorted(m for m, f in fold_of.items() if f == k)
        folds.append({"fold": k, "held_out_matches": held, "artifact": path.name,
                      "sha256": hashlib.sha256(path.read_bytes()).hexdigest()})
        print(f"fold {k} done", flush=True)
    y = train["label"].to_numpy().astype(float)
    iso = IsotonicRegression(y_min=0.0, y_max=1.0, out_of_bounds="clip").fit(oof, y)
    platt = LogisticRegression(C=1e6, max_iter=1000).fit(np.log(np.clip(oof, 1e-6, 1 - 1e-6) / np.clip(1 - oof, 1e-6, 1)).reshape(-1, 1), y)
    knots_x, knots_y = iso.X_thresholds_.tolist(), iso.y_thresholds_.tolist()
    cal = lambda p: np.interp(p, knots_x, knots_y)
    p_iso = cal(oof)
    logit = np.log(np.clip(oof, 1e-6, 1 - 1e-6) / np.clip(1 - oof, 1e-6, 1)).reshape(-1, 1)
    p_platt = platt.predict_proba(logit)[:, 1]
    report = {"oof_pair": {}, "oof_top_gated_pair": {}, "validation_full_model": {}}
    for name, p in (("raw", oof), ("isotonic", p_iso), ("platt", p_platt)):
        rows, ece = _reliability(p, y)
        report["oof_pair"][name] = {"brier": float(np.mean((p - y) ** 2)), "ece": ece, "bins": rows}
        report["oof_top_gated_pair"][name] = _top_rel(train, p, y)
    # validation: full-train model + isotonic (report only)
    full = pickle.loads(args.full_model.read_bytes())
    val = df.filter((pl.col("split") == "validation") & (pl.col("sample_kind") == "fixed") & pl.col("label").is_not_null())
    Xv = ps._matrix(val, tuple(full["numeric"]), full["dist_fill"])
    codes = [np.array([float(full["vocab"][c][v]) if v in full["vocab"][c] else np.nan for v in val[c].to_list()]) for c in full["categorical"]]
    pv = full["model"].predict_proba(np.column_stack([Xv, *codes]))[:, 1]
    yv = val["label"].to_numpy().astype(float)
    for name, p in (("raw", pv), ("isotonic", cal(pv))):
        rows, ece = _reliability(p, yv)
        report["validation_full_model"][name] = {"brier": float(np.mean((p - yv) ** 2)), "ece": ece, "bins": rows,
                                                 "top_gated_pair": _top_rel(val, p, yv)}
    q = report["oof_top_gated_pair"]["isotonic"]["quantiles"]
    out = {
        "name": "pair_gbdt_v3a_calibration_v5", "calibrator": "isotonic (sklearn IsotonicRegression, clip) on train OOF pair scores",
        "applies_to_artifact_sha256": hashlib.sha256(args.full_model.read_bytes()).hexdigest(),
        "isotonic_x": knots_x, "isotonic_y": knots_y,
        "train_oof_rows": int(train.height), "folds": folds, "fold_rule": "train maps by played_at, 3 consecutive per fold",
        "threshold_grid": {"p50": q[50], "p75": q[75], "p90": q[90]},
        "threshold_grid_rule": "isotonic OOF p of the top <=1200u pair per train fixed snapshot, 50/75/90th percentiles",
        "selected": None,
        "report": report, "sklearn_version": sklearn.__version__,
        "table_sha256": hashlib.sha256(args.table.read_bytes()).hexdigest(),
    }
    args.out.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    print(json.dumps({"grid": out["threshold_grid"], "oof_pair": {k: v["brier"] for k, v in report["oof_pair"].items()},
                      "oof_top_ece": {k: v["ece"] for k, v in report["oof_top_gated_pair"].items()},
                      "val_top_ece": {k: v["top_gated_pair"]["ece"] for k, v in report["validation_full_model"].items()},
                      "knots": len(knots_x)}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
