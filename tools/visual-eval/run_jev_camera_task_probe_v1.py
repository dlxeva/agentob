#!/usr/bin/env python3
"""Opt-in causal, clip-only TypeSafe trial. Never changes the default director.

Prepare freezes input facts, requests clocks and implementation before inference.
Run logs every request without credentials; evaluate reads posthoc events only
after all inference. No fallback policy result is described as model success.
"""
from __future__ import annotations

import argparse
import bisect
import copy
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
from agentob.candidates import generate_candidates
from agentob.engines.jev_camera_task import build_task_question, decode_task_answer, apply_task_action
from agentob.engines.jev_editorial import JevEditorialEngine, JevEditorialConfig
from agentob.engines.rule_baseline import RuleBaselineEngine, RuleBaselineConfig
from agentob.models import Story
from agentob.state_builder import StateBuilder
from agentob.tree_a import build_tree_a

MODEL = 'jev-1.13.0'
ARMS = ('rule', 'jev_old_clean', 'jev_task')
WINDOWS = [
    ('mouz_r2_defense', 'mouz', 2, 11200, 12224),
    ('mouz_r4_flash', 'mouz', 4, 26768, 27344),
    ('mouz_r5_wait', 'mouz', 5, 32088, 34552),
    ('liquid_r3_multiline', 'liquid', 3, 17328, 18448),
    ('liquid_r1_opening', 'liquid', 1, 1360, 2384),
    ('furia_r1_clock_selected', 'furia', 1, 1904, 2672),
]
OUT = ROOT / 'data/derived/jev-camera-task-study-20261006'
PREREG = ROOT / 'docs/research/jev-camera-task-prereg-v1.md'


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    spec.loader.exec_module(result)
    return result


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def file_fact(path):
    p = Path(path)
    return {'path': str(p.resolve()), 'sha256': hashlib.sha256(p.read_bytes()).hexdigest(), 'bytes': p.stat().st_size}


def dump(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + '\n')


def append(path, value):
    with Path(path).open('a') as f:
        f.write(canonical(value) + '\n')


def read_lines(path):
    return [json.loads(x) for x in Path(path).read_text().splitlines() if x.strip()]


def observation(state):
    """Explicit public-game whitelist; never a rule-generated explanation."""
    keys = ('id', 'team', 'alive', 'hp', 'x', 'y', 'z', 'yaw', 'pitch', 'weapon',
            'is_defusing', 'flash_duration')
    return {'tick': state.tick, 'round': state.round, 'phase': state.phase,
            'map': state.map, 'bomb': state.bomb.model_dump(),
            'players': [{k: getattr(p, k) for k in keys} for p in sorted(state.players, key=lambda p: p.id)],
            'events': [{'tick': e.tick, 'type': e.type, 'player_id': e.player_id,
                        **{k: e.extra[k] for k in ('weapon', 'attacker_name', 'user_name', 'dmg_health', 'blind_duration')
                           if k in e.extra and isinstance(e.extra[k], (str, int, float, bool))}}
                       for e in state.recent_events if e.tick <= state.tick]}


