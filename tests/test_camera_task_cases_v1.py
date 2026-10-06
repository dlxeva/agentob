"""Contract tests for source-derived candidate task references."""
import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("camera_task_cases", ROOT / "tools/visual-eval/build_camera_task_cases_v1.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def row(tick, target="A", round_number=1):
    return {"tick": tick, "round": round_number, "target_player_id": target, "action": "KEEP"}


def test_compound_fact_requires_final_support():
    unit = {"start_tick": 90, "max_support_tick": 200}
    assert not module.permitted(unit, 100, 0, 64, 500)
    assert module.permitted(unit, 100, 5, 64, 500)


def test_round_end_caps_permission_and_missing_support_stays_unknown():
    assert not module.permitted({"max_support_tick": 501}, 100, 30, 64, 500)
    assert not module.permitted({"max_support_tick": None}, 100, 30, 64, 500)
    assert module.permitted({"max_support_tick": 500}, 100, 30, 64, 500)


def test_clip_actual_segments_and_merge_same_target():
    segments = module.camera_segments([row(0), row(32), row(64, "B"), row(96, "B")], 16, 80, 1)
    assert [(s["start_tick"], s["end_tick"], s["target_player_id"]) for s in segments] == [(16, 64, "A"), (64, 80, "B")]
    assert segments[0]["source_entry_tick"] == 0


def test_missing_start_and_terminal_anchor_are_rejected():
    with pytest.raises(ValueError, match="incomplete camera"):
        module.camera_segments([row(32), row(96)], 16, 64, 1)
    with pytest.raises(ValueError, match="end"):
        module.camera_segments([row(0), row(32)], 0, 64, 1)


def test_duplicate_or_reverse_ticks_rejected():
    with pytest.raises(ValueError, match="monotonic"):
        module.camera_segments([row(0), row(32), row(32), row(96)], 0, 64, 1)


def test_exposure_is_half_open_and_only_requested_participants():
    segments = module.camera_segments([row(0), row(32, "B"), row(96)], 0, 64, 1)
    assert module.exposure(segments, ["A"], 16, 48) == 16
    assert module.exposure(segments, ["B"], 16, 48) == 16


def test_hash_drift_is_rejected(tmp_path):
    source = tmp_path / "source.json"
    source.write_text("{}")
    binding = module.fingerprint(source)
    assert module.verify_binding(binding) == binding
    source.write_text('{"changed":true}')
    with pytest.raises(ValueError, match="hash drift"):
        module.verify_binding(binding)


def test_output_protection_precedes_source_reads(tmp_path):
    (tmp_path / "accepted.json").write_text("{}")
    with pytest.raises(ValueError, match="preserve accepted"):
        module.build(tmp_path, tmp_path / "missing_root")


def test_hypotheses_do_not_become_human_acceptance():
    assert {s["topic"] for s in module.SPECS} == {"waiting", "defensive_context", "multiple_stories"}
    for topic in {s["topic"] for s in module.SPECS}:
        assert any(s["role"].startswith("counterexample") for s in module.SPECS if s["topic"] == topic)
    assert sum("external_window" in s for s in module.SPECS) == 1


def test_published_reference_contract_if_present():
    # Optional read-only integration assertion: build is run explicitly, not by
    # unit tests, and this check never changes the existing evidence bundle.
    output = module.DEFAULT_OUTPUT
    if not (output / "manifest.json").exists():
        pytest.skip("explicit case build not present")
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["case_count"] == 7
    assert manifest["unique_existing_pool_stories"] == 5
    assert manifest["human_accepted_case_count"] == 0
    for binding in manifest["outputs"]:
        module.verify_binding(binding)
    for path in output.glob("*.json"):
        if path.name == "manifest.json":
            continue
        card = json.loads(path.read_text())
        assert card["hypothesis"]["acceptance"] is None
        assert card["human_quality_annotation"] is None
        assert card["round_bounds"][0] <= card["window"][0] < card["window"][1] <= card["round_bounds"][1]
        assert all(u["max_support_tick"] <= card["publish_tick"] for u in card["source_information_units"] if u["permissions"]["h0"])
