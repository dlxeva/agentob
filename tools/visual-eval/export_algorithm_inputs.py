#!/usr/bin/env python3
"""Freeze the H=1 GBDT ranking recipe and export causal visual-review inputs.

This is an offline snapshot ranker, not a learned camera-switching policy.
Only the explicit frozen train split is read. Future labels are written into
a separate target artifact and never select inference timestamps.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Set limits before importing numerical libraries; also enforce at fit/predict.
os.environ["OMP_NUM_THREADS"] = "2"
os.environ["OPENBLAS_NUM_THREADS"] = "2"
os.environ["MKL_NUM_THREADS"] = "2"

import joblib
import numpy as np
import pandas as pd
import polars as pl
import sklearn
from sklearn.ensemble import HistGradientBoostingRegressor
from threadpoolctl import threadpool_limits

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools" / "oracle"))
from learned_value import FEATURES, MatchView, TICK_RATE  # noqa: E402

TRAIN_IDS = frozenset({
    "hltv106860", "hltv106867", "hltv106887", "hltv106890", "hltv106891",
    "hltv106916", "hltv106924", "hltv106925", "hltv106930", "hltv106948",
    "hltv106990", "hltv107009", "hltv107018", "hltv107044", "hltv107115",
    "hltv107116", "hltv107117", "hltv107133", "hltv107137", "hltv107138",
})
VALIDATION_IDS = frozenset({
    "hltv107140", "hltv107149", "hltv107153", "hltv107157", "hltv107158",
    "hltv107159", "hltv107160", "hltv107175", "hltv107195", "hltv107215",
})
MODEL_RECIPE = dict(max_iter=300, learning_rate=0.06, max_depth=4, random_state=0)
KEYS = ["match", "tick", "player"]
TRAIN_LABELS = ["y", "oracle_top", "oracle_top_player", "is_oracle_top", "has_signal"]
PRED_FIELDS = ["score", "rank", "menu_known", "in_menu", "in_menu_any", "in_engine_menu"]
LABEL_FIELDS = TRAIN_LABELS + ["rule_pov"]


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def fingerprint(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise ValueError(f"Required input does not exist: {path}")
    return {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": sha256(path)}


def load_training_selection(
    path: Path, *, train_ids: frozenset[str] = TRAIN_IDS,
    validation_ids: frozenset[str] = VALIDATION_IDS,
) -> list[dict[str, Any]]:
    """Validate a complete frozen split before touching any match directory."""
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list):
        raise ValueError("Split must be a list with explicit train/validation membership")
    allowed = train_ids | validation_ids
    seen: set[str] = set()
    train: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Each split row must be an object")
        raw_id = row.get("hltv_demo_id")
        if not isinstance(raw_id, (str, int)) or not str(raw_id).isdigit():
            raise ValueError("Split row requires a numeric hltv_demo_id")
        match = "hltv" + str(raw_id)
        if match not in allowed:
            raise ValueError(f"Unknown match ID in frozen split: {match}")
        if match in seen:
            raise ValueError(f"Duplicate match ID in split: {match}")
        seen.add(match)
        split = row.get("split")
        expected = "train" if match in train_ids else "validation"
        if split != expected:
            raise ValueError(f"Frozen split membership changed for {match}: {split}")
        if split == "train":
            train.append({**row, "match": match})
    if seen != allowed:
        raise ValueError(f"Frozen split is incomplete: {sorted(allowed - seen)}")
    return sorted(train, key=lambda r: r["match"])


def read_decision_records(path: Path) -> dict[int, dict[str, Any]]:
    records: dict[int, dict[str, Any]] = {}
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        row = json.loads(line)
        if not isinstance(row, dict) or "tick" not in row:
            raise ValueError(f"Decision line {line_no} has no tick")
        tick = row["tick"]
        if isinstance(tick, bool) or not isinstance(tick, int):
            raise ValueError(f"Decision line {line_no} has a noninteger tick")
        if tick in records:
            raise ValueError(f"Duplicate decision tick: {tick}")
        records[tick] = row
    if not records:
        raise ValueError("Target decision log is empty")
    return dict(sorted(records.items()))


def check_target_disjoint(
    target: dict[str, dict[str, Any]], training: list[dict[str, Any]],
    target_demo: Path | None = None,
) -> None:
    """Fail on derived or raw demo overlap, regardless of filenames."""
    target_hashes = {target[k]["sha256"] for k in ("ticks", "events")}
    target_paths = {target[k]["path"] for k in ("ticks", "events")}
    for match in training:
        for key in ("ticks", "events"):
            src = match["inputs"][key]
            if src["sha256"] in target_hashes or src["path"] in target_paths:
                raise ValueError(f"Target/training input overlap: {match['match']} {key}")
        if "demo" not in target or "raw_demo" not in match["inputs"]:
            raise ValueError("Target and every training match require raw demo fingerprints")
        if target["demo"]["sha256"] == match["inputs"]["raw_demo"]["sha256"]:
            raise ValueError(f"Target/training raw demo content overlap: {match['match']}")
        if target_demo is not None:
            source_name = Path(str(match.get("split_file_name", ""))).name
            if source_name and source_name == target_demo.name:
                raise ValueError(f"Target demo appears in training split: {match['match']}")
            source_demo = match.get("source_demo_path")
            if source_demo and Path(source_demo).resolve() == target_demo.resolve():
                raise ValueError(f"Target demo path overlaps training: {match['match']}")


def verify_rule_receipt(
    path: Path, target: dict[str, dict[str, Any]], repo: Path = REPO,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Verify the completed Rule execution and all its actual source bytes."""
    receipt = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(receipt, dict) or receipt.get("kind") != "current_rule_baseline_run":
        raise ValueError("Target Rule receipt is not a current_rule_baseline_run")
    if receipt.get("status") != "completed" or type(receipt.get("exit_code")) is not int or receipt["exit_code"] != 0:
        raise ValueError("Target Rule receipt must be completed with exit_code=0")
    if not isinstance(receipt.get("inputs"), dict) or not isinstance(receipt.get("outputs"), dict):
        raise ValueError("Target Rule receipt needs input and output fingerprints")
    verified_sources = []

    def verify_source(source: Any, label: str) -> dict[str, Any]:
        if not isinstance(source, dict) or not source.get("path") or not source.get("sha256"):
            raise ValueError(f"Rule receipt missing source fingerprint: {label}")
        actual = fingerprint(Path(source["path"]))
        if actual["sha256"] != source["sha256"] or ("bytes" in source and actual["bytes"] != source["bytes"]):
            raise ValueError(f"Rule receipt source changed: {label}")
        verified_sources.append(actual)
        return actual

    for source_key, target_key in (("ticks", "ticks"), ("events", "events"), ("raw_demo", "demo")):
        actual = verify_source(receipt["inputs"].get(source_key), source_key)
        expected = target[target_key]
        if (actual["sha256"], actual["bytes"]) != (expected["sha256"], expected["bytes"]):
            raise ValueError(f"Rule receipt input does not match target: {source_key}")
    actual = verify_source(receipt["outputs"].get("decisions"), "decisions")
    expected = target["decisions"]
    if (actual["sha256"], actual["bytes"]) != (expected["sha256"], expected["bytes"]):
        raise ValueError("Rule receipt decisions do not match target log")

    code = receipt.get("code_sources")
    if not isinstance(code, list) or not code:
        raise ValueError("Rule receipt must record executed product code_sources")
    expected_paths = {str(p.resolve()) for p in (repo / "src/agentob").rglob("*.py")}
    expected_paths.add(str((repo / "tools/tree-b-attribution/ab_runner.py").resolve()))
    declared_paths = [str(Path(src["path"]).resolve()) for src in code
                      if isinstance(src, dict) and src.get("path")]
    if len(declared_paths) != len(code) or len(set(declared_paths)) != len(code) or set(declared_paths) != expected_paths:
        raise ValueError("Rule receipt code_sources do not cover current product sources and ab_runner")
    for source in code:
        verify_source(source, "product code")
    verify_source(receipt.get("generator"), "Rule generator")

    config = receipt.get("config")
    expected_config = {"arm": "baseline", "every_n_ticks": 32,
                       "includes_event_trigger_ticks": True, "p0_hardened": False}
    if not isinstance(config, dict) or any(config.get(k) != v for k, v in expected_config.items()):
        raise ValueError("Rule receipt config is not the expected 32-tick baseline")
    argv = receipt.get("argv")
    if not isinstance(argv, list) or not all(isinstance(x, str) for x in argv):
        raise ValueError("Rule receipt must record actual argv")
    for flag, value in (("--arms", "baseline"), ("--every-n-ticks", "32")):
        if flag not in argv or argv.index(flag) + 1 >= len(argv) or argv[argv.index(flag) + 1] != value:
            raise ValueError(f"Rule receipt argv disagrees with config: {flag}")
    head = receipt.get("git_head")
    if not isinstance(head, str) or len(head) != 40 or any(c not in "0123456789abcdef" for c in head.lower()):
        raise ValueError("Rule receipt must record git HEAD")
    return receipt, verified_sources