def task_payload(state, memory):
    obs = observation(state)
    alive = {p.id for p in state.players if p.alive and p.hp > 0}
    roster = {p.id for p in state.players}
    proposals = {}
    for c in generate_candidates(state):
        participants = sorted({p for p in c.participants if p in roster} | ({c.player_id} if c.player_id in roster else set()))
        options = sorted({o.player_id for o in c.pov_options if o.player_id in alive} |
                         ({c.player_id} if c.player_id in alive else set()))
        participants = sorted(set(participants) | set(options))
        if options:
            proposals[(c.type, tuple(participants))] = options
    # This current-only wait option gives KEEP an explicit process counterpart.
    if memory['pov'] in alive:
        proposals[('current_wait', (memory['pov'],))] = [memory['pov']]
    tasks = []
    for (kind, participants), options in sorted(proposals.items()):
        tid = 'task_' + str(int(digest([kind, participants])[:12], 16))
        involved = set(participants)
        evidence = [{'observed_at_tick': state.tick, 'players': [p for p in obs['players'] if p['id'] in involved]},
                    {'recent_observed_events': [e for e in obs['events'] if e.get('player_id') in involved or
                                               e.get('attacker_name') in involved or e.get('user_name') in involved]}]
        tasks.append({'task_id': tid, 'kind': kind, 'participants': list(participants),
                      'pov_options': options, 'evidence': evidence,
                      'completion_signal': '出现新的开火、伤害、道具落点、包状态或人员位置变化时重新判断；这是计划条件',
                      'unknowns': ['第一人称真实可见性未验证', '距离不证明隔墙可见', '真实战术意图与下一步结果未知',
                                   '候选类型是当前事实形成的过程假设，并非已发生的事件']})
    result = {'tick': state.tick, 'round': state.round, 'phase': state.phase,
              'world': {k: v for k, v in obs.items() if k != 'events'}, 'observed_events': obs['events'],
              'tasks': tasks, 'camera_history': copy.deepcopy(memory['history']),
              'current_task': copy.deepcopy(memory.get('task')), 'current_player_id': memory['pov']}
    build_task_question(result)
    return result


def seed_memory(baseline, round_id, start):
    prior = [r for r in baseline if r['round'] == round_id and r['tick'] < start]
    history = []
    for row in prior:
        pid = row['target_player_id']
        if not history or history[-1]['player_id'] != pid:
            if history:
                history[-1]['end_tick'] = row['tick']
            history.append({'start_tick': row['tick'], 'end_tick': start, 'player_id': pid})
    if history:
        history[-1]['end_tick'] = start
    # Full same-round seed is common; transmitted history is limited to 20s.
    return {'pov': prior[-1]['target_player_id'] if prior else None,
            'last_switch': history[-1]['start_tick'] if history else None,
            'history': [h for h in history if h['end_tick'] > start - 1280],
            'task': None}


def advance(memory, executed, tick):
    target = executed['target_player_id']
    if target != memory['pov']:
        if memory['history']:
            memory['history'][-1]['end_tick'] = tick
        memory['history'].append({'start_tick': tick, 'end_tick': tick, 'player_id': target})
        memory['last_switch'] = tick
        memory['task'] = None
    memory['pov'] = target
    if memory['history']:
        memory['history'][-1]['end_tick'] = tick
    memory['history'] = [h for h in memory['history'] if h['end_tick'] > tick - 1280]


def sync_engine(engine, memory, tick):
    hist = engine._hist
    hist.last_switch_tick = memory['last_switch']
    hist.pov_started_tick = memory['last_switch']
    hist.last_tick = tick - 1
    hist.recent_povs = [(h['start_tick'], h['player_id']) for h in memory['history']]


def clock_for(source, r, start, end):
    # Use the frozen execution clock, including its event-aligned extra ticks.
    ticks = sorted({start, end, *[x['tick'] for x in source['baseline'] if x['round'] == r and start <= x['tick'] <= end]})
    refresh = []
    last = None
    for tick in ticks:
        if tick < end and (last is None or tick - last >= 128):
            refresh.append(tick)
            last = tick
    return ticks, refresh


def source_support():
    return module('jev_task_probe_sources', ROOT / 'tools/visual-eval/run_camera_task_study_v1.py')


