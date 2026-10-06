"""Opt-in local demo/cache -> terminal-safe, delayed-information research player.

This is an offline experiment using authorized 0/5/10/30-second information
windows. It does not implement a live broadcast buffer or change Rule defaults.
Failed attempts remain separate from the requested, atomically published output.
Published directories are local review outputs, not portable standalone packs:
their source receipts also depend on the retained .delayed-pipeline-attempts
directory and the original demo/cache. Keep those paths for later verification.
"""
from __future__ import annotations

import argparse
from bisect import bisect_right
from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import threading
import uuid

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(HERE))
from agentob.engines import delayed_director as frozen
from agentob.engines.delayed_readability import BASE_PLANNER_SOURCE_SHA256
from agentob.engines.delayed_terminal_safe import (BASE_READABILITY_SOURCE_SHA256,
                                                   TERMINAL_SAFE_VERSION, TerminalSafeKnownDeathPlanner)
import build_delay_review as renderer
from director_pipeline import (DEFAULT_CACHE, DEFAULT_MODEL, DirectorPipeline,
                               atomic_json, fingerprint, validate_clock)

TERMINAL_SAFE_SHA256 = "607597a0267c19e998e0dd31fe41931c9361b8a3d4c1be4407e8056c7d9848d2"
PIPELINE_VERSION = "offline_terminal_safe_delayed_pipeline_v1"
_adapter_lock = threading.RLock()


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    spec.loader.exec_module(result)
    return result


def study_module():
    return _load("delayed_pipeline_study", ROOT / "tools/visual-eval/run_delayed_study.py")


def epoch_module():
    return _load("delayed_pipeline_epoch", ROOT / "tools/visual-eval/run_delayed_cohort.py")


def normalize_scope(scope):
    mapping = {"menu": "menu_protected", "menu_protected": "menu_protected", "live": "live"}
    if scope not in mapping:
        raise ValueError("Scope must be menu/menu_protected or live")
    return mapping[scope]


@contextmanager
def candidate_class():
    """Scoped process-local adapter; do not run concurrent engines in this process."""
    with _adapter_lock:
        original = frozen.DelayedPlanner
        try:
            frozen.DelayedPlanner = TerminalSafeKnownDeathPlanner
            yield
        finally:
            frozen.DelayedPlanner = original


def implementation_facts():
    paths = [Path(__file__), HERE / "director_pipeline.py", HERE / "build_delay_review.py",
             HERE / "director.template.html", HERE / "index.template.html", HERE / "playback_clock.js",
             HERE / "build.py", HERE / "prepare_comparison.py", HERE / "build_comparison.py",
             HERE / "generic_director.py", HERE / "director_results.py", ROOT / "src/agentob/state_builder.py",
             ROOT / "tools/visual-eval/run_delayed_study.py", ROOT / "tools/visual-eval/run_delayed_cohort.py",
             ROOT / "src/agentob/engines/delayed_director.py", ROOT / "src/agentob/engines/delayed_readability.py",
             ROOT / "src/agentob/engines/delayed_terminal_safe.py", ROOT / "src/agentob/engines/lookahead_input.py",
             ROOT / "docs/research/delayed-directing-prereg-v1.md"]
    facts = [fingerprint(p) for p in paths]
    expected = {"delayed_director.py": BASE_PLANNER_SOURCE_SHA256,
                "delayed_readability.py": BASE_READABILITY_SOURCE_SHA256,
                "delayed_terminal_safe.py": TERMINAL_SAFE_SHA256}
    for fact in facts:
        name = Path(fact["path"]).name
        if name in expected and fact["sha256"] != expected[name]:
            raise ValueError(f"Frozen planner source changed: {name}")
    return facts


def check_facts(facts):
    unique = {}
    for fact in facts:
        previous = unique.get(fact["path"])
        if previous is not None and previous != fact:
            raise ValueError("Conflicting source fingerprints")
        unique[fact["path"]] = fact
    return [renderer.check_source(fact) for fact in unique.values()]


