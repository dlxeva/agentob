"""Windows-only CS2 demo experiment. Requires a dedicated F8 exec binding.
Samples the game clock actively. Only use in a foreground offline demo.
"""
import argparse
from contextlib import ExitStack
import ctypes
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.request import build_opener, ProxyHandler

from agentob.cs2_realtime import CausalDemoFeed, ProbeClock, RealtimeDirector


def sample_tick(text, offset, last, max_step=128):
    pairs = re.findall(r"CGameRules - paused on tick (\d+).*?CGameRules - unpaused on tick (\d+), pause duration was (\d+) ticks", text, re.S)
    if len(pairs) != 1:
        raise ValueError("Missing or ambiguous clock")
    a, b, duration = map(int, pairs[0])
    tick = a - offset
    if a != b or duration or not 0 < tick - last <= max_step or "Demo Skipping" in text:
        raise ValueError("Playback discontinuity")
    return tick


def check_status(status, ids):
    if status.get("simulation") is not None or (status.get("map") or {}).get("name") != "de_mirage":
        raise ValueError("Wrong source")
    names = {row["steamid"]: row["name"] for row in status["roster"]}
    if len(ids) != 10 or set(names) != ids or status["observed"]["steamid"] not in ids:
        raise ValueError("Roster or POV mismatch")
    if not 0 <= time.monotonic() - status["last_received_monotonic"] <= 2:
        raise ValueError("Stale GSI")
    return names


