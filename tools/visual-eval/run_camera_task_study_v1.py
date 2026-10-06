#!/usr/bin/env python3
"""Fresh paired camera-task research; frozen inputs, fixed H5 and separate H0.

This exports participant proxies and task branches, never a human-quality score.
Historical confirmations deliberately export no invented world or viewer data.
"""
from __future__ import annotations

import argparse
import bisect
from collections import Counter
import copy
from dataclasses import asdict
import importlib.util
import json
from pathlib import Path
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
sys.path.insert(0, str(ROOT / 'player'))

def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    spec.loader.exec_module(result)
    return result

study = module('camera_task_study_support', ROOT / 'tools/visual-eval/run_delayed_study.py')
cohort = module('camera_task_cohort_support', ROOT / 'tools/visual-eval/run_delayed_cohort.py')
from agentob.engines.delayed_director import PlannerConfig, PlanningFrame
from agentob.engines.lookahead_support_v2 import EventWindowSource

RECIPES = ('control', 'wait', 'defense', 'multiline', 'combined')
TRACKS = [('control_h0', 'control', 0)] + [(f'{r}_h5', r, 5) for r in RECIPES]
LABELS = {'baseline': '原版规则（回退参考）', 'control_h0': '控制 · 当前信息',
          'control_h5': '控制 · 未来5秒', 'wait_h5': '等待任务 · 未来5秒',
          'defense_h5': '防守交代 · 未来5秒', 'multiline_h5': '多线连续 · 未来5秒',
          'combined_h5': '组合候选 · 未来5秒'}
INPUT_ROOT = ROOT / 'data/derived/delayed-directing-study-20261005'
PROCESS_ROOT = ROOT / 'data/derived/delayed-process-study-20261005'
ELIGIBLE = ('hltv106422', 'hltv106559')
ELIGIBILITY = INPUT_ROOT / 'confirmation-v2/liveness-eligibility-summary.json'


def checked_facts(facts):
    return list({f['path']: study.renderer.check_source(f) for f in facts}.values())


def read_json(path):
    return json.loads(Path(path).read_text())


def actual_choices(rows):
    return [(r['tick'], r['round'], r['action'], r['target_player_id']) for r in rows]


def fresh_out(out, source_roots=()):
    lexical = Path(out).absolute()
    if any(p.is_symlink() for p in (lexical, *lexical.parents) if p.exists()):
        raise ValueError('Fresh output cannot cross a symlink')
    out = lexical.resolve()
    if out.exists() or any(out.is_relative_to(Path(p).resolve()) for p in source_roots):
        raise ValueError('Fresh output outside immutable sources required')
    return out


def load_primary(ident):
    if ident not in ('mouz', 'liquid', 'furia'):
        raise ValueError('Unknown calibration match')
    base = INPUT_ROOT / f'verified-{ident}-live-v1'
    strict = PROCESS_ROOT / f'verified-{ident}-live-handoff-v2'
    receipt = read_json(base / 'study-receipt.json')
    if receipt.get('scope') != 'live' or receipt.get('status') != 'research_not_default' or not receipt.get('same_tick_grid'):
        raise ValueError('Source must be a complete live-scope frozen study')
    strict_receipt = read_json(strict / 'probe-receipt.json')
    facts = receipt['source_files'] + receipt['implementation'] + strict_receipt['source_files'] + strict_receipt['implementation']
    names = ('study-receipt.json', 'study.json', 'study-world.json', 'planning-frames.jsonl', 'decisions_baseline.jsonl')
    facts += [study.replay.fingerprint(base / n) for n in names]
    facts += [study.replay.fingerprint(strict / n) for n in ('probe-receipt.json', 'decisions_h0.jsonl', 'decisions_h5.jsonl')]
    facts = checked_facts(facts)
    event_paths = {Path(f['path']) for f in facts if Path(f['path']).name == 'events.parquet'}
    tick_paths = {Path(f['path']) for f in facts if Path(f['path']).name == 'ticks.parquet'}
    if len(event_paths) != 1 or len(tick_paths) != 1:
        raise ValueError('Ambiguous same-source prepared events/ticks')
    original = read_json(base / 'study.json')
    return {'id': ident, 'base': base, 'strict': strict, 'facts': facts,
            'source_sha': receipt['source_sha'], 'match': receipt['match'],
            'events_path': event_paths.pop(), 'ticks_path': tick_paths.pop(),
            'baseline': study.replay.read_jsonl(base / 'decisions_baseline.jsonl'),
            'records': study.replay.read_jsonl(base / 'planning-frames.jsonl'),
            'bounds': {r['round']: (r['start_tick'], r['end_tick']) for r in original['rounds']},
            'study': original, 'world': read_json(base / 'study-world.json'),
            'expected': {f'control_h{h}': study.replay.read_jsonl(strict / f'decisions_h{h}.jsonl') for h in (0, 5)},
            'exposure': 'previously exposed calibration matches, not blind tests'}


