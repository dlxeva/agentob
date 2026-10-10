#!/usr/bin/env python3
"""Independently reconstruct actual half-open exposures and action coverage."""
import argparse
from collections import Counter
import json
from pathlib import Path


def read_rows(path):
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def audit(out):
    out = Path(out)
    evaluated = json.loads((out/'evaluation-events.json').read_text())
    checks, task_checks = 0, 0
    all_tasks, differences = {}, {}
    control = read_rows(out/'decisions_control.jsonl')
    for key, events in evaluated.items():
        rows = read_rows(out/f'decisions_{key}.jsonl')
        if [r['tick'] for r in rows] != [r['tick'] for r in control]: raise ValueError('grid')
        differences[key] = sum(a['target_player_id']!=b['target_player_id'] for a,b in zip(rows,control))
        segments = [(r['tick'], rows[i+1]['tick'], r['target_player_id']) for i,r in enumerate(rows[:-1])]
        for event in events.values():
            a,b = max(event['event_start_tick'], rows[0]['tick']),event['peak_tick']
            party = {event['killer'],event['victim']}
            covered = sum(max(0,min(b,hi)-max(a,lo)) for lo,hi,p in segments if p in party)
            if covered != event['participant_ticks_during_action']: raise ValueError('action coverage mismatch')
            if bool(b>a and covered==b-a) != event['participant_held_entire_action']: raise ValueError('full hold mismatch')
            checks += 1
        tasks = {}
        for row in rows:
            audit_row = row.get('meta',{}).get('process_task',{})
            if audit_row.get('max_support_tick',row['tick'])>row['tick']: raise ValueError('future support')
            task = audit_row.get('task')
            if not task: continue
            end = min(row['tick'],task['expires_tick'])
            if task.get('completed_tick') is not None: end=min(end,task['completed_tick'])
            entered=task['entered_tick']
            covered=sum(max(0,min(end,hi)-max(entered,lo)) for lo,hi,p in segments if p==task['target'])
            if covered != task['shown_ticks']: raise ValueError(f'task exposure mismatch {task["id"]}: {covered}/{task["shown_ticks"]}')
            tasks[task['id']] = task
            task_checks += 1
        all_tasks[key]={'unique_tasks':len(tasks),'latest_status':dict(Counter(t['status'] for t in tasks.values())),
                        'kinds':dict(Counter(t['kind'] for t in tasks.values()))}
    result={'action_coverage_checks':checks,'task_exposure_checks':task_checks,'violations':0,
            'different_targets_vs_control':differences,'task_counts':all_tasks,
            'boundary':'identities and actual simulated 2D exposures; no human quality or visibility validation'}
    (out/'independent-audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    return result


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('out',type=Path);args=p.parse_args()
    print(json.dumps(audit(args.out),ensure_ascii=False))