def safe_output(path: Path, caches=()):
    lexical = path.absolute()
    if any(p.is_symlink() for p in (lexical, *lexical.parents) if p.exists()):
        raise ValueError("Output must not cross a symlink")
    out = path.resolve()
    if out.exists() or any(out.is_relative_to(Path(cache).resolve()) for cache in caches):
        raise ValueError("Use fresh output outside source caches")
    return out


def verify_clock(status, parse_meta):
    if (status.get("state") != "complete" or parse_meta.get("map_name") != "de_mirage"
            or parse_meta.get("tick_rate") != 64):
        raise ValueError("Complete Mirage cache with verified 64-tick clock required")
    evidence = parse_meta.get("tick_rate_evidence") or {}
    cached = status.get("validation", {}).get("clock") or {}
    if not evidence.get("verified") or not cached.get("verified"):
        raise ValueError("Clock lacks actual verification evidence")
    measured = validate_clock(evidence.get("samples") or [], evidence.get("tick_rate"))
    other = validate_clock(cached.get("samples") or [], cached.get("tick_rate"))
    if measured["samples"] != other["samples"]:
        raise ValueError("Parse/cache clock evidence mismatch")
    return measured


def audit_frame_liveness(study, builder, baseline, world, deaths):
    """Compare the playback's <=P death overlay with the actual causal roster."""
    validation = study.support.validate_world(world, builder.ticks, builder.events, world["meta"]["demoSha"])
    names = [p["name"] for p in world["players"]]
    by_round = {}
    for number, values in world["frames"]:
        by_round.setdefault(number, []).append(values)
    ticks = {number: [frame[0] for frame in values] for number, values in by_round.items()}
    deaths_by_round = {}
    for kill in world["kills"]:
        deaths_by_round.setdefault(kill.get("r"), []).append(kill)
    checked = 0
    for row in baseline:
        number, tick = row["round"], row["tick"]
        pos = bisect_right(ticks.get(number, []), tick) - 1
        if pos < 0:
            raise ValueError("No same-round world frame at baseline decision")
        frame = by_round[number][pos]
        known = {kill["v"] for kill in deaths_by_round.get(number, []) if kill["tick"] <= tick}
        rendered_live = {name for i, name in enumerate(names) if frame[1+i*7+3] and name not in known}
        state = builder.at(tick)
        deaths.apply(state)
        state_live = {p.id for p in state.alive_players()}
        if state.round != number or state_live != rendered_live:
            raise ValueError(f"World/state effective liveness mismatch at {tick}")
        if not state_live or row["target_player_id"] not in state_live:
            raise ValueError(f"No legal live baseline camera at {tick}")
        checked += 1
    return {"status": "effective_liveness_verified", "decision_checks": checked,
            "world_frame_validation": validation,
            "boundary": "Latest same-round <=P frame plus <=P same-round raw deaths; no future alive mask"}


def preflight(cache: Path, study):
    status = json.loads((cache / "status.json").read_text())
    if status.get("state") != "complete":
        raise ValueError("DirectorPipeline cache must already be complete")
    paths, original, world, _results, facts = study.load_cache(cache)
    required = [paths["parse"] / name for name in ("ticks.parquet", "events.parquet", "parse_meta.json")]
    required += [paths["replay"] / "decisions_rule_liveness_control.jsonl",
                 paths["export"] / "comparison.json", paths["export"] / "comparison-world.json"]
    bound_paths = {f["path"] for f in facts}
    if any(str(p.resolve()) not in bound_paths for p in required):
        raise ValueError("Required cache source lacks a stage fingerprint")
    parse_meta = json.loads((paths["parse"] / "parse_meta.json").read_text())
    clock = verify_clock(status, parse_meta)
    raw = renderer.check_source(parse_meta.get("raw_demo") or {})
    if (raw["sha256"], raw["bytes"]) != (status["demo"]["sha256"], status["demo"]["bytes"]):
        raise ValueError("Parse/cache original demo mismatch")
    facts.append(raw)
    builder = study.StateBuilder.from_parquet(paths["parse"] / "ticks.parquet", paths["parse"] / "events.parquet", tick_rate=64)
    baseline = study.replay.read_jsonl(paths["replay"] / "decisions_rule_liveness_control.jsonl")
    deaths = study.replay.DeathIndex(builder.events.to_dicts(), [(r["tick"], r["round"]) for r in baseline])
    epoch = epoch_module().epoch_liveness_audit(builder, baseline, deaths)
    if epoch["state_player_conflict_occurrences"]:
        raise ValueError("Invalid round-start life epoch; this source is excluded")
    frames = audit_frame_liveness(study, builder, baseline, world, deaths)
    check_facts(facts)
    return {"source_sha": original["meta"]["source_sha"], "sources": facts,
            "clock": clock, "epoch": epoch, "frame_liveness": frames}


