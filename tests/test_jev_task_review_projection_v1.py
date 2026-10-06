"""Do not show local execution holds as invented model abstentions."""
import importlib.util
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('jev_review_projection_test',ROOT/'player/build_jev_camera_task_review_v1.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


def row(**kwargs):
    return {'window':'clip','arm':'jev_task','tick':100,'action':'KEEP','target_player_id':'p',
            'guard_reason':'model_abstained','inference':False,'request_id':None,**kwargs}


def test_no_call_carry_forward_is_not_model_abstention():
    view=m.view_row(row())
    assert '弃权' not in view['guard_text'] and '未调用Jev' in view['stage']
    assert view['inference'] is False


def test_real_abstention_remains_visible():
    view=m.view_row(row(inference=True,request_id=2))
    assert '弃权' in view['guard_text'] and '调用记录' in view['stage']


def test_rule_computation_is_not_labeled_model_carry_forward():
    view=m.view_row(row(arm='rule',guard_reason='same_player_task'))
    assert '规则计算记录' in view['stage']
