import numpy as np
import pytest

from tools.cs2.learned_story import LearnedPlanner, fit, script
from tools.cs2.story_pilot import synthetic, track


def test_generator_and_fit_are_stable():
    assert len({script(i) for i in range(20)}) == 20
    assert np.isfinite(fit(range(4))).all()
    np.testing.assert_allclose(fit(range(4)), fit(range(4)))
    with pytest.raises(ValueError):
        fit([])


def test_offline_labels_never_override_live_or_horizon():
    weights = fit(range(8))
    def rows(last):
        _, frames = synthetic((((4, 9, 0), (14, *last)),))
        return track(frames, 10, planner_factory=lambda cfg: LearnedPlanner(cfg, weights))
    first = rows((9, 1))
    other = rows((4, 5))
    assert first[:8] == other[:8]
    assert all(r["target_player_id"] in r["live"] and r["support"] <= r["tick"]+640 for r in first)


def test_zero_reward_equals_production():
    _, frames = synthetic((script(53),))
    assert track(frames, 10) == track(frames, 10, planner_factory=lambda cfg: LearnedPlanner(cfg, np.zeros(8)))