def prepare(out):
    if out.exists():
        raise ValueError('Fresh output required; never replace a frozen trial')
    support = source_support()
    sources = {ident: support.load_primary(ident) for ident in sorted({x[1] for x in WINDOWS})}
    windows = []
    for ident, match, r, start, end in WINDOWS:
        source = sources[match]
        lo, hi = source['bounds'][r]
        if not lo <= start < end <= hi:
            raise ValueError('Window outside frozen round')
        ticks, refresh = clock_for(source, r, start, end)
        windows.append({'id': ident, 'match': match, 'round': r, 'start_tick': start, 'end_tick': end,
                        'clock': ticks, 'refresh_ticks': refresh, 'seed': seed_memory(source['baseline'], r, start)})
    implementation = [file_fact(p) for p in [Path(__file__), PREREG,
                      ROOT / 'src/agentob/engines/jev_camera_task.py', ROOT / 'src/agentob/engines/jev_editorial.py',
                      ROOT / 'src/agentob/engines/rule_baseline.py', ROOT / 'src/agentob/candidates.py',
                      ROOT / 'src/agentob/state_builder.py', ROOT / 'src/agentob/tree_a.py',
                      ROOT / 'tests/test_jev_camera_task.py', ROOT / 'tests/test_jev_camera_task_probe_v1.py']]
    manifest = {'kind': 'jev_camera_task_causal_clip_trial_v1', 'status': 'prepared_before_inference',
                'created_at': datetime.now(timezone.utc).isoformat(), 'model': MODEL, 'arms': list(ARMS),
                'horizon_seconds': 0, 'common_min_dwell_ticks': 128, 'refresh_min_ticks': 128,
                'request_cap': 128, 'planned_requests': 2 * sum(len(w['refresh_ticks']) for w in windows),
                'retry_max': 0, 'timeout_seconds': 25, 'windows': windows, 'implementation': implementation,
                'sources': {ident: {'facts': s['facts'], 'source_sha': s['source_sha'],
                                   'events': file_fact(s['events_path']), 'ticks': file_fact(s['ticks_path'])}
                            for ident, s in sources.items()},
                'boundary': 'Exposed calibration clips; independent within-window histories, shared Rule seed. Not a full-match policy or blind quality test.'}
    if manifest['planned_requests'] > manifest['request_cap']:
        raise ValueError('Registered request cap exceeded')
    out.mkdir(parents=True)
    dump(out / 'manifest.json', manifest)
    print(canonical({'status': 'prepared', 'requests': manifest['planned_requests'], 'windows': len(windows)}))


def verify_manifest(manifest):
    for fact in manifest['implementation'] + [f for s in manifest['sources'].values() for f in s['facts'] + [s['events'], s['ticks']]]:
        if file_fact(fact['path'])['sha256'] != fact['sha256']:
            raise ValueError('Frozen implementation or source changed: ' + fact['path'])


def read_local_key(path):
    key = os.environ.get('TYPESAFE_API_KEY', '').strip()
    if key:
        return key
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line.startswith('export '):
            line = line[7:].strip()
        name, sep, value = line.partition('=')
        if sep and name.strip() == 'TYPESAFE_API_KEY':
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
                value = value[1:-1]
            if value:
                return value
    raise RuntimeError('Local credential unavailable')


class RecordedClient:
    def __init__(self, client, out, cap):
        self.client, self.out, self.cap = client, out, cap
        self.count = 0
        self.context = {}

    def system_one(self, state, questions, **kwargs):
        if self.count >= self.cap:
            raise RuntimeError('Request cap reached')
        self.count += 1
        record = {'request_id': self.count, **self.context,
                  'requested_model': kwargs.get('model'), 'state': copy.deepcopy(state),
                  'questions': copy.deepcopy(questions), 'input_sha256': digest([state, questions]),
                  'started_at': datetime.now(timezone.utc).isoformat()}
        append(self.out / 'requests.jsonl', record)
        began = time.perf_counter()
        try:
            result = self.client.system_one(state, questions, **kwargs)
        except Exception as exc:
            append(self.out / 'responses.jsonl', {'request_id': self.count, 'status': 'failed',
                   'error_class': type(exc).__name__, 'status_code': getattr(exc, 'status_code', None),
                   'cause_class': type(exc.__cause__).__name__ if exc.__cause__ else None,
                   'elapsed_seconds': time.perf_counter() - began})
            raise RuntimeError('TypeSafe request failed; see sanitized receipt') from None
        append(self.out / 'responses.jsonl', {'request_id': self.count, 'status': 'success',
               'elapsed_seconds': time.perf_counter() - began, 'response': result.model_dump(mode='json')})
        return result