def target_command(sid, roster):
    name = roster[sid]
    if not re.fullmatch(r"[a-zA-Z0-9_]{1,32}", name) or sum(n.casefold() == name.casefold() for n in roster.values()) != 1:
        raise ValueError("Unsafe or ambiguous player name")
    return "spec_player " + name


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--derived", required=True, type=Path)
    ap.add_argument("--pid", required=True, type=int)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--start", type=int, default=1250)
    ap.add_argument("--end", type=int, default=6400)
    ap.add_argument("--speed", type=int, choices=(1, 2, 4), default=1)
    ap.add_argument("--hud", type=Path)
    ap.add_argument("--horizon", type=int, choices=(0, 5, 10, 20, 30))
    ap.add_argument("--mode", choices=("delayed", "nodelay"),
                    help="Take decisions from the live_stream service instead of in-process workers")
    ap.add_argument("--picker", choices=("planner", "kill_model"), default="planner",
                    help="kill_model needs --mode nodelay")
    args = ap.parse_args()
    if args.picker == "kill_model" and args.mode != "nodelay":
        ap.error("kill_model needs --mode nodelay")
    delay = None
    if args.mode:
        from agentob.live_stream import resolve_mode
        delay, args.horizon = resolve_mode(args.mode, args.horizon)
    if args.horizon is not None and not args.hud:
        ap.error("Stream mode requires HUD clock")
    meta = json.loads((args.derived / "parse_meta.json").read_text(encoding="utf8"))
    demo = Path(meta["raw_demo"]["path"])
    with demo.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != meta["raw_demo"]["sha256"]:
            raise ValueError("Demo mismatch")
    feed = CausalDemoFeed.from_parquet(args.derived)
    last_input = int(feed._ticks["tick"].max()) // 32 * 32
    ids = {p.steamid for p in feed.at(args.start).players}
    director = RealtimeDirector(feed, confirmation_timeout=2)
    cfg = demo.parent / "cfg/agentob_step_local.cfg"
    log = demo.parent / "console.log"
    if not cfg.is_file() or not 0 < args.start < args.end:
        raise ValueError("Missing local probe or invalid range")
    user = ctypes.windll.user32
    user.GetForegroundWindow.restype = ctypes.c_void_p
    http = build_opener(ProxyHandler({}))

    def observe():
        started = time.monotonic()
        recovery = None
        while True:
            with http.open("http://127.0.0.1:8799/api/status", timeout=1) as r:
                status = json.load(r)
            # During a POV transition the game can omit player for a packet.
            now = time.monotonic()
            if (status.get("map") or {}).get("phase") == "gameover" and not director.pending:
                return status, {}
            if (status["observed"]["steamid"] is not None or now - started >= 2
                    or status.get("simulation") is not None):
                checked = check_status(status, ids)
                if recovery:
                    print("Recovery observed", checked[status["observed"]["steamid"]], flush=True)
                return status, checked
            if now - started > .45 and not recovery:
                roster = {p["steamid"]: p["name"] for p in status["roster"]}
                live = [p["steamid"] for p in status["roster"] if (p.get("health") or 0) > 0]
                if (live and set(roster) == ids and (status.get("map") or {}).get("name") == "de_mirage"
                        and now - status["last_received_monotonic"] < .5):
                    recovery = live[0]
                    send(target_command(recovery, roster))
                    print("Free camera recovery", roster[recovery], status["received_count"], flush=True)
                    with args.out.with_suffix(".recoveries.jsonl").open("a", encoding="utf8") as trace:
                        print(json.dumps(dict(packet=status["received_count"], target=roster[recovery])), file=trace)
            time.sleep(.04)

    def send(command):
        pid = ctypes.c_ulong()
        user.GetWindowThreadProcessId(ctypes.c_void_p(user.GetForegroundWindow()), ctypes.byref(pid))
        if pid.value != args.pid:
            raise RuntimeError("CS2 lost focus")
        cfg.write_text(command + "\n", encoding="ascii")
        issued = time.monotonic()
        user.keybd_event(119, 66, 8, 0)
        time.sleep(.045)
        user.keybd_event(119, 66, 10, 0)
        return issued

    with ExitStack() as stack, log.open("rb") as stream, args.out.open("x", encoding="utf8") as out:
        header = stream.read().decode(errors="replace")
        if header.rfind("CGameRules - paused on tick") <= header.rfind("CGameRules - unpaused on tick"):
            raise ValueError("Start with the demo paused")
        if "-insecure" not in header or re.findall(r"playing demo from '([^']+)'", header)[-1:] != [demo.name]:
            raise ValueError("Offline launch and demo required")
        observe()

        def query(command, pattern):
            if "Demo Skipping: skipping" in stream.read().decode(errors="replace"):
                raise ValueError("Unexpected seek")
            stream.seek(0, 2)
            send(command)
            deadline = time.monotonic() + 2
            text = ""
            while time.monotonic() < deadline:
                text += stream.read().decode(errors="replace")
                if re.search(pattern, text):
                    return text
                time.sleep(.01)
            raise RuntimeError("No fresh console response: " + command)

        # Start from an already paused demo. Confirm both the seek and its offset.
        text = query("demo_gototick " + str(args.start), "Demo Skipping finished at tick " + str(args.start) + r"\b")
        offset = int(re.search(r"skipping (?:forward )?to demo tick %d \(game tick (\d+)\)" % args.start, text)[1]) - args.start
        if any(round(s["game_time"] * 64) - s["tick"] != offset for s in meta["tick_rate_evidence"]["samples"]):
            raise ValueError("Clock mismatch")
        time.sleep(.6)
        observe()
        if args.horizon is not None:
            from stream_benchmark import packets, worker
            from agentob.stream_playback import Playback, ServicePlayback
            roster = {p.steamid: p.name for p in feed.at(args.start).players}
            if args.mode:
                from service_sim import service
                sender = stack.enter_context(service(args.mode, args.horizon, args.out.parent.name,
                                                     args.out.with_name("service.jsonl"), args.picker))
                director = ServicePlayback(packets(feed), sender, delay, args.horizon, roster)
            else:
                director = Playback(packets(feed), stack.enter_context(worker("rule")),
                                    stack.enter_context(worker(args.horizon)), args.horizon, roster)
            director.pump(args.start - 32)
        hud = None
        if args.hud:
            import numpy as np
            from hud_tick import HudClock, grab, decode
            hwnd = user.GetForegroundWindow()
            templates = np.load(args.hud, allow_pickle=False)
            actual = decode(grab(hwnd), templates)
            if abs(actual - args.start) > 2:
                raise ValueError(f"HUD calibration mismatch: {actual}")
            hud = HudClock(hwnd, templates, actual)
        send("demo_resume")
        time.sleep(.5)
        last = args.start
        speed = 1
        previous_count = 0
        previous_round = None
        while last < args.end or director.pending:
            start = time.monotonic()
            status, names = observe()
            while status["received_count"] <= previous_count and status["map"].get("phase") != "gameover":
                if time.monotonic() - start > 2:
                    raise RuntimeError("No new GSI packet")
                time.sleep(.03)
                status, names = observe()
            if status["map"].get("phase") == "gameover" and not director.pending:
                print("GSI gameover", last, status["received_count"], flush=True)
                return
            round_no = status["map"]["round"]
            if previous_round != round_no and not director.pending:
                if args.horizon is None:
                    director = RealtimeDirector(feed, confirmation_timeout=2)
                print("Round", round_no + 1, "at", last, flush=True)
                previous_round = round_no
            if hud and args.speed != speed:
                speed = args.speed
                send("demo_timescale " + str(speed))
                time.sleep(.08)
            previous_count = status["received_count"]
            if hud:
                if user.GetForegroundWindow() != hwnd:
                    raise RuntimeError("CS2 lost focus")
                if "Demo Skipping: skipping" in stream.read().decode(errors="replace"):
                    raise RuntimeError("Unexpected seek")
                source = "cs2_hud"
                try:
                    tick = hud.read(speed)
                except RuntimeError:
                    diagnostic = args.out.with_suffix(".hud.png")
                    if not diagnostic.exists():
                        grab(hwnd).save(diagnostic)
                    # Only recover a continuous, explicitly witnessed demo clock.
                    # Never issue a decision from estimated elapsed time.
                    source = "console_pair"
                    text = query("demo_pause; demo_resume", r"unpaused on tick \d+, pause duration was \d+ ticks")
                    tick = sample_tick(text, offset, last, max_step=2 * speed * 64)
                    print("Clock resync", tick, flush=True)
                    if speed != 1:
                        send("demo_timescale " + str(speed))
                    hud.last, hud.when = tick, time.monotonic()
            else:
                text = query("demo_pause; demo_resume", r"unpaused on tick \d+, pause duration was \d+ ticks")
                tick = sample_tick(text, offset, last)
            clock_read = time.monotonic()
            last = tick
            if tick >= args.end and not director.pending:
                break
            if args.horizon is not None and tick > last_input and not director.pending:
                break
            sid = status["observed"]["steamid"]
            if args.horizon is not None:
                if time.monotonic() - status["last_received_monotonic"] > 2:
                    raise RuntimeError("stale observation")
                alive = {p["steamid"] for p in status["roster"] if (p.get("health") or 0) > 0}
                rec = director.step(tick, sid, names, round_no, alive)
                rec["clock_source"] = source
            else:
                rec = director.step(ProbeClock(tick, "cs2-demo", source="cs2_hud" if hud else "console_pair"), sid,
                                    observation_age=time.monotonic() - status["last_received_monotonic"])
            rec.update(round_number=round_no+1, speed=speed, observed_name=names[sid], packet=previous_count, offset=offset)
            rec.update(gsi_received=status["last_received_monotonic"], clock_read=clock_read)
            if rec["status"] == "proposal_requires_manual_execution":
                rec["command_issued"] = send(target_command(rec["target_steamid"], names))
            print(json.dumps(rec, ensure_ascii=False), file=out, flush=True)
            if rec["status"] not in {"proposal_requires_manual_execution", "keep_observed_camera",
                                        "confirmed_at_clock_sample",
                                       "awaiting_confirmation", "target_lost_reset", "manual_takeover_reset"}:
                raise RuntimeError(rec["status"])
            time.sleep(max(0, (.5 if speed == 1 else .25) - (time.monotonic() - start)))
        if args.end < int(feed._ticks["tick"].max()) - 128:
            query("demo_pause", r"CGameRules - paused on tick \d+")
        print("Finished", last, "pending", bool(director.pending))


if __name__ == "__main__":
    main()
