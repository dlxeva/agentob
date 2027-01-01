import json
from tools.cs2.compare_stream_runs import flips, read_run
from tools.judge.event_window import KillEvent
import pytest


def test_audit_horizon_and_real_packet(tmp_path):
    (tmp_path / "gsi.jsonl").write_text(json.dumps({
        "payload": {"map": {"name": "de_mirage"}, "player": {"name": "A", "steamid": "1"},
                    "allplayers": {"1": {}}}
    }))
    row = dict(tick=100, packet=1, observed_name="A", round_number=1, clock_source="cs2_hud",
               target_steamid="1", status="keep_observed_camera", horizon=20,
               publish=96, cutoff=1376, arrived=2016, support=1376)
    log = tmp_path / "live.jsonl"
    log.write_text(json.dumps(row))
    rows, audit = read_run(tmp_path, 20, {"A"})
    assert rows[0]["tick"] == 100 and not audit["pending"]
    for change in (dict(support=1377), dict(cutoff=2016), dict(arrived=96), dict(horizon=0)):
        log.write_text(json.dumps({**row, **change}))
        with pytest.raises(ValueError):
            read_run(tmp_path, 20, {"A"})


def test_paired_flips_use_last_observation_before_kill():
    events = [KillEvent(t, "A", "B", t-1, "weapon_fire") for t in [4, 8, 12, 16]]
    def track(names):
        return [dict(tick=i*4+3, target_player_id=name) for i, name in enumerate(names)]
    assert flips(events, track("ACCA"), track("AACC")) == dict(gained=1, lost=1, both=1, neither=1)