def run(out, key_path):
    manifest = json.loads((out / 'manifest.json').read_text())
    verify_manifest(manifest)
    if (out / 'requests.jsonl').exists() or (out / 'run-receipt.json').exists():
        raise ValueError('Trial already attempted; cannot silently replay inference')
    from typesafe_sdk import TypeSafeClient, RetryPolicy
    client = TypeSafeClient(api_key=read_local_key(key_path), base_url='https://api.typesafe.ai',
                           model=MODEL, retry=RetryPolicy(max_retries=0), timeout=25)
    recorded = RecordedClient(client, out, manifest['request_cap'])
    support = source_support()
    sources = {ident: support.load_primary(ident) for ident in manifest['sources']}
    builders = {ident: StateBuilder.from_parquet(s['ticks_path'], s['events_path']) for ident, s in sources.items()}
    death_indexes = {ident: support.study.replay.DeathIndex(b.events.to_dicts(),
                     [(r['tick'], r['round']) for r in sources[ident]['baseline']]) for ident, b in builders.items()}
    began = time.perf_counter()
    try:
        for window in manifest['windows']:
            memories = {arm: copy.deepcopy(window['seed']) for arm in ARMS}
            engines = {'rule': RuleBaselineEngine(RuleBaselineConfig(min_dwell_ticks=128)),
                       'jev_old_clean': JevEditorialEngine(client=recorded, config=JevEditorialConfig(min_dwell_ticks=128))}
            refreshes = set(window['refresh_ticks'])
            for tick in window['clock']:
                world = builders[window['match']].at(tick)
                death_indexes[window['match']].apply(world)
                alive = sorted(p.id for p in world.players if p.alive and p.hp > 0)
                if not alive or world.round != window['round']:
                    raise ValueError('Invalid world round/liveness')
                world_hash = digest(observation(world))
                tree = build_tree_a(world, match_id=window['match'], tick_rate=64)
                for arm in ARMS:
                    memory = memories[arm]
                    if memory['history']:
                        memory['history'][-1]['end_tick'] = tick
                    state = world.model_copy(deep=True)
                    state.current_pov = memory['pov']
                    state.story = Story(story_id='cam:' + memory['pov'], started_tick=memory['last_switch'] or tick,
                                        protagonist=memory['pov']) if memory['pov'] else None
                    state.meta['tree_a'] = copy.deepcopy(tree)
                    state.meta['strip_model_cues'] = True
                    inference = tick in refreshes and arm != 'rule'
                    task = None
                    details = {}
                    if arm == 'rule' or (arm == 'jev_old_clean' and inference):
                        engine = engines[arm]
                        sync_engine(engine, memory, tick)
                        recorded.context = {'window': window['id'], 'arm': arm, 'tick': tick, 'world_sha256': world_hash}
                        decision = engine.decide(state)
                        decoded = {'kind': 'task', 'target_player_id': decision.target_player_id, 'task_id': None}
                        details = {'engine_action': decision.action, 'engine_reasons': decision.reason_codes,
                                   'engine_meta': decision.meta}
                    elif arm == 'jev_task' and inference:
                        payload = task_payload(state, memory)
                        ask = build_task_question(payload)
                        recorded.context = {'window': window['id'], 'arm': arm, 'tick': tick, 'world_sha256': world_hash}
                        response = recorded.system_one(ask['state'], ask['questions'], model=MODEL)
                        decoded = decode_task_answer(response, payload)
                        task = next((t for t in payload['tasks'] if t['task_id'] == decoded['task_id']), None)
                        details = {'suggested_action': decoded, 'candidate_tasks': len(payload['tasks']),
                                   'candidate_pov_actions': len(ask['actions'])}
                    else:
                        decoded = {'kind': 'abstain', 'target_player_id': None, 'task_id': None}
                    executed = apply_task_action(decoded, memory['pov'], alive, memory['last_switch'], tick)
                    if tick == window['end_tick']:
                        # Endpoint is observed but carries no dwell interval beyond the clip.
                        details['endpoint_only'] = True
                    row = {'window': window['id'], 'arm': arm, 'tick': tick, 'round': world.round,
                           'action': executed['final_action'], 'target_player_id': executed['target_player_id'],
                           'previous_player': memory['pov'], 'guard_reason': executed['guard_reason'],
                           'previous_switch_tick': memory['last_switch'],
                           'inference': inference, 'request_id': recorded.count if inference else None,
                           'world_sha256': world_hash, 'alive_players': alive, 'details': details}
                    append(out / 'decisions.jsonl', row)
                    advance(memory, executed, tick)
                    if task and task['task_id'] == executed['task_id']:
                        memory['task'] = copy.deepcopy(task)
                        memory['task']['target_player_id'] = executed['target_player_id']
                    if arm == 'jev_old_clean' and executed['guard_reason'] == 'minimum_dwell':
                        engines[arm]._story = None
            print(canonical({'window': window['id'], 'status': 'complete', 'requests_so_far': recorded.count}), flush=True)
        if recorded.count != manifest['planned_requests']:
            raise ValueError('Inference count differs from preregistered clock')
        dump(out / 'run-receipt.json', {'status': 'complete', 'requests': recorded.count,
             'elapsed_seconds': time.perf_counter() - began, 'manifest_sha256': file_fact(out / 'manifest.json')['sha256']})
    except Exception as exc:
        dump(out / 'run-receipt.json', {'status': 'failed', 'requests': recorded.count,
             'error_class': type(exc).__name__, 'elapsed_seconds': time.perf_counter() - began})
        print(canonical({'status': 'failed', 'error_class': type(exc).__name__, 'requests': recorded.count}), flush=True)
        return 1
    finally:
        client.close()
    return 0


