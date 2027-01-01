import json
import math

import pytest

from agentob.live_stream import Frame
from agentob.rule_stream import RuleStream
from agentob.spectator_feed import SpectatorFeed
from agentob.stream_maps import STREAM_MAPS


def envelope(tick=0, map_name="de_mirage"):
    players = {
        str(100+i): dict(name=f"P{i}", team="CT" if i < 5 else "T",
                         position=f"{i*100}, 2.5, 4.0", forward="0, 1, 0",
                         state=dict(health=100, armor=80), weapons={
                             "weapon_0": dict(state="active", name="weapon_ak47")})
        for i in range(10)
    }
    return dict(tick=tick, events=[], payload=dict(
        provider=dict(timestamp=1710000000, appid=730), map=dict(name=map_name, round=0),
        allplayers=players, auth={"token":"never-forward"}, previously=dict(score=9)))


@pytest.mark.parametrize("map_name", STREAM_MAPS)
def test_sender_contract(map_name):
    feed, rule = SpectatorFeed(), RuleStream()
    packet = feed.accept(envelope(0, map_name))
    assert "never-forward" not in json.dumps(packet)
    assert "previously" not in json.dumps(packet)
    assert packet["map_name"] == map_name
    player = packet["players"][3]
    assert (player["x"], player["y"], player["z"]) == (300., 2.5, 4.)
    assert player["yaw"] == 90 and player["pitch"] == 0
    assert player["weapon"] == "weapon_ak47"
    assert "steamid" not in player
    frame = rule.accept(packet)
    assert len(frame["live"]) == 10 and frame["round"] == 0
    assert rule.map_name == map_name
    data = envelope(32, map_name)
    data["payload"]["allplayers"]["103"]["state"]["health"] = 0
    data["events"] = [dict(tick=25, event_name="player_death", attacker_steamid=107,
                           user_steamid="103", future_label=True)]
    packet = feed.accept(data)
    assert packet["events"] == [dict(tick=25, event_name="player_death", attacker_name="P7", user_name="P3")]
    result = rule.accept(packet)
    assert "P3" not in result["live"]
    Frame.model_validate(dict(result, match="test", events=packet["events"]))


def test_never_synthesize_events_or_tick():
    feed = SpectatorFeed()
    data = envelope()
    del data["tick"]
    with pytest.raises(ValueError):
        feed.accept(data)
    feed.accept(envelope())
    data = envelope(32)
    data["payload"]["allplayers"]["100"]["state"]["health"] = 0
    assert feed.accept(data)["events"] == []


@pytest.mark.parametrize("mutation", [
    lambda d: d.update(tick=True),
    lambda d: d.update(tick=0),
    lambda d: d.update(tick=64),
    lambda d: d["payload"].update(agentob_sim={}),
    lambda d: d["payload"]["map"].update(name="de_inferno"),
    lambda d: d["payload"]["map"].update(round=2),
    lambda d: d["payload"]["allplayers"].pop("102"),
    lambda d: d["payload"]["allplayers"]["102"].update(name="new"),
    lambda d: d["payload"]["allplayers"]["102"].update(team="T"),
    lambda d: d["payload"]["allplayers"]["102"].update(name="P0"),
    lambda d: d["payload"]["allplayers"]["102"].update(position="nan, 2, 3"),
    lambda d: d["payload"]["allplayers"]["102"].update(forward="0, 0, 0"),
    lambda d: d["payload"]["allplayers"]["102"]["state"].update(health=math.inf),
    lambda d: d.pop("events"),
    lambda d: d.update(events=[dict(tick=33, event_name="round_start")]),
    lambda d: d.update(events=[dict(tick=0, event_name="round_start")]),
    lambda d: d.update(events=[dict(tick=t, event_name="weapon_fire") for t in (30, 20)]),
    lambda d: d.update(events=[dict(tick=32, event_name="player_death", user_name="P5")]),
    lambda d: d.update(events=[dict(tick=32, event_name="player_hurt", user_name="P5",
                                   attacker_name="P1", attacker_steamid=100)]),
])
def test_bad_frames_do_not_advance_cursor(mutation):
    feed = SpectatorFeed()
    feed.accept(envelope())
    data = envelope(32)
    mutation(data)
    with pytest.raises(ValueError):
        feed.accept(data)
    assert feed.accept(envelope(32))["tick"] == 32


def test_jsonl_fail_closed(monkeypatch, capsys):
    from io import BytesIO
    from types import SimpleNamespace
    from agentob.spectator_feed import main

    items = [envelope(), envelope(64)]
    incoming = BytesIO(b"".join(json.dumps(item).encode()+b"\n" for item in items))
    monkeypatch.setattr("sys.stdin", SimpleNamespace(buffer=incoming))
    with pytest.raises(SystemExit, match="line 2, expected tick 32"):
        main()
    out = capsys.readouterr()
    assert json.loads(out.out)["tick"] == 0
    assert "never-forward" not in out.out+out.err


@pytest.mark.parametrize("world", STREAM_MAPS)
def test_spectator_to_benchmark(world):
    from tools.cs2.spectator_benchmark import benchmark
    rows = [envelope(t, world) for t in range(0, 320, 32)]
    rows[-1]["events"] = [
        dict(tick=270, event_name="weapon_fire", user_name="P5"),
        dict(tick=281, event_name="player_death", attacker_name="P5", user_name="P1")]
    rows[-1]["payload"]["allplayers"]["101"]["state"]["health"] = 0
    report = benchmark(rows)
    assert report["map_name"] == world and report["snapshots"] == 10
    assert report["short_windows"] == {"H0": 0, "H10": 9, "H20": 9}
    assert list(report["metrics"]) == ["Rule", "H0", "H10", "H20"]
    assert all(m["kills"] == 1 and m["fallback_kills"] == 0 for m in report["metrics"].values())
    assert "never-forward" not in json.dumps(report)


def test_no_extrapolation_at_end_of_feed():
    from tools.cs2.spectator_benchmark import benchmark
    rows = [envelope(0), envelope(32)]
    rows[-1]["events"] = [dict(tick=32, event_name="player_death", attacker_name="P5", user_name="P1")]
    rows[-1]["payload"]["allplayers"]["101"]["state"]["health"] = 0
    report = benchmark(rows)
    assert report["exclusive_end_tick"] == 32 and report["scored_steps"] == 1
    assert report["excluded_tail_kills"] == 1
    assert all(m["kills"] == 0 for m in report["metrics"].values())
    with pytest.raises(ValueError, match="no complete"):
        benchmark(rows[:1])
