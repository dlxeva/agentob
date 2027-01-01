import numpy as np
import pytest

from tools.cs2 import ranking_pilot as pilot


@pytest.mark.parametrize("train,test", [([1], [1]), ([1], [2, 2]), ([], [1]), ([1], [])])
def test_invalid_partitions(train, test):
    with pytest.raises(ValueError):
        pilot.run(train, test)


def test_no_outcomes_needed_to_choose(monkeypatch):
    weights = pilot.fit(range(20))
    state = pilot.scene(501)
    assert len(state.alive_players("CT")) == len(state.alive_players("T")) == 5
    assert pilot.features(state).shape == (10, 7)
    original = state.model_dump()
    monkeypatch.setattr(pilot, "outcome", lambda *args: pytest.fail("future label accessed"))
    choices = pilot.choose(state, weights)
    assert all(state.pov_is_live(target) for target in choices.values())
    assert state.model_dump() == original


def test_reject_future_history():
    state = pilot.scene(501)
    state.meta["prev_positions"]["P0"]["tick"] = state.tick + 1
    with pytest.raises(ValueError, match="history"):
        pilot.features(state)


def test_reproducible_and_paired():
    args = (range(20), range(100, 120))
    assert np.isfinite(pilot.fit(args[0])).all()
    result = pilot.run(*args)
    assert result == pilot.run(*args)
    for row in result["hits"].values():
        assert all(0 <= count <= 20 for count in row.values())
        assert row["ridge"] - row["rule"] == row["gained"] - row["lost"]
