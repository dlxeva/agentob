import json

import pytest

from tools.judge.stream_score_v2 import score_v2


def rows(povs, rnd=1, start=0):
    return [dict(tick=start+i*32, round=rnd, live=list("ABCD"), target_player_id=p,
                 teams={"A": "CT", "B": "CT", "C": "T", "D": "T"})
            for i, p in enumerate(povs)]


def kill(tick, killer="A", victim="C", rnd=1):
    return dict(tick=tick, round=rnd, event_name="player_death",
                attacker_name=killer, user_name=victim)


def test_lead_from_final_unbroken_entry_not_pass_by():
    events = [dict(tick=1, round=1, event_name="weapon_fire", user_name="A", weapon="weapon_knife"),
              dict(tick=48, round=1, event_name="player_hurt", user_name="C", attacker_name="A"),
              kill(111)]
    r = score_v2(events, rows("ABAC"))
    assert r["peak"] == 1 and r["full_action"] == 0
    assert r["median_lead_seconds"] == -.25 and r["fallback_kills"] == 0
    r = score_v2(events, rows("BACA"))
    assert r["full_action"] == 1 and r["median_lead_seconds"] == .25
    assert score_v2(events, rows("AAAB"))["median_lead_seconds"] is None


def test_no_contact_fallback_and_lookback_cap():
    events = [dict(tick=128, round=1, event_name="weapon_fire", user_name="C"), kill(512)]
    r = score_v2(events, rows("A"*17))
    assert r["fallback_kills"] == r["full_action"] == 1
    assert r["median_lead_seconds"] == 6


def test_complete_multikill_tracks_attacker_not_victim():
    events = [kill(16), kill(528, "A", "D")]
    assert score_v2(events, rows("A"*17))["multikills_full"] == 1
    r = score_v2(events, rows("A"*8+"C"+"A"*8))
    assert (r["multikills"], r["multikills_full"], r["peak"]) == (1, 0, 2)
    assert score_v2([kill(15), events[1]], rows("A"*17))["multikills"] == 0


def test_simultaneous_and_consecutive_conflicts():
    events = [kill(8), kill(8, "B", "D")]
    r = score_v2(events, rows("A"))
    assert r["peak_rate"] == .5 and r["conflicts"] == 1 and not r["conflicts_both"]
    events[1]["tick"] = 136
    assert score_v2(events, rows("AAAAB"))["conflicts_both"] == 1
    events[1]["tick"] += 1
    assert score_v2(events, rows("AAAAB"))["conflicts"] == 0


def test_round_boundaries_reset_history():
    events = [kill(15), kill(33, "A", "D", rnd=2)]
    r = score_v2(events, rows("A")+rows("D", 2, 32))
    assert r["peak"] == 2 and r["median_lead_seconds"] == 8/64
    assert r["multikills"] == r["conflicts"] == r["switches"] == 0
    assert r["mean_dwell_seconds"] == .5


@pytest.mark.parametrize("povs,full", [("BAAC", 1), ("BACC", 0)])
def test_clutch_continues_through_one_on_one(povs, full):
    track = rows(povs)
    for row, live in zip(track, ("ABCD", "ACD", "AC", "C")):
        row["live"] = list(live)
    r = score_v2([], track)
    assert (r["clutches"], r["clutches_full"]) == (1, full)


def test_switch_actions_and_dwell_exclude_gaps():
    events = [dict(round=1, tick=80, event_name="bomb_planted", user_name="C")]
    r = score_v2(events, rows(["A", "B", "C", "C", None, "A"]))
    assert r["switches"] == 2 and r["unproductive_switches"] == 1
    assert r["unproductive_rate"] == .5 and r["mean_dwell_seconds"] == .625
    assert r["kills"] == 0 and r["peak_rate"] is None
    empty = score_v2([], rows([None]))
    assert empty["unproductive_rate"] is empty["mean_dwell_seconds"] is None
    json.dumps(empty, allow_nan=False)


def test_switch_usefulness_cutoff_is_exclusive():
    assert score_v2([kill(223)], rows("B"+"A"*7))["unproductive_switches"] == 0
    assert score_v2([kill(224)], rows("B"+"A"*7))["unproductive_switches"] == 1


@pytest.mark.parametrize("events,track", [
    ([], []), ([], rows("AAA")[::2]), ([], rows("X")),
    ([kill(1, rnd=2)], rows("A")), ([kill(32)], rows("A")),
    ([kill(15), kill(10)], rows("A")), ([kill(1, "A", "A")], rows("A")),
])
def test_invalid_inputs_fail_closed(events, track):
    with pytest.raises(ValueError):
        score_v2(events, track)


@pytest.mark.parametrize("bad", [None, -1, 1.0, True])
def test_round_required_on_events_and_rows(bad):
    e = kill(0)
    track = rows("A")
    if bad is None:
        del e["round"]
        del track[0]["round"]
    else:
        e["round"] = track[0]["round"] = bad
    with pytest.raises(ValueError):
        score_v2([e], rows("A"))
    with pytest.raises(ValueError):
        score_v2([], track)


@pytest.mark.parametrize("event", [kill(0, "x", "C"), kill(0, "A", "x")])
def test_kill_participants_must_be_rostered(event):
    with pytest.raises(ValueError, match="participant"):
        score_v2([event], rows("A"))


def test_side_swap_is_round_scoped():
    track = rows("AA")
    track[1]["teams"] = dict(A="T", B="T", C="CT", D="CT")
    with pytest.raises(ValueError, match="team mapping"):
        score_v2([], track)
    track[1]["round"] = 2
    assert score_v2([kill(32, rnd=2)], track)["peak"] == 1
    del track[0]["teams"]
    with pytest.raises(ValueError, match="roster"):
        score_v2([], track)


def test_zero_based_round_is_scored():
    result = score_v2([kill(20, rnd=0)], rows("A", rnd=0))
    assert result["peak"] == result["kills"] == 1
