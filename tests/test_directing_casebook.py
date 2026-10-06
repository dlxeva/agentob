"""Candidate extraction must preserve source identity and incomplete judgments."""
import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location("casebook", Path(__file__).resolve().parents[1] / "tools/visual-eval/build_directing_casebook.py")
casebook = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(casebook)


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload))
    return casebook.fingerprint(path)


@pytest.fixture
def cache(tmp_path):
    root = tmp_path / "library/cache"
    export, page = root / "export", root / "build/director.html"
    rows = [{"tick":tick, "round":1, "target_player_id":"a" if tick < 1000 else "b", "action":"SWITCH" if tick in {0, 1000} else "KEEP", "reason_codes":[], "blocked_by":[]} for tick in range(0, 15000, 32)]
    comparison = {"meta":{"source_sha":"demo-sha", "tick_rate":64, "match":"fixture"}, "tracks":{"rule":{"rows":rows}}}
    world = {"meta":{"demoSha":"demo-sha", "tickRate":64}, "roundBounds":{"1":[0,15000]}, "players":[{"name":"a"},{"name":"b"}], "weapons":["AK-47"], "frames":[[1,[tick,0,0,100,1,0,0,1,100,0,100,1,0,0,0]] for tick in range(0,15000,16)], "kills":[{"tick":5000,"r":1,"a":"a","v":"b","assist":None}], "grenades":{"throws":[],"c4_events":[]}}
    world["grenades"]["freeze"] = {"snapshot_tick":{"1":10}, "loadout":{"1":{"a":{"balance":100,"weapons":["AK-47"]}}}}
    files = [write(export / "comparison.json", comparison), write(export / "comparison-world.json", world)]
    page.parent.mkdir(parents=True); page.write_text("<html>source page</html>")
    write(root / "status.json", {"state":"complete", "cache_key":"cache", "demo":{"sha256":"demo-sha"}, "result_dir":str(page.parent), "stages":{"export":{"product":str(export),"files":files},"build":{"files":[casebook.fingerprint(page)]}}})
    return root


def seed(**overrides):
    return {"case_id":"SEED", "match":"fixture", "round":1, "start_tick":4800, "end_tick":5500, "categories":["ACTION"], **overrides}


def test_source_hash_drift_refused(cache):
    (cache / "export/comparison.json").write_text("changed")
    with pytest.raises(ValueError, match="drift"):
        casebook.load_cache(cache)


def test_demo_clock_and_identity_must_match(cache):
    status_path = cache / "status.json"
    status = json.loads(status_path.read_text())
    p = cache / "export/comparison-world.json"
    world = json.loads(p.read_text()); world["meta"]["tickRate"] = 128
    status["stages"]["export"]["files"][1] = write(p, world)
    write(status_path, status)
    with pytest.raises(ValueError, match="clocks disagree"):
        casebook.load_cache(cache)


@pytest.mark.parametrize("changes", [{"start_tick":-1}, {"end_tick":16000}, {"end_tick":4800}, {"round":2}, {"start_tick":True}, {"categories":["invented"]}])
def test_illegal_windows_rejected(cache, changes):
    with pytest.raises(ValueError):
        casebook.select_windows([casebook.load_cache(cache)], [seed(**changes)], 3, 1)


def test_seed_aliases_merge_without_double_counting(cache):
    windows, missing = casebook.select_windows([casebook.load_cache(cache)], [seed(), seed(case_id="OTHER", start_tick=5400, end_tick=6000)], 4, 10)
    assert len(windows) == 4 and not missing
    assert windows[0]["start_tick"] == 4800 and windows[0]["end_tick"] == 6000
    assert {s["case_id"] for s in windows[0]["seed_aliases"]} == {"SEED", "OTHER"}
    for i, a in enumerate(windows):
        for b in windows[i+1:]:
            assert a["end_tick"] <= b["start_tick"] or b["end_tick"] <= a["start_tick"]


def test_duplicate_demo_sources_do_not_multiply_samples(cache):
    assert len(casebook.discover([cache, cache])) == 1


def test_unknowns_and_gaps_remain_explicit(cache, tmp_path):
    out = tmp_path / "derived/run"
    result = casebook.build([casebook.load_cache(cache)], out, seeds=[seed()], count=4, allowed_output_root=tmp_path / "derived")
    payload = json.loads((out / "casebook.json").read_text())
    assert result["actual_count"] == 4 and result["is_gold_standard"] is False
    assert result["coverage_gaps"]["BREAK"] == "no selected mechanical evidence"
    card = payload["cases"][0]
    assert card["causal_review"]["outcome_knowledge"] == "known_outcome"
    assert card["causal_review"]["first_record_saved_before_reveal"] is False
    assert card["acceptability"]["acceptable_path_families"] == []
    assert all(v is None for v in card["presentation_review"]["judgments"].values())
    assert card["adjudication"]["annotator_and_evidence_role"]["human_annotation"] is None
    assert card["is_completed_annotation"] is False
    assert card["evidence"]["posthoc_outcomes"][0]["tick"] == 5000
    assert card["evidence"]["available_at_cutoff"][0]["tick"] <= 4800
    assert card["evidence"]["available_at_cutoff"][1]["kind"] == "round_start_equipment"
    assert card["evidence"]["available_at_cutoff"][1]["players"]["a"]["balance"] == 100
    assert "金标" in (out / "index.html").read_text()


def test_output_external_overwrite_cache_and_symlink_rejected(cache, tmp_path):
    loaded = [casebook.load_cache(cache)]
    safe = tmp_path / "derived"
    for out in [tmp_path / "elsewhere/run", cache / "new-output"]:
        with pytest.raises(ValueError, match="fresh"):
            casebook.build(loaded, out, seeds=[], count=2, allowed_output_root=safe)
    safe.mkdir()
    occupied = safe / "existing"; occupied.mkdir()
    with pytest.raises(ValueError, match="fresh"):
        casebook.build(loaded, occupied, seeds=[], count=2, allowed_output_root=safe)
    link = safe / "link"; link.symlink_to(safe, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        casebook.build(loaded, link / "new", seeds=[], count=2, allowed_output_root=safe)


def test_missing_seed_and_small_dataset_are_reported(cache, tmp_path):
    loaded = casebook.load_cache(cache)
    result = casebook.build([loaded], tmp_path / "derived/run", seeds=[seed(match="missing")], count=500,
                           allowed_output_root=tmp_path / "derived")
    assert result["actual_count"] < 500
    assert result["missing_seed_sources"] == [{"case_id":"SEED", "reason":"source demo unavailable"}]


def test_seed_export_version_drift_rejected(cache):
    with pytest.raises(ValueError, match="different export"):
        casebook.select_windows([casebook.load_cache(cache)], [seed(expected_export_sha256="old")], 4, 1)


def test_untrusted_seed_path_id_cannot_write_outside_cases(cache):
    with pytest.raises(ValueError, match="safe and unique"):
        casebook.select_windows([casebook.load_cache(cache)], [seed(case_id="../../overwrite")], 4, 1)


def test_final_source_recheck_blocks_midrun_drift(cache, tmp_path, monkeypatch):
    loaded = casebook.load_cache(cache)
    original = casebook.make_case
    def mutate(*args, **kwargs):
        result = original(*args, **kwargs)
        (cache / "build/director.html").write_text("mutated during extraction")
        return result
    monkeypatch.setattr(casebook, "make_case", mutate)
    out = tmp_path / "derived/run"
    with pytest.raises(ValueError, match="drift"):
        casebook.build([loaded], out, seeds=[seed()], count=1, allowed_output_root=tmp_path / "derived")
    assert not out.exists()
