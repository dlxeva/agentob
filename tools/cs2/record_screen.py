"""Background screen recording for the live demo run. Windows, ffmpeg with ddagrab.

Never takes focus, never opens a window, records no audio. A failure after the
start is written to record.json and does not stop the director.
Self-check without CS2:  python tools/cs2/record_screen.py
"""
import contextlib
import ctypes
import json
from pathlib import Path
import shutil
import subprocess
import threading
import time

FPS = 30
MBPS = 12
# Hardware encoders read the captured GPU frames directly. Software is a last resort.
ENCODERS = {
    "h264_nvenc": ("", []),
    "h264_amf": ("", []),
    "libx264": (",hwdownload,format=bgra,format=yuv420p", ["-preset", "ultrafast", "-threads", "4"]),
}
# No console window; lower priority than the game and the director.
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


def capture_args(encoder, seconds):
    chain, extra = ENCODERS[encoder]
    return ["-f", "lavfi", "-i", f"ddagrab=output_idx=0:framerate={FPS}:draw_mouse=0{chain}",
            "-t", str(int(seconds)), "-an", "-c:v", encoder, *extra,
            "-b:v", f"{MBPS}M", "-maxrate", f"{MBPS * 3 // 2}M", "-bufsize", f"{MBPS * 2}M", "-g", str(FPS * 2)]


def find_ffmpeg():
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError("--record needs ffmpeg on PATH. Install: winget install --id Gyan.FFmpeg -e")
    return path


def pick_encoder(ffmpeg):
    """Try one second of the real capture. Same machine, same answer for both runs."""
    errors = []
    for name in ENCODERS:
        try:
            done = subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin", *capture_args(name, 1),
                                   "-f", "null", "-"], capture_output=True, text=True, errors="replace",
                                  timeout=20, creationflags=FLAGS)
        except subprocess.TimeoutExpired:
            errors.append(name + ": timed out")
            continue
        if done.returncode == 0:
            return name
        errors.append(name + ": " + done.stderr.strip()[-300:])
    raise RuntimeError("Screen capture unavailable. " + " | ".join(errors))


def check_space(directory, seconds):
    need = seconds * MBPS * 1.5e6 / 8 + 2e9
    free = shutil.disk_usage(directory).free
    if free < need:
        raise RuntimeError(f"Recording needs {need / 1e9:.0f} GB free, found {free / 1e9:.0f} GB")


def check_primary(hwnd):
    """ddagrab output 0 is normally the primary screen. Refuse to record another one."""
    user = ctypes.windll.user32
    user.MonitorFromWindow.restype = ctypes.c_void_p
    if user.MonitorFromWindow(ctypes.c_void_p(hwnd), 0) != user.MonitorFromWindow(None, 1):
        raise RuntimeError("CS2 is not on the primary screen")


class Recorder:
    """recording.mkv plus (monotonic, video time) pairs, the clock live.jsonl uses."""
    def __init__(self, directory, command, encoder=None):
        self.directory = Path(directory)
        self.encoder = encoder
        self.video = self.directory / "recording.mkv"
        self.ready = threading.Event()
        self.log = (self.directory / "record.log").open("x", encoding="utf8")
        try:
            # Matroska stays playable even when the process is killed.
            self.proc = subprocess.Popen([*command, "-nostats", "-stats_period", "0.5", "-progress", "pipe:1",
                                          "-f", "matroska", str(self.video)], stdin=subprocess.PIPE,
                                         stdout=subprocess.PIPE, stderr=self.log, text=True, errors="replace",
                                         creationflags=FLAGS)
        except BaseException:
            self.log.close()
            raise
        self.thread = threading.Thread(target=self._clock, daemon=True)
        self.thread.start()

    def _clock(self):
        with (self.directory / "record-clock.jsonl").open("x", encoding="utf8") as out:
            for line in self.proc.stdout:
                key, _, value = line.strip().partition("=")
                if key == "out_time_us" and value.isdigit() and int(value) > 0:
                    print(json.dumps(dict(monotonic=time.monotonic(), video=int(value) / 1e6)), file=out, flush=True)
                    self.ready.set()

    def wait_ready(self, timeout=15):
        deadline = time.monotonic() + timeout
        while not self.ready.wait(.1):
            if self.proc.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("Recording did not start, see record.log")

    def finish(self):
        early_exit = self.proc.poll() is not None
        killed = False
        try:
            self.proc.stdin.write("q")
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=15)
        except subprocess.TimeoutExpired:
            killed = True
            self.proc.kill()
            self.proc.wait()
        self.thread.join(timeout=5)
        self.log.close()
        size = self.video.stat().st_size if self.video.exists() else 0
        ok = bool(size) and not early_exit and not killed and self.proc.returncode == 0
        result = dict(ok=ok, stopped_early=early_exit, killed=killed, returncode=self.proc.returncode,
                      encoder=self.encoder, fps=FPS, mbps=MBPS, bytes=size)
        (self.directory / "record.json").write_text(json.dumps(result, indent=2), encoding="utf8")
        return result


def prepare(directory, seconds):
    """Everything that can fail, before the game is launched."""
    ffmpeg = find_ffmpeg()
    check_space(directory, seconds)
    encoder = pick_encoder(ffmpeg)
    print("Recording check passed:", encoder, flush=True)
    return ([ffmpeg, "-hide_banner", "-loglevel", "warning", *capture_args(encoder, seconds)], encoder)


@contextlib.contextmanager
def recording(directory, capture):
    """Errors before the yield stop the run. Later ones are only reported."""
    command, encoder = capture
    recorder = Recorder(directory, command, encoder)
    try:
        recorder.wait_ready()
        yield recorder
    finally:
        try:
            result = recorder.finish()
            print("Recording saved:" if result["ok"] else "RECORDING FAILED, see record.json and record.log:",
                  recorder.video, f"{result['bytes'] / 1e9:.2f} GB", flush=True)
        except Exception as error:  # cleanup of the game must still run
            print("RECORDING FAILED:", error, flush=True)


if __name__ == "__main__":
    prepare(Path.cwd(), 50 * 60)
