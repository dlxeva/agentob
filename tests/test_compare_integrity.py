"""Artifact-integrity regressions; no demo, parquet, API key or network."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentob import compare_integrity as audit


def decision(tick: int, target: str = "P1", *, arm: str = "rule") -> dict:
    return {
        "tick": tick, "t_sec": tick / 64, "action": "KEEP", "target_player_id": target,
        "engine": arm,
        "meta": {
            "world_fingerprint": f"world-{tick}", "shared_guard": {"version": "v1"},
            "final_action": {"action": "KEEP", "target": target},
        },
    }


def write_run(path: Path, *, mode: str = "mock", rule=None, jev=None, reported=None) -> Path:
    path.mkdir(parents=True, exist_ok=True)
    rule = [decision(64), decision(128)] if rule is None else rule
    jev = [decision(64, arm="jev"), decision(128, arm="jev")] if jev is None else jev
    for arm, rows in (("rule", rule), ("jev", jev)):
        (path / f"decisions_{arm}.jsonl").write_text(
            "".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8"
        )
    if reported is None:
        n = sum((r['action'], r['target_player_id']) == (j['action'], j['target_player_id'])
                for r, j in zip(rule, jev))
        reported = (n, len(jev))
    (path / "compare.md").write_text(
        f"# Round-1 Rule vs Jev\n- round: 1\n- jev: **{mode}**\n"
        f"一致的最终动作: {reported[0]} / {reported[1]}\n", encoding="utf-8"
    )
    return path


def test_valid_pair_is_diagnostic_with_hashes(tmp_path):
    result = audit.audit_compare_dir(write_run(tmp_path), expected_round=1)
    assert result['status'] == 'valid'
    assert result['agreement'] == {'agree': 2, 'compared': 2}
    assert result['declared_mode'] == 'mock'
    assert result['mode_verification'] == 'producer_declaration_only'
    assert result['world_fingerprints_checked'] == 2
    assert set(result['input_sha256']) == set(audit.FILES)
    assert all(len(h) == 64 for h in result['input_sha256'].values())


@pytest.mark.parametrize('name', audit.FILES)
def test_any_single_missing_artifact_fails_closed(tmp_path, name):
    write_run(tmp_path)
    (tmp_path / name).unlink()
    result = audit.audit_compare_dir(tmp_path, expected_round=1)
    assert result['status'] == 'incomplete'
    assert result['agreement'] is None


@pytest.mark.parametrize('arm', ['rule', 'jev'])
@pytest.mark.parametrize('ticks', [[64, 64], [128, 64], [64, True], [64, '128'], [64, 128.0], [64, -1]])
def test_invalid_tick_sequences_are_rejected(tmp_path, arm, ticks):
    write_run(tmp_path)
    rows = [decision(0, arm=arm) for _ in ticks]
    for row, tick in zip(rows, ticks):
        row['tick'] = tick
    (tmp_path / f'decisions_{arm}.jsonl').write_text('\n'.join(json.dumps(r) for r in rows))
    assert audit.audit_compare_dir(tmp_path)['status'] == 'invalid'


def test_partial_overlap_is_not_full_agreement(tmp_path):
    write_run(tmp_path, jev=[decision(64, arm='jev')], reported=(1, 1))
    result = audit.audit_compare_dir(tmp_path)
    assert result['status'] == 'invalid'
    assert any('tick sequences differ' in e for e in result['errors'])
    assert result['agreement'] is None


def test_stale_compare_is_recomputed_from_decisions(tmp_path):
    write_run(tmp_path, jev=[decision(64, 'P2', arm='jev'), decision(128, arm='jev')], reported=(2, 2))
    result = audit.audit_compare_dir(tmp_path)
    assert result['status'] == 'invalid'
    assert any('stale report' in e for e in result['errors'])


def test_different_actions_on_same_pov_count_as_action_disagreement(tmp_path):
    j = decision(64, arm='jev')
    j['action'] = j['meta']['final_action']['action'] = 'SWITCH'
    write_run(tmp_path, rule=[decision(64)], jev=[j], reported=(0, 1))
    assert audit.audit_compare_dir(tmp_path)['agreement'] == {'agree': 0, 'compared': 1}


@pytest.mark.parametrize('change', ['world', 'guard', 'time', 'final', 'engine'])
def test_paired_metadata_conflicts_are_rejected(tmp_path, change):
    j = decision(64, arm='jev')
    if change == 'world': j['meta']['world_fingerprint'] = 'other-world'
    if change == 'guard': j['meta']['shared_guard'] = {'version': 'v2'}
    if change == 'time': j['t_sec'] = 100.0
    if change == 'final': j['meta']['final_action']['target'] = 'P2'
    if change == 'engine': j['engine'] = 'rule'
    write_run(tmp_path, rule=[decision(64)], jev=[j])
    assert audit.audit_compare_dir(tmp_path)['status'] == 'invalid'


def test_missing_fingerprint_is_an_explicit_evidence_gap(tmp_path):
    r, j = decision(64), decision(64, arm='jev')
    r['meta'].pop('world_fingerprint'); j['meta'].pop('world_fingerprint')
    write_run(tmp_path, rule=[r], jev=[j])
    result = audit.audit_compare_dir(tmp_path)
    assert result['status'] == 'valid'
    assert result['world_fingerprints_checked'] == 0
    assert result['warnings']


@pytest.mark.parametrize('payload', ['[]', '{', '{"tick":64,"tick":128}', '{"tick":NaN}', 'null'])
def test_corrupt_jsonl_fails_without_zero_result(tmp_path, payload):
    write_run(tmp_path)
    (tmp_path / 'decisions_jev.jsonl').write_text(payload)
    result = audit.audit_compare_dir(tmp_path)
    assert result['status'] == 'invalid'
    assert result['agreement'] is None


@pytest.mark.parametrize('mode', ['live', 'mock', 'recorded', 'live-missing-key'])
def test_empty_jev_is_never_success_for_a_non_skipped_run(tmp_path, mode):
    write_run(tmp_path, mode=mode, jev=[], reported=(0, 0))
    assert audit.audit_compare_dir(tmp_path)['status'] == 'invalid'


def test_skip_is_distinct_from_live_and_from_zero_contribution(tmp_path):
    write_run(tmp_path, mode='skipped', jev=[], reported=(0, 0))
    result = audit.audit_compare_dir(tmp_path)
    assert result['status'] == 'skipped'
    assert result['agreement'] is None
    write_run(tmp_path, mode='skipped')
    assert audit.audit_compare_dir(tmp_path)['status'] == 'invalid'


@pytest.mark.parametrize('replacement', ['- jev: **unknown**', '- jev: **mock**\n- jev: **live**', ''])
def test_ambiguous_or_missing_mode_is_rejected(tmp_path, replacement):
    write_run(tmp_path)
    p = tmp_path / 'compare.md'
    p.write_text(p.read_text().replace('- jev: **mock**', replacement))
    assert audit.audit_compare_dir(tmp_path)['status'] == 'invalid'


def test_wrong_round_and_failed_producer_are_rejected(tmp_path):
    write_run(tmp_path)
    assert audit.audit_compare_dir(tmp_path, expected_round=2)['status'] == 'invalid'
    p = tmp_path / 'compare.md'; p.write_text(p.read_text() + '\n## 错误\nAPI failed\n')
    assert audit.audit_compare_dir(tmp_path, expected_round=1)['status'] == 'invalid'


def cli_args(root):
    return ['--derived', str(root), '--rounds', '1', '--suffix', 'compare-v5', '-o', str(root / 'NOTES.md')]


def test_cli_refuses_summary_and_preserves_old_output_with_receipt(tmp_path, monkeypatch):
    write_run(tmp_path / 'r1-compare-v5')
    (tmp_path / 'r1-compare-v5/decisions_jev.jsonl').unlink()
    notes = tmp_path / 'NOTES.md'; notes.write_text('old output')
    monkeypatch.setattr(audit, '_run_summary', lambda argv: pytest.fail('invalid inputs reached scorer'))
    assert audit.main(cli_args(tmp_path)) == 2
    receipt = json.loads((tmp_path / 'NOTES.input-audit.json').read_text())
    assert receipt['status'] == 'failed'
    assert receipt['summary_exit_code'] is None
    assert notes.read_text() == 'old output'


def test_cli_forwards_valid_args_without_changing_policy(tmp_path, monkeypatch):
    write_run(tmp_path / 'r1-compare-v5')
    seen = []
    monkeypatch.setattr(audit, '_run_summary', lambda argv: seen.append(argv) or 0)
    args = cli_args(tmp_path) + ['--clutch-facts', str(tmp_path / 'facts.json')]
    assert audit.main(args) == 0
    assert seen == [args]
    receipt = json.loads((tmp_path / 'NOTES.input-audit.json').read_text())
    assert receipt['summary_exit_code'] == 0


def test_audit_only_has_no_scorer_or_network(tmp_path, monkeypatch):
    write_run(tmp_path / 'r1-compare-v5')
    monkeypatch.setattr(audit, '_run_summary', lambda argv: pytest.fail('audit-only invoked scorer'))
    assert audit.main(cli_args(tmp_path) + ['--audit-only']) == 0
    assert not (tmp_path / 'NOTES.md').exists()


def test_input_mutation_during_summary_invalidates_receipt(tmp_path, monkeypatch):
    path = write_run(tmp_path / 'r1-compare-v5')
    def mutate(argv):
        p = path / 'decisions_jev.jsonl'
        p.write_text(p.read_text() + '\n')
        return 0
    monkeypatch.setattr(audit, '_run_summary', mutate)
    assert audit.main(cli_args(tmp_path)) == 2
    receipt = json.loads((tmp_path / 'NOTES.input-audit.json').read_text())
    assert receipt['status'] == 'failed'
    assert 'changed during summary' in receipt['rounds'][0]['errors'][-1]


def test_summary_failure_is_recorded(tmp_path, monkeypatch):
    write_run(tmp_path / 'r1-compare-v5')
    monkeypatch.setattr(audit, '_run_summary', lambda argv: 2)
    assert audit.main(cli_args(tmp_path)) == 2
    receipt = json.loads((tmp_path / 'NOTES.input-audit.json').read_text())
    assert receipt['status'] == 'failed'
    assert receipt['summary_exit_code'] == 2


@pytest.mark.parametrize('rounds', ['', '0', '2-1', '-1'])
def test_cli_rejects_bad_rounds(tmp_path, rounds):
    args = cli_args(tmp_path)
    args[3] = rounds
    assert audit.main(args) == 2


@pytest.mark.parametrize('rounds', ['1,1', '1-2,2'])
def test_duplicate_rounds_do_not_double_count(tmp_path, rounds):
    args = cli_args(tmp_path); args[3] = rounds
    assert audit.main(args) == 2


@pytest.mark.parametrize('error', [ValueError, OSError, TypeError, KeyError])
def test_summary_exception_never_leaves_a_pass_receipt(tmp_path, monkeypatch, error):
    write_run(tmp_path / 'r1-compare-v5')
    def fail(argv):
        raise error('bad facts')
    monkeypatch.setattr(audit, '_run_summary', fail)
    assert audit.main(cli_args(tmp_path)) == 2
    receipt = json.loads((tmp_path / 'NOTES.input-audit.json').read_text())
    assert receipt['status'] == 'failed'
    assert receipt['summary_exit_code'] == 2


def test_entrypoint_uses_the_input_gate():
    script = Path(__file__).resolve().parents[1] / 'scripts/summarize_round_compares.py'
    assert 'from agentob.compare_integrity import main' in script.read_text()
