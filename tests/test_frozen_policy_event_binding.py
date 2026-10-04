"""Event/POV ownership and guard semantics for the repaired research engine."""
import copy
import json
from pathlib import Path

import pytest

from agentob.candidates import GeneratedCandidate, PovOption
from agentob.engines.frozen_value import FrozenValueEngine
from agentob.engines.rule_baseline import RuleBaselineEngine, _Choice
from agentob.models import GameState, Story


def setup_engine(monkeypatch, *, base=None, events=None, tick=100, players=('P6', 'P1')):
    import agentob.engines.rule_baseline as rule
    raw = json.loads((Path(__file__).parent/'fixtures/du-08_switch_cost.json').read_text())
    raw.pop('expected')
    s = GameState.model_validate(raw)
    s.tick, s.t_sec, s.round = tick, tick/64, 1
    s.meta = {}
    s.tags = []
    s.current_pov = 'P1'
    s.story = Story(story_id='cam:P1', started_tick=0, protagonist='P1')
    base = base or _Choice('P1', .7, ['EARLY_ROUND_T_BIAS'], 'early_round', False, False)
    monkeypatch.setattr(rule, 'generate_candidates', lambda state: events or [])
    monkeypatch.setattr(RuleBaselineEngine, '_choose', lambda engine, state, generated: copy.deepcopy(base))
    record = {'tick':tick, 'status':'ok', 'menu_known':True,
              'menus':{k:list(players) for k in ('pid','contact','engine')},
              'ranking':[{'player':p,'score':-1000-i,'rank':i+1} for i,p in enumerate(players)]}
    return s, base, FrozenValueEngine({tick:record}, arm='frozen_menu_guarded')


def candidate(**overrides):
    data = dict(type='initiative', player_id='P6', participants=['P6'], area=None,
                evidence=['causal_event'], valid_from_tick=0, valid_until_tick=500,
                score=.68, decision_unit='initiative', priority='P1')
    data.update(overrides)
    return GeneratedCandidate(**data)


@pytest.mark.parametrize('unit', ['global_clutch','defuse','plant','engagement_lock','local_anchor','approaching_contact'])
@pytest.mark.parametrize('clear', [False, True])
def test_p0_choice_retained_whole_for_unrelated_ranked_player(monkeypatch, unit, clear):
    base = _Choice('P1', .88, [unit.upper()], unit, clear, True)
    s, base, engine = setup_engine(monkeypatch, base=base, events=[candidate()])
    result = engine.decide(s)
    t = result.meta['frozen_value']
    assert t['p0_protected'] and t['proposal_target']=='P6'
    assert t['applied_choice']==dict(target=base.player_id, score=base.score, unit=base.unit,
                                     p0=base.p0, clear_p0=base.clear_p0,
                                     contact_override=False, reasons=base.reasons)
    assert not t['replacement_applied'] and not t['learned_deviates_from_original_p0_target']
    assert result.target_player_id=='P1'


@pytest.mark.parametrize('flag', ['clear_p0','contact_override'])
def test_inconsistent_nonp0_bypass_flag_still_protected(monkeypatch, flag):
    base = _Choice('P1', .88, ['TEST'], 'initiative', False, False)
    setattr(base, flag, True)
    s, _, engine = setup_engine(monkeypatch, base=base, events=[candidate()])
    t = engine.decide(s).meta['frozen_value']
    assert t['p0_protected'] and not t['replacement_applied']
    assert t['applied_choice'][flag] is True


