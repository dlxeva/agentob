"""Generic opt-in pipeline failure/publication gates without processing a demo."""
import copy
import importlib.util
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

spec = importlib.util.spec_from_file_location("delayed_pipeline_tested", Path(__file__).parents[1] / "player/delayed_pipeline.py")
pipeline = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = pipeline
spec.loader.exec_module(pipeline)


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines() if line]


def write_rows(path, rows):
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))


@pytest.fixture
def fake_environment(tmp_path, monkeypatch):
    cache = tmp_path / "cache"
    cache.mkdir()
    status = cache / "status.json"
    status.write_text('{"state":"complete"}')
    demo = tmp_path / "match.dem"
    demo.write_bytes(b"local demo")
    verified = {"source_sha": pipeline.fingerprint(demo)["sha256"],
                "sources": [pipeline.fingerprint(status), pipeline.fingerprint(demo)],
                "clock": {"verified": True}, "epoch": {"state_player_conflict_occurrences": 0},
                "frame_liveness": {"decision_checks": 1}}
    calls = []

    def run(_cache, directory, scope, render):
        assert pipeline.frozen.DelayedPlanner is pipeline.TerminalSafeKnownDeathPlanner
        assert render is False
        calls.append((str(_cache), scope))
        directory.mkdir()
        tracks, results = {}, {}
        for key in ("baseline", "dwell", "h0", "h5", "h10", "h30"):
            row = {"tick": 100, "round": 1, "target_player_id": "A", "player_index": 0, "action": "SWITCH",
                   "winning_unit": "FUTURE_SECRET", "reason_codes": ["future winner"], "blocked_by": [],
                   "meta": {"terminal_safety": {"version": pipeline.TERMINAL_SAFE_VERSION}}}
            path = directory / f"decisions_{key}.jsonl"
            write_rows(path, [row])
            tracks[key] = {"label": key, "rows": [copy.deepcopy(row)], "pov": [[100, 0]],
                           "switches": [[100, 0, "SWITCH", "FUTURE_SECRET", []]], "summaries": {},
                           "source": pipeline.fingerprint(path)}
            results[key] = {"events": [], "navigation": {"switches": [], "departures": [], "ping_pong": []}}
        study = {"meta": {"source_sha": verified["source_sha"], "tick_rate": 64, "first_tick": 100, "last_tick": 200,
                          "players": [{"name": "A"}], "decision_count": 1, "match": "fixture"},
                 "rounds": [{"round": 1, "start_tick": 100, "end_tick": 200}], "tracks": tracks,
                 "results": {"tracks": results, "sources": [], "human_reference": None}}
        world = {"directorTracks": copy.deepcopy(tracks), "meta": {}}
        (directory / "study.json").write_text(json.dumps(study))
        (directory / "study-world.json").write_text(json.dumps(world))
        (directory / "study-receipt.json").write_text(json.dumps({"boundaries": {}, "parameters": {}}))

    study = SimpleNamespace(run=run, replay=SimpleNamespace(read_jsonl=read_rows, write_jsonl=write_rows))
    monkeypatch.setattr(pipeline, "study_module", lambda: study)
    monkeypatch.setattr(pipeline, "preflight", lambda _cache, _study: copy.deepcopy(verified))

    def render(study_path, _world_path, out):
        page = json.loads(study_path.read_text())
        out.mkdir()
        html = pipeline.renderer.render_review(page, pipeline.renderer.blind_mapping(page))
        (out / "director.html").write_text(html)
        (out / "director-player.html").write_text("<html>sanitized fixture child</html>")

    monkeypatch.setattr(pipeline.renderer, "build", render)
    return SimpleNamespace(cache=cache, demo=demo, verified=verified, calls=calls, study=study,
                           out=tmp_path / "published", cache_root=tmp_path / "other-cache-root")


def test_publish_only_complete_six_tracks_and_actual_new_class(fake_environment):
    env = fake_environment
    original = pipeline.frozen.DelayedPlanner
    receipt = pipeline.build(cache=env.cache, out=env.out, scope="menu", cache_root=env.cache_root)
    assert env.calls == [(str(env.cache), "menu_protected")]
    assert pipeline.frozen.DelayedPlanner is original
    assert receipt["planner_version"] == pipeline.TERMINAL_SAFE_VERSION
    assert receipt["adapter_restored"] and not receipt["human_quality_verified"]
    assert receipt["horizons_seconds"] == [0, 5, 10, 30]
    assert "not standalone movable pack" in receipt["portability"]
    assert Path(receipt["attempt_directory"]).is_dir()
    assert env.out.joinpath("director.html").is_file()
    source = json.loads(env.out.joinpath("study-receipt.json").read_text())
    assert source["actual_planner_class"] == "TerminalSafeKnownDeathPlanner"
    assert any(Path(f["path"]).name == "delayed_terminal_safe.py" for f in source["adapter_implementation"])
    for key in ("h0", "h5", "h10", "h30"):
        assert read_rows(env.out / f"decisions_{key}.jsonl")[0]["engine"] == pipeline.TERMINAL_SAFE_VERSION
    assert "FUTURE_SECRET" not in env.out.joinpath("director.html").read_text()
    pipeline.check_facts(receipt["input_sources"] + receipt["source_implementation"])


