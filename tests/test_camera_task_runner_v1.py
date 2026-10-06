"""Ensure paired camera-task evidence cannot outrun the authorized clock."""
import importlib.util
from pathlib import Path
import sys
import pytest

spec = importlib.util.spec_from_file_location('camera_task_runner_v1', Path(__file__).parents[1] / 'tools/visual-eval/run_camera_task_study_v1.py')
runner = importlib.util.module_from_spec(spec); sys.modules[spec.name] = runner; spec.loader.exec_module(runner)
from agentob.engines.delayed_director import PlanningFrame


def test_fresh_output_rejects_existing_and_source_descendant(tmp_path):
    existing = tmp_path / 'existing'; existing.mkdir()
    with pytest.raises(ValueError, match='Fresh'): runner.fresh_out(existing)
    with pytest.raises(ValueError, match='Fresh'): runner.fresh_out(existing / 'new', [existing])


def test_fresh_output_rejects_symlink_ancestor(tmp_path):
    target = tmp_path / 'target'; target.mkdir()
    link = tmp_path / 'link'; link.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match='symlink'): runner.fresh_out(link / 'new')


def test_nested_evidence_maximum_beyond_cutoff_rejected():
    with pytest.raises(ValueError, match='Unauthorized'):
        runner.audit_support({'camera_task': {'alternatives': [{'max_support_tick': 201}]}}, 200)


def test_nullable_round_and_typed_flash_flag_are_preserved_without_neighbor_round():
    rows = [{'tick': 110, 'round': None, 'event_name': 'player_death', 'attacker_name': 'A', 'user_name': 'B', 'assistedflash': True},
            {'tick': 210, 'round': None, 'event_name': 'weapon_fire', 'user_name': 'C', 'weapon': 'ak47'}]
    source = runner.typed_sources(rows, {1: (100, 150), 2: (200, 250)})
    facts = source[1].window(100, 320).events
    assert len(facts) == 1 and facts[0].assistedflash is True and facts[0].tick == 110


class Spy:
    def __init__(self, config, *, recipe):
        assert config.scope == 'live' and config.min_dwell_seconds == 2 and recipe == 'control'
    def decide(self, frame, future, window, observed_events=(), *, context=None):
        assert all(frame.tick < f.tick <= window.cutoff_tick and f.round_id == frame.round_id for f in future)
        assert all(e.tick <= frame.tick for e in observed_events)
        assert context == frame.tick
        return {'target_player_id': 'A', 'action': 'KEEP', 'meta': {'camera_task': {'task': {'evidence': []}}}}


def test_clock_bounds_and_current_context_are_passed_instead_of_future_state():
    frames = [PlanningFrame(t, r, ('A',), 'A', ('A',)) for t, r in ((100, 1), (132, 1), (800, 2))]
    sources = runner.typed_sources([], {1: (100, 150), 2: (800, 850)})
    rows, params = runner.run_track(frames, sources, {1: (100, 150), 2: (800, 850)}, {f.tick: f.tick for f in frames}, recipe='control', horizon=5, planner_class=Spy)
    assert [r['tick'] for r in rows] == [100, 132, 800]
    assert params['horizon_seconds'] == 5


@pytest.mark.parametrize('failure', ['target', 'support', 'evidence'])
def test_untrusted_planner_output_refused(failure):
    class Bad(Spy):
        def decide(self, *args, **kwargs):
            result = super().decide(*args, **kwargs)
            if failure == 'target': result['target_player_id'] = 'dead'
            elif failure == 'support': result['meta']['camera_task']['max_support_tick'] = 151
            else: result['meta']['camera_task']['task']['evidence'] = [{'tick': 151}]
            return result
    frame = PlanningFrame(100, 1, ('A',), 'A', ('A',))
    with pytest.raises(ValueError):
        runner.run_track([frame], runner.typed_sources([], {1: (100, 150)}), {1: (100, 150)}, {100: 100}, recipe='control', horizon=5, planner_class=Bad)


def test_event_differences_keep_regressions_and_unchanged_event_denominator():
    old = {'e1': {'state': 'predict', 'participant_held_entire_action': True}, 'e2': {'state': 'miss'}}
    new = {'e1': {'state': 'miss', 'participant_held_entire_action': False}, 'e2': {'state': 'miss'}}
    differences = runner.event_differences({'control_h5': old, 'wait_h5': new})
    assert differences['control_h5'] == []
    assert differences['wait_h5'][0]['changes']['state'] == {'control': 'predict', 'candidate': 'miss'}
    with pytest.raises(ValueError, match='denominator'):
        runner.event_differences({'control_h5': old, 'wait_h5': {'e1': new['e1']}})


def test_task_summary_reports_no_reward_branch_as_none_instead_of_gain():
    row = {'meta': {'camera_task': {'task': {'kind': 'waiting'}, 'transition': {'kind': 'continue', 'reason': 'support_unknown'}, 'adjustments': []}, 'runner_measurement': {'decide_wall_ms': 1}}, 'reason_codes': []}
    summary = runner.task_summary([row])
    assert summary['task_type_counts'] == {'waiting': 1}
    assert summary['branch_counts']['transition_kind:continue'] == 1
    assert summary['boundary_violations'] == 0
