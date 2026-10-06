"""Build source-bound, unjudged story-window candidates from completed local caches.

Example: python tools/visual-eval/build_directing_casebook.py --library
data/derived/director-library --out data/derived/directing-standard-v1/cases-v1
All timings use demo ticks. Hints are sampling aids, not quality labels.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import html
import json
from pathlib import Path
import random
import re
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[2]
CATEGORIES = ("READ", "ACTION", "PLAN", "BREAK", "ECON", "SUPPORT", "RESET", "SPACE", "OBJECTIVE", "WAIT", "MULTI", "SAVE")
TEMPLATE = ROOT / "docs/research/directing-standard-case-template-v1.json"
SEED_SOURCE = "docs/playback-context-v1/directing-acceptance-rubric-v0.md"
DEFAULT_SEEDS = (
    dict(case_id="READ-R1", match="mouz-vs-aurora-m2-mirage", round=1, start_tick=3808, end_tick=4160, categories=["READ"]),
    dict(case_id="READ-R2", match="mouz-vs-aurora-m2-mirage", round=2, start_tick=11840, end_tick=12192, categories=["READ"]),
    dict(case_id="DEF-R2", match="mouz-vs-aurora-m2-mirage", round=2, start_tick=11200, end_tick=12192, categories=["PLAN", "SUPPORT"]),
    dict(case_id="COOP-R4", match="mouz-vs-aurora-m2-mirage", round=4, start_tick=26688, end_tick=27392, categories=["SUPPORT", "ACTION"]),
    dict(case_id="WAIT-R5", match="mouz-vs-aurora-m2-mirage", round=5, start_tick=31872, end_tick=34752, categories=["WAIT"]),
    dict(case_id="METRIC-R11", match="liquid-vs-nrg-m2-mirage", round=11, start_tick=75000, end_tick=75835, categories=["ACTION"]),
)


def fingerprint(path: Path) -> dict:
    path = path.resolve()
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return {"path": str(path), "bytes": path.stat().st_size, "sha256": h.hexdigest()}


def checked(fact: dict) -> dict:
    actual = fingerprint(Path(fact["path"]))
    if actual["sha256"] != fact.get("sha256") or actual["bytes"] != fact.get("bytes"):
        raise ValueError(f"Source hash or size drift: {actual['path']}")
    return actual


def integer(value, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{label} must be an integer")
    return value


def load_cache(path: Path) -> dict:
    path = path.resolve()
    status_path = path / "status.json"
    status = json.loads(status_path.read_text())
    if status.get("state") != "complete":
        raise ValueError(f"Cache is not complete: {path}")
    sources = [fingerprint(status_path)]
    for stage in ("export", "build"):
        sources.extend(checked(f) for f in status["stages"][stage]["files"])
    export = Path(status["stages"]["export"]["product"]).resolve()
    required = [export / "comparison.json", export / "comparison-world.json"]
    checked_paths = {f["path"] for f in sources}
    if any(str(p) not in checked_paths for p in required):
        raise ValueError("Export files are missing from the source receipt")
    comparison, world = (json.loads(p.read_text()) for p in required)
    sha = status["demo"]["sha256"]
    if comparison["meta"].get("source_sha") != sha or world["meta"].get("demoSha") != sha:
        raise ValueError("Demo identity mismatch across source exports")
    tr = integer(comparison["meta"]["tick_rate"], "tick_rate")
    if tr <= 0 or world["meta"]["tickRate"] != tr:
        raise ValueError("Source clocks disagree")
    bounds = {int(r): tuple(v) for r, v in world["roundBounds"].items()}
    for r, (a, b) in bounds.items():
        if r < 1 or integer(a, "start_tick") < 0 or integer(b, "end_tick") <= a:
            raise ValueError("Invalid source round bounds")
    tracks = comparison["tracks"]
    if "rule" not in tracks:
        raise ValueError("Missing Rule track")
    for track in tracks.values():
        ticks = [row["tick"] for row in track["rows"]]
        if ticks != sorted(set(ticks)):
            raise ValueError("Decision grid is not strictly increasing")
        for row in track["rows"]:
            r = row["round"]
            if r not in bounds or not bounds[r][0] <= row["tick"] <= bounds[r][1]:
                raise ValueError("Decision row lies outside its round")
    context = None
    for fact in status.get("stages", {}).get("parse", {}).get("files", []):
        if Path(fact["path"]).name == "world-context.json":
            sources.append(checked(fact))
            context = json.loads(Path(fact["path"]).read_text())
            if context.get("sources", {}).get("demo", {}).get("sha256") != sha:
                raise ValueError("World context belongs to another demo")
    return dict(path=path, status=status, sources=sources, comparison=comparison, world=world,
                context=context, sha=sha, tr=tr, bounds=bounds, match=comparison["meta"]["match"])


def discover(paths: list[Path], library: Path | None = None) -> list[dict]:
    candidates = list(paths)
    if library:
        for status_path in sorted(library.glob("*/status.json")):
            if json.loads(status_path.read_text()).get("state") == "complete":
                candidates.append(status_path.parent)
    if not candidates:
        raise ValueError("No completed caches supplied")
    # Explicit order wins. Automatic discovery picks the most recently completed version.
    if not paths:
        candidates.sort(key=lambda p: json.loads((p / "status.json").read_text()).get("updated_at", ""), reverse=True)
    seen, loaded = set(), []
    for path in candidates:
        cache = load_cache(path)
        if cache["sha"] not in seen:
            seen.add(cache["sha"])
            loaded.append(cache)
    return loaded


def camera_segments(cache: dict, a: int, b: int, number: int) -> dict:
    result = {}
    for name, track in cache["comparison"]["tracks"].items():
        rows = [r for r in track["rows"] if r["round"] == number]
        changes = [r for i, r in enumerate(rows) if i == 0 or r["target_player_id"] != rows[i-1]["target_player_id"]]
        segments = []
        for i, row in enumerate(changes):
            end = changes[i+1]["tick"] if i+1 < len(changes) else cache["bounds"][number][1]
            if row["tick"] >= b or end <= a:
                continue
            segments.append({"start_tick": max(a, row["tick"]), "end_tick": min(b, end),
                             "original_start_tick": row["tick"], "original_end_tick": end,
                             "target_player_id": row["target_player_id"],
                             "entry_action": row.get("action"), "entry_reason_codes": row.get("reason_codes", []),
                             "entry_blocked_by": row.get("blocked_by", []),
                             "source": track.get("source")})
        result[name] = segments
    return result


def validate_window(cache: dict, seed: dict) -> tuple[int, int, int]:
    r = integer(seed["round"], "round")
    a, b = integer(seed["start_tick"], "start_tick"), integer(seed["end_tick"], "end_tick")
    if r not in cache["bounds"] or not cache["bounds"][r][0] <= a < b <= cache["bounds"][r][1]:
        raise ValueError(f"Invalid story window: {seed.get('case_id')}")
    if any(c not in CATEGORIES for c in seed.get("categories", [])):
        raise ValueError("Unknown category")
    return r, a, b


def overlap(selected: list[dict], cache: dict, r: int, a: int, b: int) -> bool:
    return any(s["cache"]["sha"] == cache["sha"] and s["round"] == r and a < s["end_tick"] and b > s["start_tick"] for s in selected)


def raw_hints(cache: dict) -> list[dict]:
    tr, world, hints = cache["tr"], cache["world"], []
    def add(tick, r, categories, reason):
        if r in cache["bounds"]:
            a, b = cache["bounds"][r]
            start, end = max(a, tick-4*tr), min(b, tick+8*tr)
            if end-start >= 4*tr:
                hints.append(dict(round=r, start_tick=start, end_tick=end, categories=categories, reason=reason))
    kills = sorted(world.get("kills", []), key=lambda k:k["tick"])
    for i, kill in enumerate(kills):
        cats = ["ACTION"]
        if kill.get("assist"):
            cats.append("SUPPORT")
        if i and kill["r"] == kills[i-1]["r"] and kill["tick"]-kills[i-1]["tick"] <= 3*tr:
            if set((kill["a"], kill["v"])).isdisjoint((kills[i-1]["a"], kills[i-1]["v"])):
                cats.append("MULTI")
        add(kill["tick"], kill["r"], cats, "recorded death/assist; MULTI means nearby timestamps with disjoint participants, not proven simultaneous spatial stories")
    for event in world.get("grenades", {}).get("throws", []):
        if event.get("kind") == "flash":
            add(event["tick"], event["round"], ["SUPPORT"], "recorded flash throw; effective cooperation remains unjudged")
    for event in world.get("grenades", {}).get("c4_events", []):
        if event.get("type") in {"planted", "defused", "exploded"}:
            add(event["tick"], event["round"], ["OBJECTIVE"], "recorded C4 event; urgency and contest are unjudged")
    loadouts = world.get("grenades", {}).get("freeze", {})
    # Only source availability is a hint; no purchase quality or economic value is inferred.
    for number, tick in loadouts.get("snapshot_tick", {}).items():
        add(tick, int(number), ["ECON"], "recorded round-start equipment snapshot; budget/weapon story remains unjudged")
    for r, bounds in cache["bounds"].items():
        rows = [row for row in cache["comparison"]["tracks"]["rule"]["rows"] if row["round"] == r]
        if not rows:
            continue
        add(rows[0]["tick"]+4*tr, r, ["PLAN"], "round opening; plan is unjudged")
        segments = camera_segments(cache, bounds[0], bounds[1], r)["rule"]
        for seg in segments:
            age = seg["end_tick"]-seg["start_tick"]
            if age < 2*tr:
                add(seg["start_tick"], r, ["READ"], "actual camera segment shorter than 2 seconds; emergency and readability remain separate")
            if age >= 8*tr:
                add(seg["start_tick"]+age//2, r, ["WAIT"], "actual camera segment >=8 seconds; duration does not establish bad waiting")
    return hints


def select_windows(caches: list[dict], seeds: list[dict], count: int, random_seed: int) -> tuple[list[dict], list[dict]]:
    if count <= 0:
        raise ValueError("target_count must be positive")
    selected, missing, ids = [], [], set()
    for seed in seeds:
        identity = seed.get("case_id")
        if not isinstance(identity, str) or not re.fullmatch(r"[A-Za-z0-9_-]+", identity) or identity in ids:
            raise ValueError("Seed case IDs must be safe and unique")
        ids.add(identity)
        matches = [c for c in caches if (seed.get("demo_sha256") == c["sha"] if seed.get("demo_sha256") else seed.get("match") == c["match"])]
        if not matches:
            missing.append({"case_id": identity, "reason": "source demo unavailable"})
            continue
        cache = matches[0]
        r, a, b = validate_window(cache, seed)
        expected = seed.get("expected_export_sha256")
        if expected and expected != next(f["sha256"] for f in cache["sources"] if Path(f["path"]).name == "comparison.json"):
            raise ValueError("Seed was anchored to a different export version")
        overlapping = [s for s in selected if s["cache"]["sha"] == cache["sha"] and s["round"] == r and a < s["end_tick"] and b > s["start_tick"]]
        if overlapping:
            merged = overlapping[0]
            merged["start_tick"] = min(a, *(s["start_tick"] for s in overlapping))
            merged["end_tick"] = max(b, *(s["end_tick"] for s in overlapping))
            merged["seed_aliases"].append(dict(seed))
            merged["categories"] = sorted(set(merged.get("categories", [])+seed.get("categories", [])+[c for s in overlapping[1:] for c in s.get("categories", [])]))
            for other in overlapping[1:]:
                merged["seed_aliases"].extend(other["seed_aliases"])
                selected.remove(other)
            continue
        selected.append(dict(seed, seed_aliases=[dict(seed)], cache=cache, selection="existing_case_seed", sample_usage="calibration/regression"))
    if len(selected) > count:
        raise ValueError("Target count is smaller than the available seed count")
    rng = random.Random(random_seed)
    random_goal = len(selected)+(count-len(selected)+1)//2
    choices = [(c, r) for c in caches for r in c["bounds"]]
    for attempt in range(count*500):
        if len(selected) >= random_goal:
            break
        cache, r = rng.choice(choices)
        lo, hi = cache["bounds"][r]
        decision_rows = [x for x in cache["comparison"]["tracks"]["rule"]["rows"] if x["round"] == r]
        if not decision_rows:
            continue
        lo = max(lo, decision_rows[0]["tick"])
        span = 12*cache["tr"]
        if hi-lo < span:
            continue
        a = rng.randint(lo, hi-span)
        b = a+span
        if not overlap(selected, cache, r, a, b):
            selected.append(dict(cache=cache, round=r, start_tick=a, end_tick=b, categories=[], selection="fixed_seed_random_window", sample_usage="inspection", reason="random sampling independent of event result"))
    pool = [(c, h) for c in caches for h in raw_hints(c)]
    rng.shuffle(pool)
    # Round-robin by hint category prevents kill windows from monopolizing the pool.
    used = set()
    while len(selected) < count:
        added = False
        for category in CATEGORIES:
            for i, (cache, hint) in enumerate(pool):
                if i in used or category not in hint["categories"]:
                    continue
                used.add(i)
                r, a, b = validate_window(cache, hint)
                if overlap(selected, cache, r, a, b):
                    continue
                selected.append(dict(hint, cache=cache, selection="mechanical_event_or_camera_hint", sample_usage="inspection"))
                added = True
                break
            if len(selected) == count:
                break
        if not added:
            break
    for i, entry in enumerate(selected):
        entry.setdefault("case_id", f"CAND-{i+1:03d}")
        if entry["case_id"] in ids and entry["selection"] != "existing_case_seed":
            raise ValueError("Generated ID collides with a seed ID")
    return selected, missing


def make_case(entry: dict, template: dict, playback_base: str) -> dict:
    cache, r, a, b = entry["cache"], entry["round"], entry["start_tick"], entry["end_tick"]
    case = copy.deepcopy(template)
    case.update(case_id=entry["case_id"], status="draft", is_completed_annotation=False, is_gold_standard=False)
    build = Path(cache["status"]["result_dir"]).resolve() / "director.html"
    url = entry.get("playback_url")
    if not url:
        try:
            relative = build.relative_to(ROOT).as_posix()
        except ValueError:
            relative = None
        url = f"{playback_base.rstrip('/')}/{relative}?{urlencode({'tick':a})}" if relative else build.as_uri()+f"?tick={a}"
    rows = cache["comparison"]["tracks"]["rule"]["rows"]
    grid = sorted({row["tick"]-before["tick"] for before, row in zip(rows, rows[1:]) if row["round"] == before["round"]})
    case["provenance"].update(demo_sha256=cache["sha"], match=cache["match"], cache_key=cache["status"].get("cache_key"),
        round=r, tick_rate=cache["tr"], window_start_tick=a, window_end_tick=b,
        context_start_tick=max(cache["bounds"][r][0], a-5*cache["tr"]),
        decision_grid={"source":"actual stored rows", "within_round_tick_deltas":grid},
        source_files_and_sha256=cache["sources"], playback_url=url,
        policy_and_ui_versions=[{"kind":"source_cache", "code_sha256":cache["status"].get("code",{})}],
        sample_selection_method=entry["selection"], sample_usage=entry["sample_usage"],
        known_prior_exposure=[SEED_SOURCE] if entry["selection"] == "existing_case_seed" else ["existing debug-cache material; prior individual exposure unknown"])
    case["coverage_categories"] = entry.get("categories", [])
    case["seed_case_aliases"] = entry.get("seed_aliases", [])
    case["independent_story_id"] = f"{cache['sha']}:{r}:{a}-{b}"
    case["mechanical_sampling_hints"] = [{"categories":entry.get("categories", []), "reason":entry.get("reason", "existing provisional case anchor"), "are_verified_story_labels":False}]
    world = cache["world"]
    world_source = next(f for f in cache["sources"] if Path(f["path"]).name == "comparison-world.json")
    facts = []
    frame = next((f for f in reversed(world["frames"]) if f[0] == r and f[1][0] <= a), None)
    if frame:
        players = []
        for i, p in enumerate(world["players"]):
            v = frame[1][1+i*7:1+(i+1)*7]
            if len(v) != 7:
                raise ValueError("Incomplete world player frame")
            players.append(dict(player=p["name"], x=v[0], y=v[1], health=v[2], alive=bool(v[3]), yaw=v[4], weapon=world["weapons"][v[5]], side="T" if v[6] else "CT"))
        facts.append({"kind":"world_snapshot", "tick":frame[1][0], "available_at_tick":frame[1][0], "players":players, "source_file":world_source})
    freeze = world.get("grenades", {}).get("freeze", {})
    equipment_tick = freeze.get("snapshot_tick", {}).get(str(r))
    equipment = freeze.get("loadout", {}).get(str(r))
    if equipment_tick is not None and equipment is not None and equipment_tick <= a:
        facts.append({"kind":"round_start_equipment", "tick":equipment_tick, "available_at_tick":equipment_tick,
                      "players":equipment, "source_file":world_source})
    case["evidence"]["available_at_cutoff"] = facts
    case["evidence"]["posthoc_outcomes"] = [dict(k, evidence_kind="recorded_death", available_at_tick=k["tick"], source_file=world_source) for k in world.get("kills", []) if k["r"] == r and a <= k["tick"] <= b]
    case["evidence"]["recorded_window_events"] = [dict(e, evidence_kind="utility_throw", available_at_tick=e["tick"], source_file=world_source) for e in world.get("grenades",{}).get("throws",[]) if e.get("round") == r and a <= e["tick"] <= b]
    case["evidence"]["recorded_window_events"] += [dict(e, evidence_kind="c4_event", available_at_tick=e["tick"], source_file=world_source) for e in world.get("grenades",{}).get("c4_events",[]) if e.get("round") == r and a <= e["tick"] <= b]
    if equipment_tick is not None and equipment is not None and a < equipment_tick <= b:
        case["evidence"]["recorded_window_events"].append({"evidence_kind":"round_start_equipment", "tick":equipment_tick,
            "available_at_tick":equipment_tick, "players":equipment, "source_file":world_source})
    case["evidence"]["verified_actual_camera_segments"] = camera_segments(cache, a, b, r)
    case["evidence"]["observation_limits"] = ["2D source positions and names do not prove first-person visibility or tactical intent", "ammo/reload and exact sight lines are not established by these exports", "category hints and future outcomes do not establish an acceptable camera path", "raw demo SHA is bound through existing export/cache receipts; this builder does not rehash or reparse the original demo"]
    if not cache["context"]:
        case["evidence"]["observation_limits"].append("world-context equipment/objective decorations unavailable")
    case["evidence"]["user_observation_verbatim_and_source"] = entry.get("user_observation_verbatim_and_source")
    if entry["selection"] == "existing_case_seed":
        case["evidence"]["existing_provisional_card_source"] = SEED_SOURCE
    case["causal_review"].update(cutoff_tick=a, outcome_knowledge="known_outcome", first_record_saved_before_reveal=False)
    case["adjudication"]["annotator_and_evidence_role"] = {"material_preparer":"Assistant mechanical extraction", "human_annotation":None}
    return case


def build(caches: list[dict], out: Path, *, seeds=None, count=36, random_seed=20261005,
          playback_base="http://127.0.0.1:8796", allowed_output_root: Path | None = None) -> dict:
    lexical_out = out.absolute()
    if any(p.is_symlink() for p in [lexical_out, *lexical_out.parents] if p.exists()):
        raise ValueError("Output path crosses a symlink")
    out = out.resolve()
    allowed = (allowed_output_root or ROOT / "data/derived").resolve()
    if out == allowed or not out.is_relative_to(allowed) or out.exists() or any(out.is_relative_to(c["path"]) for c in caches):
        raise ValueError("Use a fresh output directory below the allowed derived root and outside source caches")
    if not out.is_relative_to(allowed) or any(p.is_symlink() for p in [out, *out.parents] if p.exists()):
        raise ValueError("Output path crosses a symlink")
    selected, missing = select_windows(caches, list(DEFAULT_SEEDS if seeds is None else seeds), count, random_seed)
    template = json.loads(TEMPLATE.read_text())
    cases = [make_case(entry, template, playback_base) for entry in selected]
    # Source checks bracket the extraction, so a changed export cannot silently bind to old hashes.
    for cache in caches:
        for fact in cache["sources"]:
            checked(fact)
    hints = {category:sum(category in c["coverage_categories"] for c in cases) for category in CATEGORIES}
    manifest = {"kind":"directing_story_candidate_casebook", "status":"unjudged_candidates", "is_gold_standard":False,
                "target_count":count, "actual_count":len(cases), "random_seed":random_seed,
                "sampling":{"random_windows":sum(c["provenance"]["sample_selection_method"] == "fixed_seed_random_window" for c in cases),
                            "event_and_camera_hints":sum(c["provenance"]["sample_selection_method"] == "mechanical_event_or_camera_hint" for c in cases)},
                "source_demo_count":len(caches), "case_ids":[c["case_id"] for c in cases],
                "missing_seed_sources":missing, "candidate_hint_counts":hints,
                "seed_alias_map":{alias["case_id"]:c["case_id"] for c in cases for alias in c["seed_case_aliases"]},
                "coverage_gaps":{c:("no selected mechanical evidence" if not n else "candidate hints exist; story interpretation and acceptance annotation are unfilled") for c,n in hints.items()},
                "builder":fingerprint(Path(__file__)), "annotation_template":fingerprint(TEMPLATE),
                "sources":[fact for cache in caches for fact in cache["sources"]]}
    out.mkdir(parents=True)
    (out / "cases").mkdir()
    for case in cases:
        (out / "cases" / f"{case['case_id']}.json").write_text(json.dumps(case, ensure_ascii=False, indent=2)+"\n")
    (out / "casebook.json").write_text(json.dumps({"manifest":manifest, "cases":cases}, ensure_ascii=False, indent=2)+"\n")
    rows = []
    for case in cases:
        p = case["provenance"]
        rows.append(f"<tr><td>{html.escape(case['case_id'])}</td><td>{html.escape(p['match'])} · R{p['round']}</td><td>{p['window_start_tick']/p['tick_rate']:.2f}–{p['window_end_tick']/p['tick_rate']:.2f}s</td><td>{html.escape(', '.join(case['coverage_categories']) or '随机窗口')}</td><td><a href='{html.escape(p['playback_url'], quote=True)}'>播放</a> · <a href='cases/{case['case_id']}.json'>事实卡</a></td></tr>")
    (out / "index.html").write_text("<!doctype html><html lang='zh'><meta charset='utf-8'><title>导播故事窗口候选池</title><style>body{font:15px system-ui;background:#161713;color:#eee;padding:28px}td,th{padding:10px;border-bottom:1px solid #555}a{color:#a7d8fc}table{border-collapse:collapse}</style><h1>导播故事窗口候选池</h1><p>机械抽取的待判材料。类别是采样线索；没有真人评分、合理路径或金标。每例后续结果已知。</p><p>播放链接定位窗口起点；原导播页会继续播放，窗口终点见事实卡。原版/候选版本仍需在配对评审中绑定。</p><table><tr><th>案例</th><th>比赛</th><th>Demo时间</th><th>线索</th><th>查看</th></tr>"+"".join(rows)+"</table></html>\n")
    manifest["outputs"] = [fingerprint(p) for p in sorted(out.rglob("*")) if p.is_file()]
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", action="append", type=Path, default=[])
    parser.add_argument("--library", type=Path)
    parser.add_argument("--seeds", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--target-count", type=int, default=36)
    parser.add_argument("--random-seed", type=int, default=20261005)
    parser.add_argument("--playback-base", default="http://127.0.0.1:8796")
    args = parser.parse_args()
    if not Path("/Volumes/ORICO").is_mount() and ROOT.is_relative_to(Path("/Volumes/ORICO")):
        raise ValueError("ORICO must be mounted before writing derived artifacts")
    seeds = json.loads(args.seeds.read_text())["seeds"] if args.seeds else None
    result = build(discover(args.cache, args.library), args.out, seeds=seeds, count=args.target_count,
                   random_seed=args.random_seed, playback_base=args.playback_base)
    print(json.dumps({k:result[k] for k in ("actual_count", "source_demo_count", "candidate_hint_counts", "missing_seed_sources")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
