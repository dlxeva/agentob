import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT=Path(__file__).resolve().parents[1]
SPEC=importlib.util.spec_from_file_location('context_reference_test',ROOT/'tools/visual-eval/annotate_case_context.py')
m=importlib.util.module_from_spec(SPEC);sys.modules[SPEC.name]=m;SPEC.loader.exec_module(m)


def fixture():
    world={'players':[{'name':'A'},{'name':'B'}],'weapons':['AWP','AK-47'],
           'frames':[[1,[t,x,0,100,1,0,0,1,600,0,100,1,0,1,0]]for t,x in [(80,0),(100,0),(120,600),(160,900),(180,900)]],
           'grenades':{'throws':[{'tick':123,'round':1,'owner':'A','kind':'flash','entity':9}],
                       'freeze':{},'c4_events':[]}}
    src={'path':'comparison-world.json','bytes':1,'sha256':'world'}
    cache={'world':world,'sources':[src],'bounds':{1:(0,200)},
           'comparison':{'tracks':{'rule':{'rows':[{'round':1,'tick':80,'target_player_id':'A'}]}}}}
    card={'case_id':'C1','independent_story_id':'S1','seed_case_aliases':[],
          'provenance':{'window_start_tick':100,'window_end_tick':185,'context_start_tick':80,'round':1,'tick_rate':10,'match':'test','playback_url':'local'},
          'evidence':{'verified_actual_camera_segments':{'rule':[{'start_tick':100,'end_tick':185,'original_start_tick':80,'original_end_tick':185,'target_player_id':'A'}]}}}
    events=[{'event_name':'weapon_fire','tick':103,'round':None,'user_name':'A','weapon':'weapon_flashbang'},
            {'event_name':'weapon_fire','tick':110,'round':None,'user_name':'A','weapon':'weapon_awp'},
            {'event_name':'player_death','tick':175,'round':None,'attacker_name':'A','user_name':'B','weapon':'awp'},
            {'event_name':'round_end','tick':184,'winner':'CT'}]
    return cache,card,events,{'path':'events.parquet','bytes':1,'sha256':'raw'}


def test_compound_fact_permissions_use_maximum_support_not_start():
    unit=m.fact('movement',160,[],{}, {},start_tick=80)
    assert m.permissions(unit,100,200,10)=={'h0':False,'h5':False,'h10':True,'h30':True}
    assert not m.permissions(m.fact('outside_round',201,[],{},{}),100,200,10)['h30']


def test_nullable_round_events_retained_and_future_path_never_h0():
    cache,card,events,src=fixture();r=m.annotate(card,cache,events,src)
    death=next(u for u in r['source_information_units']if u['kind']=='player_death')
    assert death['players']==['A','B'] and death['permissions']['h0']is False
    paths=[p for p in r['path_families']if p['family']=='participant_process']
    assert paths[0]['minimum_permission']=='h10'
    assert r['human_quality_annotation']is None and r['is_gold_standard']is False
    assert not r['completion']['visual_quality_review']


def test_event_other_round_or_overlapping_bounds_rejected():
    cache,card,events,src=fixture();cache['bounds'][2]=(170,300)
    with pytest.raises(ValueError,match='outside the case source round'):m.annotate(card,cache,events,src)


def test_raw_utility_fire_and_projectile_sample_keep_different_anchors():
    cache,card,events,src=fixture();r=m.annotate(card,cache,events,src)
    fire=next(u for u in r['source_information_units']if u['kind']=='weapon_fire'and u['payload']['weapon']=='weapon_flashbang')
    thrown=next(u for u in r['source_information_units']if u['kind']=='utility_first_projectile_sample')
    assert(fire['max_support_tick'],thrown['max_support_tick'])==(103,123)
    assert fire['source']['sha256']=='raw'and thrown['source']['sha256']=='world'


def test_four_gap_clues_explicitly_do_not_certify_intent_and_absence_requires_end():
    cache,card,events,src=fixture();clues=m.four_gap_clues(cache,card,events,cache['sources'][0],src)
    assert all(clues[k]for k in('BREAK','RESET','SPACE','SAVE'))
    assert clues['SPACE'][0]['max_support_tick']==185
    assert clues['SPACE'][0]['payload']['end_position_sample_tick']==180
    for rows in clues.values():
        assert all(u['quality_judgment']is None and u['payload']['meaning_limit']for u in rows)


def test_no_matching_save_remains_gap_and_source_unknown_not_zero_quality():
    cache,card,events,src=fixture();events=events[:-1];r=m.annotate(card,cache,events,src)
    assert r['four_category_gaps']['SAVE']=={'status':'no_matching_source_clue_in_this_window','unit_ids':[],'actual_category_membership':None}
    assert r['user_evidence']['verbatim_and_source']==[]


def test_user_source_quotes_preserved_and_proxy_card_not_misattributed(tmp_path,monkeypatch):
    journal=tmp_path/'journal.md';journal.write_text('## R1 · 用户原话\nUser: “太快了”\n\n## R2 · 用户原话\nUser: “等得久”\n')
    monkeypatch.setattr(m,'USER_JOURNAL',journal)
    c={'seed_case_aliases':[{'case_id':'READ-R1'}]};got=m.user_evidence(c)
    assert got['verbatim_and_source'][0]['verbatim']=='“太快了”'
    assert got['verbatim_and_source'][0]['line_start']==2
    assert m.user_evidence({'seed_case_aliases':[{'case_id':'METRIC-R11'}]})['prior_user_journal']is None


def test_markdown_includes_real_fact_payload_and_is_unjudged():
    cache,card,events,src=fixture();r=m.annotate(card,cache,events,src);out=m.markdown(r)
    assert 'weapon_awp'in out and '实体9'in out and '接受状态未判'in out
    assert 'HP100'in out and '原镜头轨迹（不是合理答案）'in out


def test_write_protection_existing_external_and_symlink(tmp_path,monkeypatch):
    monkeypatch.setattr(m,'ROOT',tmp_path);allowed=tmp_path/'data/derived';allowed.mkdir(parents=True)
    book=allowed/'book';book.mkdir();external=tmp_path/'external'
    with pytest.raises(ValueError):m.safe_output(book,external)
    with pytest.raises(ValueError):m.safe_output(book,book)
    alias=allowed/'alias';alias.symlink_to(allowed,target_is_directory=True)
    with pytest.raises(ValueError,match='symlink'):m.safe_output(book,alias/'fresh')
    assert m.safe_output(book,allowed/'fresh')==allowed/'fresh'


def test_hash_drift_fails_closed(tmp_path):
    path=tmp_path/'source';path.write_text('before');fact=m.support.fingerprint(path);path.write_text('after')
    with pytest.raises(ValueError,match='drift'):m.support.checked(fact)
