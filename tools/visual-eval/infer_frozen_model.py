#!/usr/bin/env python3
"""Apply the existing frozen value model to a new parsed demo without fitting.

Generates original Rule ticks/baseline, a source-checked execution receipt and
compatible frozen ranking inputs. Posthoc labels are deliberately not created.
"""
from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any

import joblib
import numpy as np
import polars as pl

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / 'src'))
from agentob.r1_compare import r1_decision_ticks
from agentob.state_builder import StateBuilder


def load_module(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


exporter = load_module('agentob_inference_export_contract', REPO / 'tools/visual-eval/export_algorithm_inputs.py')


def checked(path: Path, fact: dict[str, Any]) -> dict[str, Any]:
    actual = exporter.fingerprint(path)
    if actual['sha256'] != fact.get('sha256') or actual['bytes'] != fact.get('bytes'):
        raise ValueError(f'Source fingerprint differs: {path}')
    return actual


def validate_source(source: Path) -> tuple[dict[str, Any], Any]:
    manifest = json.loads((source / 'manifest.json').read_text())
    if manifest.get('kind') != 'frozen_causal_snapshot_ranking_inputs' or manifest.get('schema_version') != 1:
        raise ValueError('Unknown source frozen-model contract')
    recipe = manifest.get('recipe') or {}
    if recipe.get('features') != exporter.FEATURES or recipe.get('tick_rate') != 64:
        raise ValueError('Source feature order or tick rate is unsupported')
    checked(source / 'model.joblib', manifest['outputs']['model.joblib'])
    feature_source = manifest.get('code', {}).get('feature_and_label_source')
    if not feature_source:
        raise ValueError('Source model lacks feature implementation provenance')
    checked(REPO / 'tools/oracle/learned_value.py', feature_source)
    model = joblib.load(source / 'model.joblib')
    if type(model).__name__ != recipe.get('model_class') or model.n_features_in_ != len(exporter.FEATURES):
        raise ValueError('Model class or feature dimension differs')
    if model.get_params(deep=True) != recipe.get('model_params'):
        raise ValueError('Model recipe differs from recorded artifact')
    return manifest, model


def validate_derived(derived: Path, demo: Path) -> dict[str, Any]:
    meta = json.loads((derived / 'parse_meta.json').read_text())
    if meta.get('map_name') != 'de_mirage':
        raise ValueError('Only de_mirage is supported by this frozen model and player')
    declared_rate = meta.get('tick_rate', (meta.get('anchor_ticks') or {}).get('tick_rate'))
    evidence = meta.get('tick_rate_evidence') or {}
    observed_rate = evidence.get('tick_rate', evidence.get('observed_tick_rate'))
    if declared_rate is not None and declared_rate != 64:
        raise ValueError('Parsed demo tick rate is not 64')
    if observed_rate is not None and abs(float(observed_rate) - 64) > 0.01:
        raise ValueError('Observed demo tick rate is not 64')
    # New pipelines supply measured game_time evidence. Historical anchored
    # corpora explicitly declared their time conversion; record its weaker basis.
    if declared_rate is None and observed_rate is None:
        raise ValueError('Parsed demo needs explicit 64-tick timing evidence or anchored time declaration')
    recorded = meta.get('demo')
    if not recorded or Path(recorded).resolve() != demo.resolve():
        raise ValueError('Parsed demo source identity does not match target raw demo')
    if meta.get('raw_demo'):
        checked(demo, meta['raw_demo'])
    for name in ['ticks.parquet', 'events.parquet']:
        if not (derived / name).is_file():
            raise ValueError(f'Missing required parsed file: {name}')
    return meta


def json_write(path: Path, value: Any) -> None:
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def jsonl_write(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open('w') as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + '\n')


def decision_grid(builder: StateBuilder) -> list[int]:
    if 'round' not in builder.ticks.columns:
        raise ValueError('Parsed ticks lack round identities')
    rounds = sorted(int(v) for v in builder.ticks['round'].drop_nulls().unique().to_list() if int(v) > 0)
    return sorted({tick for number in rounds
                   for tick in r1_decision_ticks(builder, round_number=number, every_n_ticks=32)})


def run_baseline(derived: Path, rule_dir: Path, grid: list[int], match: str) -> tuple[list[dict], list[str]]:
    ticks_file = rule_dir / 'decision_ticks.json'
    json_write(ticks_file, grid)
    argv = [sys.executable, str(REPO / 'tools/tree-b-attribution/ab_runner.py'),
            '--derived', str(derived), '--out', str(rule_dir), '--match-id', match,
            '--arms', 'baseline', '--every-n-ticks', '32', '--ticks-list', str(ticks_file)]
    with (rule_dir / 'process.log').open('w') as log:
        subprocess.run(argv, cwd=REPO, env={**os.environ, 'PYTHONPATH': str(REPO / 'src')},
                       stdout=log, stderr=subprocess.STDOUT, check=True)
    rows = exporter.read_decision_records(rule_dir / 'decisions_baseline.jsonl')
    if sorted(rows) != grid:
        raise ValueError('Baseline did not cover the requested decision grid')
    return [rows[tick] for tick in grid], argv


def run(source_frozen: Path, derived: Path, target_demo: Path, out: Path,
        match_id: str | None = None) -> dict[str, Any]:
    source_frozen, derived, target_demo, out = (p.resolve() for p in (source_frozen, derived, target_demo, out))
    if out.exists():
        raise ValueError('Output must be new; frozen sources and completed inference are never overwritten')
    source, model = validate_source(source_frozen)
    parsed = validate_derived(derived, target_demo)
    match = match_id or derived.name
    raw = exporter.fingerprint(target_demo)
    training = source.get('training_inputs') or []
    overlap = any(raw['sha256'] == item.get('inputs', {}).get('raw_demo', {}).get('sha256') for item in training)
    target_inputs = {'demo': raw,
                     'ticks': exporter.fingerprint(derived/'ticks.parquet'),
                     'events': exporter.fingerprint(derived/'events.parquet'),
                     'parse_meta': exporter.fingerprint(derived/'parse_meta.json')}
    code = exporter.source_inventory(REPO)
    inference_source = exporter.fingerprint(Path(__file__))
    out.mkdir(parents=True)
    json_write(out/'INCOMPLETE.json', {'status': 'in_progress', 'match': match, 'fit_executed': False})
    rule_dir, frozen_dir = out/'rule', out/'frozen'
    rule_dir.mkdir(); frozen_dir.mkdir()
    print(f'Load parsed match {match}; generate original baseline grid', flush=True)
    builder = StateBuilder.from_parquet(derived/'ticks.parquet', derived/'events.parquet', tick_rate=64)
    grid = decision_grid(builder)
    if not grid:
        raise ValueError('No covered decision timestamps')
    rows, baseline_argv = run_baseline(derived, rule_dir, grid, match)
    if any('error' in r for r in rows):
        raise ValueError('Baseline emitted an error; refuse ranking export')
    rule_path = rule_dir/'decisions_baseline.jsonl'
    jsonl_write(rule_path, rows)
    target_inputs['decisions'] = exporter.fingerprint(rule_path)
    code_sources = [exporter.fingerprint(p) for p in sorted((REPO/'src/agentob').rglob('*.py'))]
    code_sources.append(exporter.fingerprint(REPO/'tools/tree-b-attribution/ab_runner.py'))
    receipt = {
        'kind': 'current_rule_baseline_run', 'status': 'completed', 'exit_code': 0,
        'inputs': {'raw_demo': raw, 'ticks': target_inputs['ticks'], 'events': target_inputs['events']},
        'outputs': {'decisions': target_inputs['decisions']}, 'code_sources': code_sources,
        'generator': inference_source, 'git_head': code['git_head'],
        'argv': baseline_argv,
        'inference_invocation': list(sys.argv),
        'config': {'arm': 'baseline', 'every_n_ticks': 32, 'includes_event_trigger_ticks': True,
                   'p0_hardened': False, 'min_dwell_ticks': 192, 'ping_pong_window_ticks': 128,
                   'candidate_k_override': None, 'dedup_mode_override': None, 'eta_mode': None},
        'decision_count': len(rows), 'fit_executed': False,
    }
    json_write(rule_dir/'manifest.json', receipt)
    exporter.verify_rule_receipt(rule_dir/'manifest.json', target_inputs)
    target_inputs['rule_receipt'] = exporter.fingerprint(rule_dir/'manifest.json')
    print(f'Predict existing model at {len(rows)} timestamps (no fit, no future labels)', flush=True)
    view = exporter.MatchView(derived, rule_path)
    features, predictions, timestamps = exporter.infer_target(view, {r['tick']: r for r in rows}, model, match)
    exporter.write_parquet(frozen_dir/'features.parquet', features, exporter.KEYS + exporter.FEATURES)
    exporter.write_parquet(frozen_dir/'predictions.parquet', predictions, exporter.KEYS + exporter.PRED_FIELDS)
    jsonl_write(frozen_dir/'predictions.jsonl', timestamps)
    shutil.copyfile(source_frozen/'model.joblib', frozen_dir/'model.joblib')
    persisted_features = pl.read_parquet(frozen_dir/'features.parquet').to_dicts()
    persisted_predictions = pl.read_parquet(frozen_dir/'predictions.parquet').to_dicts()
    recomputed = exporter.predict_feature_rows(joblib.load(frozen_dir/'model.joblib'), persisted_features)
    lookup = {(r['match'], r['tick'], r['player']): r['score'] for r in persisted_predictions}
    expected = np.asarray([lookup[tuple(r[k] for k in exporter.KEYS)] for r in persisted_features], dtype=float)
    if not np.array_equal(recomputed, expected):
        raise ValueError('Persisted model/features do not exactly reproduce scores')
    for fact in [*target_inputs.values(), inference_source, *code_sources]:
        checked(Path(fact['path']), fact)
    output_names = ['model.joblib', 'features.parquet', 'predictions.parquet', 'predictions.jsonl']
    manifest = {
        'schema_version': 1, 'kind': 'frozen_causal_snapshot_ranking_inputs',
        'status': 'complete_inputs_native_capture_pending',
        'created_at_utc': datetime.now(timezone.utc).isoformat(),
        'boundary': 'Existing frozen model inference only; no fitting or posthoc labels; no native picture quality claim.',
        'recipe': source['recipe'], 'code': code | {'inference_source': inference_source},
        'model_source': {'manifest': exporter.fingerprint(source_frozen/'manifest.json'),
                         'model': exporter.fingerprint(source_frozen/'model.joblib'), 'fit_executed': False},
        'training_inputs': training, 'target_inputs': target_inputs,
        'target_rule_receipt': {'verified': True, 'source': target_inputs['rule_receipt'], 'run': receipt},
        'evaluation_boundary': {'target_overlaps_training': overlap,
            'train_target_raw_demo_disjoint': not overlap,
            'intended_use': 'development/training replay only' if overlap else 'inference; evaluation split must be registered separately',
            'timing_evidence': parsed.get('tick_rate_evidence') or parsed.get('anchor_ticks')},
        'counts': {'train_matches': source['counts']['train_matches'], 'train_rows': source['counts']['train_rows'],
                   'target_decision_ticks': len(rows), 'target_timestamp_records': len(timestamps),
                   'target_feature_rows': len(features), 'target_prediction_rows': len(predictions),
                   'target_status': dict(Counter(r['status'] for r in timestamps))},
        'verification': {'fit_executed': False, 'posthoc_labels_read': False,
                         'input_hashes_rechecked': True, 'target_rule_receipt_verified': True,
                         'persisted_model_features_exact_score_reproduction': True,
                         'all_target_rule_timestamps_exported': len(rows) == len(timestamps)},
        'outputs': {name: exporter.fingerprint(frozen_dir/name) for name in output_names},
    }
    json_write(frozen_dir/'manifest.json', manifest)
    (out/'INCOMPLETE.json').unlink()
    print(f'Frozen model inference complete: {out}', flush=True)
    return manifest


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source-frozen', type=Path, required=True)
    p.add_argument('--derived', type=Path, required=True)
    p.add_argument('--target-demo', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--match-id')
    args = p.parse_args()
    try:
        run(args.source_frozen, args.derived, args.target_demo, args.out, args.match_id)
    except (ValueError, OSError, KeyError, TypeError, subprocess.CalledProcessError) as exc:
        print(f'Inference refused: {exc}', file=sys.stderr, flush=True)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
