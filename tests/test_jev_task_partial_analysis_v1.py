"""No interrupted clip may become a shortened, successful experiment."""
import importlib.util
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('jev_partial_completeness_test',ROOT/'tools/visual-eval/analyze_jev_camera_task_probe_v1.py')
m=importlib.util.module_from_spec(spec);sys.modules[spec.name]=m;spec.loader.exec_module(m)


def complete():
    manifest={'windows':[{'id':'clip','clock':[100,132,228],'refresh_ticks':[100]}]}
    decisions=[{'window':'clip','arm':a,'tick':t} for a in m.probe.ARMS for t in (100,132,228)]
    requests=[{'window':'clip','arm':a,'tick':100,'request_id':i+1} for i,a in enumerate(('jev_old_clean','jev_task'))]
    responses=[{'request_id':i,'status':'success'} for i in (1,2)]
    return manifest,decisions,requests,responses


def test_complete_clip_selected_without_labels():
    good,bad=m.select_complete(*complete())
    assert len(good)==1 and not bad


def test_missing_endpoint_is_not_accepted_as_shortened_clip():
    manifest,decisions,requests,responses=complete()
    decisions=decisions[:-1]
    good,bad=m.select_complete(manifest,decisions,requests,responses)
    assert not good and bad[0]['reason']=='incomplete_execution_after_stop'


def test_failed_request_not_model_success():
    manifest,decisions,requests,responses=complete();responses[-1]['status']='failed'
    assert not m.select_complete(manifest,decisions,requests,responses)[0]


def test_extra_or_missing_refresh_request_excludes_clip():
    manifest,decisions,requests,responses=complete();requests[-1]['tick']=132
    assert not m.select_complete(manifest,decisions,requests,responses)[0]


def test_unrun_window_separately_identified():
    manifest,decisions,requests,responses=complete()
    manifest['windows'].append({'id':'later','clock':[300,400],'refresh_ticks':[300]})
    good,bad=m.select_complete(manifest,decisions,requests,responses)
    assert len(good)==1 and bad[0]['reason']=='not_run_after_stop'