def causal_feature_rows(view: MatchView, tick: int, match: str) -> list[dict[str, Any]]:
    # Preserve snapshot insertion order: this is the ordering in existing build().
    out = []
    for player, state in view.snap(tick).items():
        if not state["alive"]:
            continue
        features = view.features(tick, player)
        if features is None:
            continue
        values = [float(features[f]) for f in FEATURES]
        if not np.isfinite(values).all():
            raise ValueError(f"Nonfinite causal features: {match}/{tick}/{player}")
        out.append({"match": match, "tick": tick, "player": player,
                    **dict(zip(FEATURES, values))})
    return out


def build_training_rows(
    view: MatchView, match: str, horizon: int, stride: int,
) -> list[dict[str, Any]]:
    rows = []
    for tick in view.decision_ticks[::stride]:
        feats = causal_feature_rows(view, tick, match)
        if len(feats) < 2:
            continue
        labels = {row["player"]: float(view.oracle_value(tick, row["player"], horizon))
                  for row in feats}
        top = max(labels.values())
        top_player = min(p for p, y in labels.items() if y >= top - 1e-9)
        for row in feats:
            p = row["player"]
            rows.append({**row, "y": labels[p], "oracle_top": top,
                         "oracle_top_player": top_player, "is_oracle_top": p == top_player,
                         "has_signal": top > 1e-9})
    return rows


