"""Study rendering must preserve shared facts while hiding planning-only fields."""
import copy
import importlib.util
import json
from pathlib import Path
import re
import shutil
import subprocess

import pytest

spec = importlib.util.spec_from_file_location("build_delay_review", Path(__file__).parents[1] / "player/build_delay_review.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


@pytest.fixture
def payloads(tmp_path):
    log = tmp_path / "decisions.jsonl"
    log.write_text("fixture decisions\n")
    fact = builder.fingerprint(log)
    tracks, results = {}, {}
    for key in ("baseline", "dwell", "h0", "h5", "h10", "h30"):
        rows = [{"tick": 100, "round": 1, "target_player_id": "Alice", "player_index": 0, "action": "SWITCH",
                 "winning_unit": "FUTURE_KILLER_SECRET", "reason_codes": ["future death"], "blocked_by": [],
                 "future_cutoff_tick": 2020, "model_score": 123.456},
                {"tick": 132, "round": 1, "target_player_id": "Alice", "player_index": 0, "action": "KEEP",
                 "winning_unit": "secret", "blocked_by": [], "reason_codes": []}]
        tracks[key] = {"label": f"策略 {key}", "rows": rows, "pov": [[100, 0]],
                       "switches": [[100, 0, "SWITCH", "secret", ["future death"]]], "source": fact, "summaries": {}}
        results[key] = {"events": [{"event_id": "demo:140:Bob", "tick": 140, "round": 1, "event_start_tick": 120,
                                    "killer": "Alice", "victim": "Bob", "state": "predict", "participant_one_tick_before_peak": True}],
                        "navigation": {"switches": [{"tick": 100, "round": 1, "label": "FUTURE_KILLER_SECRET"}],
                                       "ping_pong": [], "departures": []}}
    players = [{"name": "Alice", "team": "T"}, {"name": "Bob", "team": "CT"}]
    study = {"meta": {"source_sha": "a" * 64, "players": players, "tick_rate": 64, "first_tick": 100,
                      "last_tick": 160, "decision_count": 2, "common_event_count": 1, "match": "test"},
             "rounds": [{"round": 1, "start_tick": 100, "end_tick": 160}],
             "tracks": tracks, "results": {"tracks": results, "sources": [fact], "human_reference": None}}
    world = {"meta": {"demoSha": "a" * 64, "tickRate": 64}, "players": copy.deepcopy(players),
             "frames": [[1, [96]], [1, [160]]], "directorTracks": copy.deepcopy(tracks)}
    return study, world


def embedded_data(html):
    return json.loads(re.search(r'<script id="director-data" type="application/json">(.*?)</script>', html, re.S).group(1))


def test_multi_track_default_selector_matches_actual_track(payloads):
    study, world, _ = builder.prepare_study(*payloads)
    html = builder.render_review(study, builder.blind_mapping(study))
    for key in builder.ALLOWED_TRACKS:
        assert f'<option value="{key}"' in html
    assert '<option value="baseline" selected>' in html
    assert "track='baseline'" in html
    assert "director-player.html?embed=1&track=baseline" in html
    assert "actual.tick!==state.tick||actual.round!==state.round||actual.track!==track||actual.target!==target" in html
    assert "actual.cameraPlayer!==target" in html
    assert "本镜头已停留" in html
    assert "研究版，各档未采纳默认" in html


def test_no_future_reasons_in_viewing_parent_or_child(payloads):
    study, world, _ = builder.prepare_study(*payloads)
    html = builder.render_review(study, builder.blind_mapping(study))
    assert "FUTURE_KILLER_SECRET" not in html
    assert "future death" not in html
    assert "future_cutoff_tick" not in html
    assert "model_score" not in html
    assert "FUTURE_KILLER_SECRET" not in json.dumps(world)
    assert "future_cutoff_tick" not in json.dumps(world)
    data = embedded_data(html)
    assert all(not t["rows"][0]["winning_unit"] for t in data["tracks"].values())


def test_blind_disables_whole_results_hides_true_labels_and_sources(payloads):
    study, _world, _ = builder.prepare_study(*payloads)
    mapping = builder.blind_mapping(study)
    assert {v["alias"] for v in mapping.values()} == set("ABCDEF")
    assert mapping == builder.blind_mapping(study)
    html = builder.render_review(study, mapping)
    assert "get('blind')==='1'" in html
    assert "option.textContent=C.tracks[option.value].blind_label" in html
    assert "resultScope=BLIND?'so_far':e.target.value" in html
    assert "options[1].remove()" in html
    assert "textContent=BLIND?String(events.length)" in html
    assert "document.querySelector('main>details').hidden=true" in html
    assert "e.tick<=cut" in html
    assert "completed.has(e.event_id)" in html


@pytest.mark.parametrize("kind", ["unknown", "missing_baseline", "grid", "event", "event_start", "world_clock", "round_clock", "player", "world_track", "source"])
def test_reject_false_comparisons(payloads, kind):
    study, world = payloads
    if kind == "unknown":
        study["tracks"]["unknown"] = study["tracks"].pop("h30")
    elif kind == "missing_baseline":
        del study["tracks"]["baseline"]
    elif kind == "grid":
        study["tracks"]["h5"]["rows"][1]["tick"] = 133
        world["directorTracks"] = copy.deepcopy(study["tracks"])
    elif kind in {"event", "event_start"}:
        study["results"]["tracks"]["h5"]["events"][0]["tick" if kind == "event" else "event_start_tick"] += 1
    elif kind == "world_clock":
        world["meta"]["tickRate"] = 128
    elif kind == "round_clock":
        study["rounds"][0]["end_tick"] = 164
    elif kind == "player":
        study["tracks"]["h5"]["rows"][0]["target_player_id"] = "Charlie"
        world["directorTracks"] = copy.deepcopy(study["tracks"])
    elif kind == "world_track":
        world["directorTracks"]["h5"]["rows"][0]["player_index"] = 1
    else:
        Path(study["tracks"]["h5"]["source"]["path"]).write_text("changed")
    with pytest.raises(ValueError):
        builder.prepare_study(study, world)


def test_inputs_not_mutated_by_preparation_or_rendering(payloads):
    study, world = payloads
    before = copy.deepcopy(payloads)
    page, child, _ = builder.prepare_study(study, world)
    builder.render_review(page, builder.blind_mapping(page))
    assert payloads == before
    assert child["frames"] == world["frames"]
    assert child["players"] == world["players"]


def test_escape_script_and_html_labels(payloads):
    study, world = payloads
    study["tracks"]["h5"]["label"] = '</script><img src=x onerror="boom">'
    world["directorTracks"] = copy.deepcopy(study["tracks"])
    page, _, _ = builder.prepare_study(study, world)
    html = builder.render_review(page, builder.blind_mapping(page))
    assert '<img src=x onerror="boom">' not in html
    assert "&lt;/script&gt;&lt;img" in html
    assert embedded_data(html)["tracks"]["h5"]["label"] == study["tracks"]["h5"]["label"]


def test_fresh_directory_required_before_writing(payloads, tmp_path):
    study_path, world_path = tmp_path / "study.json", tmp_path / "world.json"
    study_path.write_text(json.dumps(payloads[0]))
    world_path.write_text(json.dumps(payloads[1]))
    with pytest.raises(ValueError, match="fresh"):
        builder.build(study_path, world_path, tmp_path)


def test_bad_source_aborts_before_output_directory_created(payloads, tmp_path):
    study, world = payloads
    Path(study["tracks"]["baseline"]["source"]["path"]).write_text("tampered")
    study_path, world_path = tmp_path / "study.json", tmp_path / "world.json"
    study_path.write_text(json.dumps(study))
    world_path.write_text(json.dumps(world))
    out = tmp_path / "review"
    with pytest.raises(ValueError, match="mismatch"):
        builder.build(study_path, world_path, out)
    assert not out.exists()


def test_blind_counts_only_completed_events_and_rewind_removes_them(payloads):
    node = shutil.which("node")
    if not node:
        pytest.skip("Node is required to exercise the viewing controller")
    study, _world, _ = builder.prepare_study(*payloads)
    html = builder.render_review(study, builder.blind_mapping(study))
    start, end = html.index("function resultRecords()"), html.index("function navigateResult(")
    functions = html[start:end]
    data = embedded_data(html)
    js = """
const C=DATA,BLIND=true,TR=64,track='baseline';
let state={tick:132},resultScope='so_far',resultKind='miss',resultStamp='';
const elements={};
function $(id){return elements[id]??={textContent:'',replaceChildren(){},append(){}};}
const document={body:{dataset:{}},createElement(){return {append(){}};}};
function seek(t){state.tick=t;}
FUNCTIONS
const observations=[];
for(const tick of [132,140,132]){state.tick=tick;paintResults();observations.push({tick,count:$('resultEvents').textContent,miss:$('resultMiss').textContent,switches:$('resultSwitch').textContent});}
process.stdout.write(JSON.stringify(observations));
""".replace("DATA", json.dumps(data)).replace("FUNCTIONS", functions)
    run = subprocess.run([node, "-e", js], check=True, text=True, capture_output=True)
    observations = json.loads(run.stdout)
    assert [row["count"] for row in observations] == ["0", "1", "0"]
    assert all("/" not in row["count"] for row in observations)
    assert all(row["switches"] == 1 for row in observations)
