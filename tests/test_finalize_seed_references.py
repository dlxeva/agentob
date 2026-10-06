import copy
import importlib.util
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location('finalize_seed_test',ROOT/'tools/visual-eval/finalize_seed_references_v2.py')
m=importlib.util.module_from_spec(SPEC);sys.modules[SPEC.name]=m;SPEC.loader.exec_module(m)


def valid_card():
    src={'path':'source.json','sha256':'abc','bytes':3,'locator':'unit'}
    now={'tick':100,'players':[{'player':'A','alive':True}]}
    units=[{'kind':'publish_snapshot','unit_id':'C-P','players':['A'],'source':src,'max_support_tick':100,'permissions':{'h0':True},'payload':now}]
    acc=m.profiles('READ-R1',units,now,[src],src,[src],{})
    return {'acceptability':acc,'evidence':{'source_validation':{'input_hashes_verified':True,'raw_fact_rows_checked':True,'actual_logs_read':True},'source_fact_units':units},
            'causal_review':{'cutoff_tick':100},'quality_annotation_complete':False,'is_gold_standard':False,
            'presentation_review':{'normal_speed_watch':{'status':'not_performed'},
                                   'judgments':{d:m.judgment('unknown','specific missing visual observation',[src],missing=['no source showing visible process'])for d in m.DIMS}}}


def test_protocol_complete_is_separate_from_quality_gold():
    c=valid_card();result=m.validate_card(c)
    assert result['protocol_fields_complete']and not result['quality_annotation_complete']and not result['human_gold']


@pytest.mark.parametrize('field',m.ACCEPT_FIELDS)
def test_empty_acceptability_field_cannot_fake_completion(field):
    c=valid_card();c['acceptability'][field]=[]
    result=m.validate_card(c);assert not result['protocol_fields_complete']
    assert f'empty acceptability.{field}'in result['errors']


def test_missing_source_verification_flag_fails_closed():
    c=valid_card();del c['evidence']['source_validation']['raw_fact_rows_checked']
    assert 'source verification flags missing or false'in m.validate_card(c)['errors']


def test_future_fact_must_not_be_h0():
    c=valid_card();c['evidence']['source_fact_units'][0]['max_support_tick']=101
    assert 'future fact mislabeled causal H0'in m.validate_card(c)['errors']


def test_unknown_cannot_be_gold_or_claim_human_acceptance():
    c=valid_card();c['is_gold_standard']=True;c['presentation_review']['judgments']['readability']['human_acceptance']=True
    result=m.validate_card(c)
    assert not result['protocol_fields_complete']and 'unknown counted as completed gold'in result['errors']
    assert 'fake human dimension readability'in result['errors']


def test_unknown_timing_and_unknown_dimension_require_specific_missing_sources():
    c=valid_card();c['acceptability']['phase_windows_and_target_sets'][0]['time_unknown_reason']=None
    c['presentation_review']['judgments']['key_process']['not_judged']=[]
    got=m.validate_card(c)['errors']
    assert 'unknown phase timing lacks reason'in got and 'unknown dimension lacks missing facts key_process'in got


def test_required_units_paths_and_phases_need_evidence_and_relationship():
    c=valid_card();c['acceptability']['required_information_units'][0]['evidence_refs']=[]
    c['acceptability']['acceptable_path_families'][0]['phase_ids']=['nonexistent']
    got=m.validate_card(c)['errors']
    assert 'required information unit lacks source evidence'in got and 'path references absent phase'in got


def test_actual_segments_measure_full_shot_not_clipped_window():
    rows=[{'tick':64,'round':1,'target_player_id':'A','action':'SWITCH'}, {'tick':192,'round':1,'target_player_id':'B','action':'SWITCH'}]
    got=m.actual_segments(rows,160,220,1,300,64,{'path':'log','sha256':'a','bytes':1})
    assert got[0]['start_tick']==160 and got[0]['full_shot_dwell_seconds']==2
    assert got[0]['original_start_tick']==64


def test_half_second_death_boundary_is_not_automatically_ordinary_or_approved():
    shot={'target_player_id':'A','original_start_tick':100,'original_end_tick':132,'full_shot_dwell_seconds':0.5}
    death=[{'event_name':'player_death','user_name':'A','tick':132}]
    assert m.short_shots([shot],death,64)[0]['classification']=='death_boundary_unjudged'
    assert m.short_shots([shot],[],64)[0]['classification']=='ordinary_no_recorded_death_boundary'


def test_wait_has_competing_sources_but_no_maxhold_gold():
    src={'path':'raw','sha256':'raw','bytes':1}
    units=[{'kind':'weapon_fire','players':['XANTARES'],'source':src,'unit_id':'shot','max_support_tick':34301}]
    acc=m.profiles('WAIT-R5',units,{'tick':31872,'players':[]},[src],src,[src],{})
    assert acc['timing_tolerance_and_evidence']['max_hold_seconds']is None
    assert '38.5'in acc['clear_failure_boundaries'][0]['rule']
    assert any(p['family_id']=='evidence_led_competing_story'for p in acc['acceptable_path_families'])


def test_metric_old_fraction_is_explicitly_not_migrated():
    src={'path':'raw','sha256':'raw','bytes':1}
    units=[{'kind':'player_death','players':['malbsMd','Sonic'],'source':src,'unit_id':'death','max_support_tick':75451}]
    acc=m.profiles('METRIC-R11',units,{'tick':75000,'players':[]},[],src,[src],{})
    assert '旧51/131'in acc['clear_failure_boundaries'][0]['rule']
    assert '不能复制'in acc['clear_failure_boundaries'][0]['rule']


def test_hash_drift_and_external_existing_symlink_writes_rejected(tmp_path,monkeypatch):
    source=tmp_path/'source';source.write_text('before');f=m.support.fingerprint(source);source.write_text('after')
    with pytest.raises(ValueError,match='drift'):m.checked(f)
    monkeypatch.setattr(m,'ROOT',tmp_path);base=tmp_path/'data/derived/directing-standard-v1';base.mkdir(parents=True)
    with pytest.raises(ValueError):m.safe_out(tmp_path/'external')
    with pytest.raises(ValueError):m.safe_out(base)
    alias=base/'alias';alias.symlink_to(base,target_is_directory=True)
    with pytest.raises(ValueError,match='Symlink'):m.safe_out(alias/'new')