def annotate_candidate(study, directory: Path, implementation: list[dict]):
    """Correct fresh adapter output's actual identity; old receipts are untouched."""
    study_path, world_path = directory / "study.json", directory / "study-world.json"
    page, world = json.loads(study_path.read_text()), json.loads(world_path.read_text())
    page["meta"].update(planner_version=TERMINAL_SAFE_VERSION, pipeline_version=PIPELINE_VERSION,
                        review_version=PIPELINE_VERSION, offline_only=True)
    if set(page["tracks"]) != {"baseline", "dwell", "h0", "h5", "h10", "h30"}:
        raise ValueError("Research runner did not produce the complete six-track contract")
    for key in ("h0", "h5", "h10", "h30"):
        log_path = directory / f"decisions_{key}.jsonl"
        rows = study.replay.read_jsonl(log_path)
        if any(r.get("meta", {}).get("terminal_safety", {}).get("version") != TERMINAL_SAFE_VERSION for r in rows):
            raise ValueError("Actual decisions did not use the terminal-safe candidate")
        for row in rows:
            row["engine"] = TERMINAL_SAFE_VERSION
        study.replay.write_jsonl(log_path, rows)
        page["tracks"][key]["source"] = fingerprint(log_path)
        page["tracks"][key]["label"] += " · 已知死亡与终局保护"
    page["results"]["sources"] = [track["source"] for track in page["tracks"].values()]
    world["directorTracks"] = page["tracks"]
    world["meta"]["delayedResearchVersion"] = TERMINAL_SAFE_VERSION
    atomic_json(study_path, page)
    atomic_json(world_path, world)
    receipt_path = directory / "study-receipt.json"
    receipt = json.loads(receipt_path.read_text())
    receipt.update(planner_version=TERMINAL_SAFE_VERSION, pipeline_version=PIPELINE_VERSION,
                   actual_planner_class="TerminalSafeKnownDeathPlanner", offline_only=True,
                   adapter_implementation=implementation, adapter_restored=True)
    receipt["boundaries"]["planner_identity"] = "Process-local candidate class adapter; frozen V1 source and rewards unchanged; known-death/terminal guards are a separate candidate version"
    atomic_json(receipt_path, receipt)
    return page, world


