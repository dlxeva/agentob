import json
import shutil
import subprocess
import time

import pytest

from tools.cs2 import record_screen as rec

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg not installed")


def fake_capture(seconds=60):
    """Real ffmpeg, synthetic picture in real time instead of the Windows desktop."""
    return [shutil.which("ffmpeg"), "-hide_banner", "-loglevel", "warning", "-re", "-f", "lavfi",
            "-i", "testsrc2=size=320x180:rate=30", "-t", str(seconds), "-c:v", "mpeg4"]


@needs_ffmpeg
def test_records_clock_and_stops_when_the_run_fails(tmp_path, capsys):
    with pytest.raises(RuntimeError, match="lost focus"):
        with rec.recording(tmp_path, (fake_capture(), "test")):
            time.sleep(2)
            raise RuntimeError("CS2 lost focus")
    assert json.loads((tmp_path / "record.json").read_text())["ok"]
    assert "Recording saved" in capsys.readouterr().out
    clock = [json.loads(s) for s in (tmp_path / "record-clock.jsonl").read_text().splitlines()]
    starts = [c["monotonic"] - c["video"] for c in clock]
    assert len(clock) >= 2 and max(starts) - min(starts) < .6
    subprocess.run([shutil.which("ffmpeg"), "-v", "error", "-xerror", "-i", str(tmp_path / "recording.mkv"),
                    "-f", "null", "-"], check=True)


@needs_ffmpeg
@pytest.mark.parametrize("early", [True, False])
def test_recorder_loss_does_not_stop_the_run(tmp_path, capsys, early):
    with rec.recording(tmp_path, (fake_capture(1 if early else 60), "test")) as recorder:
        if not early:
            recorder.proc.kill()
        recorder.proc.wait(timeout=10)
    result = json.loads((tmp_path / "record.json").read_text())
    assert not result["ok"] and result["stopped_early"]
    assert "RECORDING FAILED" in capsys.readouterr().out


@needs_ffmpeg
def test_failed_start_stops_before_playback(tmp_path):
    bad = [shutil.which("ffmpeg"), "-f", "lavfi", "-i", "no_such_source"]
    with pytest.raises(RuntimeError, match="did not start"):
        with rec.recording(tmp_path, (bad, "test")):
            pytest.fail("playback must not start")


def test_checks(monkeypatch, tmp_path):
    monkeypatch.setattr(rec.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="winget"):
        rec.find_ffmpeg()
    with pytest.raises(RuntimeError, match="GB free"):
        rec.check_space(tmp_path, 1e9)
    tried = []

    def run(command, **kwargs):
        tried.append(command[command.index("-c:v") + 1])
        return subprocess.CompletedProcess(command, int(tried[-1] == "h264_nvenc"), "", "no device")
    monkeypatch.setattr(rec.subprocess, "run", run)
    assert rec.pick_encoder("ffmpeg") == "h264_amf" and tried == ["h264_nvenc", "h264_amf"]
