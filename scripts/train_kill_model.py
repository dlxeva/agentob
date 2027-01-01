"""Train and export the model in src/agentob/kill_model.json.

Input: directories made by `python -m agentob.parse_demo DEMO -o DIR --tick-stride 8`,
with the verified clock fields CausalDemoFeed needs. Needs the research extra.
  python scripts/train_kill_model.py --out src/agentob/kill_model.json DIR [DIR ...]
"""
import argparse
import json
from pathlib import Path
import sys

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "src"), str(ROOT / "tools/cs2")]
from agentob.cs2_realtime import CausalDemoFeed  # noqa: E402
from agentob.kill_features import FEATURES, KillFeatures  # noqa: E402
from agentob.window_stream import RATE  # noqa: E402
from stream_benchmark import packets  # noqa: E402

HORIZON = 4 * RATE


def table(directory):
    """Features at every second grid step. Label: a kill involves the player within 4 seconds."""
    feed = CausalDemoFeed.from_parquet(directory)
    deaths = {}
    for e in feed._events.iter_rows(named=True):
        if e["event_name"] == "player_death":
            for name in {e["attacker_name"] or "", e["user_name"] or ""}:
                deaths.setdefault(name, []).append(e["tick"])
    deaths = {k: np.sort(v) for k, v in deaths.items()}
    features, xs, ys = KillFeatures(), [], []
    for p in packets(feed):
        names, x = features.accept(p["tick"], p["players"], p["events"])
        if p["tick"] // 32 % 2 or not names:
            continue
        xs.append(x)
        for name in names:
            d = deaths.get(name, np.empty(0))
            a, b = np.searchsorted(d, [p["tick"], p["tick"] + HORIZON], "right")
            ys.append(b > a)
    return np.concatenate(xs).astype(np.float32), np.array(ys)


def export(model, maps):
    out = dict(features=list(FEATURES), horizon_ticks=HORIZON, trained_on=maps,
               baseline=float(model._baseline_prediction.ravel()[0]),
               roots=[], feature=[], left=[], right=[], value=[], missing_left=[])
    for (tree,) in model._predictors:
        base = len(out["feature"])
        out["roots"].append(base)
        for n in tree.nodes:
            leaf = bool(n["is_leaf"])
            out["feature"].append(-1 if leaf else int(n["feature_idx"]))
            out["left"].append(0 if leaf else base + int(n["left"]))
            out["right"].append(0 if leaf else base + int(n["right"]))
            out["value"].append(float(n["value"] if leaf else n["num_threshold"]))
            out["missing_left"].append(int(n["missing_go_to_left"]))
    return out


def main():
    from sklearn.ensemble import HistGradientBoostingClassifier
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("derived", type=Path, nargs="+")
    a = ap.parse_args()
    directories = sorted(a.derived, key=lambda d: d.name)
    xs, ys = zip(*map(table, directories))
    x, y = np.concatenate(xs), np.concatenate(ys)
    model = HistGradientBoostingClassifier(
        max_iter=150, learning_rate=.08, max_leaf_nodes=15, min_samples_leaf=100,
        l2_regularization=5, random_state=0, early_stopping=False).fit(x, y)
    a.out.write_text(json.dumps(export(model, [d.name for d in directories]), separators=(",", ":")) + "\n",
                     encoding="utf8")
    from agentob.kill_picker import TreeModel
    gap = np.abs(TreeModel(a.out).predict(x[:20000]) - model.predict_proba(x[:20000])[:, 1]).max()
    print(f"{len(directories)} maps, {len(y)} rows, {y.mean():.4f} positive, export error {gap:.1e}")


if __name__ == "__main__":
    main()