def feature_matrix(rows: list[dict[str, Any]]) -> np.ndarray:
    if not rows:
        return np.empty((0, len(FEATURES)), dtype=float)
    return np.asarray([[row[f] for f in FEATURES] for row in rows], dtype=float)


def predict_feature_rows(model: Any, rows: list[dict[str, Any]]) -> np.ndarray:
    if not rows:
        return np.empty(0, dtype=float)
    with threadpool_limits(limits=2):
        scores = np.asarray(model.predict(feature_matrix(rows)), dtype=float)
    if scores.shape != (len(rows),) or not np.isfinite(scores).all():
        raise ValueError("Model returned invalid or nonfinite scores")
    return scores


def ranked_players(rows: list[dict[str, Any]], scores: np.ndarray) -> list[dict[str, Any]]:
    if len(rows) != len(scores):
        raise ValueError("Feature/score row count differs")
    ranking = sorted(
        ({"player": row["player"], "score": float(score)} for row, score in zip(rows, scores)),
        key=lambda row: (-row["score"], row["player"]),
    )
    return [{**row, "rank": rank} for rank, row in enumerate(ranking, 1)]


def menus_at(view: MatchView, tick: int) -> dict[str, list[str] | None]:
    pid = view.menu_pid.get(tick)
    contact = view.menu_all.get(tick)
    engine = view.menu_engine.get(tick)
    if pid is None:
        if contact is not None or engine is not None:
            raise ValueError(f"Partially known menus at tick {tick}")
        return {"pid": None, "contact": None, "engine": None}
    if contact is None or engine is None or not pid <= contact <= engine:
        raise ValueError(f"Menus are not nested at tick {tick}")
    target = view.decisions.get(tick)
    if target and not all(target in s for s in (pid, contact, engine)):
        raise ValueError(f"Rule target is missing from menus at tick {tick}")
    return {"pid": sorted(pid), "contact": sorted(contact), "engine": sorted(engine)}