def build(*, out: Path, demo: Path | None = None, cache: Path | None = None, scope="live",
          cache_root: Path = DEFAULT_CACHE, source_frozen: Path = DEFAULT_MODEL):
    if (demo is None) == (cache is None):
        raise ValueError("Specify exactly one demo or completed cache")
    scope = normalize_scope(scope)
    out = safe_output(out, [cache or cache_root])
    implementation = implementation_facts()
    input_before = fingerprint(demo) if demo is not None else fingerprint(cache / "status.json")
    if demo is not None:
        if demo.suffix.lower() != ".dem":
            raise ValueError("Input must be an existing local .dem")
        status = DirectorPipeline(cache=cache_root, source_frozen=source_frozen).process(demo)
        if status.get("state") != "complete":
            raise ValueError("Demo preparation did not complete")
        cache = cache_root.resolve() / status["cache_key"]
    cache = cache.resolve()
    out = safe_output(out, [cache, cache_root])
    study = study_module()
    verified = preflight(cache, study)
    if demo is not None and verified["source_sha"] != input_before["sha256"]:
        raise ValueError("Prepared cache differs from requested demo")
    input_facts = check_facts([input_before, *verified["sources"]])
    out.parent.mkdir(parents=True, exist_ok=True)
    attempts = out.parent / ".delayed-pipeline-attempts"
    if attempts.is_symlink():
        raise ValueError("Attempt directory must not cross a symlink")
    attempts.mkdir(exist_ok=True)
    attempt = attempts / uuid.uuid4().hex
    attempt.mkdir()
    publish = attempt / "publish"
    try:
        with candidate_class():
            study.run(cache, attempt / "study", scope=scope, render=False)
        page, _world = annotate_candidate(study, attempt / "study", implementation)
        check_facts([*input_facts, *implementation])
        renderer.build(attempt / "study/study.json", attempt / "study/study-world.json", attempt / "page")
        shutil.copytree(attempt / "study", publish)
        for p in (attempt / "page").iterdir():
            if p.is_file():
                shutil.copy2(p, publish / p.name)
        output_facts = [{"relative_path": str(p.relative_to(publish)), "bytes": p.stat().st_size,
                         "sha256": fingerprint(p)["sha256"]} for p in sorted(publish.rglob("*")) if p.is_file()]
        receipt = {"kind": "offline_delayed_pipeline", "version": PIPELINE_VERSION, "status": "research_not_default",
                   "planner_version": TERMINAL_SAFE_VERSION, "scope": scope, "horizons_seconds": [0, 5, 10, 30],
                   "source_sha": page["meta"]["source_sha"], "cache": str(cache), "input_sources": input_facts,
                   "source_implementation": implementation, "validation": {key: verified[key] for key in ("clock", "epoch", "frame_liveness")},
                   "outputs": output_facts, "attempt_directory": str(attempt), "page": str(out / "director.html"),
                   "adapter_restored": True, "human_quality_verified": False,
                   "boundary": "Offline authorized future-information study; live buffering not implemented; production Rule unchanged",
                   "portability": "Local review output, not standalone movable pack: preserve the attempt_directory plus original demo/cache for source receipt verification"}
        atomic_json(publish / "delayed-pipeline-receipt.json", receipt)
        check_facts([*input_facts, *implementation])
        for fact in output_facts:
            p = publish / fact["relative_path"]
            actual = fingerprint(p)
            if (actual["bytes"], actual["sha256"]) != (fact["bytes"], fact["sha256"]):
                raise ValueError("Output changed before publication")
        if out.exists():
            raise ValueError("Output appeared during processing")
        # No fallible filesystem operation follows the publication rename.
        atomic_json(attempt / "attempt-status.json", {"state": "ready_to_publish", "published": str(out), "version": PIPELINE_VERSION})
        publish.rename(out)
    except BaseException as exc:
        atomic_json(attempt / "attempt-status.json", {"state": "failed_unpublished", "error": str(exc), "version": PIPELINE_VERSION})
        # Failed page bytes remain available for diagnostics under a non-HTML
        # extension, while the requested publication directory stays absent.
        for p in attempt.rglob("*.html"):
            p.rename(p.with_suffix(".html.unpublished"))
        raise
    print(json.dumps({"page": str(out / "director.html"), "scope": scope, "version": TERMINAL_SAFE_VERSION}, ensure_ascii=False))
    return receipt


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    source = result.add_mutually_exclusive_group(required=True)
    source.add_argument("--demo", type=Path, help="Existing local Mirage .dem")
    source.add_argument("--cache", type=Path, help="Completed DirectorPipeline cache directory")
    result.add_argument("--out", type=Path, required=True, help="Fresh research output outside source caches")
    result.add_argument("--scope", choices=("menu", "menu_protected", "live"), default="live")
    result.add_argument("--cache-root", type=Path, default=DEFAULT_CACHE)
    result.add_argument("--source-frozen", type=Path, default=DEFAULT_MODEL)
    return result


if __name__ == "__main__":
    build(**vars(parser().parse_args()))
