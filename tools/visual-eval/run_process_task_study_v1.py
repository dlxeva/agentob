#!/usr/bin/env python3
"""Causal H0 process-task research; same world/grid, separate floor and task effects."""
from __future__ import annotations

import argparse
from collections import Counter
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'player'))
spec = importlib.util.spec_from_file_location('process_task_support', ROOT / 'tools/visual-eval/run_camera_task_study_v1.py')
support = importlib.util.module_from_spec(spec); sys.modules[spec.name] = support; spec.loader.exec_module(support)
from agentob.cs2_realtime import CausalDemoFeed
from agentob.engines.rule_baseline import RuleBaselineEngine

LABELS = {'baseline': '原版Rule（回退）', 'control': 'Rule＋共同2秒下限', 'combined': '过程任务候选＋共同2秒下限'}
CASES = [('R2-defense', 2, 11408, 12192), ('R4-coordination', 4, 26688, 27392), ('R5-wait', 5, 32088, 34552)]


def run(ident, out):
    from agentob.engines.process_tasks_v1 import ProcessTaskEngine
    files = [Path(__file__), ROOT/'src/agentob/engines/process_tasks_v1.py', ROOT/'src/agentob/cs2_realtime.py',
             ROOT/'docs/research/process-task-prereg-v1.md']
    implementation = [support.study.replay.fingerprint(p) for p in files]
    inputs = support.load_primary(ident)
    out = support.fresh_out(out, [support.INPUT_ROOT, support.PROCESS_ROOT])
    feed = CausalDemoFeed.from_parquet(inputs['events_path'].parent)
    baseline = inputs['baseline']
    deaths = support.study.replay.DeathIndex(feed._events.to_dicts(), [(r['tick'], r['round']) for r in baseline])
    engines = {'baseline': RuleBaselineEngine(), 'control': ProcessTaskEngine(recipe='control'),
               'combined': ProcessTaskEngine(recipe='tasks')}
    memories = {key: support.study.replay._ArmMemory() for key in engines}
    logs = {key: [] for key in engines}
    started = perf_counter()
    for old in baseline:
        tick = old['tick']
        world = feed.at(tick); deaths.apply(world)
        if world.round != old['round']: raise ValueError('source clock/round mismatch')
        tree = support.study.replay.build_tree_a(world, match_id=inputs['match'], tick_rate=64)
        for key, engine in engines.items():
            state = support.study.replay._arm_state(copy.deepcopy(world), copy.deepcopy(tree), memories[key])
            before = state.current_pov
            decision = engine.decide(state)
            row = support.study.replay.decision_row(decision)
            row.update(round=state.round, input_pov=before)
            if state.alive_players() and not state.pov_is_live(decision.target_player_id):
                raise ValueError('Dead candidate target')
            if 'process_task' in decision.meta:
                audit = decision.meta['process_task']
                support.audit_support(audit, tick)
                row['camera_task'] = copy.deepcopy(audit)
            support.study.replay._advance(memories[key], decision)
            # Deterministic 2D executor applies the target at T. Confirm that
            # actual camera at T, without pretending this is native CS2 ack.
            if hasattr(engine, 'confirm_camera'):
                actual = state.model_copy(deep=True)
                actual.current_pov = decision.target_player_id
                engine.confirm_camera(actual)
            logs[key].append(row)
    # Reproduce the existing reference before attributing any change to tasks.
    support.study.replay.assert_baseline_equal(logs['baseline'], baseline)
    support.study.validate_grid(logs)
    events = support.study.evaluate.load_events(inputs['events_path'].parent)
    results, full, metrics = {}, {}, {}
    for key, rows in logs.items():
        results[key], full[key], metrics[key] = support.study.evaluate_track(events, rows, inputs['match'], inputs['bounds'], key, LABELS[key], deaths)
        if key != 'baseline' and metrics[key]['ordinary_short_shots']:
            raise ValueError('Shared hard floor failed')
    if len({tuple(sorted(v)) for v in full.values()}) != 1: raise ValueError('Unequal event denominator')
    out.mkdir(parents=True)
    execution = {}
    for key, rows in logs.items():
        support.study.replay.write_jsonl(out / f'decisions_{key}.jsonl', rows)
        branches = Counter(); statuses = Counter()
        for row in rows:
            audit = row.get('meta', {}).get('process_task', {})
            branches[str(audit.get('branch'))] += 1
            task = audit.get('task') or {}
            statuses[f"{task.get('kind')}:{task.get('status')}"] += 1
        execution[key] = {'branches': dict(branches), 'task_status_samples': dict(statuses)}
    differences = support.event_differences(full, control_key='control')
    summary = {'kind': 'causal_process_task_v1', 'id': ident, 'source_sha': inputs['source_sha'],
               'horizon_seconds': 0, 'status': 'research_not_default', 'same_tick_grid': True,
               'baseline_choices_reproduced': True, 'metrics': metrics, 'execution': execution,
               'human_quality_verified': False, 'elapsed_seconds': perf_counter()-started}
    support.dump(out / 'metrics.json', metrics)
    support.dump(out / 'evaluation-events.json', full)
    support.dump(out / 'event-differences-vs-control.json', differences)
    support.dump(out / 'task-execution.json', execution)
    if ident == 'mouz':
        cases = {}
        for name, rnd, lo, hi in CASES:
            item = {'round': rnd, 'start_tick': lo, 'end_tick': hi, 'tracks': {}}
            for key, rows in logs.items():
                # Actual half-open segments clipped to case; entry can predate window.
                selected = [r for r in rows if r['round'] == rnd]
                segments = []
                for index, row in enumerate(selected):
                    end = selected[index+1]['tick'] if index+1 < len(selected) else inputs['bounds'][rnd][1]
                    a,b = max(lo,row['tick']), min(hi,end)
                    if b <= a: continue
                    if segments and segments[-1]['player'] == row['target_player_id'] and segments[-1]['end_tick'] == a:
                        segments[-1]['end_tick'] = b
                    else: segments.append({'start_tick': a, 'end_tick': b, 'player': row['target_player_id']})
                for segment in segments: segment['seconds'] = (segment['end_tick']-segment['start_tick'])/64
                item['tracks'][key] = {'segments': segments, 'rows': [r for r in selected if lo <= r['tick'] <= hi]}
            cases[name] = item
        support.dump(out / 'cases.json', cases)
    result_study = copy.deepcopy(inputs['study']); tracks = {}
    for key, rows in logs.items():
        path = out / f'decisions_{key}.jsonl'
        compact = support.study.support.compact_rows(path, result_study['meta']['players'])
        for a,b in zip(compact,rows):
            a['round'] = b['round']
            if b.get('camera_task') is not None: a['camera_task'] = b['camera_task']
        changes = support.study.support.changes(compact)
        tracks[key] = {'label': LABELS[key], 'rows': compact, 'pov': [c[:2] for c in changes],
                       'switches': changes, 'fbs': [], 'source': support.study.replay.fingerprint(path),
                       'summaries': {'research': metrics[key]}}
    result_study['tracks'] = tracks
    result_study['results'] = {'tracks': results, 'sources': [t['source'] for t in tracks.values()], 'human_reference': None}
    result_study['meta'].update(default_track='control',review_version='causal-process-task-v1')
    world = copy.deepcopy(inputs['world']);world['directorTracks'] = tracks
    support.dump(out / 'study.json', result_study, compact=True); support.dump(out / 'study-world.json', world, compact=True)
    renderer = support.module('causal_process_renderer', ROOT / 'player/build_camera_task_review_v1.py')
    renderer.build(out / 'study.json',out / 'study-world.json',out / 'review')
    support.checked_facts(implementation)
    summary['implementation'] = implementation
    summary['inputs'] = inputs['facts']
    support.checked_facts(inputs['facts'])
    support.dump(out / 'study-receipt.json',summary)
    print(json.dumps({'id':ident,'metrics':metrics},ensure_ascii=False),flush=True)
    return summary


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--matches', default='mouz,liquid')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    root = support.fresh_out(args.out,[support.INPUT_ROOT,support.PROCESS_ROOT]);root.mkdir(parents=True)
    for ident in args.matches.split(','): run(ident,root/ident)
