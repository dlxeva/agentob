import importlib.util
import json
from pathlib import Path
import pytest

spec=importlib.util.spec_from_file_location('process_audit',Path(__file__).parents[1]/'tools/visual-eval/audit_process_task_study_v1.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)


def fixture(tmp_path):
    rows=[{'tick':0,'target_player_id':'A'},{'tick':64,'target_player_id':'B'},
          {'tick':128,'target_player_id':'B','meta':{'process_task':{'max_support_tick':128,'task':{
              'id':'r1-t1','kind':'defense_context','status':'showing','target':'B',
              'entered_tick':64,'expires_tick':192,'shown_ticks':64,'completed_tick':None}}}}]
    for key in ('baseline','control','combined'):
        (tmp_path/f'decisions_{key}.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
    event={'event_start_tick':32,'peak_tick':100,'killer':'B','victim':'C',
           'participant_ticks_during_action':36,'participant_held_entire_action':False}
    (tmp_path/'evaluation-events.json').write_text(json.dumps({key:{'event':event} for key in ('baseline','control','combined')}))
    return rows


def test_independent_half_open_exposure_and_action_coverage(tmp_path):
    fixture(tmp_path)
    result=module.audit(tmp_path)
    assert result['action_coverage_checks']==3
    assert result['task_exposure_checks']==3
    assert result['violations']==0


def test_audit_rejects_proposal_time_credited_as_actual_exposure(tmp_path):
    rows=fixture(tmp_path)
    rows[-1]['meta']['process_task']['task']['shown_ticks']=96
    (tmp_path/'decisions_combined.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
    with pytest.raises(ValueError,match='exposure mismatch'): module.audit(tmp_path)


def test_audit_rejects_future_evidence(tmp_path):
    rows=fixture(tmp_path)
    rows[-1]['meta']['process_task']['max_support_tick']=129
    (tmp_path/'decisions_combined.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rows))
    with pytest.raises(ValueError,match='future support'): module.audit(tmp_path)
