import time

import pytest

from tools.cs2.windows_demo_probe import check_status, sample_tick, target_command


PAIR = "CGameRules - paused on tick 49004\nCGameRules - unpaused on tick 49004, pause duration was 0 ticks"


def test_native_sample():
    assert sample_tick(PAIR, 46814, 2158) == 2190


@pytest.mark.parametrize("sample", [
    "", PAIR * 2, PAIR.replace("0 ticks", "1 ticks"),
    PAIR.replace("on tick 49004", "on tick 49005", 1),
    "Demo Skipping" + PAIR,
])
def test_reject_uncertain_clock(sample):
    with pytest.raises(ValueError):
        sample_tick(sample, 46814, 2158)


@pytest.mark.parametrize("last", [2190, 2191, 1900])
def test_reject_clock_jump(last):
    with pytest.raises(ValueError):
        sample_tick(PAIR, 46814, last)


def test_target_validation():
    assert target_command("1", {"1": "apEX"}) == "spec_player apEX"
    for names in [{"1": "x;quit"}, {"1": "x", "2": "X"}, {"1": "a\nb"}]:
        with pytest.raises(ValueError):
            target_command("1", names)


def test_gsi_must_be_fresh_and_real():
    ids = set(map(str, range(10)))
    status = dict(roster=[dict(steamid=i, name="p" + i) for i in ids],
                  observed={"steamid": "1"}, map={"name": "de_mirage"},
                  last_received_monotonic=time.monotonic())
    assert check_status(status, ids)["1"] == "p1"
    for change in [dict(simulation={}), dict(map=None), dict(roster=[]),
                   dict(last_received_monotonic=time.monotonic() - 4)]:
        with pytest.raises(ValueError):
            check_status({**status, **change}, ids)
