"""Camera-task viewing does not expose future explanations or break controls."""
import copy
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]

def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result

builder = module('camera_task_review', ROOT/'player/build_camera_task_review_v1.py')
fixtures = module('delay_review_fixture_camera', ROOT/'tests/test_delay_review.py')
payloads = fixtures.payloads


def task_payloads(payloads):
    study, world = copy.deepcopy(payloads)
    old = study['tracks']; results = study['results']['tracks']
    names = ['control','wait','defense','multiline','combined','causal']
    study['tracks'] = {key: old[original] for key, original in zip(names, old)}
    study['results']['tracks'] = {key: results[original] for key, original in zip(names, results)}
    task = {'max_support_tick':100,'task':{'kind':'defense','participants':['Bob'],'status':'active','reason':'reason now', 'evidence':[{'tick':99,'kind':'utility','actor':'Bob'}]},'transition':{'kind':'enter','reason':'show defense'},'alternatives':[{'kind':'engagement','participants':['Alice']}]}
    for key in names:
        study['tracks'][key]['rows'][0]['camera_task'] = copy.deepcopy(task)
    study['tracks']['combined']['rows'][0]['camera_task']['max_support_tick'] = 150
    study['tracks']['combined']['rows'][0]['camera_task']['transition']['reason'] = 'FUTURE_CAMERA_SECRET'
    world['directorTracks'] = copy.deepcopy(study['tracks'])
    return study, world


def test_control_without_baseline_preserves_tracks_and_default(payloads):
    source = task_payloads(payloads)
    before = copy.deepcopy(source)
    study, world, _ = builder.prepare_study(*source)
    assert set(study['tracks']) == set(source[0]['tracks']) == set(world['directorTracks'])
    rendered = builder.render_review(study, builder.base.blind_mapping(study))
    assert '<option value="control" selected>' in rendered
    assert "track='control'" in rendered
    assert 'director-player.html?embed=1&track=control' in rendered
    assert source == before
    assert 'FUTURE_CAMERA_SECRET' not in rendered
    assert '补充防守方的信息' in rendered
    assert 'FUTURE_KILLER_SECRET' not in rendered
    assert all('camera_task' not in row for track in world['directorTracks'].values() for row in track['rows'])
    assert fixtures.embedded_data(rendered)['meta']['default_track'] == 'control'


def test_future_and_unknown_evidence_fail_closed():
    assert builder.visible_task({'max_support_tick':101,'reason':'secret'},100)['status']=='future_or_unverified'
    assert builder.visible_task({'reason':'secret'},100)['status']=='future_or_unverified'
    assert builder.visible_task(None,100)['status']=='unavailable'
    assert builder.visible_task({'max_support_tick':100,'reason':'known','evidence':[{'tick':101,'text':'future'}]},100)['status']=='future_or_unverified'


@pytest.mark.parametrize('blind',[False,True])
def test_task_ui_reasons_and_anonymity_use_real_js(blind):
    node = shutil.which('node')
    if not node: pytest.skip('Node required')
    script = builder.TASK_SCRIPT
    # Exercise the task controller itself with both safe and hidden explanations.
    script = script[:script.index("$('controlVersion').onclick")]
    tasks = {'wait':{'100':{'status':'visible','goal':'等待接触','reason':'可用事实','decision_tick':100,'evidence_max_tick':100,'sacrifice':['副线']},'132':{'status':'future_or_unverified','decision_tick':132}}}
    program = "const nodes={};const $=id=>nodes[id]??(nodes[id]={style:{},textContent:'',hidden:false});const track='wait',BLIND=BLIND_VALUE,TASKS=TASKS_VALUE;" + script + "paintCameraTask({tick:100});const first=JSON.parse(JSON.stringify(nodes));paintCameraTask({tick:132});process.stdout.write(JSON.stringify({first,last:nodes}));"
    program = program.replace('BLIND_VALUE',str(blind).lower()).replace('TASKS_VALUE',json.dumps(tasks,ensure_ascii=False))
    result=json.loads(subprocess.run([node,'-e',program],check=True,capture_output=True,text=True).stdout)
    if blind:
        assert result['first']['cameraTask']['hidden'] is True
        assert 'taskGoal' not in result['first']
    else:
        assert result['first']['taskGoal']['textContent']=='等待接触'
        assert result['first']['taskReason']['textContent']=='可用事实'
        assert result['last']['taskReason']['textContent']==''
        assert '未来信息' in result['last']['taskGoal']['textContent']


def test_wrapper_restore_when_build_fails(tmp_path,monkeypatch):
    original_prepare, original_render = builder.base.prepare_study,builder.base.render_review
    def failure(*args):
        assert builder.base.prepare_study is builder.prepare_study
        assert builder.base.render_review is builder.render_review
        raise ValueError('fail')
    monkeypatch.setattr(builder.base,'build',failure)
    with pytest.raises(ValueError,match='fail'):
        builder.build(tmp_path/'study',tmp_path/'world',tmp_path/'out')
    assert builder.base.prepare_study is original_prepare
    assert builder.base.render_review is original_render


