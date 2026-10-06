import pytest
from tools.judge.support_process import audit_flash_handoff


def rows(*choices):
    return [{'tick':tick,'round':1,'target_player_id':target}for tick,target in choices]


def audit(r,**kw):
    return audit_flash_handoff(r,flash_tick=160,death_tick=350,helper='H',executor='K',raw_assistedflash=True,**kw)


def test_matching_family_preserves_preparation_throw_execution_and_grid_lag():
    result=audit(rows((32,'H'),(128,'H'),(160,'H'),(192,'K'),(320,'K'),(350,'D')))
    assert result['matched']is True
    assert result['helper_prepare_ticks']==128
    assert result['handoff_grid_lag_seconds']==.5
    assert result['executor_expression_ticks']==158
    assert result['human_quality_verified']is False
    assert 'scope' not in result  # must not overwrite the experiment's scope key


@pytest.mark.parametrize('r',[
    rows((32,'H'),(128,'V'),(160,'V'),(192,'K'),(320,'K')),
    rows((32,'H'),(128,'H'),(160,'H'),(192,'V'),(320,'K')),
    rows((32,'H'),(128,'H'),(160,'H'),(192,'K'),(224,'V'),(320,'K')),
])
def test_later_killer_selection_does_not_repair_missing_story_phase(r):
    assert audit(r)['matched']is False


def test_damage_assist_plus_flash_does_not_establish_actual_flash_relationship():
    result=audit_flash_handoff(rows((32,'H'),(160,'H'),(192,'K'),(320,'K')),
        flash_tick=160,death_tick=350,helper='H',executor='K',raw_assistedflash=False)
    assert result['matched']is None and result['raw_relation_verified']is False


def test_missing_context_and_cross_round_are_unknown_not_success():
    assert audit(rows((192,'K'),(320,'K')))['matched']is None
    r=rows((32,'H'),(160,'H'),(192,'K'),(320,'K'));r[-1]['round']=2
    assert audit(r)['matched']is None


@pytest.mark.parametrize('bad',[[],rows((192,'K'),(160,'H')),rows((32,'H'),(32,'K'))])
def test_invalid_timeline_is_rejected(bad):
    with pytest.raises(ValueError):audit(bad)
