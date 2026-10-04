import csv
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('continuous_cohort_test', ROOT / 'tools/visual-eval/run_continuous_cohort.py')
batch = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = batch
spec.loader.exec_module(batch)


def arm(predict, miss, held, switches, ping):
    return {'n_events': 2, 'state_counts': {'predict': predict, 'miss': miss},
            'peak_boundary_sensitivity': {'participant_one_tick_before_peak_count': 2 - miss},
            'action_window_continuity': {'participant_held_entire_action_count': held},
            'switches': switches, 'ping_pong': {'ping_pong_pairs': ping}}


def fixture_report(tmp_path):
    batch.atomic_json(tmp_path / 'registration.json', {'ids': ['hltv1', 'hltv2'],
        'group': 'validation', 'boundary': 'test participant proxies'})
    match = tmp_path / 'hltv1'
    match.mkdir()
    batch.atomic_json(match / 'summary.json', {'sources': {}, 'source_event_count': 3,
        'excluded_events': [{'tick': 0, 'reason': 'outside'}],
        'arms': {batch.REFERENCE: arm(1, 1, 1, 2, 0), batch.MODEL_ARM: arm(2, 0, 1, 4, 1)}})
    rows = [{'arm': name, 'event_id': identity, 'state': state}
            for name, states in [(batch.REFERENCE, ['predict', 'miss']), (batch.MODEL_ARM, ['predict', 'predict'])]
            for identity, state in zip(['event-a', 'event-b'], states)]
    with (match / 'events.csv').open('w') as stream:
        writer = csv.DictWriter(stream, fieldnames=['arm', 'event_id', 'state'])
        writer.writeheader(); writer.writerows(rows)
    batch.atomic_json(match / 'status.json', {'state': 'complete',
        'summary': batch.fingerprint(match / 'summary.json'), 'events': batch.fingerprint(match / 'events.csv')})
    return match


def test_match_metrics_separate_coverage_from_switch_cost():
    metrics = batch.match_metrics(arm(1, 1, 1, 4, 1))
    assert metrics == {'predict_rate': 50, 'miss_rate': 50, 'participant_before_peak_rate': 50,
                       'entire_action_rate': 50, 'switches_per_100_events': 200, 'ping_pong_per_100_events': 50}
    with pytest.raises(ValueError, match='denominator'):
        batch.match_metrics({'n_events': 0})


def test_partial_cohort_keeps_pending_and_pair_identity(tmp_path):
    fixture_report(tmp_path)
    result = batch.summarize(tmp_path)
    assert not result['all_registered_matches_complete']
    assert result['completed_matches'] == 1 and result['registered_matches'] == 2
    assert result['incomplete_matches'] == [{'match': 'hltv2', 'state': 'pending', 'error': None}]
    assert result['aggregate']['predict_rate']['mean_paired_delta'] == 50
    assert result['aggregate']['entire_action_rate']['mean_paired_delta'] == 0
    assert result['matches'][0]['event_state_changes'] == [{'event_id': 'event-b', 'rule': 'miss', 'model': 'predict'}]
    assert result['matches'][0]['source_events'] == 3
    assert result['model_status'] == 'experimental'
    assert result['aggregate'] == batch.summarize(tmp_path)['aggregate']


def test_changed_event_file_refuses_statistics(tmp_path):
    match = fixture_report(tmp_path)
    with (match / 'events.csv').open('a') as stream:
        stream.write('changed\n')
    with pytest.raises(ValueError, match='changed'):
        batch.summarize(tmp_path)


def test_unequal_event_identity_refused_even_if_equal_size(tmp_path):
    match = fixture_report(tmp_path)
    file = match / 'events.csv'
    content = file.read_text().replace(batch.MODEL_ARM + ',event-b', batch.MODEL_ARM + ',different')
    file.write_text(content)
    status = json.loads((match / 'status.json').read_text())
    status['events'] = batch.fingerprint(file)
    batch.atomic_json(match / 'status.json', status)
    with pytest.raises(ValueError, match='Unpaired'):
        batch.summarize(tmp_path)


def registered_rows(group):
    n = 10 if group == 'validation' else 21
    return [{'id': f'hltv{i}', 'group': group, 'raw_demo': {'sha256': f'sha{i}'}} for i in range(1, n + 1)]


def test_registration_cannot_silently_change_source_version(tmp_path, monkeypatch):
    cohort = tmp_path / 'cohort.json'
    batch.atomic_json(cohort, {'matches': registered_rows('validation')})
    monkeypatch.setattr(batch, 'COHORT', cohort)
    monkeypatch.setattr(batch, 'execution_sources', lambda: {'version': 'first'})
    out = tmp_path / 'registered'
    rows, record = batch.register('validation', out)
    assert len(rows) == 10 and record['acceptance']['tolerance'] == 0
    monkeypatch.setattr(batch, 'execution_sources', lambda: {'version': 'changed'})
    with pytest.raises(ValueError, match='changed'):
        batch.register('validation', out)


def test_confirmation_requires_finished_matching_validation(tmp_path, monkeypatch):
    cohort = tmp_path / 'cohort.json'
    batch.atomic_json(cohort, {'matches': registered_rows('historical_holdout_v2')})
    monkeypatch.setattr(batch, 'COHORT', cohort)
    monkeypatch.setattr(batch, 'execution_sources', lambda: {'version': 'frozen'})
    with pytest.raises(ValueError, match='requires'):
        batch.register('historical_holdout_v2', tmp_path / 'holdout')
    report = tmp_path / 'comparison.json'
    batch.atomic_json(report, {'kind': 'continuous_cohort_comparison', 'group': 'validation',
                             'all_registered_matches_complete': False})
    with pytest.raises(ValueError, match='all 10'):
        batch.register('historical_holdout_v2', tmp_path / 'holdout', report)


def test_corruption_invalidates_stage_and_preserves_file(tmp_path):
    file = tmp_path / 'output'
    file.write_text('original')
    fact = batch.fingerprint(file)
    stage = {'state': 'complete', 'files': [fact]}
    assert batch.checked_products(stage)
    file.write_text('broken')
    assert not batch.checked_products(stage)
    assert file.read_text() == 'broken'
