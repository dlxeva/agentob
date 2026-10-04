"""Cache and failure tests do not load a model or process a real demo."""
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "player"))
from director_pipeline import DirectorPipeline, STAGES, cache_key, code_inventory, validate_clock


def sources(tmp_path):
    demo = tmp_path / "match.dem"
    demo.write_bytes(b"demo-source")
    model = tmp_path / "frozen"
    model.mkdir()
    (model / "model.joblib").write_bytes(b"frozen-model")
    (model / "manifest.json").write_text('{"recipe":"fixed"}')
    return demo, model


def inspector(_):
    return {"map": "de_mirage", "clock": {"tick_rate": 64, "verified": True}}


def fake_runner(calls, fail=None):
    def run(stage, demo, dependencies, attempt, evidence):
        calls.append(stage)
        if fail and stage == fail[0]:
            fail[0] = None
            (attempt / "partial.txt").write_text("preserve failed attempt")
            raise RuntimeError("deliberate stage failure")
        product = attempt / "product"
        product.mkdir()
        (product / "evidence.json").write_text(json.dumps({"stage": stage, "demo": demo.name,
                                                          "dependencies": list(dependencies)}))
        return product
    return run


def test_cache_identity_binds_demo_model_code_config_and_manifest():
    original = cache_key("d", "m", "r", {"parse": "v1"}, {"menu": "engine"})
    assert original == cache_key("d", "m", "r", {"parse": "v1"}, {"menu": "engine"})
    for values in [("other", "m", "r", {"parse": "v1"}, {"menu": "engine"}),
                   ("d", "other", "r", {"parse": "v1"}, {"menu": "engine"}),
                   ("d", "m", "other", {"parse": "v1"}, {"menu": "engine"}),
                   ("d", "m", "r", {"parse": "v2"}, {"menu": "engine"}),
                   ("d", "m", "r", {"parse": "v1"}, {"menu": "pid"})]:
        assert cache_key(*values) != original


def test_code_inventory_tracks_execution_sources_without_unrelated_diagnostics(tmp_path):
    tools = tmp_path / "tools/visual-eval"
    tools.mkdir(parents=True)
    executed = tools / "infer_frozen_model.py"
    unrelated = tools / "diagnose_policy_losses.py"
    executed.write_text("version = 1")
    unrelated.write_text("report = 1")
    first = code_inventory(tmp_path)
    unrelated.write_text("report = 2")
    assert code_inventory(tmp_path) == first
    executed.write_text("version = 2")
    assert code_inventory(tmp_path) != first


def test_verified_stages_resume_and_corruption_invalidates_downstream(tmp_path):
    demo, model = sources(tmp_path)
    calls = []
    pipeline = DirectorPipeline(cache=tmp_path / "cache", source_frozen=model,
                                inspector=inspector, stage_runner=fake_runner(calls), code={"v": "1"})
    first = pipeline.process(demo)
    assert calls == list(STAGES)
    calls.clear()
    second = pipeline.process(demo)
    assert calls == [] and second["state"] == "complete"
    product = Path(first["stages"]["replay"]["product"])
    (product / "evidence.json").write_text("corrupted")
    pipeline.process(demo)
    assert calls == list(STAGES[2:])
    assert product.exists()  # old evidence remains on disk


def test_failure_preserves_attempt_and_resumes_without_repeating_parse(tmp_path):
    demo, model = sources(tmp_path)
    calls, failure, progress = [], ["infer"], []
    pipeline = DirectorPipeline(cache=tmp_path / "cache", source_frozen=model,
                                inspector=inspector, stage_runner=fake_runner(calls, failure), code={})
    with pytest.raises(RuntimeError, match="deliberate"):
        pipeline.process(demo, progress.append)
    assert progress[-1]["state"] == "error" and progress[-1]["error"]["stage"] == "infer"
    partial = list((tmp_path / "cache").rglob("partial.txt"))
    assert len(partial) == 1
    calls.clear()
    result = pipeline.process(demo)
    assert calls == list(STAGES[1:]) and result["state"] == "complete"
    assert partial[0].read_text() == "preserve failed attempt"


def test_code_change_generates_new_cache_without_overwriting_evidence(tmp_path):
    demo, model = sources(tmp_path)
    paths = []
    for version in ("1", "2"):
        p = DirectorPipeline(cache=tmp_path / "cache", source_frozen=model, inspector=inspector,
                             stage_runner=fake_runner([]), code={"policy": version})
        paths.append(p.process(demo)["result_dir"])
    assert paths[0] != paths[1] and all(Path(p).is_dir() for p in paths)


def test_map_or_clock_validation_failure_runs_no_stage(tmp_path):
    demo, model = sources(tmp_path)
    calls = []
    def unsupported(_):
        raise ValueError("当前只支持 Mirage")
    p = DirectorPipeline(cache=tmp_path / "cache", source_frozen=model, inspector=unsupported,
                         stage_runner=fake_runner(calls), code={})
    with pytest.raises(ValueError, match="Mirage"):
        p.process(demo)
    assert calls == []
    assert json.loads(next((tmp_path / "cache").rglob("status.json")).read_text())["stage"] == "validate"


@pytest.mark.parametrize("changed", ["demo", "model", "manifest"])
def test_input_or_frozen_source_change_during_processing_cannot_complete(tmp_path, changed):
    demo, model = sources(tmp_path)
    run = fake_runner([])
    def mutate(stage, source, dependencies, attempt, evidence):
        result = run(stage, source, dependencies, attempt, evidence)
        if stage == "build":
            path = {"demo": demo, "model": model / "model.joblib", "manifest": model / "manifest.json"}[changed]
            path.write_bytes(b"changed during processing")
        return result
    p = DirectorPipeline(cache=tmp_path / "cache", source_frozen=model, inspector=inspector,
                         stage_runner=mutate, code={})
    with pytest.raises(ValueError, match="变化"):
        p.process(demo)
    status = json.loads(next((tmp_path / "cache").rglob("status.json")).read_text())
    assert status["state"] == "error" and status["stage"] == "integrity"
    assert "result_dir" not in status


def test_runtime_code_change_cannot_complete(tmp_path, monkeypatch):
    import director_pipeline as module
    demo, model = sources(tmp_path)
    current = {"version": "1"}
    monkeypatch.setattr(module, "code_inventory", lambda: current.copy())
    run = fake_runner([])
    def mutate(stage, source, dependencies, attempt, evidence):
        result = run(stage, source, dependencies, attempt, evidence)
        if stage == "build":
            current["version"] = "2"
        return result
    p = DirectorPipeline(cache=tmp_path / "cache", source_frozen=model, inspector=inspector, stage_runner=mutate)
    with pytest.raises(ValueError, match="源码"):
        p.process(demo)


def test_clock_evidence_uses_three_actual_game_time_points():
    rows = [{"tick": t, "game_time": 800 + t / 64} for t in (8, 72, 136)]
    result = validate_clock(rows)
    assert result["verified"] and result["measured_rates"] == [64, 64]


@pytest.mark.parametrize("rows,declared", [
    ([{"tick": t, "game_time": t / 128} for t in (8, 72, 136)], None),
    ([{"tick": t, "game_time": t / 64} for t in (8, 72, 136)], 128),
    ([{"tick": 8, "game_time": 1}], None),
    ([{"tick": t, "game_time": 1} for t in (8, 72, 136)], None),
    ([{"tick": t, "game_time": float("nan")} for t in (8, 72, 136)], None),
])
def test_clock_rejects_unknown_nonfinite_or_unsupported_rates(rows, declared):
    with pytest.raises(ValueError):
        validate_clock(rows, declared)
