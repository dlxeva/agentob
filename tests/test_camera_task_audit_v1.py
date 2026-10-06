"""Independent camera-output audit: event accounting, hashes and intervals."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("camera_task_audit", ROOT / "tools/visual-eval/audit_camera_tasks_v1.py")
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


def camera(tick, player="A", number=1):
    return {"tick": tick, "round": number, "target_player_id": player}


def event(state="predict", full=True, ticks=128):
    return {"state": state, "participant_held_entire_action": full, "participant_ticks_during_action": ticks}


def dump(path, value):
    path.write_text(json.dumps(value))


def synthetic_study(tmp_path):
    """Build real files/receipts, with explicit event denominators and logs."""
    directory = tmp_path / "study"
    directory.mkdir()
    ctx = [{"tick": tick, "round_id": 1, "players": [
        {"player_id": "A", "team": "T", "alive": True},
        {"player_id": "B", "team": "CT", "alive": True}]} for tick in (0, 128, 256)]
    (directory / "context-frames.jsonl").write_text("\n".join(json.dumps(r) for r in ctx))
    for track in audit.TRACKS:
        horizon = 0 if track == "control_h0" else 5
        logs = [{**camera(tick), "input_pov": "A", "action": "KEEP", "meta": {
            "runner_measurement": {"cutoff_tick": tick+horizon*64},
            "camera_task": {"max_support_tick": tick, "adjustments": [], "task": {"evidence": []}}}}
            for tick in (0, 128, 256)]
        (directory / f"decisions_{track}.jsonl").write_text("\n".join(json.dumps(r) for r in logs))
    events = {track: {"first": event(), "second": event("miss", False, 0)} for track in audit.TRACKS}
    dump(directory / "evaluation-events.json", events)
    receipt = {"smoke_only": False, "same_tick_grid": True, "same_event_ids": True,
               "source_files": [], "implementation": [],
               "outputs": [audit.fingerprint(p) for p in sorted(directory.iterdir())],
               "metrics": {track: {"n_events": 2, "miss": 1, "full_action_hold": 1,
                                   "action_covered_ticks": 128, "ordinary_short_shots": 0,
                                   "emergency_short_shots": 0} for track in audit.TRACKS},
               "match": "synthetic-match", "match_id": "synthetic", "source_sha": "0"*64}
    dump(directory / "study-receipt.json", receipt)
    return directory, receipt


def rebind(directory, receipt):
    receipt["outputs"] = [audit.fingerprint(p) for p in sorted(directory.iterdir()) if p.name != "study-receipt.json"]
    dump(directory / "study-receipt.json", receipt)


def test_camera_intervals_are_half_open_and_query_clipped():
    log = [camera(0), camera(32, "B"), camera(64, "B"), camera(96)]
    assert audit.segments(log, 16, 64, 1) == [{"start": 16, "end": 32, "player": "A", "round": 1}, {"start": 32, "end": 64, "player": "B", "round": 1}]
    assert audit.segments(log, 32, 32, 1) == []
    assert audit.segments(log, 64, 96, 1) == [{"start": 64, "end": 96, "player": "B", "round": 1}]


def test_segments_do_not_bridge_round_gap_or_merge_across_equal_boundary():
    assert audit.segments([camera(0), camera(32), camera(64, number=2), camera(96, number=2)], 0, 96) == [
        {"start": 0, "end": 32, "player": "A", "round": 1}, {"start": 64, "end": 96, "player": "A", "round": 2}]
    # Equal tick is legal as a per-round boundary representation; the two
    # occupied intervals must not become a single cross-round camera shot.
    assert audit.segments([camera(0), camera(32), camera(32, number=2), camera(64, number=2)], 0, 64) == [
        {"start": 0, "end": 32, "player": "A", "round": 1}, {"start": 32, "end": 64, "player": "A", "round": 2}]


def test_selected_round_never_uses_other_round_camera():
    log = [camera(0), camera(32), camera(64, "B", 2), camera(96, "B", 2)]
    assert audit.segments(log, 0, 96, 2) == [{"start": 64, "end": 96, "player": "B", "round": 2}]


def test_camera_at_includes_new_target_at_exact_switch_tick():
    log = [camera(0), camera(32, "B"), camera(64, "C")]
    assert audit.camera_at(log, [0, 32, 64], -1) is None
    assert audit.camera_at(log, [0, 32, 64], 31) == "A"
    assert audit.camera_at(log, [0, 32, 64], 32) == "B"


def test_event_delta_reports_both_sides_when_net_counts_are_zero():
    before = {"a": event("miss", False, 0), "b": event("predict", True, 128), "c": event()}
    after = {"a": event("react", True, 128), "b": event("miss", False, 0), "c": event()}
    result = audit.event_delta(before, after)
    assert result["full_gains"] == ["a"] and result["full_losses"] == ["b"]
    assert result["miss_gains"] == ["a"] and result["miss_losses"] == ["b"]
    assert result["coverage_gains"] == [{"event_id": "a", "delta_ticks": 128}]
    assert result["coverage_losses"] == [{"event_id": "b", "delta_ticks": -128}]
    assert result["counts"]["full_gains"]-result["counts"]["full_losses"] == 0


def test_event_denominator_drift_rejected():
    with pytest.raises(ValueError, match="denominator"):
        audit.event_delta({"a": event()}, {"b": event()})


def test_hash_verification_reads_actual_file_and_rejects_drift(tmp_path):
    path = tmp_path / "source.json"
    path.write_text("{}")
    binding = audit.fingerprint(path)
    audit.verify(binding)
    path.write_text('{"changed":true}')
    with pytest.raises(ValueError, match="drift"):
        audit.verify(binding)


def test_actual_output_hash_drift_rejected_by_match_audit(tmp_path):
    directory, receipt = synthetic_study(tmp_path)
    audit.audit_match(directory)
    with (directory / "decisions_wait_h5.jsonl").open("a") as stream:
        stream.write("\n")
    with pytest.raises(ValueError, match="drift"):
        audit.audit_match(directory)


def test_absolute_miss_and_full_must_be_recomputed_even_if_net_deltas_match(tmp_path):
    directory, receipt = synthetic_study(tmp_path)
    # Every claimed metric has the same wrong offset. Relative deltas alone
    # still agree, so the audit must count the bound event table itself.
    for metric in receipt["metrics"].values():
        metric["miss"] = 2
        metric["full_action_hold"] = 2
    dump(directory / "study-receipt.json", receipt)
    with pytest.raises(ValueError, match="[Mm]iss|[Ff]ull|count"):
        audit.audit_match(directory)


def test_miss_gain_net_must_match_reported_metric_delta(tmp_path):
    directory, receipt = synthetic_study(tmp_path)
    receipt["metrics"]["wait_h5"]["miss"] = 0
    dump(directory / "study-receipt.json", receipt)
    with pytest.raises(ValueError, match="[Mm]iss|count"):
        audit.audit_match(directory)


def test_legal_metric_changes_are_derived_from_per_event_gains_and_losses(tmp_path):
    directory, receipt = synthetic_study(tmp_path)
    full = audit.read(directory / "evaluation-events.json")
    full["wait_h5"]["second"] = event("react", True, 128)
    dump(directory / "evaluation-events.json", full)
    receipt["metrics"]["wait_h5"].update(miss=0, full_action_hold=2, action_covered_ticks=256)
    rebind(directory, receipt)
    summary, _ = audit.audit_match(directory)
    assert summary["event_deltas"]["wait_h5"]["miss_gains"] == ["second"]
    assert summary["event_deltas"]["wait_h5"]["full_gains"] == ["second"]


def test_dead_current_camera_rejected_independently_of_planner_claim(tmp_path):
    directory, receipt = synthetic_study(tmp_path)
    path = directory / "context-frames.jsonl"
    contexts = audit.rows(path)
    contexts[1]["players"][0]["alive"] = False
    path.write_text("\n".join(json.dumps(r) for r in contexts))
    rebind(directory, receipt)
    with pytest.raises(ValueError, match="Dead current camera"):
        audit.audit_match(directory)


def short_log_and_contexts(dead=False, other_round=False):
    log = [{**camera(0), "action": "SWITCH"}, {**camera(32, "B", 2 if other_round else 1), "action": "SWITCH"}]
    contexts = {32: {"players": [{"player_id": "A", "alive": not dead}, {"player_id": "B", "alive": True}]}}
    return log, contexts


def test_ordinary_short_is_recomputed_instead_of_trusting_zero_flag():
    log, contexts = short_log_and_contexts()
    metric = {"n_events": 0, "miss": 0, "full_action_hold": 0, "action_covered_ticks": 0,
              "ordinary_short_shots": 0, "emergency_short_shots": 0}
    with pytest.raises(ValueError, match="ordinary_short_shots"):
        audit.verify_metrics(metric, {}, log, contexts)
    metric["ordinary_short_shots"] = 1
    assert audit.verify_metrics(metric, {}, log, contexts)["ordinary_short_shots"] == 1


def test_dead_recovery_and_new_round_are_not_ordinary_short_shots():
    metric = {"n_events": 0, "miss": 0, "full_action_hold": 0, "action_covered_ticks": 0,
              "ordinary_short_shots": 0, "emergency_short_shots": 1}
    log, contexts = short_log_and_contexts(dead=True)
    assert audit.verify_metrics(metric, {}, log, contexts)["emergency_short_shots"] == 1
    log, contexts = short_log_and_contexts(other_round=True)
    metric["emergency_short_shots"] = 0
    assert audit.verify_metrics(metric, {}, log, contexts)["ordinary_short_shots"] == 0


def case_bundle(tmp_path):
    directory = tmp_path / "cases"
    directory.mkdir()
    source = tmp_path / "source.txt"
    source.write_text("source")
    builder = tmp_path / "builder.py"
    builder.write_text("# builder")
    case = directory / "CASE-1.json"
    dump(case, {"source_bindings": [audit.fingerprint(source)]})
    dump(directory / "manifest.json", {"case_count": 1, "source_bindings": [audit.fingerprint(source)],
                                       "outputs": [audit.fingerprint(case)], "builder": audit.fingerprint(builder)})
    return directory, case, source


def test_case_source_and_case_output_drift_rejected(tmp_path):
    directory, case, source = case_bundle(tmp_path)
    assert audit.verify_case_sources(directory) == [case]
    source.write_text("source changed")
    with pytest.raises(ValueError, match="drift"):
        audit.verify_case_sources(directory)


def test_case_changed_window_cannot_silently_pass_hash_audit(tmp_path):
    directory, case, _ = case_bundle(tmp_path)
    card = audit.read(case)
    card["window"] = [0, 99999]
    dump(case, card)
    with pytest.raises(ValueError, match="drift"):
        audit.verify_case_sources(directory)


def test_case_added_without_manifest_membership_rejected(tmp_path):
    directory, _, _ = case_bundle(tmp_path)
    dump(directory / "ADDED.json", {"source_bindings": []})
    with pytest.raises(ValueError, match="count drift"):
        audit.verify_case_sources(directory)
