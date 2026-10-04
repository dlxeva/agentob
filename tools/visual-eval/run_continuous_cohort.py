#!/usr/bin/env python3
"""Source-frozen, restartable continuous evaluation of registered Mirage matches.

Uses the existing model without fitting. Raw demos are freshly parsed with the
same stride-8 pipeline as the local library, including measured game-time clock
evidence. All matches and failures remain in the registered denominator.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import csv
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'player'))
from director_pipeline import DirectorPipeline, atomic_json, code_inventory, fingerprint, inspect_demo

MODEL = ROOT / 'data/derived/algorithm-inputs-v0/frozen-ranking'
COHORT = ROOT / 'docs/visual-eval-v0/continuous-validation-cohort-v1.json'
REFERENCE, MODEL_ARM = 'rule_liveness_control', 'own_menu_guarded'
CONFIG = {'tick_stride': 8, 'decision_stride': 32, 'tick_rate': 64,
          'menu_level': 'engine', 'selection_policy': 'event_preserving',
          'reference': REFERENCE, 'model_arm': MODEL_ARM, 'fit_executed': False}


def now():
    return datetime.now(timezone.utc).isoformat()


def verify(fact):
    actual = fingerprint(Path(fact['path']))
    if actual['sha256'] != fact['sha256'] or actual['bytes'] != fact['bytes']:
        raise ValueError(f"Source changed: {fact['path']}")
    return actual


def execution_sources():
    return {'code': code_inventory(), 'runner': fingerprint(Path(__file__)),
            'model': fingerprint(MODEL / 'model.joblib'),
            'model_manifest': fingerprint(MODEL / 'manifest.json'), 'cohort': fingerprint(COHORT)}


def execute(arguments, directory):
    with (directory / 'process.log').open('a') as log:
        subprocess.run([sys.executable, *map(str, arguments)], cwd=ROOT,
                       env={**os.environ, 'PYTHONPATH': str(ROOT / 'src')},
                       stdout=log, stderr=subprocess.STDOUT, check=True)


def checked_products(stage):
    if not stage or stage.get('state') != 'complete' or not stage.get('files'):
        return False
    try:
        for fact in stage['files']:
            verify(fact)
    except (ValueError, OSError):
        return False
    return True


def process_match(row, out, sources):
    directory = out / row['id']
    directory.mkdir(exist_ok=True)
    status_path = directory / 'status.json'
    status = json.loads(status_path.read_text()) if status_path.exists() else {
        'match': row['id'], 'stages': {}, 'created_at': now()}
    dependencies = {}
    active = 'source_validation'
    def save(state):
        status.update(state=state, active_stage=active, updated_at=now())
        atomic_json(status_path, status)
    try:
        save('running')
        for key in ('raw_demo', 'ticks', 'events', 'parse_meta'):
            verify(row[key])
        if execution_sources() != sources:
            raise ValueError('Frozen execution sources changed')
        for active in ('prepare', 'infer', 'replay', 'evaluate'):
            stage = status['stages'].get(active)
            if checked_products(stage):
                dependencies[active] = Path(stage['product'])
                continue
            names = ('prepare', 'infer', 'replay', 'evaluate')
            for later in names[names.index(active):]:
                status['stages'].pop(later, None)
            attempt = directory / active / uuid.uuid4().hex
            attempt.mkdir(parents=True)
            product = attempt / (Path(row['raw_demo']['path']).stem if active == 'prepare' else 'product')
            status['stages'][active] = {'state': 'running', 'attempt': str(attempt)}
            save('running')
            if active == 'prepare':
                evidence = inspect_demo(Path(row['raw_demo']['path']))
                product = DirectorPipeline()._run_stage('parse', Path(row['raw_demo']['path']), {}, attempt, evidence)
                meta = json.loads((product / 'parse_meta.json').read_text())
                if meta.get('tick_stride') != CONFIG['tick_stride']:
                    raise ValueError('New parse sampling differs from preregistered stride')
            elif active == 'infer':
                execute([ROOT / 'tools/visual-eval/infer_frozen_model.py', '--source-frozen', MODEL,
                         '--derived', dependencies['prepare'], '--target-demo', row['raw_demo']['path'],
                         '--out', product, '--match-id', row['id']], attempt)
            elif active == 'replay':
                execute([ROOT / 'tools/visual-eval/replay_frozen_policy.py', '--frozen', dependencies['infer'] / 'frozen',
                         '--rule-decisions', dependencies['infer'] / 'rule/decisions_baseline.jsonl',
                         '--derived', dependencies['prepare'], '--out', product,
                         '--menu-level', 'engine', '--selection-policy', 'event_preserving'], attempt)
            else:
                execute([ROOT / 'tools/visual-eval/evaluate_frozen_policy.py', '--derived', dependencies['prepare'],
                         '--replay', dependencies['replay'], '--out', product], attempt)
            status['stages'][active].update(state='complete', product=str(product),
                files=[fingerprint(p) for p in sorted(product.rglob('*')) if p.is_file()])
            dependencies[active] = product
            save('running')
        for key in ('raw_demo', 'ticks', 'events', 'parse_meta'):
            verify(row[key])
        if execution_sources() != sources:
            raise ValueError('Execution sources changed during match')
        status['summary'] = fingerprint(dependencies['evaluate'] / 'summary.json')
        status['events'] = fingerprint(dependencies['evaluate'] / 'events.csv')
        status.pop('error', None)
        save('complete')
    except Exception as exc:
        status['error'] = {'type': type(exc).__name__, 'message': str(exc), 'stage': active}
        save('error')
    return status


def register(group, out, validation_report=None):
    cohort = json.loads(COHORT.read_text())
    rows = sorted([row for row in cohort['matches'] if row['group'] == group],
                  key=lambda row: int(row['id'].removeprefix('hltv')))
    expected = 10 if group == 'validation' else 21
    if len(rows) != expected or len({r['raw_demo']['sha256'] for r in rows}) != expected:
        raise ValueError('Cohort is incomplete or duplicated')
    out.mkdir(parents=True, exist_ok=True)
    file = out / 'registration.json'
    sources = execution_sources()
    if file.exists():
        existing = json.loads(file.read_text())
        if existing['sources'] != sources or existing['config'] != CONFIG or existing['ids'] != [r['id'] for r in rows]:
            raise ValueError('Registration changed; never silently overwrite a frozen batch')
        return rows, existing
    gate = None
    if group == 'historical_holdout_v2':
        if not validation_report:
            raise ValueError('Confirmation requires completed registered validation report')
        report = json.loads(validation_report.read_text())
        if report.get('kind') != 'continuous_cohort_comparison' or report.get('group') != 'validation' or not report.get('all_registered_matches_complete'):
            raise ValueError('Validation report does not prove all 10 completed')
        registration = json.loads(Path(report['registration']['path']).read_text())
        verify(report['registration'])
        if registration['sources'] != sources or registration['config'] != CONFIG:
            raise ValueError('Validation and confirmation source/config versions differ')
        gate = fingerprint(validation_report)
    record = {'kind': 'continuous_cohort_preregistration', 'created_at': now(), 'group': group,
              'ids': [r['id'] for r in rows], 'sources': sources, 'config': CONFIG, 'validation_gate': gate,
              'acceptance': {'primary': ['participant_before_peak_rate', 'entire_action_rate'],
                  'secondary': ['predict_rate', 'miss_rate'], 'cost': ['switches_per_100_events', 'ping_pong_per_100_events'],
                  'tolerance': 0, 'policy': 'No default promotion without primary improvement and no coverage/stability regressions; report tradeoffs explicitly',
                  'statistics': 'paired match bootstrap; 10000 resamples; seed 20261004; descriptive event identities retained'},
              'boundary': 'Mirage participant proxies only; old holdout reused historically; teams overlap; no native/human quality claim'}
    atomic_json(file, record)
    return rows, record


def match_metrics(arm):
    n = arm['n_events']
    if not n:
        raise ValueError('No common event denominator')
    return {'predict_rate': 100 * arm['state_counts']['predict'] / n,
            'miss_rate': 100 * arm['state_counts']['miss'] / n,
            'participant_before_peak_rate': 100 * arm['peak_boundary_sensitivity']['participant_one_tick_before_peak_count'] / n,
            'entire_action_rate': 100 * arm['action_window_continuity']['participant_held_entire_action_count'] / n,
            'switches_per_100_events': 100 * arm['switches'] / n,
            'ping_pong_per_100_events': 100 * arm['ping_pong']['ping_pong_pairs'] / n}


def summarize(out):
    reg = json.loads((out / 'registration.json').read_text())
    records, errors, sources = [], [], []
    for match in reg['ids']:
        file = out / match / 'status.json'
        status = json.loads(file.read_text()) if file.exists() else {'state': 'pending'}
        if status['state'] != 'complete':
            errors.append({'match': match, 'state': status['state'], 'error': status.get('error')})
            continue
        for key in ('summary', 'events'):
            verify(status[key]); sources.append(status[key])
        summary = json.loads(Path(status['summary']['path']).read_text())
        for fact in summary['sources'].values():
            verify(fact)
        arms = summary['arms']
        rule, model = match_metrics(arms[REFERENCE]), match_metrics(arms[MODEL_ARM])
        with Path(status['events']['path']).open() as stream:
            events = list(csv.DictReader(stream))
        by_arm = {name: {r['event_id']: r for r in events if r['arm'] == name} for name in (REFERENCE, MODEL_ARM)}
        if set(by_arm[REFERENCE]) != set(by_arm[MODEL_ARM]) or not by_arm[REFERENCE]:
            raise ValueError('Unpaired event denominator')
        if any(len(by_arm[name]) != arms[name]['n_events'] for name in by_arm):
            raise ValueError('CSV and summary denominators differ')
        changed = [{ 'event_id': identity, 'rule': by_arm[REFERENCE][identity]['state'], 'model': by_arm[MODEL_ARM][identity]['state']}
                   for identity in sorted(by_arm[REFERENCE]) if by_arm[REFERENCE][identity]['state'] != by_arm[MODEL_ARM][identity]['state']]
        records.append({'match': match, 'n_events': arms[REFERENCE]['n_events'],
                        'source_events': summary['source_event_count'], 'excluded_events': summary['excluded_events'],
                        'rule': rule, 'model': model, 'deltas': {k: model[k] - rule[k] for k in rule},
                        'event_state_changes': changed, 'raw_arms': {k: arms[k] for k in (REFERENCE, MODEL_ARM)}})
    aggregate = {}
    if records:
        rng = np.random.default_rng(20261004)
        indices = rng.integers(0, len(records), size=(10000, len(records)))
        for metric in records[0]['deltas']:
            values = np.asarray([r['deltas'][metric] for r in records])
            estimate = values[indices].mean(axis=1)
            aggregate[metric] = {'mean_paired_delta': float(values.mean()),
                'match_bootstrap_95_interval': np.quantile(estimate, [.025, .975]).tolist(),
                'matches_positive': int((values > 0).sum()), 'matches_negative': int((values < 0).sum()),
                'matches_equal': int((values == 0).sum())}
    result = {'kind': 'continuous_cohort_comparison', 'group': reg['group'], 'created_at': now(),
        'registration': fingerprint(out / 'registration.json'), 'sources': sources,
        'registered_matches': len(reg['ids']), 'completed_matches': len(records),
        'all_registered_matches_complete': len(records) == len(reg['ids']) and not errors,
        'incomplete_matches': errors, 'matches': records, 'aggregate': aggregate,
        'default_policy': 'Rule', 'model_status': 'experimental',
        'boundary': reg['boundary'],
        'statistical_boundary': 'Equal-weight paired match bootstrap; within-match events not iid. Team/roster correlations beyond matches remain unadjusted. Small-cohort intervals exploratory, zero inclusion is not equivalence.',
        'native_picture_status': 'unknown', 'human_quality_status': 'unknown'}
    atomic_json(out / 'comparison.json', result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--group', choices=['validation', 'historical_holdout_v2'], required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--limit', type=int)
    parser.add_argument('--workers', type=int, default=2, choices=[1, 2])
    parser.add_argument('--validation-report', type=Path)
    parser.add_argument('--summarize-only', action='store_true')
    args = parser.parse_args()
    args.out = args.out.resolve()
    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / 'run.lock').open('a+') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows, reg = register(args.group, args.out, args.validation_report)
        if args.limit and (args.group != 'validation' or not 0 < args.limit <= 10):
            raise ValueError('Limit is only for preselected validation mechanism checks')
        if not args.summarize_only:
            atomic_json(args.out / 'process.json', {'pid': os.getpid(), 'state': 'running', 'started_at': now(), 'ids': reg['ids']})
            with ThreadPoolExecutor(max_workers=args.workers) as pool:
                tasks = [pool.submit(process_match, row, args.out, reg['sources']) for row in rows[:args.limit]]
                for task in as_completed(tasks):
                    status = task.result()
                    print(f"{status['match']}: {status['state']} {status.get('error', '')}", flush=True)
            atomic_json(args.out / 'process.json', {'pid': os.getpid(), 'state': 'terminal', 'finished_at': now()})
        result = summarize(args.out)
        print(json.dumps({'completed': result['completed_matches'], 'registered': result['registered_matches'],
                          'all_complete': result['all_registered_matches_complete']}, ensure_ascii=False), flush=True)
        failures = [r for r in result['incomplete_matches'] if r['state'] != 'pending']
        return 1 if failures or (not args.limit and not result['all_registered_matches_complete']) else 0


if __name__ == '__main__':
    raise SystemExit(main())