def test_supported_primary_uses_its_event_score_unit_and_reasons(monkeypatch):
    s, _, engine = setup_engine(monkeypatch, events=[candidate(extra={'reason_codes':['INITIATIVE','MID_ROUND']})], tick=400)
    result = engine.decide(s)
    t = result.meta['frozen_value']
    assert result.action=='SWITCH' and result.target_player_id=='P6'
    assert t['applied_choice']==dict(target='P6',score=.68,unit='initiative',p0=False,
                                    clear_p0=False,contact_override=False,
                                    reasons=['INITIATIVE','MID_ROUND','FROZEN_VALUE_TARGET'])
    assert 'EARLY_ROUND_T_BIAS' not in result.reason_codes
    assert t['ordinary_event_binding']['score_source']=='event_primary_score'
    assert result.story_id=='cam:P6'
    assert result.meta['story']['started_tick']==400
    assert s.story.protagonist=='P1'


def test_alternate_uses_own_expression_and_cannot_borrow_primary_margin(monkeypatch):
    event = candidate(player_id='P2', score=.99, participants=['P2','P6'],
                      pov_options=[PovOption('P6', .2, {}, ['own_expression'])])
    s, _, engine = setup_engine(monkeypatch, events=[event])
    result = engine.decide(s)
    t = result.meta['frozen_value']
    assert t['applied_heuristic_choice_score']==.2
    assert t['ordinary_event_binding']['score_source']=='target_pov_expression'
    assert t['ordinary_event_binding']['evidence']==['own_expression']
    assert result.action=='KEEP' and result.target_player_id=='P1'
    assert 'MIN_DWELL' in result.reason_codes
    assert not result.meta['editorial']['soft_overridden']
    assert result.story_id=='cam:P1' and result.meta['story']['started_tick']==0


@pytest.mark.parametrize('overrides', [
    {'player_id':'P2','participants':['P6']},
    {'priority':''}, {'priority':'P2'}, {'priority':'P0'},
    {'decision_unit':''}, {'decision_unit':'site_pressure'},
    {'clear_p0':True}, {'valid_from_tick':101}, {'valid_until_tick':99},
    {'score':float('nan')}, {'score':float('inf')}, {'score':-1}, {'score':2},
])
def test_unsupported_or_invalid_event_cannot_enable_model_replacement(monkeypatch, overrides):
    s, _, engine = setup_engine(monkeypatch, events=[candidate(**overrides)])
    t = engine.decide(s).meta['frozen_value']
    assert not t['replacement_applied']
    assert t['learned_selected']=='P1'  # skip unsupported top and confirm Rule
    assert t['rejected_unsupported_ordinary_players']==['P6']


def test_no_supported_ranked_target_falls_back_to_rule(monkeypatch):
    s, _, engine = setup_engine(monkeypatch, events=[], players=('P6',))
    t = engine.decide(s).meta['frozen_value']
    assert t['proposal_target']=='P6' and t['learned_selected'] is None
    assert t['replacement_block_reason']=='no_supported_ordinary_event'
    assert t['fallback_reason'] is None  # menu/ranking existed; separate semantic block
    assert t['applied_choice']['target']=='P1'


def test_same_target_preserves_original_choice_even_with_other_event_score(monkeypatch):
    s, base, engine = setup_engine(monkeypatch, events=[candidate(player_id='P1',score=.99)],players=('P1','P6'))
    result=engine.decide(s)
    t=result.meta['frozen_value']
    assert t['applied_choice']['score']==base.score
    assert t['applied_choice']['unit']==base.unit
    assert t['ordinary_event_binding'] is None and not t['replacement_applied']


def test_p0_invalid_target_can_be_overruled_only_by_hard_guard(monkeypatch):
    base = _Choice('absent', .88, ['GLOBAL_CLUTCH'], 'global_clutch', True, True)
    s, _, engine = setup_engine(monkeypatch,base=base,events=[candidate()])
    result=engine.decide(s);t=result.meta['frozen_value']
    assert t['applied_choice']['target']=='absent' and not t['replacement_applied']
    assert result.target_player_id=='P1' and result.action=='KEEP'
    assert t['final_deviates_from_original_p0_target']
    assert t['final_p0_deviation_guard_reasons']==['INVALID_TARGET']
    assert result.story_id=='cam:P1'