def test_adapter_restores_on_runner_failure_and_no_output_published(fake_environment):
    env = fake_environment
    original = pipeline.frozen.DelayedPlanner

    def fail(*args, **kwargs):
        assert pipeline.frozen.DelayedPlanner is pipeline.TerminalSafeKnownDeathPlanner
        raise RuntimeError("runner failed")

    env.study.run = fail
    with pytest.raises(RuntimeError, match="runner failed"):
        pipeline.build(cache=env.cache, out=env.out, cache_root=env.cache_root)
    assert pipeline.frozen.DelayedPlanner is original
    assert not env.out.exists()
    assert list(env.out.parent.glob(".delayed-pipeline-attempts/*/attempt-status.json"))


def test_renderer_failure_preserves_unpublished_diagnostics_only(fake_environment, monkeypatch):
    env = fake_environment

    def fail(_s, _w, out):
        out.mkdir()
        (out / "director.html").write_text("unverified")
        raise RuntimeError("render failed")

    monkeypatch.setattr(pipeline.renderer, "build", fail)
    with pytest.raises(RuntimeError, match="render failed"):
        pipeline.build(cache=env.cache, out=env.out, cache_root=env.cache_root)
    assert not env.out.exists()
    assert not list(env.out.parent.glob(".delayed-pipeline-attempts/**/*.html"))
    assert list(env.out.parent.glob(".delayed-pipeline-attempts/**/*.html.unpublished"))


def test_publication_status_failure_leaves_requested_output_absent(fake_environment, monkeypatch):
    env = fake_environment
    real_write = pipeline.atomic_json

    def fail_ready(path, data):
        if data.get("state") == "ready_to_publish":
            raise OSError("status disk failure")
        return real_write(path, data)

    monkeypatch.setattr(pipeline, "atomic_json", fail_ready)
    with pytest.raises(OSError, match="status disk failure"):
        pipeline.build(cache=env.cache, out=env.out, cache_root=env.cache_root)
    assert not env.out.exists()
    assert not list(env.out.parent.glob(".delayed-pipeline-attempts/**/*.html"))


def test_attempt_directory_symlink_refused_before_runner(fake_environment, tmp_path):
    env = fake_environment
    hidden = env.out.parent / ".delayed-pipeline-attempts"
    target = tmp_path / "other-attempt-directory"
    target.mkdir()
    hidden.symlink_to(target, target_is_directory=True)
    with pytest.raises(ValueError, match="Attempt directory"):
        pipeline.build(cache=env.cache, out=env.out, cache_root=env.cache_root)
    assert not env.out.exists() and env.calls == []


def test_source_change_before_publication_is_refused(fake_environment):
    env = fake_environment
    old = env.study.run

    def tamper(*args, **kwargs):
        old(*args, **kwargs)
        (env.cache / "status.json").write_text("changed source")

    env.study.run = tamper
    with pytest.raises(ValueError, match="mismatch"):
        pipeline.build(cache=env.cache, out=env.out, cache_root=env.cache_root)
    assert not env.out.exists()


def test_actual_wrong_candidate_is_refused_even_if_runner_returns(fake_environment):
    env = fake_environment
    old = env.study.run

    def wrong(cache, directory, **kwargs):
        old(cache, directory, **kwargs)
        path = directory / "decisions_h5.jsonl"
        rows = read_rows(path)
        rows[0]["meta"].pop("terminal_safety")
        write_rows(path, rows)

    env.study.run = wrong
    with pytest.raises(ValueError, match="did not use"):
        pipeline.build(cache=env.cache, out=env.out, cache_root=env.cache_root)
    assert not env.out.exists()


def test_preflight_failure_runs_no_policy(fake_environment, monkeypatch):
    env = fake_environment

    def excluded(*args):
        raise ValueError("Invalid round-start life epoch")

    monkeypatch.setattr(pipeline, "preflight", excluded)
    with pytest.raises(ValueError, match="epoch"):
        pipeline.build(cache=env.cache, out=env.out, cache_root=env.cache_root)
    assert env.calls == [] and not env.out.exists()


