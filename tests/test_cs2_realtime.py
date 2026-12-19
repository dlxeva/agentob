import copy
from types import SimpleNamespace

import polars as pl
import pytest

from agentob.cs2_realtime import CausalDemoFeed, ProbeClock, RealtimeDirector
from agentob.models import Decision, GameState, Player


def test_future_rows_and_events_cannot_change_released_world():
    rows = [{'tick': t, 'player_id': 'A', 'steamid': '1', 'team': 'CT',
             'x': x, 'y': 0.0, 'z': 0.0, 'health': 100}
            for t, x in [(64, 1.0), (128, 2.0), (1000, 900.0)]]
    events = pl.DataFrame([{'tick': 1000, 'event': 'round_end', 'winner': 'T'}])
    original = CausalDemoFeed(pl.DataFrame(rows), events).at(128)
    rows[-1]['x'] = -9999.0
    changed = CausalDemoFeed(pl.DataFrame(rows), events.with_columns(pl.lit('CT').alias('winner'))).at(128)
    assert original.model_dump() == changed.model_dump()
    assert original.players[0].x == 2.0
    assert all(e.tick <= 128 for e in original.recent_events)
    assert original.meta['release_cutoff_tick'] == 128


class Feed:
    def at(self, tick):
        return GameState(tick=tick, t_sec=tick / 64, map='de_mirage',
                         players=[Player(id=p, steamid=s, team='CT')
                                  for p, s in [('A', '1'), ('B', '2'), ('C', '3')]],
                         meta={'release_cutoff_tick': tick})


class Engine:
    def __init__(self):
        self.calls = 0
        self._hist = SimpleNamespace(last_tick=None, pov_started_tick=None,
                                     last_switch_tick=None, recent_povs=[])

    def decide(self, state):
        self.calls += 1
        self._hist.last_tick = self._hist.last_switch_tick = self._hist.pov_started_tick = state.tick
        self._hist.recent_povs.append((state.tick, 'B'))
        return Decision(tick=state.tick, t_sec=state.t_sec, action='SWITCH', target_player_id='B')


def step(runtime, tick=64, observed='1', now=0, **clock):
    return runtime.step(ProbeClock(tick, 'demo-1', **clock), observed,
                        observation_age=0, now=now)


def test_suggestion_does_not_commit_history_until_actual_camera_confirmed():
    runtime = RealtimeDirector(Feed(), engine_factory=Engine)
    assert step(runtime)['status'] == 'proposal_requires_manual_execution'
    assert runtime.engine.calls == 0 and runtime.engine._hist.last_switch_tick is None
    assert step(runtime, 96, now=1)['status'] == 'awaiting_confirmation'
    assert step(runtime, 128, '2', now=2)['status'] == 'confirmed_at_clock_sample'
    assert runtime.engine.calls == 1
    assert runtime.engine._hist.last_switch_tick == 128
    assert runtime.engine._hist.last_tick == 128
    assert runtime.engine._hist.recent_povs == [(128, 'B')]


@pytest.mark.parametrize('cause', ['stale', 'pause', 'jump', 'timeout', 'manual'])
def test_old_pending_proposal_cancelled_on_discontinuity(cause):
    runtime = RealtimeDirector(Feed(), engine_factory=Engine)
    step(runtime)
    if cause == 'stale':
        result = runtime.step(ProbeClock(96, 'demo-1'), '1', observation_age=4, now=1)
    elif cause == 'pause':
        result = step(runtime, 64, paused=True, now=1)
    elif cause == 'jump':
        result = step(runtime, 32, '2', jump=True, now=1)
    elif cause == 'timeout':
        result = step(runtime, 96, now=9)
    else:
        result = step(runtime, 96, '3', now=1)
    assert runtime.pending is None
    assert result['status'] != 'confirmed_at_clock_sample'
    assert runtime.engine._hist.last_switch_tick != 64


def test_identity_and_clock_fail_closed():
    runtime = RealtimeDirector(Feed(), engine_factory=Engine)
    assert step(runtime, observed='unknown')['status'] == 'unmapped_observer_hold'
    assert runtime.engine.calls == 0
    with pytest.raises(ValueError):
        ProbeClock(64, 'demo-1', source='gsi_timestamp')
    with pytest.raises(ValueError):
        ProbeClock(True, 'demo-1')


def test_parquet_clock_metadata_is_checked_before_loading_tables(tmp_path):
    import json
    meta = {'map_name': 'de_mirage', 'tick_rate': 64,
            'tick_rate_evidence': {'samples': [{'tick': t, 'game_time': t / 128}
                                               for t in (64, 128, 192)]}}
    (tmp_path / 'parse_meta.json').write_text(json.dumps(meta))
    with pytest.raises(ValueError, match='64 tick/s'):
        CausalDemoFeed.from_parquet(tmp_path)
    meta.pop('tick_rate_evidence')
    (tmp_path / 'parse_meta.json').write_text(json.dumps(meta))
    with pytest.raises(ValueError, match='evidence'):
        CausalDemoFeed.from_parquet(tmp_path)


def test_pending_target_death_releases_camera_without_timeout():
    class DyingFeed(Feed):
        def at(self, tick):
            state = super().at(tick)
            if tick >= 96:
                state.players[1].alive = False
            return state
    runtime = RealtimeDirector(DyingFeed(), engine_factory=Engine)
    assert step(runtime)['status'] == 'proposal_requires_manual_execution'
    assert step(runtime, 96, now=0.5)['status'] == 'target_lost_reset'
    assert runtime.pending is None