def test_new_hub_requires_real_reviews(tmp_path):
    with pytest.raises(ValueError,match='Missing'):
        builder.build_hub(tmp_path/'hub',[{'review':str(tmp_path/'missing'),'label':'MOUZ'}])
    review=tmp_path/'review';review.mkdir()
    (review/'director.html').write_text('ok');(review/'review-receipt.json').write_text('{}')
    hub=builder.build_hub(tmp_path/'hub',[{'review':str(review),'label':'MOUZ <safe>'}])
    assert '../review/director.html?blind=1' in hub.read_text()
    assert 'MOUZ &lt;safe&gt;' in hub.read_text()
    with pytest.raises(ValueError,match='fresh'):
        builder.build_hub(tmp_path/'hub',[])


def test_real_track_names_control_default_and_anonymous_controls(payloads):
    source=task_payloads(payloads)
    keys=['control_h5','wait_h5','defense_h5','multiline_h5','combined_h5','control_h0']
    source[0]['tracks']=dict(zip(keys,source[0]['tracks'].values()))
    source[0]['results']['tracks']=dict(zip(keys,source[0]['results']['tracks'].values()))
    source[1]['directorTracks']=copy.deepcopy(source[0]['tracks'])
    study,world,_=builder.prepare_study(*source)
    rendered=builder.render_review(study,builder.base.blind_mapping(study))
    assert '<option value="control_h5" selected>' in rendered
    assert "CONTROL=\"control_h5\"" in rendered
    assert set(fixtures.embedded_data(rendered)['tracks']) == set(keys)
    node=shutil.which('node')
    if not node: pytest.skip('Node required')
    blind_fixtures=module('camera_markup_nodes',ROOT/'tests/test_delay_review_blind_v2.py')
    markup=blind_fixtures.MarkupNodes();markup.feed(rendered)
    # Run real anonymity selectors against the page's actual markup hierarchy.
    anonymize=builder.TASK_SCRIPT[builder.TASK_SCRIPT.index('if(BLIND){\n'):]
    program=r'''
const nodes=DATA;
for(const n of nodes){n.hidden=false;n.style={};n.setAttribute=(k,v)=>n[k]=v;n.closest=(tag)=>{let p=n;while(p){if(p.tag===tag)return p;p=nodes[p.parent];}return null;};}
const $=id=>nodes.find(n=>n.id===id),BLIND=true;
const document={body:{dataset:{}},querySelectorAll:s=>nodes.filter(n=>s.startsWith('#')?n.id===s.slice(1):n.className.split(' ').includes(s.slice(1))),querySelector:s=>nodes.find(n=>n.tag===s)};
SCRIPT
const hidden=n=>n.hidden||(n.parent!==null&&hidden(nodes[n.parent]));
process.stdout.write(JSON.stringify({hidden:['taskGoal','resultMiss','resultKind','changes','decision','versionLinks'].map(id=>hidden($(id))),visible:['play','timeline','policy','controlVersion','target','clock'].map(id=>!hidden($(id)))}));
'''.replace('DATA',json.dumps(markup.nodes)).replace('SCRIPT',anonymize)
    result=json.loads(subprocess.run([node,'-e',program],capture_output=True,text=True,check=True).stdout)
    assert result['hidden']==[True]*6
    assert result['visible']==[True]*6


def test_false_maximum_and_nested_viewer_payload_do_not_leak(payloads):
    study,world = task_payloads(payloads)
    contaminated = study['tracks']['wait']['rows'][0]
    contaminated['camera_task']['task']['evidence'][0].update(tick=151, text='FORGED_MAX_FUTURE_SECRET')
    contaminated['camera_task']['transition']['reason']='FUTURE_REASON_FORGED_SECRET'
    study['tracks']['defense']['rows'][0]['meta'] = {'camera_task':{'max_support_tick':151,'reason':'NESTED_FUTURE_SECRET'}}
    del study['tracks']['defense']['rows'][0]['camera_task']
    study['meta']['camera_task'] = {'reason':'META_FUTURE_SECRET'}
    world['directorTracks'] = copy.deepcopy(study['tracks'])
    world['meta']['camera_task'] = {'reason':'META_FUTURE_SECRET'}
    page,child,_ = builder.prepare_study(study,world)
    rendered = builder.render_review(page,builder.base.blind_mapping(page))
    for secret in ('FORGED_MAX_FUTURE_SECRET','FUTURE_REASON_FORGED_SECRET','NESTED_FUTURE_SECRET','META_FUTURE_SECRET'):
        assert secret not in rendered
        assert secret not in json.dumps(child)
    embedded = fixtures.embedded_data(rendered)
    assert 'camera_task' not in json.dumps(embedded)
    assert builder.visible_task(contaminated['camera_task'],100)['status']=='future_or_unverified'
    assert builder.visible_task({'max_support_tick':100,'alternatives':[{'max_support_tick':151,'reason':'secret'}]},100)['status']=='future_or_unverified'
