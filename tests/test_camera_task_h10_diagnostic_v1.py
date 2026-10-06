"""H10 diagnoses original history; case slicing never starts a new planner."""
import importlib.util
from pathlib import Path
import sys
import pytest

spec=importlib.util.spec_from_file_location('camera_task_h10_diagnostic_v1',Path(__file__).parents[1]/'tools/visual-eval/run_camera_task_h10_diagnostic_v1.py')
module=importlib.util.module_from_spec(spec);sys.modules[spec.name]=module;spec.loader.exec_module(module)
from agentob.engines.delayed_director import PlanningFrame


def test_clipped_path_keeps_camera_entered_before_case_and_merges_keeps():
    rows=[{'tick':10,'target_player_id':'A'},{'tick':20,'target_player_id':'A'},{'tick':30,'target_player_id':'B'},{'tick':40,'target_player_id':'B'}]
    assert module.clipped_path(rows,15,35)==[{'start_tick':15,'end_tick':30,'player':'A'},{'start_tick':30,'end_tick':35,'player':'B'}]


def test_context_cannot_drop_initial_history_or_duplicate_clock():
    frame=PlanningFrame(100,1,('A',),'A',('A',))
    record={'tick':100,'round_id':1,'players':[{'player_id':'A','team':'CT','alive':True,'x':0,'y':0,'z':0}]}
    assert module.contexts_from_records([record],[frame])[100].tick==100
    with pytest.raises(ValueError,match='initial'):module.contexts_from_records([],[frame])
    with pytest.raises(ValueError,match='Duplicate'):module.contexts_from_records([record,record],[frame])


def test_horizon_deltas_keep_new_miss_and_less_cutting_separate():
    control={k:0 for k in ['miss','full_action_hold','switches','ordinary_short_shots','emergency_short_shots','action_covered_ticks']}
    candidate={**control,'miss':1,'full_action_hold':2,'switches':-1}
    delta=module.metric_delta(candidate,control)
    assert delta['miss']==1 and delta['full_action_hold']==2 and delta['switches']==-1
