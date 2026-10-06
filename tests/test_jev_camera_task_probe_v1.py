"""Research runner causal input/history tests; no remote calls or credentials."""
import importlib.util
from pathlib import Path
import sys

import pytest

from agentob.models import GameState, Player, EventRecord
from agentob.engines.jev_camera_task import TaskContractError

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('jev_task_probe_test', ROOT / 'tools/visual-eval/run_jev_camera_task_probe_v1.py')
probe = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = probe
spec.loader.exec_module(probe)


def world():
    return GameState(tick=300, t_sec=300/64, map='de_mirage', round=1,
                     players=[Player(id='ct', team='CT', x=0), Player(id='t', team='T', x=300)],
                     recent_events=[EventRecord(tick=280, type='weapon_fire', player_id='ct',
                                                extra={'weapon':'weapon_ak47', 'score':999, 'private_note':'ignore'})])


def memory():
    return {'pov':'ct', 'last_switch':250, 'history':[{'start_tick':250,'end_tick':300,'player_id':'ct'}], 'task':None}


def test_payload_whitelists_facts_and_removes_generated_scores():
    payload = probe.task_payload(world(), memory())
    assert payload['tasks']
    assert 'private_note' not in probe.canonical(payload)
    assert 'score' not in probe.canonical(payload)
    assert 'weapon_ak47' in probe.canonical(payload)


def test_same_task_identifier_survives_history_changes():
    first = probe.task_payload(world(), memory())
    other = memory(); other['history'] = []; other['last_switch'] = None
    second = probe.task_payload(world(), other)
    a = {(t['kind'],tuple(t['participants'])):t['task_id'] for t in first['tasks']}
    b = {(t['kind'],tuple(t['participants'])):t['task_id'] for t in second['tasks']}
    assert a.keys() & b.keys()
    assert all(a[k] == b[k] for k in a.keys() & b.keys())


def test_future_camera_history_rejected():
    m = memory(); m['history'][0]['end_tick'] = 301
    with pytest.raises(TaskContractError, match='future'):
        probe.task_payload(world(), m)


def test_future_events_not_transmitted():
    s = world(); s.recent_events.append(EventRecord(tick=301,type='player_death',player_id='t'))
    assert all(e['tick'] <= 300 for e in probe.observation(s)['events'])


def test_advance_tracks_executed_camera_and_forgets_old_task():
    m = memory(); m['task'] = {'task_id':'task_1'}
    probe.advance(m, {'target_player_id':'t'}, 400)
    assert m['pov'] == 't' and m['last_switch'] == 400 and m['task'] is None
    assert m['history'][-2]['end_tick'] == 400
    assert m['history'][-1] == {'start_tick':400,'end_tick':400,'player_id':'t'}


def test_seed_does_not_read_current_or_future_baseline_decisions():
    base=[{'tick':100,'round':1,'target_player_id':'ct'}, {'tick':200,'round':1,'target_player_id':'t'},
          {'tick':300,'round':1,'target_player_id':'future'}]
    m = probe.seed_memory(base,1,300)
    assert m['pov'] == 't' and m['last_switch'] == 200
    assert 'future' not in probe.canonical(m)


def test_refresh_schedule_shared_and_excludes_endpoint():
    source={'baseline':[{'tick':t,'round':1} for t in (100,132,164,200,228,260)]}
    ticks, refresh = probe.clock_for(source,1,100,260)
    assert ticks == [100,132,164,200,228,260]
    assert refresh == [100,228]
