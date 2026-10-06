"""Empty event windows are known-empty, not permission to skip frame checks."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("delayed_tradeoff_window_v2", ROOT / "tools/visual-eval/audit_delayed_tradeoffs_v2.py")
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def row(**updates):
    measurement = {"decide_wall_ms": 2.5, "publish_tick": 10, "requested_horizon_ticks": 320,
                   "cutoff_tick": 110, "max_frame_support_tick": 90,
                   "max_event_support_tick": None, "future_event_count": 0}
    measurement.update(updates)
    return {"tick": 10, "round": 1, "meta": {"runner_measurement": measurement,
                                                "lookahead": {"planning_cutoff_tick": 100}}}


def test_legal_empty_window_keeps_null_event_span_and_validates_all_core_rows():
    result = audit.timing([row()])
    assert result["unknown_window_rows"] == 0
    assert result["empty_event_window_rows"] == 1
    assert result["validated_core_window_rows"] == 1
    assert result["input_future_span_ticks"]["n"] == 1
    assert result["input_future_span_ticks"]["p50"] == 100
    assert result["frame_support_future_span_ticks"]["p50"] == 80
    assert result["planning_future_span_ticks"]["p50"] == 90
    assert result["event_support_future_span_ticks"] == {"n": 0, "min": None, "p50": None, "p95": None, "max": None}
    window = result["windows"][0]
    assert window["status"] == "validated_empty_event_window"
    assert window["max_event_support_tick"] is None
    assert window["event_support_future_span_ticks"] is None
    assert not result["deployment_latency_verified"]


@pytest.mark.parametrize("updates", [{"max_frame_support_tick": 111}, {"publish_tick": 11},
                                     {"cutoff_tick": 331}, {"cutoff_tick": 9},
                                     {"max_frame_support_tick": 9}])
def test_empty_event_window_does_not_bypass_publish_horizon_cutoff_or_frame_bounds(updates):
    with pytest.raises(ValueError, match="Unauthorized"):
        audit.timing([row(**updates)])


def test_empty_event_window_does_not_bypass_planning_cutoff():
    entry = row()
    entry["meta"]["lookahead"]["planning_cutoff_tick"] = 111
    with pytest.raises(ValueError, match="Unauthorized planning cutoff"):
        audit.timing([entry])


def test_missing_event_support_field_is_unknown_but_still_checks_known_core_boundaries():
    entry = row()
    del entry["meta"]["runner_measurement"]["max_event_support_tick"]
    result = audit.timing([entry])
    assert result["unknown_window_rows"] == 1
    assert result["missing_event_support_field_rows"] == 1
    assert result["empty_event_window_rows"] == 0
    assert result["validated_core_window_rows"] == 1
    assert result["windows"][0]["status"] == "unknown_event_support_field"
    entry["meta"]["runner_measurement"]["max_frame_support_tick"] = 111
    with pytest.raises(ValueError, match="Unauthorized"):
        audit.timing([entry])


@pytest.mark.parametrize("key", ["cutoff_tick", "publish_tick", "requested_horizon_ticks", "max_frame_support_tick"])
def test_missing_core_measurement_field_remains_unknown(key):
    entry = row()
    del entry["meta"]["runner_measurement"][key]
    result = audit.timing([entry])
    assert result["unknown_window_rows"] == 1
    assert result["empty_event_window_rows"] == 0
    assert result["windows"][0]["missing_fields"] == [key]


def test_null_core_field_is_unknown_and_not_confused_with_legal_null_event_support():
    result = audit.timing([row(max_frame_support_tick=None)])
    assert result["unknown_window_rows"] == 1
    assert result["windows"][0]["null_required_fields"] == ["max_frame_support_tick"]
    assert result["validated_core_window_rows"] == 0


def test_numeric_event_quantiles_do_not_zero_fill_empty_windows():
    result = audit.timing([row(), row(max_event_support_tick=30, future_event_count=1)])
    assert result["event_support_future_span_ticks"]["n"] == 1
    assert result["event_support_future_span_ticks"]["p50"] == 20
    assert result["empty_event_window_rows"] == 1
    assert result["input_future_span_ticks"]["n"] == 2


def test_null_event_support_cannot_claim_nonempty_future_events():
    with pytest.raises(ValueError, match="nonempty future event count"):
        audit.timing([row(future_event_count=1)])


def test_numeric_event_support_over_cutoff_is_rejected():
    with pytest.raises(ValueError, match="Unauthorized event support window"):
        audit.timing([row(max_event_support_tick=111, future_event_count=1)])
