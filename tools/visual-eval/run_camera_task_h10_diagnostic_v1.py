#!/usr/bin/env python3
"""One exposed-match H10 diagnostic; all H5 sources and parameters stay frozen.

This is a horizon sensitivity check, not an independent confirmation or selection
of a winning policy. All five tracks retain full initial camera/task history.
"""
from __future__ import annotations
import argparse
from dataclasses import asdict
import importlib.util
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))

def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec); sys.modules[name] = result; spec.loader.exec_module(result)
    return result

runner = module('camera_task_h10_support', ROOT / 'tools/visual-eval/run_camera_task_study_v1.py')
from agentob.engines.camera_tasks import ContextPlayer, TaskContext
from agentob.engines.delayed_director import PlanningFrame

DEFAULT_H5 = ROOT / 'data/derived/camera-task-study-20261005/matches/mouz'
DEFAULT_OUT = ROOT / 'data/derived/camera-task-study-20261005/h10-diagnostic-mouz-v1'
FREEZE = ROOT / 'data/derived/camera-task-study-20261005/freeze-receipt-v1.json'
CASE_WINDOWS = {
    'r2_defense': (11200, 12192),
    'r5_spinx_wait': (32088, 34552),
    'r4_flash_handoff': (26768, 27241),
    'r2_soulfly_loss_counterexample': (11984, 12128),
}


def contexts_from_records(records, frames):
    contexts = {}
    for record in records:
        context = TaskContext(record['tick'], record['round_id'], tuple(ContextPlayer(**p) for p in record['players']))
        if context.tick in contexts: raise ValueError('Duplicate current context clock')
        contexts[context.tick] = context
    if set(contexts) != {f.tick for f in frames}: raise ValueError('Context/full initial frame clock mismatch')
    for frame in frames:
        context = contexts[frame.tick]
        if context.round_id != frame.round_id or {p.player_id for p in context.players if p.alive} != set(frame.live_players):
            raise ValueError('Current context round/liveness mismatch')
    return contexts


def clipped_path(rows, start, end):
    """Actual camera occupancy, including a camera entered before the case."""
    if start >= end: raise ValueError('Invalid case interval')
    path = []
    for index, row in enumerate(rows):
        lo = max(start, row['tick'])
        hi = min(end, rows[index + 1]['tick'] if index + 1 < len(rows) else end)
        if lo >= hi: continue
        if path and path[-1]['player'] == row['target_player_id'] and path[-1]['end_tick'] == lo:
            path[-1]['end_tick'] = hi
        else: path.append({'start_tick': lo, 'end_tick': hi, 'player': row['target_player_id']})
    return path


def case_reports(logs, full):
    cases = {}
    for name, (lo, hi) in CASE_WINDOWS.items():
        cases[name] = {'start_tick': lo, 'end_tick': hi, 'inclusive_event_boundary': True,
            'quality_verdict': 'unknown; path and proxy diagnostic only', 'tracks': {}}
        for key, rows in logs.items():
            adjustments = [{'tick': r['tick'], 'adjustments': r.get('meta', {}).get('camera_task', {}).get('adjustments', [])}
                           for r in rows if lo <= r['tick'] <= hi and r.get('meta', {}).get('camera_task', {}).get('adjustments')]
            cases[name]['tracks'][key] = {'path': clipped_path(rows, lo, hi), 'adjustment_rows': adjustments,
                'event_proxies': {ident: event for ident, event in full[key].items() if lo <= int(ident.split(':')[-2]) <= hi}}
    return cases


def metric_delta(candidate, control):
    keys = ('miss', 'full_action_hold', 'switches', 'ordinary_short_shots', 'emergency_short_shots', 'action_covered_ticks')
    return {k: candidate[k]-control[k] for k in keys}