def infer_target(
    view: MatchView, records: dict[int, dict[str, Any]], model: Any, match: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """No oracle access here: every Rule timestamp gets an explicit record."""
    all_features = []
    all_predictions = []
    timestamps = []
    for tick, rule in sorted(records.items()):
        features = causal_feature_rows(view, tick, match)
        scores = predict_feature_rows(model, features)
        ranking = ranked_players(features, scores)
        menus = menus_at(view, tick)
        menu_known = menus["pid"] is not None
        sets = {name: set(values or []) for name, values in menus.items()}
        for row in ranking:
            row.update({"menu_known": menu_known, "in_menu": row["player"] in sets["pid"],
                        "in_menu_any": row["player"] in sets["contact"],
                        "in_engine_menu": row["player"] in sets["engine"]})
            all_predictions.append({"match": match, "tick": tick, **row})
        picks = {
            level: next((r["player"] for r in ranking if r["player"] in values), None)
            if menu_known else None
            for level, values in sets.items()
        }
        picks["all"] = ranking[0]["player"] if ranking else None
        status = ("rule_error" if "error" in rule else
                  "no_feature_players" if not features else
                  "single_feature_player" if len(features) == 1 else "ok")
        snapshot = view.snap(tick)
        alive = [p for p, state in snapshot.items() if state["alive"]]
        timestamps.append({
            "match": match, "tick": tick, "status": status,
            "snapshot_tick": next(iter(snapshot.values()))["tick"] if snapshot else None,
            "rule_target": rule.get("target_player_id"), "rule_action": rule.get("action"),
            "rule_error": rule.get("error"), "n_alive": len(alive),
            "n_feature_players": len(features),
            "alive_without_features": sorted(set(alive) - {r["player"] for r in features}),
            "menu_known": menu_known, "menus": menus, "ranking": ranking, "top1": picks,
            "ranking_kind": "fixed_snapshot_ranking",
        })
        all_features.extend(features)
    return all_features, all_predictions, timestamps


def posthoc_label_rows(
    view: MatchView, features: list[dict[str, Any]], horizon: int,
) -> list[dict[str, Any]]:
    # Executed after all target predictions. Labels never enter infer_target().
    grouped: dict[int, list[dict[str, Any]]] = {}
    for row in features:
        grouped.setdefault(row["tick"], []).append(row)
    labels = []
    for tick, group in grouped.items():
        values = {r["player"]: float(view.oracle_value(tick, r["player"], horizon)) for r in group}
        top = max(values.values())
        first = min(p for p, y in values.items() if y >= top - 1e-9)
        for row in group:
            p = row["player"]
            labels.append({k: row[k] for k in KEYS} | {
                "y": values[p], "oracle_top": top, "oracle_top_player": first,
                "is_oracle_top": p == first, "has_signal": top > 1e-9,
                "rule_pov": view.decisions.get(tick),
            })
    return labels


def write_parquet(path: Path, rows: list[dict[str, Any]], columns: list[str]) -> None:
    # Explicit columns ensure an empty feature/prediction table remains readable.
    frame = pd.DataFrame(rows, columns=columns)
    pl.from_pandas(frame).write_parquet(path)


def source_inventory(repo: Path) -> dict[str, Any]:
    def git(*args: str) -> str:
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True).strip()
    head = git("rev-parse", "HEAD")
    tracked = git("ls-files", "-z").split("\0")
    dirty = git("diff", "HEAD", "--name-only", "-z").split("\0")
    untracked = git("ls-files", "--others", "--exclude-standard", "-z").split("\0")
    # Exclude active review/case tools: they do not affect fitting or inference.
    dependency_paths = {
        "tools/oracle/learned_value.py", "tools/visual-eval/export_algorithm_inputs.py",
        "tools/tree-b-attribution/ab_runner.py", "pyproject.toml",
    }
    def sources(paths: list[str]) -> list[dict[str, Any]]:
        return [fingerprint(repo / p) | {"repo_path": p}
                for p in sorted(set(paths)) if p and (repo / p).is_file()
                and (p in dependency_paths or (p.startswith("src/agentob/") and p.endswith(".py")))]
    return {"git_head": head, "tracked_code_sources": sources(tracked),
            "dirty_code_sources": sources(dirty + untracked),
            "exporter_source": fingerprint(Path(__file__)),
            "feature_and_label_source": fingerprint(REPO / "tools/oracle/learned_value.py")}


