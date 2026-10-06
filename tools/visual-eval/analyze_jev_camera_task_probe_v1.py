#!/usr/bin/env python3
"""Describe only fully executed, fixed clips after an interrupted Jev trial.

The inference receipt remains failed. Completeness is checked before posthoc
labels are loaded; incomplete clips cannot silently shorten their denominator.
"""
from __future__ import annotations

import argparse
from collections import Counter
import importlib.util
import json
from pathlib import Path
import statistics
import sys

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('jev_complete_clip_analysis', ROOT / 'tools/visual-eval/run_jev_camera_task_probe_v1.py')
probe = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = probe
spec.loader.exec_module(probe)


def select_complete(manifest, decisions, requests, responses):
    successes = {r['request_id'] for r in responses if r['status'] == 'success'}
    windows, excluded = [], []
    for w in manifest['windows']:
        rows = [r for r in decisions if r['window'] == w['id']]
        calls = [r for r in requests if r['window'] == w['id']]
        valid_clock = all([r['tick'] for r in rows if r['arm'] == a] == w['clock'] for a in probe.ARMS)
        expected = {(a,t) for a in ('jev_old_clean','jev_task') for t in w['refresh_ticks']}
        actual = {(r['arm'],r['tick']) for r in calls}
        complete = valid_clock and actual == expected and len(calls) == len(expected) and all(r['request_id'] in successes for r in calls)
        if complete:
            windows.append(w)
        else:
            excluded.append({'window':w['id'],'reason':'incomplete_execution_after_stop' if rows or calls else 'not_run_after_stop',
                             'decision_rows':len(rows),'calls':len(calls),'successful_calls':sum(r['request_id'] in successes for r in calls)})
    return windows, excluded