def run(out=DEFAULT_OUT, *, prereg, h5=DEFAULT_H5):
    out = runner.fresh_out(out, (runner.INPUT_ROOT, runner.PROCESS_ROOT, h5))
    h5 = Path(h5).resolve(); prereg = Path(prereg).resolve()
    if not prereg.is_file(): raise ValueError('New H10 preregistration required before execution')
    freeze = runner.read_json(FREEZE)
    runner.checked_facts(freeze['files'])
    inputs = runner.load_primary('mouz')
    h5_receipt = runner.read_json(h5 / 'study-receipt.json')
    if h5_receipt.get('smoke_only') or not h5_receipt.get('same_tick_grid') or h5_receipt['source_sha'] != inputs['source_sha']:
        raise ValueError('Complete same-source H5 study required')
    # Receipt-bound H5 files are checked, including context and every prior log.
    facts = inputs['facts'] + h5_receipt['source_files'] + h5_receipt['implementation'] + h5_receipt['outputs']
    facts += [runner.study.replay.fingerprint(p) for p in (h5 / 'study-receipt.json', FREEZE, prereg)]
    strict_h10 = inputs['strict'] / 'decisions_h10.jsonl'
    facts.append(runner.study.replay.fingerprint(strict_h10))
    facts = runner.checked_facts(facts)
    implementation = [runner.study.replay.fingerprint(Path(__file__))]
    frames = [PlanningFrame(tick=r['tick'], round_id=r['round'], live_players=tuple(r['live_players']),
        baseline_target=r['baseline_target'], menu=tuple(r['menu']), protected=r['protected'], round_start_tick=r.get('round_start_tick'))
        for r in inputs['records']]
    if runner.study.replay.read_jsonl(h5 / 'planning-frames.jsonl') != inputs['records']:
        raise ValueError('H10 must retain all original frames from initial history')
    contexts = contexts_from_records(runner.study.replay.read_jsonl(h5 / 'context-frames.jsonl'), frames)
    builder = runner.study.StateBuilder.from_parquet(inputs['ticks_path'], inputs['events_path'], tick_rate=64)
    deaths = runner.study.replay.DeathIndex(builder.events.to_dicts(), [(r['tick'], r['round']) for r in inputs['baseline']])
    sources = runner.typed_sources(builder.events.to_dicts(), inputs['bounds'])
    events = runner.study.evaluate.load_events(inputs['events_path'].parent)
    logs = {}; parameters = {}; execution = {}; elapsed = {}; results = {}; full = {}; metrics = {}
    for recipe in runner.RECIPES:
        key = f'{recipe}_h10'; started = perf_counter()
        logs[key], parameters[key] = runner.run_track(frames, sources, inputs['bounds'], contexts, recipe=recipe, horizon=10)
        if recipe == 'control' and runner.actual_choices(logs[key]) != runner.actual_choices(runner.study.replay.read_jsonl(strict_h10)):
            raise ValueError('H10 control differs from frozen strict H10 actual choices')
        expected = dict(h5_receipt['parameters'][f'{recipe}_h5']); expected['horizon_seconds'] = 10
        if parameters[key] != expected: raise ValueError('H10 diagnostic changed a non-horizon parameter')
        elapsed[key] = perf_counter()-started; execution[key] = runner.task_summary(logs[key])
        results[key], full[key], metrics[key] = runner.study.evaluate_track(events, logs[key], inputs['match'], inputs['bounds'], key, key, deaths)
        if metrics[key]['ordinary_short_shots']: raise ValueError('H10 violated ordinary 2s experiment floor')
        print(json.dumps({'recipe': recipe, 'horizon': 10, 'seconds': elapsed[key]}, ensure_ascii=False), flush=True)
    runner.study.validate_grid({'baseline': inputs['baseline'], **logs})
    same_h_differences = runner.event_differences(full, control_key='control_h10')
    h5_full = runner.read_json(h5 / 'evaluation-events.json')
    for key in logs:
        old = key.replace('_h10', '_h5')
        if set(full[key]) != set(h5_full[old]): raise ValueError('H5/H10 event denominator differs')
    runner.checked_facts(facts + implementation + freeze['files'])
    out.mkdir(parents=True)
    for key, rows in logs.items(): runner.study.replay.write_jsonl(out / f'decisions_{key}.jsonl', rows)
    comparisons = {
        'same_h10_vs_control': {key: metric_delta(m, metrics['control_h10']) for key, m in metrics.items()},
        'same_recipe_h10_vs_h5': {key: metric_delta(m, h5_receipt['metrics'][key.replace('_h10', '_h5')]) for key, m in metrics.items()},
    }
    all_logs = {**logs, **{f'{r}_h5': runner.study.replay.read_jsonl(h5 / f'decisions_{r}_h5.jsonl') for r in runner.RECIPES}}
    all_full = {**full, **{f'{r}_h5': h5_full[f'{r}_h5'] for r in runner.RECIPES}}
    for name, value in [('metrics', metrics), ('evaluation-events', full), ('metric-deltas', comparisons),
                        ('event-differences-vs-control', same_h_differences), ('case-paths', case_reports(all_logs, all_full)), ('task-execution', execution)]:
        runner.dump(out / f'{name}.json', value)
    runner.checked_facts(facts + implementation + freeze['files'])
    receipt = {'kind': 'camera_task_h10_secondary_diagnostic_v1', 'status': 'research_not_default',
        'match_id': 'mouz', 'source_sha': inputs['source_sha'], 'source_files': facts, 'implementation': implementation,
        'parameters': parameters, 'same_initial_history': True, 'same_tick_grid': True, 'same_event_ids': True,
        'strict_h10_control_actual_choices_equal': True, 'h5_frozen_files_unchanged': True,
        'metrics': metrics, 'metric_deltas': comparisons, 'task_execution': execution, 'elapsed_seconds': elapsed,
        'boundaries': {'human_quality_verified': False, 'default_policy_changed': False, 'tuning_after_results': False,
            'independent_match_added': False, 'fit_run': False, 'viewer_exported': False,
            'claim': 'H10 horizon sensitivity on one exposed match, not new quality confirmation'},
        'outputs': [runner.study.replay.fingerprint(p) for p in sorted(out.iterdir()) if p.is_file()]}
    runner.dump(out / 'study-receipt.json', receipt)
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--prereg', type=Path, required=True)
    parser.add_argument('--out', type=Path, default=DEFAULT_OUT)
    parser.add_argument('--h5', type=Path, default=DEFAULT_H5)
    args = parser.parse_args(); run(args.out, prereg=args.prereg, h5=args.h5)
