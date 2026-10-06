"""Build an isolated, source-checked Rule / hard-dwell review from a library cache.

No model training, demo parsing, production policy changes or cache overwrites.
The two existing player track keys are presentation slots, explicitly relabeled.
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
from pathlib import Path
import subprocess
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "src"))
from agentob.state_builder import StateBuilder
from build_comparison import digest, prepare_page
from director_results import load_results
import generic_director as generic
import prepare_comparison as support


def module(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools/visual-eval" / filename)
    result = importlib.util.module_from_spec(spec)
    sys.modules[name] = result
    spec.loader.exec_module(result)
    return result


def render_review(data: dict) -> str:
    html = (HERE / "director.template.html").read_text()
    substitutions = {
        '<title>AgentOB · 自动导播播放器</title>': '<title>AgentOB · 防快闪试看 v1</title>',
        '<h1>AgentOB · 自动导播播放器</h1>': '<h1>AgentOB · 防快闪试看 v1</h1>',
        '<option value="rule">规则导播</option>': '<option value="rule">原版规则（回退）</option>',
        '<option value="fixed_engine">模型导播（实验）</option>': '<option value="fixed_engine" selected>防快闪 · 最少2秒（试看）</option>',
        "track='rule'": "track='fixed_engine'",
        "director-player.html?embed=1&track=rule": "director-player.html?embed=1&track=fixed_engine",
        '<div id="decision" class="why">播放后自动换人</div>': '<div id="decision" class="why">播放后自动换人</div><p id="shotAge" aria-live="off"></p><p id="dwellReason"></p>',
        '默认使用规则导播，与对照中的存活状态一致。GBDT模型导播保留为实验选项；跨场验证没有显示稳定覆盖收益，切镜更多。': '版本 v1：原版规则与2秒硬停留候选，可随时切回原版。当前选手死亡或视角失效仍允许立即换人；2秒和这些例外均待试看确认。本页两项都使用规则，GBDT未参与。',
    }
    for old, new in substitutions.items():
        if html.count(old) != 1:
            raise ValueError(f"Review template binding changed: {old}")
        html = html.replace(old, new)
    marker = " paintResults();checks++;"
    if html.count(marker) != 1:
        raise ValueError("Missing shot-duration insertion point")
    html = html.replace(marker, """ const sameRound=C.tracks[track].rows.filter(x=>x.round===state.round&&x.tick<=state.tick);
 const lastChange=sameRound.findLastIndex((x,i)=>i===0||x.target_player_id!==sameRound[i-1].target_player_id);
 const age=lastChange<0?0:Math.max(0,(state.tick-sameRound[lastChange].tick)/TR);
 $('shotAge').textContent=row?`本镜头已停留 ${age.toFixed(1)}秒`:'';
 $('dwellReason').textContent=row&&row.blocked_by.includes('HARD_MIN_DWELL')?'未满2秒，暂不换人':track==='fixed_engine'?'最少2秒 · 死亡/失效允许立即换人':'原版规则 · 可随时回退';
 paintResults();checks++;""")
    return html.replace("__DIRECTOR_DATA__", json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")).replace("__PLAYBACK_CLOCK__", (HERE / "playback_clock.js").read_text())


def build(cache: Path, out: Path) -> dict:
    cache, out = cache.resolve(), out.resolve()
    if out.exists() or out.is_relative_to(cache):
        raise ValueError("Use a fresh output directory outside the original cache")
    status = json.loads((cache / "status.json").read_text())
    paths = {name: Path(stage["product"]) for name, stage in status["stages"].items()}
    # Verify existing frozen outputs before using them, and again on completion.
    sources = []
    for stage in ("parse", "replay", "export", "build"):
        for fact in status["stages"][stage]["files"]:
            sources.append(support.checked_file(Path(fact["path"]), fact))
    comparison = json.loads((paths["export"] / "comparison.json").read_text())
    world = json.loads((paths["export"] / "comparison-world.json").read_text())
    original = prepare_page(comparison, world)
    results = load_results(original)
    replay = module("dwell_review_replay", "replay_frozen_policy.py")
    evaluate = module("dwell_review_evaluate", "evaluate_frozen_policy.py")
    probe = module("dwell_review_probe", "hard_min_dwell_probe.py")
    old_path = paths["replay"] / "decisions_rule_liveness_control.jsonl"
    old = replay.read_jsonl(old_path)
    derived = paths["parse"]
    builder = StateBuilder.from_parquet(derived / "ticks.parquet", derived / "events.parquet", tick_rate=64)
    deaths = replay.DeathIndex(builder.events.to_dicts(), [(r["tick"], r["round"]) for r in old])
    args = dict(arm=replay.LIVENESS_CONTROL, menu_level="engine", match_id=derived.name, deaths=deaths)
    clock = {r["tick"]: {} for r in old}
    # Detect source/config drift before attributing a change to the hard floor.
    replay.assert_baseline_equal(replay.replay_arm(builder, clock, **args), old)
    with probe.enabled(128):
        candidate = replay.replay_arm(builder, clock, **args)
    if [(r["tick"], r["round"]) for r in candidate] != [(r["tick"], r["round"]) for r in old]:
        raise ValueError("Candidate decision grid changed")
    switches = [r for r in candidate if r["action"] == "SWITCH"]
    short = [b for a, b in zip(switches, switches[1:])
             if a["round"] == b["round"] and b["tick"] - a["tick"] < 128]
    ordinary_short = [r for r in short if not {"DEAD_POV", "INVALID_POV"}.intersection(r.get("blocked_by", []))]
    if ordinary_short:
        raise ValueError("Ordinary switch broke the 2-second floor")
    original_switches = [r for r in old if r["action"] == "SWITCH"]
    original_short = [b for a, b in zip(original_switches, original_switches[1:])
                      if a["round"] == b["round"] and b["tick"] - a["tick"] < 128]
    original_emergency = sum("DEAD_POV" in r.get("blocked_by", []) for r in original_short)
    out.mkdir(parents=True)
    log_path = out / "decisions_hard_min_2s.jsonl"
    replay.write_jsonl(log_path, candidate)
    compact = support.compact_rows(log_path, original["meta"]["players"])
    for row, raw in zip(compact, candidate):
        row["round"] = raw["round"]
    bounds = {r["round"]: (r["start_tick"], r["end_tick"]) for r in original["rounds"]}
    timeline = {r["tick"]: r["target_player_id"] for r in candidate}
    ticks = list(timeline)
    events, event_rows = [], {}
    for event in evaluate.load_events(derived):
        if not ticks[0] <= event.tick <= ticks[-1]:
            continue
        identity = f"{derived.name}:{event.tick}:{event.victim}"
        classified = evaluate.classify_state(event, timeline, ticks, lead_search=evaluate.DEFAULT_LEAD_SEARCH)
        row = {"event_id": identity, "killer": event.killer, "victim": event.victim, **classified,
               **evaluate.action_window_coverage(event, timeline, ticks)}
        event_rows[identity] = row
        events.append({"event_id": identity, "tick": event.peak_tick,
                       "round": support.round_of(event.peak_tick, bounds),
                       "event_start_tick": event.event_start_tick, "killer": event.killer, "victim": event.victim,
                       "state": classified["state"],
                       "participant_one_tick_before_peak": evaluate.pov_at(timeline, ticks, event.peak_tick - 1) in event.party})
    if {(e["event_id"], e["tick"], e["event_start_tick"]) for e in events} != {(e["event_id"], e["tick"], e["event_start_tick"]) for e in results["tracks"]["rule"]["events"]}:
        raise ValueError("Review event denominator changed")
    navigation = generic.track_navigation(compact, event_rows, bounds, "fixed_engine", "防快闪 · 2秒试看")
    changes = support.changes(compact)
    track = {"label": "防快闪 · 最少2秒（试看）", "pov": [r[:2] for r in changes],
             "rows": compact, "switches": changes, "fbs": [], "source": replay.fingerprint(log_path),
             "summaries": {"review": {"hard_min_ticks": 128, "status": "candidate_not_default"}}}
    data = {"meta": copy.deepcopy(original["meta"]), "rounds": original["rounds"],
            "tracks": {"rule": copy.deepcopy(original["tracks"]["rule"]), "fixed_engine": track},
            "results": {"tracks": {"rule": results["tracks"]["rule"], "fixed_engine": {"events": events, "navigation": navigation}},
                        "sources": results["sources"] + [replay.fingerprint(log_path)], "human_reference": None}}
    data["tracks"]["rule"]["label"] = "原版规则（回退）"
    data["meta"].update(comparison_available=False, review_version="v1-hard-min-2s", default_track="fixed_engine")
    world["directorTracks"] = data["tracks"]
    world["meta"]["comparisonBoundary"] = "原版规则与2秒硬停留候选，同源世界轨迹；GBDT未参与。"
    world_path = out / "review-world.json"
    world_path.write_text(json.dumps(world, ensure_ascii=False, separators=(",", ":")))
    evaluation_path = out / "review-events.json"
    evaluation_path.write_text(json.dumps(event_rows, ensure_ascii=False, indent=2))
    parent = out / "director.html"
    parent.write_text(render_review(data))
    subprocess.run([sys.executable, str(HERE / "build.py"), "--demo", f"match={world_path}", "-o", str(out / "director-player.html")], cwd=ROOT, check=True)
    for fact in sources:
        support.checked_file(Path(fact["path"]), fact)
    receipt = {"kind": "hard_dwell_playable_review", "status": "candidate_not_default", "source_sha": data["meta"]["source_sha"],
               "match": data["meta"]["match"], "hard_min_ticks": 128, "baseline_reproduced": True,
               "original_sources_unchanged": sources, "probe": replay.fingerprint(ROOT / "tools/visual-eval/hard_min_dwell_probe.py"),
               "builder": replay.fingerprint(Path(__file__)), "decisions": len(candidate),
               "readability": {"ordinary_short_shots": len(ordinary_short), "emergency_short_shots": len(short),
                               "floor_blocks": sum("HARD_MIN_DWELL" in r.get("blocked_by", []) for r in candidate)},
               "original_readability": {"ordinary_short_shots": len(original_short) - original_emergency,
                                        "emergency_short_shots": original_emergency},
               "metrics": {key: {"switches": len(value["navigation"]["switches"]),
                                 "ping_pong": len(value["navigation"]["ping_pong"]),
                                 "miss": sum(e["state"] == "miss" for e in value["events"])} for key, value in data["results"]["tracks"].items()},
               "outputs": [replay.fingerprint(p) for p in sorted(out.iterdir()) if p.is_file()]}
    (out / "review-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"page": str(parent), "metrics": receipt["metrics"]}, ensure_ascii=False))
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    options = parser.parse_args()
    build(options.cache, options.out)
