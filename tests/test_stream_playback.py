from agentob.stream_playback import Playback
from agentob.window_stream import WindowStream
import pytest

NAMES = {"1": "A", "2": "B"}


def controller(horizon):
    packets = (dict(tick=t, events=[]) for t in range(0, 4096, 32))

    def rule(p):
        return dict(tick=p["tick"], round=1, live=["A", "B"], target_player_id="B")

    return Playback(packets, rule, WindowStream(horizon).accept, horizon, NAMES)


@pytest.mark.parametrize("horizon", [0, 20])
def test_external_history_must_follow_observation(horizon):
    c = controller(horizon)
    c.pump(64)
    first = c.step(96, "1", NAMES, 1, NAMES, 0)
    assert first["status"] == "keep_observed_camera"
    assert first["cutoff"] == 96 + horizon * 64
    assert first["support"] <= first["cutoff"] <= first["arrived"]
    proposal = c.step(224, "1", NAMES, 1, NAMES, .5)
    assert proposal["target_steamid"] == "2"
    assert c.step(256, "1", NAMES, 1, NAMES, 1)["status"] == "awaiting_confirmation"
    assert c.step(288, "2", NAMES, 1, NAMES, 1.5)["status"] == "confirmed_at_clock_sample"
    assert c.entered == 288


def test_dead_target_and_timeout():
    for alive in ({"1"}, set(NAMES)):
        c = controller(0)
        c.step(0, "1", NAMES, 1, NAMES, 0)
        c.step(128, "1", NAMES, 1, NAMES, .5)
        if "2" in alive:
            with pytest.raises(RuntimeError):
                c.step(160, "1", NAMES, 1, alive, 3)
        else:
            assert c.step(160, "1", NAMES, 1, alive, 1)["status"] == "target_lost_reset"
            assert c.pending is None


def test_late_confirmation_does_not_read_past_eof():
    c = controller(20)
    c.source = iter(dict(tick=t, events=[]) for t in range(0, 129, 32))
    c.step(0, "1", NAMES, 1, NAMES, 0)
    request = c.step(128, "1", NAMES, 1, NAMES, .5)
    assert request["status"] == "proposal_requires_manual_execution"
    row = c.step(192, "2", NAMES, 1, NAMES, 1)
    assert row["status"] == "confirmed_at_clock_sample"
    assert row["support"] is None and row["cutoff"] == 128
    assert c.pending is None
