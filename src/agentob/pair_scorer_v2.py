"""Columnar offline pair scorer v2: movement/view and zones on top of distance.

Research only. Never imported by the live director, Top-K, RuleBaseline, Jev,
CLEAR_P0 or any guard. Two steps, both streaming so a multi-match corpus fits
in memory:

  ``table``  adapter JSONL (fixed-cadence samples and/or exact event-anchor
             samples, validated per file with the kernel's own validators)
             -> one parquet row per (snapshot, T x CT pair).
  ``score``  fit frozen LR/GBDT variants on TRAIN fixed-cadence labelled rows
             only, then rank every held-out snapshot's complete pair set.

Variants (fixed a priori; hyper-parameters are the v1 ones, never tuned):
  distance                 nearest pair first (baseline)
  lr_distance              distance, log distance
  lr_move / gbdt_move      + motion/view (closing speed, speeds, yaw/pitch offsets,
                             mutual facing, LOS proxy, time since damage)
  lr_zone / gbdt_zone      distance + T/CT zone (LR also zone pair)
  lr_nozone / gbdt_nozone  full minus zones
  lr_full / gbdt_full      distance + motion/view + zones + weapons + |dz| +
                             alive counts, time bucket, phase
Ties break by distance then ids, as in the kernel. Probabilities are not
calibrated claims. Metrics are pair-ranking proxies, not First Blood POV
pre-roll and not watch quality.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable

from agentob.map_event_prior import (
    EVENT_ANCHOR,
    MOTION_FEATURES,
    _date,
    is_event_anchor,
    validate_anchor_samples,
    validate_samples,
)

KS = (1, 3, 5)
ID_COLUMNS = ("match_id", "series_id", "demo_sha256", "split", "played_at", "zone_schema", "sample_kind",
              "target", "horizon_s", "tick_rate", "round", "tick", "snap", "n_t", "n_ct", "t_id", "ct_id", "label")
CAT_FEATURES = ("t_zone", "ct_zone", "t_weapon", "ct_weapon", "phase")
NUM_FEATURES = ("distance_units", "dz_units", "time_bucket", *sorted(MOTION_FEATURES))
MOVE_COLUMNS = ("closing_speed", "t_speed", "ct_speed", "t_yaw_off", "ct_yaw_off", "t_pitch_off", "ct_pitch_off",
                "mutual_facing_30", "los_proxy", "since_pair_damage_s", "since_t_damage_s", "since_ct_damage_s")
# value scale, fill when missing (since_* missing = no damage this round = cap)
MOVE_SCALE = {"closing_speed": (100.0, 0.0), "t_speed": (100.0, 0.0), "ct_speed": (100.0, 0.0),
              "t_yaw_off": (180.0, 0.0), "ct_yaw_off": (180.0, 0.0), "t_pitch_off": (90.0, 0.0),
              "ct_pitch_off": (90.0, 0.0), "mutual_facing_30": (1.0, 0.0), "los_proxy": (1.0, 0.0),
              "since_pair_damage_s": (30.0, 30.0), "since_t_damage_s": (30.0, 30.0),
              "since_ct_damage_s": (30.0, 30.0)}
DIST = ("distance_k", "log_distance", "distance_missing")
MOVE = tuple(n for c in MOVE_COLUMNS for n in (c, c + "_missing"))
CONTEXT = ("dz", "dz_missing", "alive_t", "alive_ct", "time_bucket")
NOZONE_CATS = ("t_weapon", "ct_weapon", "phase")
VARIANTS: dict[str, tuple[str, tuple[str, ...], tuple[str, ...]]] = {
    "lr_distance": ("lr", DIST, ()),
    "lr_move": ("lr", DIST + MOVE, ()),
    "gbdt_move": ("gbdt", DIST + MOVE, ()),
    "lr_zone": ("lr", DIST, ("t_zone", "ct_zone", "zone_pair")),
    "gbdt_zone": ("gbdt", DIST, ("t_zone", "ct_zone")),
    "lr_nozone": ("lr", DIST + MOVE + CONTEXT, NOZONE_CATS),
    "gbdt_nozone": ("gbdt", DIST + MOVE + CONTEXT, NOZONE_CATS),
    "lr_full": ("lr", DIST + MOVE + CONTEXT, NOZONE_CATS + ("t_zone", "ct_zone", "zone_pair")),
    "gbdt_full": ("gbdt", DIST + MOVE + CONTEXT, NOZONE_CATS + ("t_zone", "ct_zone")),
}
# v3 ablations: does the gain survive without "already fighting" signals?
DAMAGE_COLUMNS = ("since_pair_damage_s", "since_t_damage_s", "since_ct_damage_s")
FACING_COLUMNS = ("mutual_facing_30", "los_proxy", "t_yaw_off", "ct_yaw_off")
MOVE_NODMG = tuple(n for c in MOVE_COLUMNS if c not in DAMAGE_COLUMNS for n in (c, c + "_missing"))
MOVE_KIN = tuple(n for c in MOVE_COLUMNS if c not in DAMAGE_COLUMNS + FACING_COLUMNS for n in (c, c + "_missing"))
VARIANTS["gbdt_full_nodmg"] = ("gbdt", DIST + MOVE_NODMG + CONTEXT, NOZONE_CATS + ("t_zone", "ct_zone"))
VARIANTS["gbdt_full_kin"] = ("gbdt", DIST + MOVE_KIN + CONTEXT, NOZONE_CATS + ("t_zone", "ct_zone"))
RANKERS = ("distance", *VARIANTS)
HOT_S, COLD_S = 5.0, 10.0
STRATA = ("cold", "warm", "hot", "pair_hot5")
POV_RANKERS = ("distance", "gbdt_full", "gbdt_full_nodmg", "gbdt_full_kin")
# (name, minuend, subtrahend); the first is the single pre-registered primary contrast
CONTRASTS = (
    ("primary_gbdt_full_vs_distance", "gbdt_full", "distance"),
    *((f"{n}_vs_distance", n, "distance") for n in VARIANTS if n != "gbdt_full"),
    ("zones_gbdt_full_vs_gbdt_nozone", "gbdt_full", "gbdt_nozone"),
    ("zones_lr_full_vs_lr_nozone", "lr_full", "lr_nozone"),
    ("move_gbdt_move_vs_lr_distance", "gbdt_move", "lr_distance"),
    ("move_lr_move_vs_lr_distance", "lr_move", "lr_distance"),
    ("ablation_gbdt_full_vs_nodmg", "gbdt_full", "gbdt_full_nodmg"),
    ("ablation_nodmg_vs_kin", "gbdt_full_nodmg", "gbdt_full_kin"),
)


def stratum_of(since_t: float | None, since_ct: float | None) -> str:
    """Kill pair heat at the anchor from causal last-damage times (seconds, <= T).

    hot: either player in any damage within HOT_S; cold: neither within COLD_S
    (including no damage this round); warm: in between.
    """
    recent = [v for v in (since_t, since_ct) if v is not None]
    if not recent or min(recent) > COLD_S:
        return "cold"
    return "hot" if min(recent) <= HOT_S else "warm"


def _single_pov(order: list[tuple[str, str]], t_side: set[str]) -> str:
    """One POV from a ranking: most frequent player in the top-3 pairs; ties ->
    in top-1 pair, then T side, then id."""
    top3 = order[:3]
    counts: dict[str, int] = defaultdict(int)
    for t, ct in top3:
        counts[t] += 1
        counts[ct] += 1
    first = set(order[0])
    return sorted(counts, key=lambda p: (-counts[p], p not in first, p not in t_side, p))[0]


def pov_proxy(snapshot_pairs: list[tuple[str, str]], ranks: list[int], killer: str, victim: str) -> dict[str, Any]:
    """POV pre-roll PROXY for one first-kill anchor snapshot under one ranking."""
    order = [pair for _, pair in sorted(zip(ranks, snapshot_pairs))]
    want = {killer, victim}
    union = {p for pair in order[:3] for p in pair}
    single = _single_pov(order, {t for t, _ in snapshot_pairs})
    return {"top1pair": float(bool(want & set(order[0]))), "top3union": float(bool(want & union)),
            "top3union_size": float(len(union)), "single": float(single in want), "single_killer": float(single == killer)}


def pov_random(snapshot_pairs: list[tuple[str, str]], killer: str, victim: str) -> dict[str, float]:
    import itertools as it

    n_t = len({t for t, _ in snapshot_pairs})
    n_ct = len({c for _, c in snapshot_pairs})
    want = {killer, victim}
    combos = list(it.combinations(snapshot_pairs, min(3, len(snapshot_pairs))))
    union = sum(bool(want & {p for pair in combo for p in pair}) for combo in combos) / len(combos)
    return {"top1pair": (n_t + n_ct - 1) / (n_t * n_ct), "top3union": union, "single": 2 / (n_t + n_ct),
            "single_killer": 1 / (n_t + n_ct)}


# --------------------------------------------------------------------------- table
def _iter_jsonl(path: Path) -> Iterable[dict[str, Any]]:
    with path.open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def _rows_of(samples: list[dict[str, Any]], snap0: int) -> dict[str, list[Any]]:
    cols: dict[str, list[Any]] = {c: [] for c in (*ID_COLUMNS, *CAT_FEATURES, *NUM_FEATURES)}
    for offset, s in enumerate(samples):
        kind = EVENT_ANCHOR if is_event_anchor(s) else "fixed"
        n_t, n_ct = len(s["alive_t_ids"]), len(s["alive_ct_ids"])
        for p in s["pairs"]:
            f = p["features"]
            for c, v in (("match_id", s["match_id"]), ("series_id", s["series_id"]), ("demo_sha256", s["demo_sha256"]),
                         ("split", s["split"]), ("played_at", s["played_at"]), ("zone_schema", s["zone_schema"]),
                         ("sample_kind", kind), ("target", s["target"]), ("horizon_s", s["horizon_s"]),
                         ("tick_rate", s["tick_rate"]), ("round", s["round"]), ("tick", s["tick"]),
                         ("snap", snap0 + offset), ("n_t", n_t), ("n_ct", n_ct), ("t_id", p["t_id"]),
                         ("ct_id", p["ct_id"]), ("label", p["label"])):
                cols[c].append(v)
            for c in CAT_FEATURES:
                cols[c].append(f[c])
            for c in NUM_FEATURES:
                v = f.get(c)
                if c == "time_bucket":
                    v = float(min(int(v), 15)) if str(v).isdigit() else 0.0
                cols[c].append(None if v is None else float(v))
    return cols


def build_table(samples_paths: list[Path], anchor_paths: list[Path], out: Path) -> dict[str, Any]:
    """Validate each per-match file with the kernel validators, then write one parquet.

    Cross-file: match_id / series_id / demo_sha256 must map to one split, and
    one demo cannot appear as two matches (kernel rules, re-checked globally).
    """
    import polars as pl

    if out.exists():
        raise ValueError("choose a new output path; inputs and old runs are never overwritten")
    if len(samples_paths) != len(anchor_paths):
        raise ValueError("one anchor file per samples file")
    frames = []
    identity: dict[tuple[str, str], str] = {}
    demo_match: dict[str, str] = {}
    snap = 0
    summary = []
    for sp, ap in zip(samples_paths, anchor_paths):
        samples = list(_iter_jsonl(sp))
        validate_samples(samples)
        if any(is_event_anchor(s) for s in samples):
            raise ValueError(f"{sp}: event-anchor rows inside fixed samples")
        anchors = list(_iter_jsonl(ap))
        if anchors:
            validate_anchor_samples(samples, anchors)
        for s in samples[:1] + anchors[:1]:
            for field in ("match_id", "series_id", "demo_sha256"):
                key = (field, s[field])
                if identity.setdefault(key, s["split"]) != s["split"]:
                    raise ValueError(f"split leakage via {field}")
            if demo_match.setdefault(s["demo_sha256"], s["match_id"]) != s["match_id"]:
                raise ValueError("one demo cannot masquerade as multiple matches")
        for group in (samples, anchors):
            if group:
                frames.append(pl.DataFrame(_rows_of(group, snap), infer_schema_length=None))
                snap += len(group)
        summary.append({"samples_file": str(sp), "anchor_file": str(ap), "match_id": samples[0]["match_id"],
                        "split": samples[0]["split"], "fixed_snapshots": len(samples), "anchor_snapshots": len(anchors)})
        del samples, anchors
    table = pl.concat(frames, how="diagonal_relaxed")
    out.parent.mkdir(parents=True, exist_ok=True)
    table.write_parquet(out)
    return {"rows": table.height, "snapshots": snap, "files": summary}


# --------------------------------------------------------------------------- features
def _matrix(df: Any, numeric: tuple[str, ...], dist_fill: float) -> Any:
    import numpy as np

    d = df["distance_units"].to_numpy().astype(float)
    miss = np.isnan(d)
    d = np.where(miss, dist_fill, d)
    out: dict[str, Any] = {"distance_k": d / 1000.0, "log_distance": np.log1p(d), "distance_missing": miss.astype(float)}
    dz = df["dz_units"].to_numpy().astype(float)
    out["dz"], out["dz_missing"] = np.where(np.isnan(dz), 0.0, dz / 100.0), np.isnan(dz).astype(float)
    out["alive_t"], out["alive_ct"] = df["n_t"].to_numpy().astype(float), df["n_ct"].to_numpy().astype(float)
    out["time_bucket"] = df["time_bucket"].to_numpy().astype(float)
    for c in MOVE_COLUMNS:
        scale, fill = MOVE_SCALE[c]
        v = df[c].to_numpy().astype(float) if c in df.columns else np.full(df.height, np.nan)
        out[c] = np.where(np.isnan(v), fill / scale if scale else 0.0, v / scale)
        out[c + "_missing"] = np.isnan(v).astype(float)
    return np.column_stack([out[n] for n in numeric])


def _cats(df: Any, cats: tuple[str, ...]) -> dict[str, Any]:
    out = {}
    for c in cats:
        if c == "zone_pair":
            out[c] = (df["t_zone"] + "|" + df["ct_zone"]).to_numpy()
        else:
            out[c] = df[c].to_numpy()
    return out


class _Variant:
    def __init__(self, kind: str, numeric: tuple[str, ...], cats: tuple[str, ...], seed: int):
        self.kind, self.numeric, self.cats, self.seed = kind, numeric, cats, seed

    def fit(self, df: Any, y: Any, dist_fill: float) -> "_Variant":
        import numpy as np
        from sklearn.ensemble import HistGradientBoostingClassifier
        from sklearn.linear_model import LogisticRegression

        self.dist_fill = dist_fill
        X = _matrix(df, self.numeric, dist_fill)
        cats = _cats(df, self.cats)
        self.vocab = {c: {v: i for i, v in enumerate(sorted(set(cats[c].tolist())))} for c in self.cats}
        if self.kind == "lr":
            self.mean, self.std = X.mean(axis=0), X.std(axis=0)
            self.std[self.std == 0] = 1.0
            self.model = LogisticRegression(C=1.0, max_iter=3000, solver="lbfgs").fit(self._sparse(X, cats), y)
        else:
            mask = [False] * len(self.numeric) + [True] * len(self.cats)
            self.model = HistGradientBoostingClassifier(
                max_iter=200, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=200, l2_regularization=1.0,
                early_stopping=False, random_state=self.seed, categorical_features=mask if any(mask) else None,
            ).fit(self._dense(X, cats), y)
        return self

    def _sparse(self, X: Any, cats: dict[str, Any]) -> Any:
        import numpy as np
        from scipy import sparse

        blocks = [sparse.csr_matrix((X - self.mean) / self.std)]
        for c in self.cats:
            vocab = self.vocab[c]
            idx = np.array([vocab.get(v, -1) for v in cats[c].tolist()])
            keep = idx >= 0  # unseen categories encode as all-zero
            rows = np.nonzero(keep)[0]
            blocks.append(sparse.csr_matrix((np.ones(len(rows)), (rows, idx[keep])), shape=(X.shape[0], len(vocab))))
        return sparse.hstack(blocks, format="csr")

    def _dense(self, X: Any, cats: dict[str, Any]) -> Any:
        import numpy as np

        codes = [np.array([float(self.vocab[c][v]) if v in self.vocab[c] else np.nan for v in cats[c].tolist()])
                 for c in self.cats]
        return np.column_stack([X, *codes]) if codes else X

    def predict(self, df: Any) -> Any:
        X = _matrix(df, self.numeric, self.dist_fill)
        cats = _cats(df, self.cats)
        design = self._sparse(X, cats) if self.kind == "lr" else self._dense(X, cats)
        return self.model.predict_proba(design)[:, 1]


# --------------------------------------------------------------------------- ranking / metrics
def _ranks(df: Any, scores: Any | None) -> Any:
    """1-based rank of each row within its snapshot; ties -> distance, t_id, ct_id."""
    import numpy as np

    d = df["distance_units"].to_numpy().astype(float)
    d = np.where(np.isnan(d), np.inf, d)
    t_code = df["t_id"].rank("dense").to_numpy()
    ct_code = df["ct_id"].rank("dense").to_numpy()
    primary = np.zeros(len(d)) if scores is None else -np.asarray(scores, dtype=float)
    snap = df["snap"].to_numpy()
    order = np.lexsort((ct_code, t_code, d, primary, snap))
    ranks = np.empty(len(d), dtype=np.int64)
    sorted_snap = snap[order]
    starts = np.r_[0, np.nonzero(np.diff(sorted_snap))[0] + 1]
    pos = np.arange(len(d)) - np.repeat(starts, np.diff(np.r_[starts, len(d)]))
    ranks[order] = pos + 1
    return ranks


def _ci(values: Any) -> list[float] | None:
    import numpy as np

    values = np.asarray(values, dtype=float)
    values = values[~np.isnan(values)]
    if values.size == 0:
        return None
    return [float(np.quantile(values, 0.025)), float(np.quantile(values, 0.975))]


def evaluate(df_eval: Any, ranks: dict[str, Any], probs: dict[str, Any], events: list[dict[str, Any]], *,
             horizon_s: int, target: str, bootstrap: int, seed: int) -> dict[str, Any]:
    import numpy as np
    import polars as pl

    names = list(ranks)
    fixed = (df_eval["sample_kind"] == "fixed").to_numpy() & df_eval["label"].is_not_null().to_numpy()
    anchor = (df_eval["sample_kind"] == EVENT_ANCHOR).to_numpy()
    fx = df_eval.filter(pl.Series(fixed))
    lab = fx["label"].to_numpy().astype(float)
    n_pairs_fx = (fx["n_t"] * fx["n_ct"]).to_numpy().astype(float)
    clusters_fx = list(zip(fx["match_id"].to_list(), fx["round"].to_list()))
    # ---- fixed-snapshot recall
    report: dict[str, Any] = {}
    fx_hits = {n: {k: lab * (ranks[n][fixed] <= k) for k in KS} for n in names}
    rand = {k: lab * np.minimum(k, n_pairs_fx) / n_pairs_fx for k in KS}
    pos_total = lab.sum()
    report["fixed_snapshot_pair_recall"] = {
        "snapshots": int(fx["snap"].n_unique()), "positive_pair_windows": int(pos_total),
        "rounds": len(set(clusters_fx)),
        "recall_at_k": {n: {str(k): float(fx_hits[n][k].sum() / pos_total) for k in KS} for n in names}
        | {"random": {str(k): float(rand[k].sum() / pos_total) for k in KS}},
        "brier": {n: float(((probs[n][fixed] - lab) ** 2).mean()) for n in probs},
        "per_match_recall_at_3": {},
    }
    fx_match = fx["match_id"].to_numpy()
    for m in sorted(set(fx_match.tolist())):
        sel = fx_match == m
        pos = lab[sel].sum()
        report["fixed_snapshot_pair_recall"]["per_match_recall_at_3"][m] = (
            {n: (float(fx_hits[n][3][sel].sum() / pos) if pos else None) for n in names}
            | {"random": float(rand[3][sel].sum() / pos) if pos else None, "positive_pair_windows": int(pos)})
    # ---- exact-anchor recall
    an = df_eval.filter(pl.Series(anchor)).with_columns(pl.Series("_row", np.nonzero(anchor)[0]))
    an_ranks = {n: ranks[n][anchor] for n in names}
    key_to_rows: dict[tuple, dict[frozenset, int]] = defaultdict(dict)
    meta: dict[tuple, tuple[bool, int]] = {}
    has_heat = all(c in an.columns for c in DAMAGE_COLUMNS)
    heat = {c: an[c].to_list() for c in DAMAGE_COLUMNS} if has_heat else {}
    snap_pairs: dict[tuple, list[tuple[int, str, str]]] = defaultdict(list)
    for i, (m, r, t, a, c, lb, nt, nc) in enumerate(zip(an["match_id"].to_list(), an["round"].to_list(),
                                                       an["tick"].to_list(), an["t_id"].to_list(),
                                                       an["ct_id"].to_list(), an["label"].to_list(),
                                                       an["n_t"].to_list(), an["n_ct"].to_list())):
        key_to_rows[(m, r, t)][frozenset((a, c))] = i
        snap_pairs[(m, r, t)].append((i, a, c))
        meta[(m, r, t)] = (lb is None, nt * nc)
    rates = dict(zip(an["match_id"].to_list(), an["tick_rate"].to_list()))
    kind = "player_death" if target == "kill" else "player_hurt"
    counts = {"unaligned": 0, "censored": 0, "pair_absent": 0}
    rows: list[dict[str, Any]] = []
    for e in events:
        if e.get("type") != kind or e.get("match_id") not in rates:
            continue
        key = (e["match_id"], e["round"], e["tick"] - horizon_s * rates[e["match_id"]])
        if key not in key_to_rows:
            counts["unaligned"] += 1
            continue
        if meta[key][0]:
            counts["censored"] += 1
            continue
        i = key_to_rows[key].get(frozenset((e["attacker_id"], e["victim_id"])))
        if i is None:
            counts["pair_absent"] += 1
            continue
        row = {"match_id": e["match_id"], "round": e["round"], "tick": e["tick"], "n_pairs": meta[key][1],
               "ranks": {n: int(an_ranks[n][i]) for n in names}, "key": key,
               "killer": e["attacker_id"], "victim": e["victim_id"]}
        if has_heat:
            row["stratum"] = stratum_of(heat["since_t_damage_s"][i], heat["since_ct_damage_s"][i])
            sp = heat["since_pair_damage_s"][i]
            row["pair_hot5"] = sp is not None and sp <= HOT_S
        rows.append(row)

    def an_recall(sel: list[dict[str, Any]]) -> dict[str, dict[str, float]]:
        out = {n: {str(k): (sum(r["ranks"][n] <= k for r in sel) / len(sel)) if sel else float("nan") for k in KS}
               for n in names}
        out["random"] = {str(k): (sum(min(k, r["n_pairs"]) / r["n_pairs"] for r in sel) / len(sel)) if sel else float("nan")
                         for k in KS}
        return out

    first: dict[tuple, dict[str, Any]] = {}
    for r in rows:
        c = (r["match_id"], r["round"])
        if c not in first or r["tick"] < first[c]["tick"]:
            first[c] = r
    all_events: dict[tuple, list[int]] = defaultdict(list)
    for e in events:
        if e.get("type") == kind and e.get("match_id") in rates:
            all_events[(e["match_id"], e["round"])].append(e["tick"])
    fb_rows = list(first.values())
    report["event_anchored_pair_recall"] = {
        "query_set": "exact_event_anchor_snapshots", "anchored_events": len(rows), **counts,
        "recall_at_k": an_recall(rows),
        "per_match_recall_at_3": {m: {n: v["3"] for n, v in an_recall([r for r in rows if r["match_id"] == m]).items()}
                                  | {"events": sum(r["match_id"] == m for r in rows)}
                                  for m in sorted({r["match_id"] for r in rows})},
    }
    report["first_death_pair_at_minus_h"] = {
        "label": "pair ranking of each round's first attributed death at -H s; NOT First Blood POV pre-roll, NOT watch quality",
        "rounds": len(fb_rows),
        "first_death_not_anchorable": sum(1 for c, r in first.items() if min(all_events[c]) != r["tick"]),
        "top1": {n: sum(r["ranks"][n] <= 1 for r in fb_rows) for n in names},
        "top3": {n: sum(r["ranks"][n] <= 3 for r in fb_rows) for n in names},
        "random_expected_top3": sum(min(3, r["n_pairs"]) / r["n_pairs"] for r in fb_rows),
    }
    # ---- cluster bootstrap over (match, round)
    all_c = sorted(set(clusters_fx) | {(r["match_id"], r["round"]) for r in rows})
    index = {c: i for i, c in enumerate(all_c)}
    nc = len(all_c)
    cf = np.array([index[c] for c in clusters_fx], dtype=np.int64)
    fx_pos_c = np.bincount(cf, weights=lab, minlength=nc)
    fx_h3 = {n: np.bincount(cf, weights=fx_hits[n][3], minlength=nc) for n in names}
    ca = np.array([index[(r["match_id"], r["round"])] for r in rows], dtype=np.int64)
    an_n = np.bincount(ca, minlength=nc).astype(float)
    an_h3 = {n: np.bincount(ca, weights=np.array([float(r["ranks"][n] <= 3) for r in rows]), minlength=nc)
             for n in names}
    cb = np.array([index[(r["match_id"], r["round"])] for r in fb_rows], dtype=np.int64)
    fb_h3 = {n: np.bincount(cb, weights=np.array([float(r["ranks"][n] <= 3) for r in fb_rows]), minlength=nc)
             for n in names}
    rng = np.random.default_rng(seed)
    weights = rng.multinomial(nc, [1.0 / nc] * nc, size=bootstrap).astype(float) if bootstrap > 0 else np.zeros((0, nc))
    ci: dict[str, Any] = {}
    for label, a, b in CONTRASTS:
        if a not in names or b not in names:
            continue
        with np.errstate(invalid="ignore", divide="ignore"):
            d_an = weights @ (an_h3[a] - an_h3[b]) / (weights @ an_n)
            d_fx = weights @ (fx_h3[a] - fx_h3[b]) / (weights @ fx_pos_c)
            d_fb = weights @ (fb_h3[a] - fb_h3[b])
        ci[label] = {
            "minuend": a, "subtrahend": b,
            "anchored_r3": {"point": float((an_h3[a] - an_h3[b]).sum() / an_n.sum()) if an_n.sum() else None,
                            "ci95": _ci(d_an)},
            "fixed_r3": {"point": float((fx_h3[a] - fx_h3[b]).sum() / fx_pos_c.sum()), "ci95": _ci(d_fx)},
            "first_death_top3_count": {"point": float((fb_h3[a] - fb_h3[b]).sum()), "ci95": _ci(d_fb)},
        }
    report["bootstrap"] = {"unit": "(match_id, round) clusters resampled with replacement", "reps": bootstrap,
                           "seed": seed, "clusters": nc, "contrasts": ci}

    def contrast(sel_rows: list[dict[str, Any]], value: Any, a: str, b: str, *, rate: bool) -> dict[str, Any]:
        """Cluster-bootstrap difference of a per-row value between rankers a and b, same resamples."""
        if not sel_rows:
            return {"point": None, "ci95": None}
        idx = np.array([index[(r["match_id"], r["round"])] for r in sel_rows], dtype=np.int64)
        da = np.bincount(idx, weights=np.array([value(r, a) - value(r, b) for r in sel_rows]), minlength=nc)
        cnt = np.bincount(idx, minlength=nc).astype(float)
        with np.errstate(invalid="ignore", divide="ignore"):
            boot = weights @ da / (weights @ cnt) if rate else weights @ da
        point = da.sum() / cnt.sum() if rate else da.sum()
        return {"point": float(point), "ci95": _ci(boot)}

    hit3 = lambda r, n: float(r["ranks"][n] <= 3)  # noqa: E731
    if rows and "stratum" in rows[0]:
        fb_keys = {(r["match_id"], r["round"], r["tick"]) for r in fb_rows}
        strata: dict[str, Any] = {}
        for name in STRATA:
            sel = [r for r in rows if (r["pair_hot5"] if name == "pair_hot5" else r["stratum"] == name)]
            fb_sel = [r for r in sel if (r["match_id"], r["round"], r["tick"]) in fb_keys]
            strata[name] = {
                "anchored_events": len(sel), "first_death_rounds": len(fb_sel),
                "recall_at_3": {n: (sum(hit3(r, n) for r in sel) / len(sel) if sel else None) for n in names}
                | {"random": (sum(min(3, r["n_pairs"]) / r["n_pairs"] for r in sel) / len(sel) if sel else None)},
                "anchored_r3_vs_distance": {n: contrast(sel, hit3, n, "distance", rate=True) for n in names if n != "distance"},
                "first_death_top3": {n: sum(hit3(r, n) for r in fb_sel) for n in names},
                "first_death_top3_vs_distance": {n: contrast(fb_sel, hit3, n, "distance", rate=False)
                                                 for n in names if n != "distance"},
            }
            for a, b in (("gbdt_full", "gbdt_full_nodmg"), ("gbdt_full_nodmg", "gbdt_full_kin")):
                if a in names and b in names:
                    strata[name][f"anchored_r3_{a}_minus_{b}"] = contrast(sel, hit3, a, b, rate=True)
        report["strata"] = {
            "definition": f"kill pair at anchor T: hot = either player in any player_hurt within {HOT_S:g}s <= T; "
                          f"cold = neither within {COLD_S:g}s (incl. none this round); warm = between; "
                          f"pair_hot5 = these two damaged each other within {HOT_S:g}s (subset of hot)",
            "first_death_composition": {k: sum(1 for r in fb_rows if r["stratum"] == k) for k in ("cold", "warm", "hot")},
            **strata,
        }
    # ---- POV pre-roll proxy on first-death anchors
    pov_names = [n for n in POV_RANKERS if n in names]
    if fb_rows and pov_names:
        per: dict[str, list[dict[str, float]]] = {n: [] for n in pov_names}
        rand: list[dict[str, float]] = []
        for r in fb_rows:
            pairs = snap_pairs[r["key"]]
            ids = [(a, c) for _, a, c in pairs]
            for n in pov_names:
                r.setdefault("pov", {})[n] = pov_proxy(ids, [int(an_ranks[n][i]) for i, _, _ in pairs], r["killer"], r["victim"])
                per[n].append(r["pov"][n])
            rand.append(pov_random(ids, r["killer"], r["victim"]))
        keys = ("top1pair", "top3union", "single", "single_killer")
        pov_value = lambda metric: (lambda r, n: r["pov"][n][metric])  # noqa: E731
        report["pov_preroll_proxy"] = {
            "label": "PROXY ONLY: at the first kill's -H s anchor, would the ranker's chosen player(s) include the "
                     "eventual first killer or victim? Not Tree B / Rule director metric, not watch quality.",
            "rounds": len(fb_rows),
            "rate": {n: {k: float(np.mean([x[k] for x in per[n]])) for k in (*keys, "top3union_size")} for n in pov_names}
            | {"random": {k: float(np.mean([x[k] for x in rand])) for k in keys}},
            "vs_distance": {n: {k: contrast(fb_rows, pov_value(k), n, "distance", rate=True) for k in keys}
                            for n in pov_names if n != "distance"},
        }
    return report


def score(table: Path, events_path: Path, *, eval_split: str, horizon_s: int = 3, target: str = "kill",
          bootstrap: int = 2000, seed: int = 0, include: tuple[str, ...] = tuple(VARIANTS)) -> dict[str, Any]:
    import numpy as np
    import polars as pl

    df = pl.read_parquet(table).filter((pl.col("target") == target) & (pl.col("horizon_s") == horizon_s))
    train = df.filter((pl.col("split") == "train") & (pl.col("sample_kind") == "fixed") & pl.col("label").is_not_null())
    if df.filter((pl.col("split") == "train") & (pl.col("sample_kind") == EVENT_ANCHOR)).height:
        pass  # train anchors may exist in the table; they are never fitted
    eval_splits = eval_split.split("+")
    if any(sp not in ("validation", "test") for sp in eval_splits):
        raise ValueError("eval split must be validation, test or validation+test")
    held = df.filter(pl.col("split").is_in(eval_splits))
    if train.is_empty() or held.is_empty():
        raise ValueError("both train and held-out rows are required")
    if max(_date(v) for v in train["played_at"].unique().to_list()) >= min(_date(v) for v in held["played_at"].unique().to_list()):
        raise ValueError("training matches must precede held-out matches")
    if set(train["match_id"].unique().to_list()) & set(held["match_id"].unique().to_list()):
        raise ValueError("match in both train and held-out")
    y = train["label"].to_numpy().astype(int)
    if y.min() == y.max():
        raise ValueError("training labels need both classes")
    dist_fill = float(train["distance_units"].drop_nulls().max())
    ranks: dict[str, Any] = {"distance": _ranks(held, None)}
    probs: dict[str, Any] = {"_base_rate": np.full(held.height, float(y.mean()))}
    for name in include:
        kind, numeric, cats = VARIANTS[name]
        model = _Variant(kind, numeric, cats, seed).fit(train, y, dist_fill)
        p = model.predict(held)
        ranks[name], probs[name] = _ranks(held, p), p
    events = list(_iter_jsonl(events_path))
    report = evaluate(held, ranks, probs, events, horizon_s=horizon_s, target=target, bootstrap=bootstrap, seed=seed)
    motion_cov = {c: float(held[c].is_not_null().mean()) for c in MOVE_COLUMNS if c in held.columns}
    report.update({
        "schema_version": 2, "eval_split": eval_split, "target": target, "horizon_s": horizon_s,
        "zone_schema": sorted(df["zone_schema"].unique().to_list()),
        "train_matches": sorted(train["match_id"].unique().to_list()),
        "evaluation_matches": sorted(held["match_id"].unique().to_list()),
        "train_pair_rows": train.height, "train_base_rate": float(y.mean()),
        "held_out_motion_feature_coverage": motion_cov,
        "evidence_level": "offline_experiment_not_ob_quality", "calibrated": False,
        "input_sha256": hashlib.sha256(table.read_bytes()).hexdigest(),
        "implementation_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
    })
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("table", help="adapter JSONL -> columnar pair parquet")
    t.add_argument("--samples", type=Path, nargs="+", required=True)
    t.add_argument("--anchors", type=Path, nargs="+", required=True)
    t.add_argument("--out", type=Path, required=True)
    s = sub.add_parser("score", help="fit on train, evaluate held-out split")
    s.add_argument("--table", type=Path, required=True)
    s.add_argument("--events", type=Path, required=True, help="Duel JSONL (adapter --events-out, concatenated)")
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--eval-split", choices=("validation", "test", "validation+test"), default="validation")
    s.add_argument("--horizon", type=int, default=3)
    s.add_argument("--target", choices=("kill", "damage"), default="kill")
    s.add_argument("--bootstrap", type=int, default=2000)
    s.add_argument("--seed", type=int, default=0)
    args = parser.parse_args(argv)
    try:
        if args.out.exists():
            raise ValueError("choose a new output path; inputs and old runs are never overwritten")
        if args.cmd == "table":
            result = build_table(args.samples, args.anchors, args.out)
            print(json.dumps({k: v for k, v in result.items() if k != "files"}))
            return 0
        report = score(args.table, args.events, eval_split=args.eval_split, horizon_s=args.horizon,
                       target=args.target, bootstrap=args.bootstrap, seed=args.seed)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        with args.out.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, allow_nan=True, default=float)
        print(f"Wrote {args.out}")
        return 0
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