class Progress:
    """Keep expensive native fitting visible without changing the estimator."""
    def __init__(self, label: str):
        self.label = label
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        began = time.monotonic()
        while not self.stop.wait(20):
            print(f"{self.label}: elapsed {time.monotonic() - began:.0f}s", flush=True)

    def __enter__(self) -> "Progress":
        print(self.label, flush=True)
        self.thread.start()
        return self

    def __exit__(self, *_: Any) -> None:
        self.stop.set()
        self.thread.join()


def export(args: argparse.Namespace) -> dict[str, Any]:
    if args.out.exists():
        raise ValueError("Output exists; preserve frozen artifacts and choose a new --out")
    if (args.horizon, args.training_stride, args.train_subdir) != (1, 4, "ab-povopt"):
        raise ValueError("This frozen recipe requires H=1, training_stride=4, train_subdir=ab-povopt")
    selected = load_training_selection(args.split)
    print(f"Validated frozen split: {len(selected)} train; validation/confirmation are not read", flush=True)
    split_input = fingerprint(args.split)
    target_inputs = {
        "ticks": fingerprint(args.target_derived / "ticks.parquet"),
        "events": fingerprint(args.target_derived / "events.parquet"),
        "decisions": fingerprint(args.target_decisions), "demo": fingerprint(args.target_demo),
    }
    target_meta_path = args.target_derived / "parse_meta.json"
    if target_meta_path.is_file():
        target_inputs["parse_meta"] = fingerprint(target_meta_path)
        target_meta = json.loads(target_meta_path.read_text(encoding="utf-8"))
        if target_meta.get("demo") and Path(target_meta["demo"]).resolve() != args.target_demo.resolve():
            raise ValueError("Target parse_meta.json does not refer to --target-demo")
    rule_receipt, rule_sources = verify_rule_receipt(args.target_rule_receipt, target_inputs)
    target_inputs["rule_receipt"] = fingerprint(args.target_rule_receipt)
    training_inputs = []
    raw_paths: set[str] = set()
    raw_hashes: set[str] = set()
    for i, selected_row in enumerate(selected, 1):
        match = selected_row["match"]
        print(f"Fingerprint train raw demo {i}/{len(selected)}: {match}", flush=True)
        path = args.corpus_root / match
        sources = {
            "ticks": fingerprint(path / "ticks.parquet"), "events": fingerprint(path / "events.parquet"),
            "decisions": fingerprint(path / args.train_subdir / "decisions_baseline.jsonl"),
        }
        item = {"match": match, "split": "train",
                "split_file_name": selected_row.get("file_name"), "inputs": sources}
        meta_path = path / "parse_meta.json"
        item["inputs"]["parse_meta"] = fingerprint(meta_path)
        source_demo = json.loads(meta_path.read_text(encoding="utf-8")).get("demo")
        if not isinstance(source_demo, str) or not Path(source_demo).is_absolute():
            raise ValueError(f"Training parse_meta must identify an absolute raw demo path: {match}")
        split_file = selected_row.get("file_name")
        if not isinstance(split_file, str) or Path(split_file).is_absolute() or ".." in Path(split_file).parts:
            raise ValueError(f"Training split requires a relative raw demo file_name: {match}")
        if not Path(source_demo).as_posix().endswith("/" + Path(split_file).as_posix()):
            raise ValueError(f"Training raw demo does not match split file_name: {match}")
        raw_demo = fingerprint(Path(source_demo))
        if raw_demo["path"] in raw_paths or raw_demo["sha256"] in raw_hashes:
            raise ValueError(f"Duplicate raw demo among frozen training matches: {match}")
        raw_paths.add(raw_demo["path"])
        raw_hashes.add(raw_demo["sha256"])
        item["source_demo_path"] = raw_demo["path"]
        item["inputs"]["raw_demo"] = raw_demo
        training_inputs.append(item)
    check_target_disjoint(target_inputs, training_inputs, args.target_demo)
    records = read_decision_records(args.target_decisions)
    code = source_inventory(REPO)
    if rule_receipt["git_head"] != code["git_head"]:
        raise ValueError("Target Rule receipt git HEAD differs from current export HEAD")
    code["target_rule_receipt_source"] = target_inputs["rule_receipt"]
    code["target_rule_generator_source"] = next(
        src for src in rule_sources if src["path"] == str(Path(rule_receipt["generator"]["path"]).resolve())
    )
    args.out.mkdir(parents=True)
    incomplete = args.out / "INCOMPLETE.json"
    incomplete.write_text(json.dumps({"status": "in_progress", "boundary": "Not a completed export"}) + "\n")
    rows = []
    match_counts = []
    for i, item in enumerate(training_inputs, 1):
        print(f"Train rows {i}/{len(training_inputs)}: {item['match']}", flush=True)
        view = MatchView(args.corpus_root / item["match"], Path(item["inputs"]["decisions"]["path"]))
        built = build_training_rows(view, item["match"], args.horizon, args.training_stride)
        rows.extend(built)
        n_groups = len({r["tick"] for r in built})
        match_counts.append({"match": item["match"], "rows": len(built), "groups": n_groups,
                             "zero_signal_groups": len({r["tick"] for r in built if not r["has_signal"]})})
        del view
    if not rows:
        raise ValueError("Frozen training data has no eligible rows")
    model = HistGradientBoostingRegressor(**MODEL_RECIPE)
    with Progress(f"Fit frozen GBDT: {len(rows)} rows; zero-signal rows retained"):
        with threadpool_limits(limits=2):
            model.fit(feature_matrix(rows), np.asarray([r["y"] for r in rows], dtype=float))
    write_parquet(args.out / "training_rows.parquet", rows, KEYS + FEATURES + TRAIN_LABELS)
    joblib.dump(model, args.out / "model.joblib", compress=3)
    print(f"Predict target at every Rule timestamp: {len(records)}", flush=True)
    target = MatchView(args.target_derived, args.target_decisions)
    with Progress("Target causal feature extraction and prediction"):
        features, predictions, timestamps = infer_target(target, records, model, args.target_derived.name)
    write_parquet(args.out / "features.parquet", features, KEYS + FEATURES)
    write_parquet(args.out / "predictions.parquet", predictions, KEYS + PRED_FIELDS)
    with (args.out / "predictions.jsonl").open("w", encoding="utf-8") as fh:
        for row in timestamps:
            fh.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")
    print("Write isolated posthoc labels; these never filter target inference", flush=True)
    labels = posthoc_label_rows(target, features, args.horizon)
    write_parquet(args.out / "posthoc_labels.parquet", labels, KEYS + LABEL_FIELDS)
    # Independently read persisted features and model; verify exact score equality.
    persisted_features = pl.read_parquet(args.out / "features.parquet").to_dicts()
    restored_model = joblib.load(args.out / "model.joblib")
    restored = predict_feature_rows(restored_model, persisted_features)
    persisted_pred = pl.read_parquet(args.out / "predictions.parquet").to_dicts()
    score_map = {(r["match"], r["tick"], r["player"]): r["score"] for r in persisted_pred}
    expected = np.asarray([score_map[tuple(r[k] for k in KEYS)] for r in persisted_features], dtype=float)
    if not np.array_equal(restored, expected):
        raise ValueError("Persisted model/features did not reproduce predictions exactly")
    print("Recheck frozen input hashes after export", flush=True)
    input_files = [split_input, *target_inputs.values()]
    input_files += [src for item in training_inputs for src in item["inputs"].values()]
    with Progress("Recheck raw demos, derived inputs, Rule receipt and executed sources"):
        for src in input_files + rule_sources:
            if sha256(Path(src["path"])) != src["sha256"]:
                raise ValueError(f"Input or executed Rule source changed during export: {src['path']}")
        for src in [code["exporter_source"], code["feature_and_label_source"], *code["dirty_code_sources"]]:
            if sha256(Path(src["path"])) != src["sha256"]:
                raise ValueError(f"Code changed during export: {src['path']}")
    output_names = ["model.joblib", "training_rows.parquet", "features.parquet",
                    "predictions.parquet", "predictions.jsonl", "posthoc_labels.parquet"]
    status_counts = {s: sum(r["status"] == s for r in timestamps) for s in sorted({r["status"] for r in timestamps})}
    manifest = {
        "schema_version": 1, "kind": "frozen_causal_snapshot_ranking_inputs",
        "status": "complete_inputs_native_capture_pending",
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "boundary": "GBDT scores rank players at fixed snapshots. No learned KEEP/SWITCH policy or native POV rendering is produced.",
        "recipe": {"horizon_seconds": args.horizon, "tick_rate": TICK_RATE,
                   "training_stride_over_decision_ticks": args.training_stride,
                   "training_decision_subdir": args.train_subdir, "training_arm": "baseline",
                   "training_match_ids": [r["match"] for r in selected],
                   "training_row_order": "match name ascending; decision tick ascending; snapshot player insertion order",
                   "training_filter": "At least two feature-eligible alive players; zero-signal groups retained",
                   "target_time_filter": "Every supplied Rule decision tick, regardless of future signal",
                   "tie_break": "score descending, player name ascending",
                   "features": FEATURES, "model_class": type(model).__name__,
                   "model_params": model.get_params(deep=True),
                   "threads": {"OMP_NUM_THREADS": 2, "threadpoolctl_limits": 2},
                   "label_boundary": "training y is a fit label; target labels are isolated in posthoc_labels.parquet"},
        "environment": {"python": sys.version, "platform": platform.platform(),
                        "numpy": np.__version__, "pandas": pd.__version__, "polars": pl.__version__,
                        "sklearn": sklearn.__version__, "joblib": joblib.__version__},
        "code": code, "split_input": split_input, "training_inputs": training_inputs,
        "target_inputs": target_inputs,
        "target_rule_receipt": {"verified": True, "source": target_inputs["rule_receipt"],
                                "run": rule_receipt},
        "counts": {"train_matches": len(selected), "train_rows": len(rows),
                   "training_matches": match_counts, "target_decision_ticks": len(records),
                   "target_timestamp_records": len(timestamps), "target_feature_rows": len(features),
                   "target_prediction_rows": len(predictions), "target_status": status_counts,
                   "target_posthoc_zero_signal_groups": len({r["tick"] for r in labels if not r["has_signal"]})},
        "verification": {"train_target_content_disjoint": True, "train_target_raw_demo_disjoint": True,
                         "input_hashes_rechecked": True, "target_rule_receipt_verified": True,
                         "target_rule_executed_sources_match_current_files": True,
                         "persisted_model_features_exact_score_reproduction": True,
                         "all_target_rule_timestamps_exported": len(records) == len(timestamps),
                         "known_menus_nested_and_include_rule_target": True,
                         "native_capture_executed": False},
        "outputs": {name: fingerprint(args.out / name) for name in output_names},
    }
    (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    incomplete.unlink()
    print(f"Frozen export complete: {args.out}", flush=True)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus-root", type=Path, required=True)
    parser.add_argument("--split", type=Path, required=True)
    parser.add_argument("--train-subdir", default="ab-povopt")
    parser.add_argument("--horizon", type=int, default=1)
    parser.add_argument("--training-stride", type=int, default=4)
    parser.add_argument("--target-derived", type=Path, required=True)
    parser.add_argument("--target-decisions", type=Path, required=True)
    parser.add_argument("--target-rule-receipt", type=Path, required=True)
    parser.add_argument("--target-demo", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        export(args)
    except (ValueError, OSError) as exc:
        print(f"Export refused: {exc}", file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
