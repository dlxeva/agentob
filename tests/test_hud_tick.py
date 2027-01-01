import json
import numpy as np
from PIL import Image
import pytest
from tools.cs2 import hud_tick as hud
from tools.cs2.verify_demo_run import verify


def digits(label):
    patterns = np.random.default_rng(123).integers(0, 2, (10, 17, 12), dtype=np.uint8)
    return Image.fromarray(np.hstack([patterns[int(d)] for d in label]) * 160 + 20)


def test_decode_digits():
    labels = ["012345", "678901"]
    model = hud.calibrate([(s, digits(s)) for s in labels])
    assert hud.decode(digits("109876"), model) == 109876
    with pytest.raises(ValueError):
        hud.decode(Image.new("L", (72, 17)), model)
    with pytest.raises(ValueError):
        hud.calibrate([("123456", digits("123456"))])
    with pytest.raises(ValueError):
        hud.decode(digits("111111"), np.repeat(model[1:2], 10, axis=0))


def test_reject_jump_and_stale_frame(monkeypatch):
    readings = iter([100, 100, 13000, 13001, 102, 104])
    monkeypatch.setattr(hud, "grab", lambda h: None)
    monkeypatch.setattr(hud, "decode", lambda *args: next(readings))
    assert hud.HudClock(None, None, 100).read(1) == 104


def test_verify_against_real_packet(tmp_path):
    records = [dict(tick=11, packet=1, round_number=1, observed_name="A", clock_source="cs2_hud",
                    status="proposal_requires_manual_execution", target_steamid="2"),
               dict(tick=43, packet=2, round_number=1, observed_name="B", clock_source="cs2_hud",
                    status="confirmed_at_clock_sample")]
    packets = [dict(payload=dict(map={"name": "de_mirage"}, player=dict(steamid=s, name=n),
                                 allplayers={"1": {}, "2": {}})) for s, n in [("1", "A"), ("2", "B")]]

    def write(name, data):
        (tmp_path / name).write_text("".join(json.dumps(x) + "\n" for x in data), encoding="utf8")

    write("live.jsonl", records)
    write("gsi.jsonl", packets)
    assert verify(tmp_path)["median_confirmation_demo_seconds"] == .5
    packets[1]["payload"]["player"]["steamid"] = "1"
    write("gsi.jsonl", packets)
    with pytest.raises(ValueError):
        verify(tmp_path)


def test_tick_display_shift_at_forty_minutes():
    labels = ["012345", "678901"]
    model = hud.calibrate([(s, digits(s)) for s in labels])
    pixels = np.asarray(digits("153750")).copy()
    shifted = np.roll(pixels.reshape(17, 6, 12), 1, axis=2).reshape(17, 72)
    assert hud.decode(Image.fromarray(shifted), model) == 153750