def load_historical(ident):
    if ident not in ELIGIBLE:
        raise ValueError('Only the two registered eligible historical matches')
    eligibility = read_json(ELIGIBILITY)
    if eligibility['records'][ident]['unique_epoch_conflicts'] or eligibility['records']['hltv106791']['status'] != 'excluded_invalid_liveness':
        raise ValueError('Historical eligibility/exclusion changed')
    base = INPUT_ROOT / 'confirmation-v1' / ident
    strict = PROCESS_ROOT / f'confirmation-{ident}-verified-handoff-v2'
    _status, paths, meta, source = cohort.load_source(cohort.INPUT_ROOT / ident)
    receipt = read_json(strict / 'probe-receipt.json')
    facts = source + receipt['implementation'] + receipt['source_files_before']
    facts += [study.replay.fingerprint(ELIGIBILITY)]
    facts += [study.replay.fingerprint(base / n) for n in ('study-receipt.json', 'planning-frames.jsonl', 'decisions_baseline.jsonl')]
    facts += [study.replay.fingerprint(strict / n) for n in ('probe-receipt.json', 'decisions_live_h0.jsonl', 'decisions_live_h5.jsonl')]
    facts = checked_facts(facts)
    baseline = study.replay.read_jsonl(base / 'decisions_baseline.jsonl')
    return {'id': ident, 'base': base, 'strict': strict, 'facts': facts, 'source_sha': meta['raw_demo']['sha256'],
            'match': paths['prepare'].name, 'events_path': paths['prepare'] / 'events.parquet',
            'ticks_path': paths['prepare'] / 'ticks.parquet', 'baseline': baseline,
            'records': study.replay.read_jsonl(base / 'planning-frames.jsonl'),
            'bounds': cohort.decision_bounds(baseline), 'study': None, 'world': None,
            'expected': {f'control_h{h}': study.replay.read_jsonl(strict / f'decisions_live_h{h}.jsonl') for h in (0, 5)},
            'exposure': 'previously exposed eligible historical confirmation; no fresh blind test'}


def typed_sources(raw_events, bounds):
    """Use verified tick intervals; raw nullable round fields are not a clock."""
    grouped = {r: [] for r in bounds}
    ranges = sorted((lo, hi, r) for r, (lo, hi) in bounds.items())
    starts = [lo for lo, _, _ in ranges]
    for row in raw_events:
        index = bisect.bisect_right(starts, row['tick']) - 1
        if index >= 0 and row['tick'] <= ranges[index][1]:
            grouped[ranges[index][2]].append(row)
    return {r: EventWindowSource(rows, bounds[r][1]) for r, rows in grouped.items()}


def audit_support(value, cutoff):
    """Check all actual numeric support maxima; proposed future plans are separate."""
    if isinstance(value, dict):
        for key, child in value.items():
            if key in ('max_support_tick', 'support_tick', 'context_tick') and isinstance(child, (int, float)) and child > cutoff:
                raise ValueError(f'Unauthorized task support {key}={child} > {cutoff}')
            audit_support(child, cutoff)
    elif isinstance(value, (list, tuple)):
        for child in value:
            audit_support(child, cutoff)


