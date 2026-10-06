"""Delayed research export preserves causal menus and paired event clocks."""
import copy
import importlib.util
import json
from pathlib import Path
import sys

import pytest

spec = importlib.util.spec_from_file_location("run_delayed_study", Path(__file__).parents[1] / "tools/visual-eval/run_delayed_study.py")
runner = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = runner
spec.loader.exec_module(runner)
from agentob.engines.delayed_director import PlanningFrame
from agentob.engines.lookahead_input import EventWindowSource


def test_menu_includes_actual_view_options_but_excludes_dead_players():
    row = {"target_player_id": "A", "all_candidates": [
        {"player_id": "B", "participants": ["D"], "pov_options": [{"player_id": "C"}, {"player_id": "dead"}]}]}
    assert runner.causal_menu(row, ("A", "B", "C", "D")) == ("A", "B", "C")


@pytest.mark.parametrize("change", ["tick", "round", "missing"])
def test_grid_mismatch_cannot_be_reported_as_paired_gain(change):
    baseline = [{"tick": 100, "round": 1}, {"tick": 132, "round": 1}]
    candidate = copy.deepcopy(baseline)
    if change == "missing":
        candidate.pop()
    else:
        candidate[1][change] += 1
    with pytest.raises(ValueError, match="clock"):
        runner.validate_grid({"baseline": baseline, "h5": candidate})


def test_future_window_never_imports_neighboring_round_events():
    rows = [{"tick": 120, "round": 1, "event_name": "weapon_fire", "user_name": "A", "weapon": "ak47"},
            {"tick": 170, "round": 2, "event_name": "player_death", "attacker_name": "B", "user_name": "C"},
            {"tick": 210, "round": 2, "event_name": "weapon_fire", "user_name": "B", "weapon": "ak47"}]
    sources = runner.round_event_sources(rows, {1: (100, 150), 2: (200, 250)})
    window = sources[1].window(100, 30 * 64)
    assert [e.tick for e in window.events] == [120]
    assert window.cutoff_tick == 150


def test_nullable_raw_round_does_not_silently_empty_future_facts():
    rows = [{"tick": 120, "round": None, "event_name": "weapon_fire", "user_name": "A", "weapon": "ak47"},
            {"tick": 140, "round": None, "event_name": "player_death", "attacker_name": "A", "user_name": "B"}]
    sources = runner.round_event_sources(rows, {1: (100, 150)})
    assert [e.tick for e in sources[1].window(100, 320).events] == [120, 140]


def test_stable_source_order_survives_menu_filtering():
    row = {"target_player_id": "Alpha", "all_candidates": [{"player_id": "Zulu", "pov_options": [{"player_id": "Mike"}]}]}
    assert runner.causal_menu(row, ("Zulu", "Mike", "Alpha")) == ("Zulu", "Mike", "Alpha")


def test_emergency_string_does_not_become_letters_or_ordinary_flash():
    rows = [{"tick": 100, "round": 1, "target_player_id": "A", "action": "SWITCH", "blocked_by": []},
            {"tick": 132, "round": 1, "target_player_id": "B", "action": "SWITCH", "blocked_by": "dead_or_invalid_camera"}]
    _r, _e, stats = runner.evaluate_track([], rows, "match", {1: (100, 150)}, "h5", "test")
    assert stats["ordinary_short_shots"] == 0
    assert stats["emergency_short_shots"] == 1


