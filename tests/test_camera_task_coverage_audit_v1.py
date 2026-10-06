import importlib.util
from pathlib import Path


spec = importlib.util.spec_from_file_location("coverage_audit", Path(__file__).resolve().parents[1] / "tools/visual-eval/audit_camera_task_coverage_v1.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def test_death_tick_switch_does_not_erase_entire_action_or_add_departure():
    log = [{"tick": 0, "target_player_id": "A"}, {"tick": 128, "target_player_id": "X"}]
    event = {"event_start_tick": 64, "peak_tick": 128, "killer": "A", "victim": "B"}
    result = audit.count(log, event)
    assert result == {"participant_ticks_during_action": 64, "participant_exits_during_action": 0,
                      "action_window_ticks": 64, "participant_held_entire_action": True}


def test_middle_departure_is_counted_even_if_returned_before_death():
    log = [{"tick": 0, "target_player_id": "A"}, {"tick": 32, "target_player_id": "X"},
           {"tick": 96, "target_player_id": "B"}]
    event = {"event_start_tick": 0, "peak_tick": 128, "killer": "A", "victim": "B"}
    result = audit.count(log, event)
    assert result["participant_ticks_during_action"] == 64
    assert result["participant_exits_during_action"] == 1
    assert result["participant_held_entire_action"] is False


def test_window_clips_to_first_actual_decision_and_zero_window_is_not_full():
    log = [{"tick": 64, "target_player_id": "A"}]
    event = {"event_start_tick": 0, "peak_tick": 64, "killer": "A", "victim": "B"}
    result = audit.count(log, event)
    assert result["action_window_ticks"] == 0
    assert result["participant_held_entire_action"] is False
