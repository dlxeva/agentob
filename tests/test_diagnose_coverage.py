import pytest

from tools.cs2.diagnose_coverage import alignment, annotate, at
from tools.judge.event_window import KillEvent


def packet(i, target):
    return ("2" if target else "1", "A" if target else "C",
            {"B": 100 if i < 3 else 0}, i / 4)


@pytest.mark.parametrize("ack,timing,ms", [(2, "before", -250), (3, "same", 0), (4, "later", 250)])
def test_pending_is_not_sampled_credit(ack, timing, ms):
    rows = annotate([
        dict(tick=32, packet=1, observed_name="C", status="proposal_requires_manual_execution",
             target_name="A", target_steamid="2"),
        dict(tick=96, packet=4, observed_name="A", status="confirmed_at_clock_sample"),
    ])
    stream = [None] + [packet(i, i >= ack) for i in range(1, 5)]
    event = KillEvent(64, "A", "B", 32, "weapon_fire")
    result = alignment(at(rows, event.tick), event, stream)
    assert result["intent"] in event.party
    assert result["observed"] not in event.party
    assert (result["timing"], result["relative_ms"]) == (timing, ms)
    assert at(rows, 96) is rows[1]
    with pytest.raises(ValueError):
        at(rows, 31)


def test_reset_ends_request_and_missing_hp_is_not_a_death():
    rows = annotate([
        dict(packet=1, status="proposal_requires_manual_execution", target_name="A", target_steamid="2"),
        dict(packet=2, tick=32, status="awaiting_confirmation", observed_name="C"),
        dict(packet=3, status="target_lost_reset"),
    ])
    assert rows[1]["request"]["end"] == 3 and rows[2]["request"] is None
    stream = [None] + [packet(i, i == 4) for i in range(1, 5)]
    event = KillEvent(64, "A", "B", 32, "weapon_fire")
    assert alignment(rows[1], event, stream)["timing"] == "unconfirmed"
    stream[3][2].clear()
    with pytest.raises(ValueError, match="death packet"):
        alignment(rows[1], event, stream)
    with pytest.raises(ValueError, match="incomplete"):
        annotate(rows[:-1])
