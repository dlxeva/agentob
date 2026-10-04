"""The two views must share identity, decision tracks and frame coverage."""
import copy
import importlib.util
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("build_comparison", Path(__file__).parents[1] / "player/build_comparison.py")
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


@pytest.fixture
def payloads():
    tracks = {"rule": {"pov": [[100, 0]]}, "fixed": {"pov": [[100, 1]]}}
    comparison = {
        "meta": {"source_sha": "demo", "players": [{"name": "A"}], "tick_rate": 64, "first_tick": 100, "last_tick": 220},
        "tracks": tracks,
        "comparisons": {"model": {"left": "rule", "right": "fixed"}},
        "cases": [{"id": "c1", "round": 1, "start_tick": 100, "anchor_tick": 128, "end_tick": 140, "comparison": "model"}],
        "navigation": {"model": {"switches": [{"round": 2, "tick": 208}]}},
    }
    world = {"meta": {"demoSha": "demo", "tickRate": 64}, "players": [{"name": "A"}], "directorTracks": copy.deepcopy(tracks), "frames": [[1, [96]], [1, [144]], [2, [192]], [2, [224]]]}
    return comparison, world


def test_replay_bounds_use_actual_frames_and_decision_coverage(payloads):
    page = builder.prepare_page(*payloads)
    assert page["rounds"] == [{"round": 1, "start_tick": 100, "end_tick": 144}, {"round": 2, "start_tick": 192, "end_tick": 220}]


@pytest.mark.parametrize("kind", ["demo", "players", "tick_rate", "track"])
def test_reject_pairing_that_could_display_false_comparisons(payloads, kind):
    comparison, world = payloads
    if kind == "demo":
        world["meta"]["demoSha"] = "other"
    elif kind == "players":
        world["players"][0]["name"] = "B"
    elif kind == "tick_rate":
        world["meta"]["tickRate"] = 128
    else:
        world["directorTracks"]["fixed"]["pov"][0][1] = 0
    with pytest.raises(ValueError):
        builder.prepare_page(comparison, world)


@pytest.mark.parametrize("kind", ["case", "anchor"])
def test_reject_windows_in_unrendered_round_gaps(payloads, kind):
    comparison, world = payloads
    if kind == "case":
        comparison["cases"][0]["end_tick"] = 150
    else:
        comparison["navigation"]["model"]["switches"][0]["tick"] = 160
    with pytest.raises(ValueError):
        builder.prepare_page(comparison, world)