def run_track(frames, sources, bounds, contexts, *, recipe, horizon, planner_class=None):
    if planner_class is None:
        from agentob.engines.camera_tasks import CameraTaskPlanner
        planner_class = CameraTaskPlanner
    config = PlannerConfig(tick_rate=64, horizon_seconds=horizon, scope='live', min_dwell_seconds=2.0)
    planner = planner_class(config, recipe=recipe)
    ticks = [f.tick for f in frames]
    rows = []
    for index, frame in enumerate(frames):
        source = sources[frame.round_id]
        window = source.window(frame.tick, horizon * 64, available_until_tick=bounds[frame.round_id][1])
        future = [f for f in frames[index + 1:bisect.bisect_right(ticks, window.cutoff_tick)] if f.round_id == frame.round_id]
        observed = source.observed(frame.tick, 3 * 64)
        if any(not frame.tick < f.tick <= window.cutoff_tick for f in future) or any(e.tick > frame.tick for e in observed):
            raise ValueError('Unauthorized future frame/observed event')
        started = perf_counter()
        row = planner.decide(frame, future, window, observed_events=observed, context=contexts[frame.tick])
        elapsed = (perf_counter() - started) * 1000
        if row['target_player_id'] not in frame.live_players:
            raise ValueError('Dead or invalid camera task target')
        if 'camera_task' not in row.get('meta', {}):
            raise ValueError('Missing task audit')
        audit_support(row['meta'], window.cutoff_tick)
        for evidence in row['meta']['camera_task'].get('task', {}).get('evidence', []):
            if evidence['tick'] > window.cutoff_tick: raise ValueError('Unauthorized task evidence')
        row.update(tick=frame.tick, round=frame.round_id, t_sec=frame.tick / 64,
                   winning_unit='camera_task_research', engine=f'camera_task_{recipe}_h{horizon}')
        row.setdefault('candidates', []); row.setdefault('all_candidates', [])
        row['meta']['runner_measurement'] = {'decide_wall_ms': elapsed, 'future_event_count': len(window.events),
            'observed_event_count': len(observed), 'future_frame_count': len(future),
            'publish_tick': frame.tick, 'cutoff_tick': window.cutoff_tick,
            'max_event_support_tick': window.max_support_tick,
            'max_frame_support_tick': future[-1].tick if future else frame.tick,
            'context_is_current_state_only': True, 'boundary_violations': 0}
        rows.append(row)
    return rows, asdict(config)


def task_summary(rows):
    branches = Counter(); states = Counter(); reasons = Counter()
    for row in rows:
        audit = row['meta']['camera_task']
        for key in ('branch', 'transition', 'exit_reason', 'reason'):
            value = audit.get(key)
            if isinstance(value, str):
                branches[f'{key}:{value}'] += 1
        transition = audit.get('transition', {})
        for name in ('kind', 'reason'):
            if isinstance(transition.get(name), str): branches[f'transition_{name}:{transition[name]}'] += 1
        for adjustment in audit.get('adjustments', []):
            branches[f"adjustment:{adjustment['kind']}"] += 1
        value = audit.get('task', {}).get('kind')
        if isinstance(value, str): states[value] += 1
        for reason in row.get('reason_codes', []):
            if 'task' in reason: reasons[reason] += 1
    times = [r['meta']['runner_measurement']['decide_wall_ms'] for r in rows]
    return {'decisions': len(rows), 'branch_counts': dict(branches), 'task_type_counts': dict(states),
            'task_reason_counts': dict(reasons), 'boundary_checks': len(rows), 'boundary_violations': 0,
            'decide_wall_ms_max': max(times, default=None),
            'scope': 'decide only; source preparation/rendering not included'}


def event_differences(full, control_key='control_h5'):
    control = full[control_key]
    output = {}
    for key, events in full.items():
        if set(events) != set(control): raise ValueError('Unequal event denominator')
        differences = []
        for ident in sorted(events):
            old, new = control[ident], events[ident]
            fields = ('state', 'participant_held_entire_action', 'participant_ticks_during_action', 'participant_exits_during_action')
            changed = {f: {'control': old.get(f), 'candidate': new.get(f)} for f in fields if old.get(f) != new.get(f)}
            if changed: differences.append({'event_id': ident, 'changes': changed})
        output[key] = differences
    return output


def dump(path, payload, compact=False):
    text = json.dumps(payload, ensure_ascii=False, **({'separators': (',', ':')} if compact else {'indent': 2}))
    Path(path).write_text(text.replace('<', '\\u003c') + '\n')


