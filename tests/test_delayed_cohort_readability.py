"""Safe-entry cohort remains a single-factor, source-bound descriptive check."""
import importlib.util
import json
from pathlib import Path
import sys

import pytest

SPEC=importlib.util.spec_from_file_location("safe_entry_cohort_test",Path(__file__).resolve().parents[1]/"tools/visual-eval/run_delayed_cohort_readability.py")
runner=importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name]=runner
SPEC.loader.exec_module(runner)


def test_candidate_class_restored_even_after_failure():
    original=runner.frozen.DelayedPlanner
    with pytest.raises(RuntimeError):
        with runner.candidate_class():
            assert runner.frozen.DelayedPlanner is runner.KnownDeathDwellPlanner
            raise RuntimeError("stop")
    assert runner.frozen.DelayedPlanner is original


@pytest.mark.parametrize("change",["target_player_id","action","tick","round"])
def test_h0_actual_choice_fingerprint_detects_any_execution_change(change):
    old=[{"tick":100,"round":1,"action":"KEEP","target_player_id":"A"}]
    new=[{**old[0],change:"different"}]
    assert runner.actual_choices(old)!=runner.actual_choices(new)


def test_delta_keeps_readability_and_coverage_cost_separate():
    old={"miss":2,"full_action_hold":4,"switches":8,"ordinary_short_shots":0,"emergency_short_shots":3,"ping_pong":0,"action_covered_ticks":100,"events_with_departure":2}
    new={**old,"miss":3,"emergency_short_shots":1,"full_action_hold":3}
    delta=runner.metric_delta(new,old)
    assert delta["miss"]==1 and delta["emergency_short_shots"]==-2 and delta["full_action_hold"]==-1


def old_fixture(tmp_path,monkeypatch):
    monkeypatch.setattr(runner,"OLD_ROOT",tmp_path)
    snapshot=tmp_path / "run_delayed_cohort-v1.py";snapshot.write_text("original helper bytes")
    old=runner.study.replay.fingerprint(snapshot)
    original={**old,"path":str(tmp_path/'mutable-current-helper/run_delayed_cohort.py')}
    base=tmp_path / "match";base.mkdir()
    receipt={"status":"descriptive_research_not_default","same_tick_grid":True,"same_event_ids":True,"source_files_before":[],"outputs":[],"implementation":[original]}
    (base/'study-receipt.json').write_text(json.dumps(receipt))
    return base,snapshot,receipt


def test_old_helper_bound_to_immutable_snapshot_not_current_path(tmp_path,monkeypatch):
    base,snapshot,receipt=old_fixture(tmp_path,monkeypatch)
    loaded,facts,mapping=runner.check_old(base)
    assert loaded==receipt
    assert mapping[0]["original_receipt_fact"]["path"]!=str(snapshot)
    assert mapping[0]["immutable_snapshot_fact"]["path"]==str(snapshot)
    assert any(f["path"]==str(snapshot)for f in facts)


def test_old_snapshot_hash_mismatch_refused(tmp_path,monkeypatch):
    base,snapshot,_receipt=old_fixture(tmp_path,monkeypatch)
    snapshot.write_text("different helper bytes")
    with pytest.raises(ValueError,match="snapshot"):runner.check_old(base)


def test_third_cohort_cannot_be_run_to_replace_an_eligible_loss(tmp_path):
    with pytest.raises(ValueError,match="fixed eligible"):
        runner.run_match("hltv106791",tmp_path / "out",[])
    assert runner.ELIGIBLE==("hltv106422","hltv106559")
