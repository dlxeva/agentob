"""Launch the local offline demo and run Rule. Windows, Steam and prepared inputs required."""
import argparse
import contextlib
import ctypes
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
import threading
import time

from phase2_probe import ProbeStore, make_server, write_cfg

ROOT = Path(__file__).resolve().parents[2]


def ps(script):
    return subprocess.check_output(["powershell.exe", "-NoProfile", "-Command", script],
                                   creationflags=subprocess.CREATE_NO_WINDOW).decode(errors="replace").strip()


def release_binding(steam, game):
    """Recover a stuck probe binding through CS2's own config writer."""
    def bound():
        return any(re.search(r'"F8"\s+"exec agentob_step_local"', k.read_text(encoding="utf8"), re.I)
                   for k in steam.glob("userdata/*/730/local/cfg/cs2_user_keys_0_slot0.vcfg"))

    if not bound():
        return
    if ps("if(Get-Process cs2 -ErrorAction SilentlyContinue){'running'}"):
        raise RuntimeError("Close CS2 before recovering the binding")
    name = "agentob_restore_" + secrets.token_hex(6) + ".cfg"
    path = game / "cfg" / name
    with path.open("x", encoding="ascii") as file:
        file.write("unbind F8\nhost_writeconfig\n")
    try:
        print("Restoring the temporary F8 binding through Steam", flush=True)
        time.sleep(4)
        subprocess.Popen([str(steam / "steam.exe"), "-applaunch", "730", "-insecure",
                          "+exec", name], cwd=steam, creationflags=subprocess.CREATE_NO_WINDOW)
        deadline = time.monotonic() + 65
        while time.monotonic() < deadline and bound():
            time.sleep(1)
        if bound():
            raise RuntimeError("Could not verify F8 release")
        time.sleep(3)
        ps("$c=Get-CimInstance Win32_Process -Filter \"Name='cs2.exe'\" | "
           "Where-Object {$_.CommandLine.Contains('" + name + "')}; "
           "if($c){$p=Get-Process -Id $c.ProcessId; $null=$p.CloseMainWindow(); $null=$p.WaitForExit(15000)}")
        if bound():
            raise RuntimeError("F8 was rebound on exit")
    finally:
        if path.read_text(encoding="ascii") == "unbind F8\nhost_writeconfig\n":
            path.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--derived", type=Path, default=ROOT / "data/derived/cs2-phase2-inputs/vitality-vs-furia-m1-mirage")
    parser.add_argument("--speed", type=int, choices=(1, 2, 4), default=1)
    parser.add_argument("--start", type=int, default=1250)
    parser.add_argument("--end", type=int, default=177465)
    parser.add_argument("--console-clock", action="store_true")
    parser.add_argument("--horizon", type=int, choices=(0, 5, 10, 20, 30))
    parser.add_argument("--mode", choices=("delayed", "nodelay"),
                        help="Use the live_stream service: delayed looks 10 s ahead, nodelay never does")
    parser.add_argument("--picker", choices=("planner", "kill_model"), default="planner",
                        help="kill_model: causal kill scores, needs --mode nodelay")
    parser.add_argument("--record", action="store_true", help="Record the screen in the background, needs ffmpeg")
    parser.add_argument("--restore-binding", action="store_true", help="Recover an AgentOB F8 binding and exit")
    a = parser.parse_args()
    if a.picker == "kill_model" and a.mode != "nodelay":
        parser.error("kill_model needs --mode nodelay")
    hud = ROOT / "data/derived/cs2-phase2-inputs/digits-1440.npy"
    if (a.speed != 1 or a.horizon is not None or a.mode) and (a.console_clock or not hud.exists()):
        raise ValueError("Accelerated playback requires calibrated HUD digits")
    raw = json.loads((a.derived / "parse_meta.json").read_text(encoding="utf8"))["raw_demo"]
    demo = Path(raw["path"])
    steam = demo.parents[5]
    game = demo.parent
    if not re.fullmatch(r"[\w.-]+\.dem", demo.name) or not demo.is_file() or not (steam / "steam.exe").is_file():
        raise ValueError("Check Steam and demo paths")
    if ps("if(Get-Process cs2 -ErrorAction SilentlyContinue){'running'}"):
        raise RuntimeError("Close CS2 before starting")
    if a.restore_binding:
        release_binding(steam, game)
        return
    for keys in steam.glob("userdata/*/730/local/cfg/cs2_user_keys_0_slot0.vcfg"):
        binding = re.search(r'"F8"\s+"([^"]+)"', keys.read_text(encoding="utf8"), re.I)
        if binding and binding[1] != "exec agentob_step_local":
            raise RuntimeError("F8 already assigned")
    capture = None
    if a.record:
        import record_screen
        # The time limit only matters if this process is killed and cannot stop ffmpeg.
        capture = record_screen.prepare(ROOT, (a.end - a.start) / 64 / a.speed + 600)
    run = ROOT / "data/derived/cs2-phase2-runs" / time.strftime("show-%Y%m%d-%H%M%S")
    run.mkdir(parents=True)
    print(run, flush=True)
    cfg = game / "cfg"
    init = cfg / "agentob_probe_local.cfg"
    step = cfg / "agentob_step_local.cfg"
    auth = cfg / "gamestate_integration_agentob.cfg"
    log = game / "console.log"
    if any(p.exists() for p in (init, step, auth, log)):
        raise RuntimeError("Local test files already exist. Preserve them before starting.")
    token = secrets.token_urlsafe(32)
    store = ProbeStore(run / "gsi.jsonl")
    server = make_server(store, token, 8799)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = ctypes.c_void_p
    pid = None
    files = []

    def active():
        owner = ctypes.c_ulong()
        user.GetWindowThreadProcessId(ctypes.c_void_p(user.GetForegroundWindow()), ctypes.byref(owner))
        return owner.value == pid

    def press(command):
        if not active():
            raise RuntimeError("CS2 not foreground")
        step.write_text(command + "\n", encoding="ascii")
        user.keybd_event(119, 66, 8, 0)
        time.sleep(.06)
        user.keybd_event(119, 66, 10, 0)

    try:
        write_cfg(auth, 8799, token)
        files.append(auth)
        for path, content in [(step, ""), (init, 'bind F8 "exec agentob_step_local"\nplaydemo "' + demo.name + '"\n')]:
            with path.open("x", encoding="ascii") as file:
                files.append(path)
                file.write(content)
        subprocess.Popen([str(steam / "steam.exe"), "-applaunch", "730", "-insecure", "-condebug",
                          "+exec", init.name], cwd=steam, creationflags=subprocess.CREATE_NO_WINDOW)
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            time.sleep(.5)
            s = store.status()
            if (s.get("map") or {}).get("name") == "de_mirage" and len(s["roster"]) == 10:
                break
        else:
            raise RuntimeError("Timed out waiting for Mirage")
        proc = ps("$p=Get-Process cs2; Write-Output ($p.Id.ToString()+' '+$p.MainWindowHandle.ToString())")
        pid, hwnd = map(int, proc.split())
        header = log.read_text(errors="ignore")
        if "-insecure" not in header or init.name not in header or "playing demo from '" + demo.name + "'" not in header:
            raise RuntimeError("Wrong session")
        user.ShowWindowAsync(ctypes.c_void_p(hwnd), 9)
        user.SetForegroundWindow(ctypes.c_void_p(hwnd))
        for _ in range(60):
            if "CGameRules - unpaused on tick" in log.read_text(errors="ignore"):
                break
            time.sleep(.25)
        time.sleep(1)
        for _ in range(3):
            press("spec_player ZywOo; demo_pause")
            time.sleep(.8)
            text = log.read_text(errors="ignore")
            if text.rfind("CGameRules - paused on tick") > text.rfind("CGameRules - unpaused on tick") and store.status()["observed"]["name"] == "ZywOo":
                break
        if capture:
            record_screen.check_primary(hwnd)
        with record_screen.recording(run, capture) if capture else contextlib.nullcontext():
            subprocess.run([sys.executable, "-u", str(ROOT / "tools/cs2/windows_demo_probe.py"),
                            "--derived", str(a.derived), "--pid", str(pid), "--start", str(a.start),
                            "--end", str(a.end), "--speed", str(a.speed), "--out", str(run / "live.jsonl")] +
                           (["--horizon", str(a.horizon)] if a.horizon is not None else []) +
                           (["--mode", a.mode, "--picker", a.picker] if a.mode else []) +
                           (["--hud", str(hud)] if hud.exists() and not a.console_clock else []), check=True)
    finally:
        if pid and active():
            press("demo_timescale 1; unbind F8; host_writeconfig")
            time.sleep(.8)
            for _ in range(2):
                if not active() or not any('"exec agentob_step_local"' in k.read_text(encoding="utf8") for k in steam.glob("userdata/*/730/local/cfg/cs2_user_keys_0_slot0.vcfg")):
                    break
                press("demo_timescale 1; unbind F8; host_writeconfig")
                time.sleep(.6)
            ps("$p=Get-Process -Id %d -ErrorAction SilentlyContinue; if($p -and $p.Name -eq 'cs2'){$null=$p.CloseMainWindow(); $null=$p.WaitForExit(10000)}" % pid)
        server.shutdown()
        server.server_close()
        if not ps("if(Get-Process cs2 -ErrorAction SilentlyContinue){'running'}"):
            if log.exists():
                files.append(log)
            for path in files:
                if path.exists():
                    import shutil
                    shutil.move(str(path), run / path.name)
            if pid:
                release_binding(steam, game)
        else:
            print("CS2 still open. Restore F8 and archive the probe files after closing.")
    from build_review import build
    print("Review:", build(run))

if __name__ == "__main__":
    main()
