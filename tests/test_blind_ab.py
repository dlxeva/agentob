import importlib.util
import json
from pathlib import Path

import polars as pl
import pytest

spec = importlib.util.spec_from_file_location(
    "blind_ab", Path(__file__).resolve().parents[1] / "tools/visual-eval/blind_ab.py")
ab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ab)


def write_run(path, camera, end=6400, lag=.5, glitch=None):
    path.mkdir()
    rows = [dict(tick=t, packet=i + 1, observed_name=camera(t), clock_source="cs2_hud", speed=1,
                 clock_read=100 + t / 64) for i, t in enumerate(range(0, end, 32))]
    if glitch:
        rows[glitch // 32]["clock_source"] = "console_pair"
    (path / "live.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    clock = [dict(monotonic=100 + lag + i * .5 + .3 * (i % 2), video=i * .5) for i in range(1, end // 32)]
    (path / "record-clock.jsonl").write_text("".join(json.dumps(r) + "\n" for r in clock))
    (path / "recording.mkv").touch()
    return ab.Run(path)


def test_tiles_need_a_visible_difference_and_clean_video(tmp_path):
    a = write_run(tmp_path / "a", lambda t: "X", glitch=3264)
    b = write_run(tmp_path / "b", lambda t: "Y" if t >= 1500 else "X")
    assert a.video_time(1280) == pytest.approx(19.5)
    runs = dict(nodelay=a, delayed=b)
    found, counts = ab.candidates([(1, 200, 1300), (2, 1300, 5500)], runs)
    assert found == {2: [1300, 4372]}  # 2324 and 3348 touch the glitch
    assert counts == dict(tiles=5, unusable=2, too_similar=1, eligible=2)
    assert ab.describe(b, 1300, []) == dict(cuts=1, shortest_hold_seconds=None, kills=0, kills_on_camera=0)


def test_recording_gap_is_unusable(tmp_path):
    run = write_run(tmp_path / "a", lambda t: "X")
    assert run.usable(1000, 2000)
    run.clock = [c for c in run.clock if c["video"] < 10]
    assert not run.usable(1000, 2000)


def test_draw_spreads_over_rounds_and_is_fixed():
    found = {n: [n * 10000, n * 10000 + 1024] for n in range(1, 9)}
    order = ab.draw(found)
    assert order == ab.draw(found) and len(order) == 16
    assert {p["round"] for p in order[:8]} == set(found)


def test_live_spans(tmp_path):
    pl.DataFrame(dict(tick=[0, 0, 100, 900, 1500, 2500], event_name=[
        "round_start", "round_end", "round_freeze_end", "round_end", "round_freeze_end", "round_end"])
    ).write_parquet(tmp_path / "events.parquet")
    assert ab.live_spans(tmp_path) == [(1, 100, 900), (2, 1500, 2500)]


def make_key(batch=1):
    facts = dict(nodelay=dict(kills_on_camera=0), delayed=dict(kills_on_camera=1))
    pairs = [dict(round=i, start=i, order=list(ab.ARMS[::-1] if i % 2 else ab.ARMS), repeat_of=None, facts=facts)
             for i in range(12)]
    pairs += [dict(pairs[i], order=pairs[i]["order"][::-1], repeat_of=i) for i in (0, 1)]
    return dict(batch=batch, pack=f"p{batch}", sources={}, pairs=pairs)


def answer(key, preferred):
    """preferred: arm, 'same' or 'broken' for each shown pair."""
    return dict(pack=key["pack"], answers=[
        dict(choice=w if w in ("same", "broken") else str(p["order"].index(w) + 1), problem="missed", unacceptable=[])
        for p, w in zip(key["pairs"], preferred)])


def test_score_unblinds_and_ignores_repeats():
    key = make_key()
    won = ab.score([key], [answer(key, ["delayed"] * 10 + ["same", "nodelay"] + ["delayed", "nodelay"])])
    assert won["verdict"] == "delayed" and won["wins"] == dict(nodelay=1, delayed=10)
    assert won["repeats"] == dict(consistent=1, inconsistent=1)
    assert won["problems_of_the_worse_clip"]["nodelay"] == {"missed": 10}
    assert won["preference_vs_kill_coverage"] == dict(agree=10, disagree=1, no_difference=0)
    close = ab.score([key], [answer(key, ["delayed"] * 9 + ["same"] * 3 + ["delayed"] * 2)])
    assert (close["verdict"], close["next_step"]) == ("undecided", "batch 2 is optional")
    flat = ab.score([key], [answer(key, ["same"] * 12 + ["same"] * 2)])
    assert flat["next_step"] == "stop"


def test_second_batch_uses_the_pooled_threshold():
    keys = [make_key(1), make_key(2)]
    answers = [answer(k, ["delayed"] * 9 + ["nodelay"] * 3 + ["delayed"] * 2) for k in keys]
    pooled = ab.score(keys, answers)
    assert (pooled["wins_needed"], pooled["verdict"]) == (18, "delayed")
    with pytest.raises(ValueError):
        ab.score(keys[1:], answers[1:])
    with pytest.raises(ValueError):
        ab.score(keys[:1], answers[1:])


def test_thresholds():
    assert [ab.needed(n) for n in (5, 12, 24)] == [None, 10, 18]
