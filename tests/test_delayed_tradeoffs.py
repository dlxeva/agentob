"""Boundary checks for offline diagnostics; no planner execution or new trials."""
import importlib.util
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("delayed_tradeoff_audit", ROOT / "tools/visual-eval/audit_delayed_tradeoffs_v1.py")
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def event(eid, lo, hi, players, rn=1):
    return {"id": eid, "round": rn, "start": lo, "end": hi, "participants": players}


def track(choices, end=100):
    return audit.Track([{"tick": tick, "round": 1, "target_player_id": name} for tick, name in choices], {1: (0, end)})


def test_shared_participant_overlaps_are_one_story_not_independent_lines():
    events = [event("a", 10, 40, ["x", "y"]), event("b", 30, 60, ["x", "z"]),
              event("c", 20, 50, ["u", "v"])]
    result = audit.multi_line(events, {"h0": track([(0, "x")])})
    assert result["story_count"] == 2
    assert result["multi_line_pair_count"] == 1
    assert result["multi_line_episode_count"] == 1
    assert result["episodes"][0]["independent_pair_samples"] is False
    assert result["pairs"][0]["horizons"]["h0"]["lost_event_ids"] == ["c"]


def test_multi_line_partial_both_neither_and_peak_only_are_distinguished():
    events = [event("a", 10, 40, ["x", "y"]), event("b", 10, 40, ["u", "v"])]
    result = audit.multi_line(events, {"both": track([(0, "x"), (25, "u")]),
                                     "neither": track([(0, "other")]),
                                     "peak_only": track([(0, "other"), (40, "x")])})
    metrics = result["pairs"][0]["horizons"]
    assert metrics["both"]["choice"] == "both_partial"
    assert metrics["both"]["a_exposure_ticks"] + metrics["both"]["b_exposure_ticks"] == 30
    assert metrics["neither"]["choice"] == "neither"
    assert sorted(metrics["neither"]["lost_event_ids"]) == ["a", "b"]
    assert metrics["peak_only"]["choice"] == "neither"
    assert metrics["peak_only"]["lost_event_ids"] == ["b"]


def test_group_exposure_does_not_double_count_overlapping_windows():
    camera = track([(0, "x")])
    assert camera.exposure([event("a", 10, 40, ["x"]), event("b", 30, 60, ["x"])], 0, 100, 1) == 50
    assert camera.exposure([event("a", 10, 60, ["x"]), event("b", 30, 40, ["x"])], 0, 100, 1) == 50
    assert audit.multi_line([event("a", 10, 20, ["x"]), event("b", 20, 30, ["y"])], {"h0": camera})["multi_line_pair_count"] == 0


def test_action_identity_drift_and_raw_mismatch_fail_closed():
    raw = {(40, "y"): {"attacker_name": "x"}}
    base = {"e": {"killer": "x", "victim": "y", "event_start_tick": 10, "peak_tick": 40}}
    evaluation = {f"h{h}": base for h in audit.HORIZONS}
    assert len(audit.fixed_events(evaluation, {1: (0, 100)}, raw)) == 1
    evaluation["h5"] = {"e": {**base["e"], "event_start_tick": 9}}
    with pytest.raises(ValueError, match="denominator"):
        audit.fixed_events(evaluation, {1: (0, 100)}, raw)
    evaluation["h5"] = base
    with pytest.raises(ValueError, match="raw death"):
        audit.fixed_events(evaluation, {1: (0, 100)}, {})


def timing_row(tick, elapsed, cutoff, requested=320):
    return {"tick": tick, "round": 1, "meta": {"runner_measurement": {
        "decide_wall_ms": elapsed, "publish_tick": tick, "requested_horizon_ticks": requested,
        "cutoff_tick": cutoff, "max_event_support_tick": tick, "max_frame_support_tick": cutoff},
        "lookahead": {"planning_cutoff_tick": cutoff}}}


def test_timing_reports_actual_clipped_windows_and_offline_scope():
    result = audit.timing([timing_row(0, 2, 320), timing_row(10, 8, 100), timing_row(20, 4, 100)])
    assert result["decide_wall_ms"]["p50"] == 4
    assert result["decide_wall_ms"]["p95"] == pytest.approx(7.6)
    assert result["clipped_input_window_rows"] == 2
    assert result["windows"][1]["input_cutoff_tick"] == 100
    assert result["windows"][1]["requested_until_tick"] == 330
    assert not result["deployment_latency_verified"]
    assert not result["actual_over_budget_fallback_verified"]
    with pytest.raises(ValueError, match="Unauthorized"):
        audit.timing([timing_row(0, 2, 321)])