def test_time_travel_keeps_current_story_even_when_p0_proposes_other_player(monkeypatch):
    base = _Choice('P6', .88, ['GLOBAL_CLUTCH'], 'global_clutch', True, True)
    s, _, engine = setup_engine(monkeypatch,base=base)
    engine._hist.last_tick=200
    result=engine.decide(s)
    assert result.action=='KEEP' and result.target_player_id=='P1'
    assert result.reason_codes==['TIME_TRAVEL']
    assert result.story_id=='cam:P1' and result.meta['story']['pov']=='P1'


def test_dead_ranked_target_is_filtered_before_event_binding(monkeypatch):
    s, _, engine = setup_engine(monkeypatch,events=[candidate()])
    s.player_by_id('P6').alive=False
    t=engine.decide(s).meta['frozen_value']
    assert t['rejected_nonlive_ranked_players']==['P6'] and not t['replacement_applied']


def test_supported_binding_selection_deterministic_when_candidates_reordered(monkeypatch):
    first=candidate(type='initiative_a',score=.65)
    second=candidate(type='initiative_b',score=.72)
    s, _, engine=setup_engine(monkeypatch,events=[first,second],tick=400)
    a=engine.decide(s).meta['frozen_value']['ordinary_event_binding']
    s, _, engine=setup_engine(monkeypatch,events=[second,first],tick=400)
    b=engine.decide(s).meta['frozen_value']['ordinary_event_binding']
    assert a==b and a['score']==.72


def test_nan_alternate_expression_rejected(monkeypatch):
    event=candidate(player_id='P2',pov_options=[PovOption('P6',float('nan'),{})])
    s, _, engine=setup_engine(monkeypatch,events=[event])
    t=engine.decide(s).meta['frozen_value']
    assert not t['replacement_applied']


def test_ordinary_replacement_cannot_bypass_ping_pong(monkeypatch):
    s, _, engine=setup_engine(monkeypatch,events=[candidate(score=.99)],tick=400)
    engine._hist.recent_povs=[(350,'P6'),(390,'P1')]
    result=engine.decide(s)
    assert result.action=='KEEP' and result.target_player_id=='P1'
    assert 'PING_PONG' in result.reason_codes
    assert not result.meta['editorial']['soft_overridden']


def test_future_rankings_and_posthoc_labels_ignored_by_repaired_policy(monkeypatch):
    s, _, engine=setup_engine(monkeypatch,events=[candidate()],tick=400)
    other=copy.deepcopy(engine.rankings)
    other[400]['posthoc_labels']={'future_death':999}
    other[500]={'ranking':[{'player':'P10','score':1e9,'rank':1}]}
    result=engine.decide(s)
    second=FrozenValueEngine(other,arm='frozen_menu_guarded').decide(s)
    assert result.model_dump()==second.model_dump()


def test_p0_same_ranked_target_is_not_rebound_to_ordinary_event(monkeypatch):
    base=_Choice('P1',.88,['DEFUSE'],'defuse',True,True)
    s, _, engine=setup_engine(monkeypatch,base=base,events=[candidate(player_id='P1',score=.2)],players=('P1',))
    t=engine.decide(s).meta['frozen_value']
    assert t['p0_protected'] and t['ordinary_event_binding'] is None
    assert t['applied_choice']['score']==.88 and t['applied_choice']['unit']=='defuse'


def test_same_camera_story_at_tick_zero_keeps_start_in_replay_memory(monkeypatch):
    from agentob.r1_compare import _ArmMemory, _advance
    s, _, engine=setup_engine(monkeypatch,events=[],players=('P1',))
    memory=_ArmMemory(pov='P1',story=s.story.model_copy(deep=True))
    result=engine.decide(s)
    assert result.meta['story']['committed'] is False
    _advance(memory,result)
    assert memory.story.started_tick==0 and memory.story.protagonist=='P1'