def test_demo_route_uses_local_director_pipeline_and_checks_identity(fake_environment, monkeypatch):
    env = fake_environment
    root = env.cache.parent / "ingested"
    target = root / "prepared-cache"
    target.mkdir(parents=True)
    (target / "status.json").write_text('{"state":"complete"}')
    calls = []

    class FakePipeline:
        def __init__(self, **kwargs):
            calls.append(kwargs)

        def process(self, demo):
            assert demo == env.demo
            return {"state": "complete", "cache_key": "prepared-cache"}

    monkeypatch.setattr(pipeline, "DirectorPipeline", FakePipeline)
    receipt = pipeline.build(demo=env.demo, out=env.out, cache_root=root)
    assert calls[0]["cache"] == root
    assert receipt["cache"] == str(target)
    assert env.calls[0][0] == str(target)


def test_frozen_implementation_identity_is_explicit():
    facts = pipeline.implementation_facts()
    actual = next(f for f in facts if Path(f["path"]).name == "delayed_terminal_safe.py")
    assert actual["sha256"] == pipeline.TERMINAL_SAFE_SHA256


@pytest.mark.parametrize("scope,expected", [("menu", "menu_protected"), ("menu_protected", "menu_protected"), ("live", "live")])
def test_scope_aliases_and_cli_contract(scope, expected):
    assert pipeline.normalize_scope(scope) == expected
    args = pipeline.parser().parse_args(["--cache", "/tmp/cache", "--out", "/tmp/fresh", "--scope", scope])
    assert args.scope == scope
    assert args.demo is None and args.cache == Path("/tmp/cache")


def test_invalid_scope_and_ambiguous_input_refused(fake_environment):
    with pytest.raises(ValueError, match="Scope"):
        pipeline.normalize_scope("all")
    env = fake_environment
    with pytest.raises(ValueError, match="exactly one"):
        pipeline.build(cache=env.cache, demo=env.demo, out=env.out)
    with pytest.raises(SystemExit):
        pipeline.parser().parse_args(["--demo", "one.dem", "--cache", "cache", "--out", "fresh"])


def test_output_cannot_overwrite_or_enter_cache(tmp_path):
    cache = tmp_path / "cache"
    cache.mkdir()
    with pytest.raises(ValueError, match="fresh"):
        pipeline.safe_output(cache)
    with pytest.raises(ValueError, match="fresh"):
        pipeline.safe_output(cache / "new", [cache])
    link = tmp_path / "link"
    link.symlink_to(cache)
    with pytest.raises(ValueError, match="symlink"):
        pipeline.safe_output(link / "new")


def clock_metadata():
    evidence = {"verified": True, "tick_rate": 64,
                "samples": [{"tick": 100, "game_time": 10.0}, {"tick": 164, "game_time": 11.0}, {"tick": 228, "game_time": 12.0}]}
    return {"state": "complete", "validation": {"clock": copy.deepcopy(evidence)}}, {"map_name": "de_mirage", "tick_rate": 64, "tick_rate_evidence": evidence}


def test_clock_checks_actual_samples_not_only_verified_flag():
    status, meta = clock_metadata()
    assert pipeline.verify_clock(status, meta)["tick_rate"] == 64
    meta["tick_rate_evidence"]["samples"][2]["game_time"] = 13.0
    with pytest.raises(ValueError, match="实测"):
        pipeline.verify_clock(status, meta)


def test_incomplete_cache_refused_before_cache_loader(tmp_path):
    (tmp_path / "status.json").write_text('{"state":"running"}')
    study = SimpleNamespace(load_cache=lambda _: pytest.fail("must not load incomplete cache"))
    with pytest.raises(ValueError, match="already be complete"):
        pipeline.preflight(tmp_path, study)


def test_frame_alive_mismatch_is_refused_and_known_past_death_overlay_is_valid():
    world = {"meta": {"demoSha": "sha"}, "players": [{"name": "A"}, {"name": "B"}],
             "frames": [[1, [100, 0, 0, 100, 1, 0, 0, 0, 0, 0, 100, 1, 0, 0, 1]]],
             "kills": [{"r": 1, "tick": 110, "v": "B"}]}
    state = SimpleNamespace(round=1, alive_players=lambda: [SimpleNamespace(id="A")])
    builder = SimpleNamespace(ticks=None, events=None, at=lambda _: state)
    study = SimpleNamespace(support=SimpleNamespace(validate_world=lambda *args: {"status": "source_checked"}))
    deaths = SimpleNamespace(apply=lambda _: None)
    rows = [{"tick": 120, "round": 1, "target_player_id": "A"}]
    assert pipeline.audit_frame_liveness(study, builder, rows, world, deaths)["decision_checks"] == 1
    world["kills"] = []
    with pytest.raises(ValueError, match="liveness mismatch"):
        pipeline.audit_frame_liveness(study, builder, rows, world, deaths)
