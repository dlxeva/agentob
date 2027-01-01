import numpy as np
import pytest

from agentob.engines.delayed_director import PlanningFrame
from agentob.engines.delayed_terminal_safe import TerminalSafeKnownDeathPlanner
from agentob.engines.lookahead_input import EventObservation
from agentob.window_stream import RATE, STEP, StreamConfig
from tools.cs2.story_pilot import SCRIPTS, StoryPlanner, synthetic, track
from tools.judge.stream_score_v2 import score_v2


def test_bridge_uses_only_the_bounded_interval_and_the_actor():
    config = StreamConfig(horizon_seconds=20, scope="live")
    base, story = TerminalSafeKnownDeathPlanner(config), StoryPlanner(config)
    players = ("A", "B", "C")
    frames = [PlanningFrame(i*RATE, 1, players, "A", players) for i in range(4)]
    kills = [EventObservation(RATE//2, "player_death", "A", "B"),
             EventObservation(2*RATE, "player_death", "A", "C")]
    def bonus(facts):
        args = frames, facts, players, 3*RATE
        return story._rewards(*args)-base._rewards(*args)

    assert not bonus(kills[:1]).any()
    expected = np.zeros((4, 3))
    expected[:2, 0] = [1., 2.]
    np.testing.assert_allclose(bonus(kills), expected)
    with pytest.raises(ValueError, match="beyond cutoff"):
        bonus([EventObservation(3*RATE+1, "player_death", "A", "B")])


@pytest.mark.parametrize("h", [10, 20])
def test_tail_invariance_and_round_isolation(h):
    _, frames = synthetic((((5, 9, 0), (h+3, 9, 1)),))
    _, changed = synthetic((((5, 9, 0), (h+3, 4, 5)),))
    original = track(frames, h, True)
    prefix = 3*RATE//STEP
    assert original[:prefix] == track(changed, h, True)[:prefix]
    assert all(r["tick"] <= r["support"] <= r["cutoff"] <= r["tick"]+h*RATE for r in original)
    _, two_rounds = synthetic((((5, 9, 0), (h+3, 9, 1)), SCRIPTS[0]))
    joined = track(two_rounds, h, True)
    assert [r["target_player_id"] for r in original] == [
        r["target_player_id"] for r in joined[:len(original)]]


def test_shared_grid_scoring_and_injected_planner():
    events, frames = synthetic(SCRIPTS[:1])
    base = track(frames, 20)
    custom = track(frames, 20, planner_factory=StoryPlanner)
    assert custom == track(frames, 20, True)
    for rows in (base, custom):
        score = score_v2(events, rows)
        assert score["kills"] == 8 and score["fallback_kills"] == 0
        assert score["multikills"] and score["conflicts"]
        assert all(row["target_player_id"] in row["live"] for row in rows)
    with pytest.raises(ValueError, match="single objective"):
        track(frames, 20, True, planner_factory=StoryPlanner)


@pytest.mark.parametrize("script", [((0, 0, 5),), ((2, 0, 1),),
                                    ((1, 9, 0), (2, 0, 5)), ((2, 4, 12),)])
def test_invalid_scenarios_rejected(script):
    with pytest.raises(ValueError):
        synthetic((script,))
