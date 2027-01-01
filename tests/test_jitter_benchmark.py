import pytest

from tools.cs2.jitter_benchmark import measure, schedule


@pytest.mark.parametrize("h", [0, 10, 20])
def test_deadline_inclusive_and_duplicates(h):
    clean = measure(h, schedule(30-h))
    assert clean["decisions"] == 240 and clean["short"] == 0
    repeated = measure(h, schedule(30-h, duplicate=True))
    assert repeated["duplicates_ignored"] > 0
    assert dict(repeated, duplicates_ignored=0) == clean


@pytest.mark.parametrize("h,lag,short,minimum", [
    (10, 15, 0, 10), (20, 15, 10, 15), (10, 25, 10, 5), (20, 25, 30, 5),
])
def test_late_frame_shortens_horizon_then_recovers(h, lag, short, minimum):
    result = measure(h, schedule(lag))
    assert result["decisions"] == 240 and result["short"] == short
    assert result["min_available_seconds"] == minimum


@pytest.mark.parametrize("lag", [35, None])
def test_never_publish_past_gap(lag):
    result = measure(20, schedule(lag))
    assert result["first_hold_publish_seconds"] == 60
    assert result["decisions"] == 120 and result["short"] == 40
    assert result["min_available_seconds"] == 0


def test_no_source_or_future_arrival():
    assert measure(10, [])["decisions"] == 0
    with pytest.raises(ValueError):
        measure(10, [(0, 32)])
