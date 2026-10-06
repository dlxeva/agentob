"""Build an isolated multi-track delayed-directing study, without running policies.

The input contract matches build_dwell_review's meta/rounds/tracks/results data.
Blind mode hides condition names and posthoc totals in the viewing UI; it is not
cryptographic concealment from someone inspecting the local JSON or HTML source.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import html
import json
import os
from pathlib import Path
import random
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
ALLOWED_TRACKS = {"baseline", "dwell", "h0", "h5", "h10", "h30"}
STATES = {"predict", "react", "pass_by", "miss"}


def fingerprint(path: Path) -> dict:
    payload = path.read_bytes()
    return {"path": str(path.resolve()), "bytes": len(payload),
            "sha256": hashlib.sha256(payload).hexdigest()}


def check_source(fact: dict) -> dict:
    if not isinstance(fact, dict) or not {"path", "bytes", "sha256"} <= fact.keys():
        raise ValueError("Missing source fingerprint")
    path = Path(fact["path"])
    if not path.is_absolute() or type(fact["bytes"]) is not int or fact["bytes"] < 0:
        raise ValueError("Source path must be absolute and size nonnegative")
    actual = fingerprint(path)
    if actual["sha256"] != fact["sha256"] or actual["bytes"] != fact["bytes"]:
        raise ValueError(f"Source SHA/bytes mismatch: {path}")
    return actual


def source_facts(value):
    """Traverse nested source manifests, skipping explicit unavailable entries."""
    if isinstance(value, dict):
        if value.get("available") is False:
            return
        if {"path", "bytes", "sha256"} <= value.keys():
            yield value
        else:
            for child in value.values():
                yield from source_facts(child)
    elif isinstance(value, list):
        for child in value:
            yield from source_facts(child)


def integer(value, label):
    if type(value) is not int or value < 0:
        raise ValueError(f"Invalid {label}")
    return value


def prepare_study(study: dict, world: dict) -> tuple[dict, dict, list[dict]]:
    """Verify identity, clocks, targets and evaluation denominator before copying."""
    meta = study["meta"]
    if (meta["source_sha"] != world["meta"]["demoSha"]
            or meta["players"] != world["players"]
            or meta["tick_rate"] != world["meta"]["tickRate"]):
        raise ValueError("Study/world identity or clock mismatch")
    integer(meta["tick_rate"], "tick_rate")
    if meta["tick_rate"] == 0:
        raise ValueError("tick_rate must be positive")
    keys = set(study["tracks"])
    if "baseline" not in keys or not keys <= ALLOWED_TRACKS:
        raise ValueError("Missing baseline or unknown study track")
    if keys != set(study["results"]["tracks"]) or study["tracks"] != world["directorTracks"]:
        raise ValueError("Study/world/results track mismatch")
    rounds = study["rounds"]
    if not rounds:
        raise ValueError("Missing rounds")
    bounds = {}
    previous = -1
    frames = {}
    for number, frame in world["frames"]:
        frames.setdefault(number, []).append(frame[0])
    for r in rounds:
        number = integer(r["round"], "round")
        start, end = integer(r["start_tick"], "start_tick"), integer(r["end_tick"], "end_tick")
        if (number in bounds or number <= max(bounds, default=-1) or start > end
                or start <= previous or number not in frames
                or start < min(frames[number]) or end > max(frames[number])):
            raise ValueError("Invalid round clock or world frame coverage")
        bounds[number] = (start, end)
        previous = end
    if rounds[0]["start_tick"] != meta["first_tick"] or rounds[-1]["end_tick"] != meta["last_tick"]:
        raise ValueError("Study bounds/round clock mismatch")

    def round_tick(tick, number):
        integer(tick, "tick")
        if number not in bounds or not bounds[number][0] <= tick <= bounds[number][1]:
            raise ValueError("Tick outside round clock")

    names = [p["name"] for p in meta["players"]]
    if not names or len(set(names)) != len(names):
        raise ValueError("Invalid player mapping")
    sources = []
    grid, denominator = None, None
    for key, track in study["tracks"].items():
        sources.append(check_source(track["source"]))
        rows = track["rows"]
        if not rows:
            raise ValueError("Empty decision track")
        last = -1
        changes = []
        for i, row in enumerate(rows):
            round_tick(row["tick"], row["round"])
            if row["tick"] <= last or row["action"] not in {"KEEP", "SWITCH"}:
                raise ValueError("Invalid decision clock or action")
            last = row["tick"]
            target = row["target_player_id"]
            index = row["player_index"]
            if type(index) is not int or not 0 <= index < len(names) or names[index] != target:
                raise ValueError("Unknown decision target/player mapping")
            if i == 0 or target != rows[i - 1]["target_player_id"]:
                changes.append([row["tick"], index])
        if track["pov"] != changes or [c[:2] for c in track["switches"]] != changes:
            raise ValueError("Track POV/switches differ from decision rows")
        current_grid = [(r["tick"], r["round"]) for r in rows]
        if grid is not None and grid != current_grid:
            raise ValueError("Cross-track decision clock mismatch")
        grid = current_grid
        result = study["results"]["tracks"][key]
        events, identities = result["events"], []
        for e in events:
            round_tick(e["tick"], e["round"])
            round_tick(e["event_start_tick"], e["round"])
            if (e["event_start_tick"] > e["tick"] or e["killer"] not in names or e["victim"] not in names
                    or e["state"] not in STATES or type(e["participant_one_tick_before_peak"]) is not bool):
                raise ValueError("Invalid event identity/state")
            identities.append((e["event_id"], e["tick"], e["event_start_tick"], e["round"], e["killer"], e["victim"]))
        if len({e[0] for e in identities}) != len(identities):
            raise ValueError("Duplicate event identity")
        if denominator is not None and denominator != sorted(identities):
            raise ValueError("Cross-track event denominator mismatch")
        denominator = sorted(identities)
        if meta.get("common_event_count", len(events)) != len(events):
            raise ValueError("Study event denominator mismatch")
        ids = {e["event_id"] for e in events}
        for kind in ("switches", "ping_pong", "departures"):
            for anchor in result["navigation"][kind]:
                round_tick(anchor["tick"], anchor["round"])
                if kind == "departures" and anchor.get("event_id") not in ids:
                    raise ValueError("Departure refers to unknown event")
    if meta.get("decision_count", len(grid)) != len(grid):
        raise ValueError("Study decision count mismatch")
    for fact in source_facts({"meta": meta.get("source", {}), "results": study["results"].get("sources", []),
                              "world": world["meta"].get("sources", {})}):
        sources.append(check_source(fact))
    page, rendered_world = copy.deepcopy(study), copy.deepcopy(world)
    page["meta"].update(default_track="baseline", comparison_available=False, review_version="delay-study")
    # The child player never receives planner reasons, scores or future cutoffs.
    rendered_world["directorTracks"] = viewing_tracks(study["tracks"])
    return page, rendered_world, sources


def viewing_tracks(tracks: dict) -> dict:
    result = {}
    for key, track in tracks.items():
        result[key] = {"label": "研究轨道", "pov": copy.deepcopy(track["pov"]), "fbs": [],
                       "source": "本地研究回放", "summaries": {},
                       "switches": [c[:3] + ["", []] for c in track["switches"]],
                       "rows": [{**{k: r[k] for k in ("tick", "round", "target_player_id", "player_index", "action")},
                                 "winning_unit": "", "blocked_by": [], "reason_codes": []} for r in track["rows"]]}
    return result


def blind_mapping(study: dict) -> dict:
    keys = list(study["tracks"])
    random.Random(study["meta"]["source_sha"]).shuffle(keys)
    return {key: {"alias": chr(65 + i), "label": study["tracks"][key]["label"]} for i, key in enumerate(keys)}


def replace_once(text: str, old: str, new: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"Review template binding changed: {old}")
    return text.replace(old, new)


def render_review(study: dict, mapping: dict) -> str:
    page = copy.deepcopy(study)
    # Planner metadata remains in the study input/receipt, never in viewing rows.
    page["tracks"] = viewing_tracks(study["tracks"])
    for key, track in page["tracks"].items():
        track["label"] = study["tracks"][key]["label"]
        track["blind_label"] = mapping[key]["alias"]
    for result in page["results"]["tracks"].values():
        for kind, anchors in result["navigation"].items():
            for anchor in anchors:
                anchor["label"] = {"switches": "镜头变化", "ping_pong": "短时间返回镜头", "departures": "交火中离开参与者"}.get(kind, "异常记录")
    page["meta"].pop("source", None)
    page["results"].pop("sources", None)
    content = (HERE / "director.template.html").read_text()
    options = ''.join(f'<option value="{key}"{" selected" if key == "baseline" else ""}>{html.escape(track["label"])}</option>' for key, track in study["tracks"].items())
    replacements = {
        '<title>AgentOB · 自动导播播放器</title>': '<title>AgentOB · 延迟导播研究</title>',
        '<h1>AgentOB · 自动导播播放器</h1>': '<h1>AgentOB · 延迟导播研究</h1>',
        '<option value="rule">规则导播</option><option value="fixed_engine">模型导播（实验）</option>': options,
        "track='rule'": "track='baseline'",
        "director-player.html?embed=1&track=rule": "director-player.html?embed=1&track=baseline",
        '<div id="decision" class="why">播放后自动换人</div>': '<div id="decision" class="why">播放后自动换人</div><p id="shotAge"></p>',
        '默认使用规则导播，与对照中的存活状态一致。GBDT模型导播保留为实验选项；跨场验证没有显示稳定覆盖收益，切镜更多。': '研究版，各档未采纳默认。默认展示原版对照；档位标签见策略菜单。',
        '<a href="comparison.html">查看双栏对照与AI观察</a>': '<a href="comparison.html" hidden>查看双栏对照与AI观察</a> <a href="review-receipt.json">查看来源与构建回执</a> · <a href="blind-mapping.json">查看策略映射</a>',
        "`${row.action==='SWITCH'?'切换镜头':'继续跟随'} · ${UNIT[row.winning_unit]||row.winning_unit||'普通选择'}`": "`${row.action==='SWITCH'?'切换镜头':'继续跟随'}`",
        "const C=JSON.parse(document.getElementById('director-data').textContent),": "const BLIND=new URLSearchParams(location.search).get('blind')==='1';\nconst C=JSON.parse(document.getElementById('director-data').textContent),",
        "$('resultScope').onchange=e=>{resultScope=e.target.value;paint();};": "$('resultScope').onchange=e=>{resultScope=BLIND?'so_far':e.target.value;paint();};",
        "$('resultEvents').textContent=`${events.length} / ${r.events.length}`;": "$('resultEvents').textContent=BLIND?String(events.length):`${events.length} / ${r.events.length}`;",
        " paintResults();checks++;": " const sameRound=C.tracks[track].rows.filter(x=>x.round===state.round&&x.tick<=state.tick);\n const changed=sameRound.findLastIndex((x,i)=>i===0||x.target_player_id!==sameRound[i-1].target_player_id);\n $('shotAge').textContent=changed<0?'':`本镜头已停留 ${Math.max(0,(state.tick-sameRound[changed].tick)/TR).toFixed(1)}秒`;\n paintResults();checks++;",
    }
    for old, new in replacements.items():
        content = replace_once(content, old, new)
    blind = """if(BLIND){
 document.title='AgentOB · 盲评回放';document.querySelector('h1').textContent='AgentOB · 盲评回放';
 for(const option of $('policy').options)option.textContent=C.tracks[option.value].blind_label;
 $('resultScope').value='so_far';$('resultScope').disabled=true;
 $('resultScope').options[0].textContent='播放到这里';$('resultScope').options[1].remove();
 $('resultHint').textContent='只显示播放到这里已发生的记录。';
 document.querySelector('main>details').hidden=true;
 document.querySelector('.human-ref').hidden=true;
 document.body.dataset.blind='true';
}
"""
    content = replace_once(content, "screen.onload=()=>", blind + "screen.onload=()=>")
    payload = json.dumps(page, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    return content.replace("__DIRECTOR_DATA__", payload).replace("__PLAYBACK_CLOCK__", (HERE / "playback_clock.js").read_text())


def build(study_path: Path, world_path: Path, out: Path) -> dict:
    study_path, world_path, out = study_path.resolve(), world_path.resolve(), out.resolve()
    if out.exists() or out in (study_path.parent, world_path.parent):
        raise ValueError("Use a fresh output directory")
    inputs = [fingerprint(study_path), fingerprint(world_path)]
    dependencies = [fingerprint(p) for p in (HERE / "director.template.html", HERE / "playback_clock.js",
                                              HERE / "index.template.html", HERE / "build.py")]
    study, world, sources = prepare_study(json.loads(study_path.read_text()), json.loads(world_path.read_text()))
    mapping = blind_mapping(study)
    parent = render_review(study, mapping)
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".delay-review-", dir=out.parent) as tmp:
        staging = Path(tmp)
        copied_world = staging / "review-world.json"
        copied_world.write_text(json.dumps(world, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c"))
        (staging / "director.html").write_text(parent)
        (staging / "blind-mapping.json").write_text(json.dumps(mapping, ensure_ascii=False, indent=2) + "\n")
        env = {**os.environ, "PYTHONPATH": str(ROOT / "src")}
        subprocess.run([sys.executable, str(HERE / "build.py"), "--demo", f"match={copied_world}", "-o", str(staging / "director-player.html")], cwd=ROOT, env=env, check=True)
        for fact in inputs + sources + dependencies:
            check_source(fact)
        outputs = [{"name": p.name, "bytes": p.stat().st_size, "sha256": fingerprint(p)["sha256"]} for p in sorted(staging.iterdir())]
        receipt = {"kind": "delayed_directing_review", "status": "research_not_default", "source_sha": study["meta"]["source_sha"],
                   "tracks": list(study["tracks"]), "default_track": "baseline", "inputs": inputs,
                   "source_files_verified": sources, "dependencies": dependencies, "builder": fingerprint(Path(__file__)),
                   "outputs": outputs, "blind_mode": "display_anonymization_not_cryptographic", "human_review": "pending"}
        (staging / "review-receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
        staging.rename(out)
    print(json.dumps({"page": str(out / "director.html"), "tracks": receipt["tracks"]}, ensure_ascii=False))
    return receipt


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--world", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    build(args.study, args.world, args.out)