def run(ident, out, *, historical=False, render=False, rounds=None, recipes=None):
    source_roots = [INPUT_ROOT, PROCESS_ROOT, cohort.INPUT_ROOT]
    out = fresh_out(out, source_roots)
    inputs = load_historical(ident) if historical else load_primary(ident)
    from agentob.engines.camera_tasks import context_from_state
    implementation_paths = [Path(__file__), ROOT / 'src/agentob/engines/camera_tasks.py',
        ROOT / 'src/agentob/engines/delayed_verified_handoff.py', ROOT / 'src/agentob/engines/lookahead_support_v2.py',
        ROOT / 'docs/research/camera-task-prereg-v1.md']
    if render:
        implementation_paths.append(ROOT / 'player/build_camera_task_review_v1.py')
    implementation = [study.replay.fingerprint(p) for p in implementation_paths]
    builder = study.StateBuilder.from_parquet(inputs['ticks_path'], inputs['events_path'], tick_rate=64)
    baseline = inputs['baseline']
    deaths = cohort.historical_deaths(builder) if historical else study.replay.DeathIndex(builder.events.to_dicts(), [(r['tick'], r['round']) for r in baseline])
    if historical:
        liveness = cohort.epoch_liveness_audit(builder, baseline, deaths)
        if liveness['state_player_conflict_occurrences']: raise ValueError('Historical liveness epoch conflict')
    else: liveness = None
    frames = [PlanningFrame(tick=r['tick'], round_id=r['round'], live_players=tuple(r['live_players']),
              baseline_target=r['baseline_target'], menu=tuple(r['menu']), protected=r['protected'], round_start_tick=r.get('round_start_tick')) for r in inputs['records']]
    bounds = inputs['bounds']
    if rounds is not None:
        chosen = set(rounds)
        if not chosen or not chosen <= set(bounds): raise ValueError('Unknown/empty smoke rounds')
        frames = [f for f in frames if f.round_id in chosen]
        baseline = [r for r in baseline if r['round'] in chosen]
        bounds = {r: v for r, v in bounds.items() if r in chosen}
    sources = typed_sources(builder.events.to_dicts(), bounds)
    contexts = {}
    for frame in frames:
        state = builder.at(frame.tick); deaths.apply(state)
        if state.round != frame.round_id: raise ValueError('Context/frame round mismatch')
        if {p.id for p in state.alive_players()} != set(frame.live_players): raise ValueError('Context/frozen liveness mismatch')
        contexts[frame.tick] = context_from_state(state)
    logs = {'baseline': baseline}; parameters = {}; execution = {}; elapsed = {}
    selected = set(recipes or RECIPES)
    if not selected <= set(RECIPES) or 'control' not in selected: raise ValueError('Control recipe required')
    for key, recipe, horizon in TRACKS:
        if recipe not in selected: continue
        started = perf_counter()
        logs[key], parameters[key] = run_track(frames, sources, bounds, contexts, recipe=recipe, horizon=horizon)
        elapsed[key] = perf_counter() - started
        if key in inputs['expected']:
            old = inputs['expected'][key]
            if rounds is not None: old = [r for r in old if r['round'] in set(rounds)]
            if actual_choices(logs[key]) != actual_choices(old): raise ValueError(f'{key} differs from frozen strict-flash control')
        execution[key] = task_summary(logs[key])
        print(json.dumps({'match': ident, 'track': key, 'seconds': round(elapsed[key], 3)}, ensure_ascii=False), flush=True)
    study.validate_grid(logs)
    events = study.evaluate.load_events(inputs['events_path'].parent)
    results = {}; full = {}; metrics = {}
    for key, rows in logs.items():
        results[key], full[key], metrics[key] = study.evaluate_track(events, rows, inputs['match'], bounds, key, LABELS[key], deaths)
        if key != 'baseline' and metrics[key]['ordinary_short_shots']: raise ValueError('Task candidate violated ordinary 2s experimental dwell')
    differences = event_differences(full)
    checked_facts(inputs['facts'] + implementation)
    out.mkdir(parents=True)
    for key, rows in logs.items(): study.replay.write_jsonl(out / f'decisions_{key}.jsonl', rows)
    study.replay.write_jsonl(out / 'planning-frames.jsonl', [r for r in inputs['records'] if rounds is None or r['round'] in set(rounds)])
    study.replay.write_jsonl(out / 'context-frames.jsonl', [asdict(contexts[f.tick]) for f in frames])
    for name, value in [('metrics', metrics), ('evaluation-events', full), ('event-differences-vs-control', differences), ('task-execution', execution)]: dump(out / f'{name}.json', value)
    if inputs['study'] is not None:
        result_study = copy.deepcopy(inputs['study']); tracks = {}
        for key, rows in logs.items():
            path = out / f'decisions_{key}.jsonl'
            compact = study.support.compact_rows(path, result_study['meta']['players'])
            for a, b in zip(compact, rows):
                a['round'] = b['round']
                if 'camera_task' in b.get('meta', {}): a['camera_task'] = copy.deepcopy(b['meta']['camera_task'])
            changes = study.support.changes(compact)
            tracks[key] = {'label': LABELS[key], 'rows': compact, 'pov': [c[:2] for c in changes], 'switches': changes,
                           'fbs': [], 'source': study.replay.fingerprint(path), 'summaries': {'research': metrics[key]}}
        result_study['tracks'] = tracks
        result_study['results'] = {'tracks': results, 'sources': [t['source'] for t in tracks.values()], 'human_reference': None}
        result_study['rounds'] = [r for r in result_study['rounds'] if r['round'] in bounds]
        result_study['meta'].update(review_version='camera-task-v1', default_track='control_h5', common_event_count=len(full['baseline']),
            decision_count=len(baseline), first_tick=min(lo for lo, _ in bounds.values()), last_tick=max(hi for _, hi in bounds.values()))
        world = inputs['world']; world['directorTracks'] = tracks
        dump(out / 'study.json', result_study, compact=True); dump(out / 'study-world.json', world, compact=True)
        if render:
            task_renderer = module('camera_task_renderer_v1', ROOT / 'player/build_camera_task_review_v1.py')
            task_renderer.build(out / 'study.json', out / 'study-world.json', out / 'review')
    checked_facts(inputs['facts'] + implementation)
    receipt = {'kind': 'camera_task_study_v1', 'status': 'research_not_default', 'match_id': ident, 'match': inputs['match'],
        'source_sha': inputs['source_sha'], 'source_files': inputs['facts'], 'implementation': implementation,
        'same_tick_grid': True, 'same_event_ids': True, 'strict_control_actual_choices_equal': {'h0': True, 'h5': True},
        'parameters': parameters, 'metrics': metrics, 'task_execution': execution, 'elapsed_seconds': elapsed,
        'control_h0_is_separate_causal_comparison': True, 'single_factor_h5': ['wait', 'defense', 'multiline'],
        'combined_is_not_single_factor': True, 'exposure': inputs['exposure'], 'liveness_audit': liveness,
        'smoke_only': rounds is not None, 'rounds': sorted(bounds), 'viewer_exported': inputs['study'] is not None,
        'boundaries': {'human_quality_verified': False, 'default_policy_changed': False, 'fit_run': False,
            'ordinary_min_dwell_seconds': '2s experiment, not final user threshold',
            'evaluation': 'identity/action-window proxies; task evidence is not true tactical intent or POV visibility',
            'context': 'StateBuilder.at(P) and same-source death overlay only; future context unavailable',
            'historical_excluded': 'hltv106791 invalid liveness; no replacement'},
        'outputs': [study.replay.fingerprint(p) for p in sorted(out.iterdir()) if p.is_file()]}
    dump(out / 'study-receipt.json', receipt)
    return receipt


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--id', choices=('mouz', 'liquid', 'furia', *ELIGIBLE), required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--historical', action='store_true')
    rendering = p.add_mutually_exclusive_group()
    rendering.add_argument('--render', action='store_true', help='Build the new camera-task wrapper; default exports only')
    rendering.add_argument('--no-render', action='store_true', help='Explicit default: export only')
    p.add_argument('--rounds', help='Comma-separated mechanical smoke rounds')
    p.add_argument('--recipes', help='Comma-separated recipes; control always required')
    args = p.parse_args()
    run(args.id, args.out, historical=args.historical, render=args.render,
        rounds=[int(s) for s in args.rounds.split(',')] if args.rounds else None,
        recipes=args.recipes.split(',') if args.recipes else None)