def suspense_fixture(winner="CT", health=100, side="TERRORIST"):
    frames = [{"tick": 20, "round": 1, "live_players": ["x", "y"]},
              {"tick": 30, "round": 1, "live_players": ["x", "y"]}]
    raw = [{"tick": 16, "round": 1, "name": "x", "team_name": "CT", "is_alive": True, "health": health},
           {"tick": 16, "round": 1, "name": "y", "team_name": side, "is_alive": True, "health": 100}]
    events = [{"type": "round_start", "tick": 0, "round": 1},
              {"type": "round_end", "tick": 80, "round": 1, "winner": winner}]
    teams = {"1": {"x": "CT", "y": audit.norm_side(side)}}
    return frames, raw, events, teams


def test_genuine_1v1_winner_entry_and_loser_exposure_are_calibration():
    frames, raw, events, teams = suspense_fixture()
    result = audit.suspense(frames, raw, events, teams,
                            {"h0": track([(0, "y"), (30, "x")]), "h30": track([(0, "x")])}, {1: (0, 100)})
    assert result["verified_stage_count"] == 1
    metrics = result["stages"][0]["horizons"]
    assert not metrics["h0"]["selected_subsequent_winner_at_entry"]
    assert metrics["h0"]["loser_had_any_camera"]
    assert metrics["h30"]["selected_subsequent_winner_at_entry"]
    assert not metrics["h30"]["loser_had_any_camera"]


@pytest.mark.parametrize("options,reason", [({"winner": None}, "unknown_round_winner"),
                                          ({"health": 0}, "unknown_or_conflicting_raw_alive_flags"),
                                          ({"side": None}, "unknown_roster_team")])
def test_suspense_insufficient_winner_alive_or_side_is_unknown(options, reason):
    frames, raw, events, teams = suspense_fixture(**options)
    result = audit.suspense(frames, raw, events, teams, {"h0": track([(0, "x")])}, {1: (0, 100)})
    assert result["verified_stage_count"] == 0
    assert result["unknown_stage_count"] == 1
    assert result["stages"][0]["unknown_reason"] == reason
    assert result["stages"][0]["horizons"] == {}


def test_same_side_survivors_are_not_a_1v1():
    frames, raw, events, teams = suspense_fixture(side="CT")
    assert audit.suspense(frames, raw, events, teams, {"h0": track([(0, "x")])}, {1: (0, 100)})["verified_stage_count"] == 0


def test_observed_death_can_correct_sample_flags_without_using_future_death():
    frames, raw, events, teams = suspense_fixture()
    raw.append({"tick": 16, "round": 1, "name": "z", "team_name": "CT", "is_alive": True, "health": 100})
    teams["1"]["z"] = "CT"
    events.append({"type": "player_death", "tick": 20, "user_name": "z"})
    result = audit.suspense(frames, raw, events, teams, {"h0": track([(0, "x")])}, {1: (0, 100)})
    assert result["verified_stage_count"] == 1
    events[-1]["tick"] = 31
    result = audit.suspense(frames, raw, events, teams, {"h0": track([(0, "x")])}, {1: (0, 100)})
    assert result["verified_stage_count"] == 0
    assert result["stages"][0]["unknown_reason"] == "raw_and_planning_roster_mismatch"


def test_old_new_comparison_lists_sacrificed_event_and_rejects_changed_story_windows():
    events = [event("a", 10, 40, ["x", "y"]), event("b", 10, 40, ["u", "v"])]
    def result(target):
        tracks = {f"h{h}": track([(0, target)]) for h in audit.HORIZONS}
        return {"demo_sha256": "same-demo", "multi_line": audit.multi_line(events, tracks),
                "suspense": {"summary": {key: {} for key in tracks}},
                "offline_timing": {key: {"decide_wall_ms": {}} for key in tracks}}
    current, prior = result("u"), result("x")
    delta = audit.compare_group(current, prior)["h10"]
    assert delta["lost_event_ids_added"] == ["a"]
    assert delta["lost_event_ids_removed"] == ["b"]
    assert len(delta["changed_overlap_pairs"]) == 1
    current["multi_line"]["stories"][0]["start"] = 9
    with pytest.raises(ValueError, match="story denominator"):
        audit.compare_group(current, prior)


def test_unknown_timing_does_not_become_zero_latency_or_valid_window():
    result = audit.timing([{"tick": 10, "round": 1, "meta": {}}])
    assert result["missing_or_invalid_timing_rows"] == 1
    assert result["unknown_window_rows"] == 1
    assert result["decide_wall_ms"]["p50"] is None
    assert result["input_future_span_ticks"]["n"] == 0
