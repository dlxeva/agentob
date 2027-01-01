import json
import sys

import pytest

from agentob.cstv_feed import forward, main, packets
from agentob.live_sender import Sender
from tools.cs2.service_sim import cstv_tables, service
from tools.cs2.service_sim import main as simulate


def players(tick, rnd=1):
    return [dict(tick=tick, round=rnd, player_id=f"P{i}", name=f"P{i}", steamid=str(i+1),
                 team_name="CT" if i < 5 else "TERRORIST", X=i*100., Y=0., Z=0., yaw=0., pitch=0.,
                 health=100, armor_value=0, is_alive=True) for i in range(10)]


def step(tick, rnd=1, events=()):
    return dict(tick=tick, src_tick=tick+960, wall_ms=1, players=players(tick, rnd), events=list(events))


def segment(n, base=960, name="de_mirage"):
    return dict(segment=n, base=base, map_name=name)


def lines(*rows):
    return [json.dumps(r) for r in rows]


START = dict(event_name="round_start", tick=0, round=1)
KILL = dict(event_name="player_death", tick=40, user_name="P1", attacker_name="P6", weapon="ak47", dmg_health=100)


@pytest.mark.parametrize("rows", [
    (step(0),),                                           # data before a segment
    (segment(2),),                                        # first segment missing
    (segment(1, base=961),),                              # not on the 32-tick grid
    (segment(1), step(0), step(64)),                      # lost step
    (segment(1), step(32)),                               # does not start at zero
    (segment(1, name="de_unknown"),),
    (segment(1), step(0)),                                # reader died
])
def test_bad_streams_are_rejected(rows):
    with pytest.raises(ValueError):
        list(packets(lines(*rows)))


def test_service_gets_every_step_and_restarts_on_a_new_segment(tmp_path):
    out = []
    source = lines(segment(1), step(0, events=[START]), step(32), step(64, events=[KILL]),
                   segment(2, base=1920), step(0, events=[START]), step(32), dict(end="finished"))
    with service("delayed", 10, "m", tmp_path / "log") as sender:
        assert forward(source, sender, out.append) == "finished"
        assert sender.match == "m#2"
        # The old match is gone, the new one plays out from tick 0.
        assert sender.playout(0, "P0", 0)["status"] == "decision"
    assert [r["match"] for r in out if r["status"] == "segment"] == ["m", "m#2"]
    assert [r["next_tick"] for r in out if r["status"] == "accepted"] == [32, 64, 96, 32, 64]
    log = [json.loads(line) for line in (tmp_path / "log").read_text().splitlines()]
    assert [r["match"] for r in log if r["status"] == "ready"] == ["m", "m#2"]


def test_new_segment_starts_with_fresh_kill_scores(tmp_path):
    def alive(tick, *who):
        rows = players(tick)
        for i, row in enumerate(rows):
            row["health"] = 100 if i in who else 0
            row["is_alive"] = i in who
        return dict(step(tick), players=rows)

    sent = []
    with service("nodelay", 0, "m", tmp_path / "log", "kill_model") as sender:
        ask = sender._ask
        sender._ask = lambda body, accept: (sent.append(json.loads(body)), ask(body, accept))[1]
        # P0 is alone against two, which raises his score until that round is over.
        forward(lines(segment(1), alive(0, 0, 5, 6), alive(32, 0, 5, 6),
                      segment(2, base=1920), alive(0, 0, 5), dict(end="finished")), sender, lambda row: None)
    with service("nodelay", 0, "m", tmp_path / "log2", "kill_model") as sender:
        ask2 = sender._ask
        sender._ask = lambda body, accept: (sent.append(json.loads(body)), ask2(body, accept))[1]
        forward(lines(segment(1), alive(0, 0, 5), dict(end="finished")), sender, lambda row: None)
    scores = [f["scores"] for f in sent if "scores" in f]
    assert len(scores) == 4 and scores[1]["P0"] > 2
    assert scores[2] == scores[3]


def fake_tap(tmp_path, *rows):
    data = tmp_path / "rows"
    data.write_text("\n".join(lines(*rows)) + "\n")
    script = tmp_path / "tap"
    script.write_text(f"#!{sys.executable}\nprint(open({str(data)!r}).read(), end='')\n")
    script.chmod(0o755)
    return str(script)


@pytest.mark.skipif(sys.platform == "win32", reason="uses a script as the reader binary")
def test_command_line(tmp_path, capsys):
    with service("delayed", 0, "m", tmp_path / "log") as sender:
        args = ["--url", "http://127.0.0.1:9/secret", "--match", "m", "--port", str(sender.port), "--tap"]
        assert main(args + [fake_tap(tmp_path, segment(1), step(0, events=[START]), dict(end="finished"))]) == 0
    shown = capsys.readouterr().out
    assert "secret" not in shown
    assert json.loads(shown.splitlines()[-1]) == dict(status="ended", match="m", reason="finished")


def test_restart_needs_a_ready_reply():
    sender = Sender(1, "m")
    sender._ask = lambda body, accept: accept(dict(status="rejected", next_tick=0))
    with pytest.raises(ValueError):
        sender.restart("m#2")
    assert sender.match == "m"


def test_saved_output_runs_through_the_simulator(tmp_path):
    saved = tmp_path / "tap.jsonl"
    rows = [step(t, events=[START] if t == 0 else [KILL] if t == 64 else []) for t in range(0, 1280, 32)]
    saved.write_text("\n".join(lines(segment(1), step(0), segment(2), *rows, dict(end="finished"))))
    assert cstv_tables(saved)._ticks["tick"].max() == 1248
    report = simulate(["--cstv", str(saved), "--mode", "delayed", "--out", str(tmp_path / "out")])
    assert report["audit"]["max_lookahead_seconds"] == 10
    assert report["on_screen"]["kills"] == 1