def test_planner_receives_only_authorized_frames_and_observed_past(monkeypatch):
    import agentob.engines.delayed_director as planner_module
    records = []

    class Spy:
        def __init__(self, config):
            assert config.scope == "live"

        def decide(self, frame, future, window, observed_events=()):
            records.append((frame.tick, [f.tick for f in future], window.cutoff_tick, [e.tick for e in observed_events]))
            assert all(frame.tick < f.tick <= window.cutoff_tick and f.round_id == frame.round_id for f in future)
            assert all(e.tick <= frame.tick for e in observed_events)
            return {"target_player_id": "A", "action": "KEEP", "reason_codes": [], "blocked_by": [], "meta": {}}

    monkeypatch.setattr(planner_module, "DelayedPlanner", Spy)
    frames = [PlanningFrame(tick=t, round_id=r, live_players=("A",), baseline_target="A", menu=("A",))
              for t, r in ((100, 1), (132, 1), (420, 1), (800, 2))]
    sources = {1: EventWindowSource([{"tick": 90, "event_name": "weapon_fire", "user_name": "A", "weapon": "ak47"}], 500),
               2: EventWindowSource([], 900)}
    rows = runner.run_planner(frames, sources, {1: (90, 500), 2: (800, 900)}, horizon=5, scope="live")
    assert records[0] == (100, [132, 420], 420, [90])
    assert records[2] == (420, [], 500, [])
    assert [r["tick"] for r in rows] == [100, 132, 420, 800]


def test_invalid_planner_target_refused(monkeypatch):
    import agentob.engines.delayed_director as planner_module

    class Bad:
        def __init__(self, config):
            pass

        def decide(self, *args, **kwargs):
            return {"target_player_id": "dead"}

    monkeypatch.setattr(planner_module, "DelayedPlanner", Bad)
    frame = PlanningFrame(100, 1, ("A",), "A", ("A",))
    with pytest.raises(ValueError, match="dead"):
        runner.run_planner([frame], {1: EventWindowSource([], 150)}, {1: (100, 150)}, horizon=0, scope="live")


def test_reported_support_beyond_actual_cutoff_is_refused(monkeypatch):
    import agentob.engines.delayed_director as planner_module

    class Leaking:
        def __init__(self, config):
            pass

        def decide(self, *args, **kwargs):
            return {"target_player_id": "A", "action": "KEEP", "meta": {"lookahead": {"max_support_tick": 151}}}

    monkeypatch.setattr(planner_module, "DelayedPlanner", Leaking)
    frame = PlanningFrame(100, 1, ("A",), "A", ("A",))
    with pytest.raises(ValueError, match="unauthorized support"):
        runner.run_planner([frame], {1: EventWindowSource([], 150)}, {1: (100, 150)}, horizon=5, scope="live")


def test_reuses_event_start_and_action_continuity_contract():
    from event_window import KillEvent
    rows = [{"tick": t, "round": 1, "target_player_id": target, "action": "SWITCH", "blocked_by": []}
            for t, target in ((100, "A"), (132, "C"), (164, "B"), (196, "B"))]
    event = KillEvent(tick=180, killer="A", victim="B", event_start_tick=120, start_source="weapon_fire")
    result, full, stats = runner.evaluate_track([event], rows, "match", {1: (100, 196)}, "h5", "test")
    assert result["events"][0]["event_start_tick"] == 120
    assert full["match:180:B"]["participant_ticks_during_action"] == 28
    assert full["match:180:B"]["participant_exits_during_action"] == 1
    assert stats["full_action_hold"] == 0
    # An early entry followed by departure may still have predict classification.
    assert result["events"][0]["state"] == "predict"


def test_cache_tampering_refused_before_parse_or_replay(tmp_path):
    demo = tmp_path / "demo.dem"
    demo.write_bytes(b"demo")
    status = {"config": {"tick_rate": 64}, "demo": runner.replay.fingerprint(demo), "stages": {}}
    (tmp_path / "status.json").write_text(json.dumps(status))
    demo.write_bytes(b"other")
    with pytest.raises(ValueError, match="mismatch"):
        runner.load_cache(tmp_path)


def test_cache_incomplete_stage_refused(tmp_path):
    demo = tmp_path / "demo.dem"
    demo.write_bytes(b"demo")
    status = {"config": {"tick_rate": 64}, "demo": runner.replay.fingerprint(demo),
              "stages": {"parse": {"state": "running", "files": []}}}
    (tmp_path / "status.json").write_text(json.dumps(status))
    with pytest.raises(ValueError, match="incomplete"):
        runner.load_cache(tmp_path)


def test_run_cannot_overwrite_cache_or_existing_result(tmp_path):
    existing = tmp_path / "existing"
    existing.mkdir()
    with pytest.raises(ValueError, match="fresh"):
        runner.run(tmp_path, existing)
