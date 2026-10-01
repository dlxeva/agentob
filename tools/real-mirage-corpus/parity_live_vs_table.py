"""Live contact_ranker features vs the offline v2 pair table on real held-out snapshots."""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json, sys, math, random
import numpy as np, polars as pl
sys.path.insert(0, REPO + "/src")
from agentob import pair_scorer_v2 as ps
from agentob.contact_ranker import load_contact_ranker, pair_features, design_row
from agentob.state_builder import StateBuilder

ranker = load_contact_ranker(CORPUS + "/models/pair_gbdt_v3a.pkl")
spec = ranker.spec
man = json.load(open(CORPUS + "/manifest-v2.json"))
table = pl.read_parquet(CORPUS + "/runs-v2/pairs-v2.parquet").filter(
    (pl.col("target") == "kill") & (pl.col("horizon_s") == 3) & (pl.col("sample_kind") == "fixed"))
report = {}
rng = random.Random(0)
for e in man["entries"]:
    if e["split"] == "train":
        continue
    sub = table.filter(pl.col("match_id") == e["match_id"])
    ticks = sorted(set(sub["tick"].to_list()))
    pick = sorted(rng.sample(ticks, min(60, len(ticks))))
    b = StateBuilder.from_parquet(e["ticks_path"], e["events_path"], lookback_ticks=32)
    sid = dict(zip(*[b.ticks[c].cast(pl.Utf8).to_list() for c in ("steamid", "player_id")]))
    max_abs = 0.0; n = 0; cat_mis = 0; p_abs = 0.0
    for t in pick:
        rows = sub.filter(pl.col("tick") == t)
        st = b.at(t)
        by = {p.id: p for p in st.players}
        X_off = ps._matrix(rows, tuple(spec["numeric"]), spec["dist_fill"])
        codes = [[spec["vocab"][c].get(v, float("nan")) for v in rows[c].to_list()] for c in spec["categorical"]]
        D_off = np.column_stack([X_off, *[np.array(cc, dtype=float) for cc in codes]])
        live = []
        for r in rows.select("t_id", "ct_id").to_dicts():
            tp, cp = by[sid[r["t_id"]]], by[sid[r["ct_id"]]]
            live.append(design_row(pair_features(st, tp, cp, spec["zone_fill"]), spec))
        D_live = np.asarray(live, dtype=float)
        both_nan = np.isnan(D_off) & np.isnan(D_live)
        diff = np.where(both_nan, 0.0, np.abs(D_off - D_live))
        diff = np.where(np.isnan(diff), np.inf, diff)
        max_abs = max(max_abs, float(diff.max())); n += len(rows)
        cat_mis += int((diff[:, len(spec["numeric"]):] > 0).sum())
        p_off = ranker.model.predict_proba(D_off)[:, 1]; p_live = ranker.model.predict_proba(D_live)[:, 1]
        p_abs = max(p_abs, float(np.abs(p_off - p_live).max()))
    report[e["match_id"]] = {"split": e["split"], "snapshots": len(pick), "pairs": n, "max_abs_feature_diff": max_abs,
                             "categorical_mismatches": cat_mis, "max_abs_prob_diff": p_abs}
    print(e["match_id"], report[e["match_id"]], flush=True)
json.dump(report, open(CORPUS + "/v4/parity_live_vs_table.json", "w"), indent=2)
