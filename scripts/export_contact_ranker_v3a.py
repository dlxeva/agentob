"""Export v3 variant (a) ``gbdt_full_nodmg`` as the opt-in live contact ranker artifact.

Offline only. Fits on the v2 TRAIN split exactly as ``pair_scorer_v2 score``
does (target kill, H=3, fixed snapshots, labelled rows; frozen v2
hyperparameters, random_state 0), then pickles the fitted model plus the
feature spec the live module needs. The artifact is not committed; its
sha256 goes into ``models/contact_ranker_pair_gbdt_v3a.card.json``.

    PYTHONPATH=src python scripts/export_contact_ranker_v3a.py \
        --table runs-v2/pairs-v2.parquet --zone-fill runs-v2/zone-fill-v2.json \
        --out /path/pair_gbdt_v3a.pkl
"""

from __future__ import annotations

import argparse
import hashlib
import json
import pickle
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    import numpy as np
    import polars as pl
    import sklearn

    from agentob import pair_scorer_v2 as ps

    parser = argparse.ArgumentParser()
    parser.add_argument("--table", type=Path, required=True)
    parser.add_argument("--zone-fill", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    if args.out.exists():
        raise SystemExit("refusing to overwrite an existing artifact")

    df = pl.read_parquet(args.table).filter((pl.col("target") == "kill") & (pl.col("horizon_s") == 3))
    train = df.filter((pl.col("split") == "train") & (pl.col("sample_kind") == "fixed") & pl.col("label").is_not_null())
    y = train["label"].to_numpy().astype(int)
    dist_fill = float(train["distance_units"].drop_nulls().max())
    kind, numeric, cats = ps.VARIANTS["gbdt_full_nodmg"]
    model = ps._Variant(kind, numeric, cats, 0).fit(train, y, dist_fill)

    # Parity: held-out fixed-snapshot Recall@3 must match the v3 run.
    val = df.filter((pl.col("split") == "validation") & (pl.col("sample_kind") == "fixed"))
    p = model.predict(val)
    ranks = ps._ranks(val, p)
    pos = val["label"].to_numpy() == 1
    recall3 = float((ranks[pos] <= 3).mean())

    fill = json.loads(args.zone_fill.read_text(encoding="utf-8"))
    payload = {
        "name": "pair_gbdt_v3a",
        "format_version": 1,
        "model": model.model,
        "numeric": list(numeric),
        "categorical": list(cats),
        "vocab": model.vocab,
        "dist_fill": dist_fill,
        "move_scale": {c: list(ps.MOVE_SCALE[c]) for c in ps.MOVE_COLUMNS if c not in ps.DAMAGE_COLUMNS},
        "time_bucket_cap": 15,
        "lookback_ticks": 32,
        "zone_fill": fill,
        "train_matches": sorted(train["match_id"].unique().to_list()),
        "train_pair_rows": train.height,
        "sklearn_version": sklearn.__version__,
        "numpy_version": np.__version__,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("wb") as handle:
        pickle.dump(payload, handle, protocol=5)
    sha = hashlib.sha256(args.out.read_bytes()).hexdigest()
    print(json.dumps({
        "artifact": str(args.out), "sha256": sha, "bytes": args.out.stat().st_size,
        "zone_schema": fill["zone_schema"], "dist_fill": dist_fill, "train_pair_rows": train.height,
        "train_matches": len(payload["train_matches"]), "validation_fixed_recall_at_3": recall3,
        "table_sha256": hashlib.sha256(args.table.read_bytes()).hexdigest(),
        "sklearn_version": sklearn.__version__,
    }, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
