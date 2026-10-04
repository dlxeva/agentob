from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

import joblib
import numpy as np
import polars as pl
import pytest
from sklearn.dummy import DummyRegressor

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('frozen_model_inference_test', ROOT / 'tools/visual-eval/infer_frozen_model.py')
inference = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = inference
spec.loader.exec_module(inference)


def inputs(tmp_path):
    demo = tmp_path / 'test.dem'
    demo.write_bytes(b'raw-source-test-fixture')
    derived = tmp_path / 'parsed'
    derived.mkdir()
    rows = [dict(tick=tick, round=number, name=name, X=float(i * 150), Y=0., Z=0.,
                 is_alive=True, team_name='T' if i == 0 else 'CT', health=100,
                 armor_value=100, yaw=0., active_weapon_name='weapon_ak47')
            for number, times in [(1, [32, 64, 96]), (2, [224, 256, 288])]
            for tick in times for i, name in enumerate(['A', 'B', 'C'])]
    pl.DataFrame(rows).write_parquet(derived / 'ticks.parquet')
    events = [dict(tick=t, event_name=kind, attacker_name=None, user_name=None)
              for t, kind in [(0, 'round_start'), (32, 'round_freeze_end'), (96, 'round_end'),
                              (192, 'round_start'), (224, 'round_freeze_end'), (288, 'round_end')]]
    events += [dict(tick=70, event_name='player_death', attacker_name='A', user_name='B')]
    pl.DataFrame(events).sort('tick').write_parquet(derived / 'events.parquet')
    meta = {'demo': str(demo), 'map_name': 'de_mirage', 'tick_rate': 64,
            'raw_demo': inference.exporter.fingerprint(demo)}
    inference.json_write(derived / 'parse_meta.json', meta)
    frozen = tmp_path / 'frozen'
    frozen.mkdir()
    model = DummyRegressor(strategy='constant', constant=.25).fit(
        np.zeros((2, len(inference.exporter.FEATURES))), np.zeros(2))
    joblib.dump(model, frozen / 'model.joblib')
    source = {'schema_version': 1, 'kind': 'frozen_causal_snapshot_ranking_inputs',
              'recipe': {'features': inference.exporter.FEATURES, 'tick_rate': 64,
                         'model_class': 'DummyRegressor', 'model_params': model.get_params()},
              'outputs': {'model.joblib': inference.exporter.fingerprint(frozen / 'model.joblib')},
              'code': {'feature_and_label_source': inference.exporter.fingerprint(ROOT / 'tools/oracle/learned_value.py')},
              'training_inputs': [], 'counts': {'train_matches': 0, 'train_rows': 0}}
    inference.json_write(frozen / 'manifest.json', source)
    return frozen, derived, demo


def test_only_inference_covers_both_rounds_and_actual_cli_receipt(tmp_path, monkeypatch):
    frozen, derived, demo = inputs(tmp_path)
    def forbidden(*args, **kwargs):
        raise AssertionError('Inference must not fit or access future values')
    monkeypatch.setattr(DummyRegressor, 'fit', forbidden)
    monkeypatch.setattr(inference.exporter.MatchView, 'oracle_value', forbidden)
    out = tmp_path / 'result'
    manifest = inference.run(frozen, derived, demo, out, 'fixture')
    assert manifest['counts']['target_decision_ticks'] == 7
    timestamps = [json.loads(line) for line in (out / 'frozen/predictions.jsonl').read_text().splitlines()]
    assert [row['tick'] for row in timestamps] == [32, 64, 70, 96, 224, 256, 288]
    receipt = json.loads((out / 'rule/manifest.json').read_text())
    assert receipt['argv'][1] == str(ROOT / 'tools/tree-b-attribution/ab_runner.py')
    assert '--ticks-list' in receipt['argv']
    assert receipt['exit_code'] == 0
    assert (out / 'rule/process.log').is_file()
    assert manifest['verification']['persisted_model_features_exact_score_reproduction']
    assert (frozen / 'model.joblib').read_bytes() == (out / 'frozen/model.joblib').read_bytes()
    assert not list(out.rglob('*posthoc*'))
    assert not (out / 'INCOMPLETE.json').exists()
    with pytest.raises(ValueError, match='new'):
        inference.run(frozen, derived, demo, out)


@pytest.mark.parametrize('mutation,message', [
    ({'map_name': 'de_inferno'}, 'de_mirage'),
    ({'tick_rate': 128}, 'not 64'),
    ({'tick_rate': None}, 'timing evidence'),
    ({'demo': '/another/test.dem'}, 'source identity'),
    ({'tick_rate_evidence': {'tick_rate': 128}}, 'not 64'),
])
def test_invalid_demo_metadata_refused_before_output(tmp_path, mutation, message):
    frozen, derived, demo = inputs(tmp_path)
    path = derived / 'parse_meta.json'
    inference.json_write(path, json.loads(path.read_text()) | mutation)
    out = tmp_path / 'out'
    with pytest.raises(ValueError, match=message):
        inference.run(frozen, derived, demo, out)
    assert not out.exists()


def test_changed_raw_demo_and_model_refused(tmp_path):
    frozen, derived, demo = inputs(tmp_path)
    demo.write_bytes(b'different')
    with pytest.raises(ValueError, match='fingerprint'):
        inference.validate_derived(derived, demo)
    model = frozen / 'model.joblib'
    model.write_bytes(model.read_bytes() + b'changed')
    with pytest.raises(ValueError, match='fingerprint'):
        inference.validate_source(frozen)


def test_feature_order_must_match_frozen_training(tmp_path):
    frozen, _, _ = inputs(tmp_path)
    path = frozen / 'manifest.json'
    data = json.loads(path.read_text())
    data['recipe']['features'] = data['recipe']['features'][::-1]
    inference.json_write(path, data)
    with pytest.raises(ValueError, match='feature order'):
        inference.validate_source(frozen)