def analyze(out):
    manifest = json.loads((out / 'manifest.json').read_text())
    probe.verify_manifest(manifest)
    receipt = json.loads((out / 'run-receipt.json').read_text())
    decisions = probe.read_lines(out / 'decisions.jsonl')
    requests = probe.read_lines(out / 'requests.jsonl')
    responses = probe.read_lines(out / 'responses.jsonl')
    if [r['request_id'] for r in requests] != [r['request_id'] for r in responses]:
        raise ValueError('Missing request/response receipt')
    for request in requests:
        if request['input_sha256'] != probe.digest([request['state'], request['questions']]):
            raise ValueError('Request body/hash mismatch')
        if request['arm'] == 'jev_task':
            probe.build_task_question(request['state'])
    completed, excluded = select_complete(manifest, decisions, requests, responses)
    if not completed:
        raise ValueError('No complete clips to describe')
    # Load labels only after the fixed completion criterion, never to select clips.
    support = probe.source_support()
    sources = {ident:support.load_primary(ident) for ident in sorted({w['match'] for w in completed})}
    evaluator = probe.module('jev_complete_clip_events', ROOT / 'tools/visual-eval/evaluate_frozen_policy.py')
    events = {ident:evaluator.load_events(s['events_path'].parent) for ident,s in sources.items()}
    summary = {a:Counter() for a in probe.ARMS}
    event_results, window_results = [], []
    for w in completed:
        logs = {a:[r for r in decisions if r['window'] == w['id'] and r['arm'] == a] for a in probe.ARMS}
        clock = w['clock']
        if any(len({logs[a][i]['world_sha256'] for a in probe.ARMS}) != 1 for i in range(len(clock))):
            raise ValueError('Unequal world facts')
        for request in [r for r in requests if r['window'] == w['id']]:
            i=clock.index(request['tick'])
            if request['world_sha256'] != logs[request['arm']][i]['world_sha256']:
                raise ValueError('Inference/world hash mismatch')
        stats = {}
        for a,log in logs.items():
            if any(r['target_player_id'] not in r['alive_players'] for r in log):
                raise ValueError('Dead/invalid camera')
            violations = sum(r['action']=='SWITCH' and r['previous_player'] in r['alive_players'] and
                             r['previous_switch_tick'] is not None and r['tick']-r['previous_switch_tick']<128 for r in log)
            if violations:
                raise ValueError('Ordinary minimum dwell violated')
            switches = [r for r in log if r['action']=='SWITCH' and r['tick']<w['end_tick']]
            short = [right for left,right in zip(switches,switches[1:]) if right['tick']-left['tick']<128]
            ordinary_short = sum(r['previous_player'] in r['alive_players'] for r in short)
            stats[a] = {'switches':len(switches),'ordinary_switch_dwell_violations':violations,
                        'ordinary_short_closed_shots':ordinary_short,'death_short_closed_shots':len(short)-ordinary_short,
                        'common_guard_blocks':sum(r['guard_reason']=='minimum_dwell' for r in log),
                        'model_keep':sum(r['details'].get('suggested_action',{}).get('kind')=='keep' for r in log),
                        'model_abstain':sum(r['details'].get('suggested_action',{}).get('kind')=='abstain' for r in log),
                        'different_intervals_from_rule':sum(r['target_player_id']!=ref['target_player_id'] for r,ref in zip(log[:-1],logs['rule'][:-1])),
                        'ct_camera_ticks':sum(clock[i+1]-r['tick'] for i,r in enumerate(log[:-1]) if
                             r['target_player_id'] in _ct_players(requests,w['id'],r['tick']))}
            summary[a].update(stats[a])
        included = [e for e in events[w['match']] if w['start_tick'] <= e.event_start_tick < e.peak_tick <= w['end_tick']]
        omitted = [e for e in events[w['match']] if w['start_tick'] <= e.peak_tick <= w['end_tick'] and e not in included]
        for e in included:
            entry={'window':w['id'],'peak_tick':e.peak_tick,'start_tick':e.event_start_tick,
                   'killer':e.killer,'victim':e.victim,'arms':{}}
            for a,log in logs.items():
                cov=evaluator.action_window_coverage(e,{r['tick']:r['target_player_id'] for r in log},clock)
                entry['arms'][a]=cov
                summary[a].update(participant_ticks=cov['participant_ticks_during_action'],action_ticks=cov['action_window_ticks'],
                                  full_action_events=int(cov['participant_held_entire_action']),events=1)
            event_results.append(entry)
        window_results.append({'window':w['id'],'stats':stats,'fully_covered_event_count':len(included),
                               'excluded_events':[{'tick':e.peak_tick,'reason':'action_start_outside_clip_or_zero_duration'} for e in omitted]})
    totals={a:dict(summary[a]) for a in probe.ARMS}
    for a in probe.ARMS:
        totals[a]['coverage_ratio']=summary[a]['participant_ticks']/summary[a]['action_ticks'] if summary[a]['action_ticks'] else None
    success_responses=[r for r in responses if r['status']=='success']
    durations=[r['elapsed_seconds'] for r in success_responses]
    result={'status':'partial_descriptive_completed_clips','inference_status':receipt['status'],
            'completed_windows':[w['id'] for w in completed],'planned_windows':len(manifest['windows']),
            'excluded_windows':excluded,'summary':totals,'windows':window_results,'events':event_results,
            'boundary':'Three fixed completed clips of one exposed match; stopped fourth clip and remaining clips excluded by execution completeness, not outcomes.',
            'audit':{'same_world_clock':True,'no_dead_targets':True,'new_payload_contract':True,
                     'total_requests':len(requests),'successful_responses':len(success_responses),
                     'failed_responses':[r for r in responses if r['status']!='success'],
                     'actual_models':sorted({r['response']['model'] for r in success_responses}),
                     'response_median_seconds':statistics.median(durations),'response_max_seconds':max(durations),
                     'input_tokens':sum((r['response'].get('usage') or {}).get('input_tokens') or 0 for r in success_responses),
                     'output_tokens':sum((r['response'].get('usage') or {}).get('output_tokens') or 0 for r in success_responses)},
            'limitations':['incomplete preregistered campaign','nonrandom window order / service rejection bias',
                           'participant proxy only','old/new bundled design change','Chinese new question / English old question',
                           'shared Rule seed and clip-only trajectories','no default deployment or human acceptance'],
            'analysis_implementation':probe.file_fact(Path(__file__)), 'manifest':probe.file_fact(out/'manifest.json')}
    probe.dump(out/'results-partial.json',result)
    print(probe.canonical({'status':result['status'],'completed':result['completed_windows'],'summary':totals,'audit':result['audit']}))
    return result


def _ct_players(requests,window,tick):
    # Side is constant inside each registered round; latest same-round new-arm
    # public roster supplies identity, not its eventual camera choice.
    candidates=[r for r in requests if r['window']==window and r['arm']=='jev_task' and r['tick']<=tick]
    if not candidates:
        return set()
    return {p['id'] for p in candidates[-1]['state']['world']['players'] if p['team']=='CT'}


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);args=p.parse_args();analyze(args.out)
