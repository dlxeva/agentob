import json
import subprocess
import sys

import numpy as np
import pytest

from agentob.cs2_realtime import CausalDemoFeed
from agentob.gsi_replay import synthetic_tables
from agentob.kill_features import FEATURES, KillFeatures, weapon_class
from agentob.kill_picker import CLUTCH, KillScorer, TreeModel
from agentob.live_sender import Sender
from agentob.live_stream import LiveSession
from agentob.score_picker import MIN_DWELL, ScorePicker
from agentob.window_stream import STEP, WindowStream
from tools.cs2.service_sim import main, packets


def player(tick, name, team, x, yaw=0., health=100, **extra):
    return dict(tick=tick, round=1, player_id=name, team=team, x=x, y=0., z=0., health=health,
                yaw=yaw, pitch=0., weapon="weapon_ak47", **extra)


def packet(tick, *players, events=()):
    return dict(tick=tick, players=list(players), events=list(events))


def test_later_packets_cannot_change_earlier_scores():
    stream = list(packets(CausalDemoFeed(*synthetic_tables())))
    a, b = KillScorer(), KillScorer()
    cut = len(stream) // 2
    first = [a.accept(p) for p in stream][:cut]
    assert first == [b.accept(p) for p in stream[:cut]]
    assert any(first)


def test_parser_and_spectator_field_names_give_the_same_features():
    gsi = [player(0, "A", "T", 0.), player(0, "B", "CT", 500., 180.)]
    demo = [dict(tick=0, round=1, player_id=r["player_id"], X=r["x"], Y=0., Z=0., health=100, yaw=r["yaw"],
                 pitch=0., is_alive=True, active_weapon_name="AK-47",
                 team_name={"T": "TERRORIST", "CT": "CT"}[r["team"]]) for r in gsi]
    (n1, x1), (n2, x2) = (KillFeatures().accept(0, rows, []) for rows in (gsi, demo))
    assert n1 == n2 == ["A", "B"]
    np.testing.assert_array_equal(x1, x2)
    assert x1[0, FEATURES.index("near_dist")] == 500
    assert x1[0, FEATURES.index("near_aim")] == x1[0, FEATURES.index("near_aimed_at")] == 0
    assert weapon_class("weapon_m4a1_silencer") == weapon_class("M4A1-S") == 4
    assert weapon_class("weapon_hegrenade") == weapon_class("High Explosive Grenade") == 1
    assert weapon_class("M9 Bayonet") == weapon_class(None) == 0


def test_facing_duel_scores_above_distant_players_and_dead_are_left_out():
    rows = [player(0, "A", "T", 0.), player(0, "B", "CT", 400., 180.), player(0, "C", "T", -6000., 180.),
            player(0, "D", "CT", 7000.), player(0, "E", "CT", 50., health=0)]
    scores = KillScorer().accept(packet(0, *rows))
    assert set(scores) == set("ABCD")
    assert min(scores["A"], scores["B"]) > max(scores["C"], scores["D"])


def test_lone_survivor_stays_on_top_through_the_last_duel():
    s = KillScorer()
    a, b, c = player(0, "A", "T", 0.), player(0, "B", "CT", 900.), player(0, "C", "CT", 5000.)
    scores = s.accept(packet(0, a, b, c))
    assert max(scores, key=scores.get) == "A" and scores["A"] > CLUTCH
    scores = s.accept(packet(32, *(dict(r, tick=32) for r in (a, b))))
    assert max(scores, key=scores.get) == "A"
    assert max(KillScorer().accept(packet(0, a, b)).values()) < 1  # a plain 1v1 is not a clutch


def test_living_target_is_never_left_before_the_floor_but_a_dead_one_is():
    p = ScorePicker()
    assert p.decide(0, 1, dict(A=.3, B=.1)) == "A"
    for t in range(STEP, MIN_DWELL, STEP):
        assert p.decide(t, 1, dict(A=0., B=3.)) == "A"
    assert p.decide(MIN_DWELL, 1, dict(A=.2, B=.35)) == "A"  # not enough to gain
    assert p.decide(MIN_DWELL + STEP, 1, dict(A=0., B=3.)) == "B"
    assert p.decide(MIN_DWELL + 2*STEP, 1, dict(A=.1)) == "A"
    p.observe("B", MIN_DWELL + 2*STEP, 1)  # the real camera restarts the clock
    assert p.decide(MIN_DWELL + 3*STEP, 1, dict(A=1., B=0.)) == "B"
    assert p.decide(MIN_DWELL + 4*STEP, 1, {}) is None


def test_model_file_must_match_the_feature_code(tmp_path):
    spec = json.loads(json.dumps(dict(features=["other"])))
    path = tmp_path / "m.json"
    path.write_text(json.dumps(spec))
    with pytest.raises(ValueError):
        TreeModel(path)


def test_service_refuses_lookahead_and_missing_or_partial_scores():
    with pytest.raises(ValueError):
        WindowStream(10, "kill_model")
    with pytest.raises(ValueError):
        WindowStream(0, "unknown")
    s = LiveSession("m", 0, delay=0, picker="kill_model")
    frame = dict(match="m", tick=0, round=1, live=["A", "B"], target_player_id="A", events=[])
    for bad in (frame, dict(frame, scores=dict(A=1.)), dict(frame, scores=dict(A=1., B=float("nan")))):
        with pytest.raises(ValueError):
            s.ingest(json.dumps(bad).encode())
    s.ingest(json.dumps(dict(frame, scores=dict(A=.1, B=.9))).encode())
    row = s.poll()
    assert row["target_player_id"] == "B" and row["support"] == row["cutoff"] == 0


def test_default_sender_format_is_unchanged():
    assert Sender(1, "m").scorer is None
    # The default path must not need numpy, which is only an optional dependency.
    code = ("import sys; import agentob.live_stream; from agentob.live_sender import Sender; "
            "Sender(1, 'm'); sys.exit('agentob.kill_picker' in sys.modules)")
    subprocess.run([sys.executable, "-c", code], check=True)


def test_whole_service_runs_with_the_kill_model(tmp_path):
    report = main(["--synthetic", "--mode", "nodelay", "--picker", "kill_model", "--out", str(tmp_path / "r")])
    assert report["audit"]["max_lookahead_seconds"] == 0
    assert report["audit"]["statuses"]["confirmed_at_clock_sample"] >= 1