def evaluate(out):
    manifest = json.loads((out / 'manifest.json').read_text())
    receipt = json.loads((out / 'run-receipt.json').read_text())
    if receipt['status'] != 'complete':
        raise ValueError('Incomplete inference cannot become an effect result')
    verify_manifest(manifest)
    evaluator = module('jev_task_probe_eval', ROOT / 'tools/visual-eval/evaluate_frozen_policy.py')
    rows = read_lines(out / 'decisions.jsonl')
    requests = read_lines(out / 'requests.jsonl')
    responses = read_lines(out / 'responses.jsonl')
    summary = {a: {'switches': 0, 'ordinary_short_closed_shots': 0, 'death_short_closed_shots': 0,
                    'ordinary_switch_dwell_violations': 0, 'model_keep': 0, 'model_abstain': 0,
                    'common_guard_blocks': 0,
                    'participant_ticks': 0, 'action_ticks': 0, 'full_action_events': 0,
                    'events': 0, 'differences_from_rule_intervals': 0} for a in ARMS}
    events_out, windows_out = [], []
    support = source_support()
    sources = {ident: support.load_primary(ident) for ident in manifest['sources']}
    events = {ident: evaluator.load_events(s['events_path'].parent) for ident, s in sources.items()}
    for window in manifest['windows']:
        logs = {a: [r for r in rows if r['window'] == window['id'] and r['arm'] == a] for a in ARMS}
        clock = window['clock']
        if any([r['tick'] for r in log] != clock for log in logs.values()):
            raise ValueError('Unequal clocks')
        if any(len({logs[a][i]['world_sha256'] for a in ARMS}) != 1 for i in range(len(clock))):
            raise ValueError('Unequal world facts')
        stats = {}
        for arm, log in logs.items():
            if any(r['target_player_id'] not in r['alive_players'] for r in log):
                raise ValueError('Dead target')
            switches = [r for r in log if r['action'] == 'SWITCH' and r['tick'] < window['end_tick']]
            ordinary_short = death_short = 0
            for left, right in zip(switches, switches[1:]):
                if right['tick'] - left['tick'] < 128:
                    if left['target_player_id'] in right['alive_players']:
                        ordinary_short += 1
                    else:
                        death_short += 1
            differences = sum(r['target_player_id'] != ref['target_player_id'] for r, ref in zip(log[:-1], logs['rule'][:-1]))
            violations = sum(r['action'] == 'SWITCH' and r['previous_player'] in r['alive_players'] and
                             r['previous_switch_tick'] is not None and r['tick'] - r['previous_switch_tick'] < 128 for r in log)
            if violations:
                raise ValueError('Ordinary switch violated actual minimum dwell')
            stats[arm] = {'switches': len(switches), 'ordinary_short_closed_shots': ordinary_short,
                          'death_short_closed_shots': death_short, 'differences_from_rule_intervals': differences}
            stats[arm].update(ordinary_switch_dwell_violations=violations,
                             model_keep=sum(r['details'].get('suggested_action', {}).get('kind') == 'keep' for r in log),
                             model_abstain=sum(r['details'].get('suggested_action', {}).get('kind') == 'abstain' for r in log),
                             common_guard_blocks=sum(r['guard_reason'] == 'minimum_dwell' for r in log))
            for k, v in stats[arm].items():
                summary[arm][k] += v
        included = [e for e in events[window['match']] if window['start_tick'] <= e.event_start_tick < e.peak_tick <= window['end_tick']]
        clipped = [e for e in events[window['match']] if window['start_tick'] <= e.peak_tick <= window['end_tick'] and e not in included]
        for ev in included:
            entry = {'window': window['id'], 'peak_tick': ev.peak_tick, 'start_tick': ev.event_start_tick,
                     'killer': ev.killer, 'victim': ev.victim, 'arms': {}}
            for arm, log in logs.items():
                cov = evaluator.action_window_coverage(ev, {r['tick']: r['target_player_id'] for r in log}, clock)
                entry['arms'][arm] = cov
                summary[arm]['participant_ticks'] += cov['participant_ticks_during_action']
                summary[arm]['action_ticks'] += cov['action_window_ticks']
                summary[arm]['full_action_events'] += int(cov['participant_held_entire_action'])
                summary[arm]['events'] += 1
            events_out.append(entry)
        windows_out.append({'window': window['id'], 'stats': stats, 'fully_covered_event_count': len(included),
                            'excluded_events': [{'tick': e.peak_tick, 'reason': 'action_start_outside_clip_or_zero_duration'} for e in clipped]})
    valid_ids = [r['request_id'] for r in responses if r['status'] == 'success']
    if len(requests) != manifest['planned_requests'] or valid_ids != [r['request_id'] for r in requests]:
        raise ValueError('Missing/failed/model request receipt')
    new_requests = [r for r in requests if r['arm'] == 'jev_task']
    for r in new_requests:
        build_task_question(r['state'])
    actual_models = sorted({r['response'].get('model') for r in responses})
    result = {'status': 'descriptive_exposed_clip_result', 'boundary': manifest['boundary'], 'summary': summary,
              'windows': windows_out, 'events': events_out,
              'audit': {'same_world_clock': True, 'no_dead_targets': True,
                        'new_payload_contract': True, 'requests': len(requests), 'actual_models': actual_models,
                        'abstain_answers': sum((r['response'].get('answers') or r['response'].get('choices') or {}).get('JEV_TASK_CHOICE', {}).get('choice') == 'ABSTAIN' for r in responses),
                        'response_seconds': [round(r['elapsed_seconds'], 3) for r in responses],
                        'usage': [r['response'].get('usage') for r in responses]},
              'limitations': ['participant proxy only', 'clip windows exposed', 'old/new bundled design change',
                              'same Rule warm-start; not whole-match trajectories', 'no human acceptance or runtime deployment']}
    dump(out / 'results.json', result)
    print(canonical({'status': result['status'], 'summary': summary, 'requests': len(requests), 'models': actual_models}))


def main():
    p = argparse.ArgumentParser()
    p.add_argument('mode', choices=('prepare', 'run', 'evaluate'))
    p.add_argument('--out', type=Path, default=OUT)
    p.add_argument('--key-file', type=Path, default=Path('/Users/hu/.hermes/.env'))
    args = p.parse_args()
    if args.mode == 'prepare':
        prepare(args.out)
    elif args.mode == 'run':
        return run(args.out, args.key_file)
    else:
        evaluate(args.out)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
