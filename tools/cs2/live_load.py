"""Accelerated 5v5 synthetic load through Sender, TCP, Relay and WindowStream."""
import argparse
import asyncio
from collections import deque
import hashlib
import json
import math
import sys
import time

from agentob.live_sender import Sender
from agentob.live_stream import DELAY, LiveSession, listen
from agentob.window_stream import HORIZONS, RATE, STEP

ROUND = 60 * RATE
DEATHS = [(s * RATE - 4, i) for s, i in zip((9, 13, 17, 22, 31, 38, 43, 49),
                                            (0, 5, 1, 6, 2, 7, 3, 8))]


def name(player, rnd):
    return f"P{player // 5 * 5 + (player + rnd) % 5}"


def roster(tick):
    rnd, t = divmod(tick, ROUND)
    dead = {player for when, player in DEATHS if when <= t}
    for i in range(10):
        ct = i < 5
        pid = name(i, rnd)
        yield dict(tick=tick, round=rnd+1, player_id=pid, steamid=pid[1:], team="CT" if ct else "T",
                   x=(1 if ct else -1)*(850 - min(t/RATE, 15)*42),
                   y=(i % 5)*90.+40*math.sin(t/RATE+i), z=0., yaw=180. if ct else 0.,
                   health=0 if i in dead else 100, armor=80, weapon="m4a1" if ct else "ak47",
                   is_defusing=i == 4 and 51*RATE <= t < 56*RATE)


def snapshot(tick):
    rnd, t = divmod(tick, ROUND)
    events = []
    for second, kind, actor in [(0, "round_start", None), (4, "round_freeze_end", None),
                                (28, "bomb_planted", 9), (51, "bomb_begindefuse", 4),
                                (56, "bomb_defused", 4), (57, "round_end", None)]:
        if t == second * RATE:
            event = dict(tick=tick, event_name=kind)
            if actor is not None:
                event["user_name"] = name(actor, rnd)
            if kind == "round_end":
                event["winner"] = "CT"
            events.append(event)
    for when, victim in DEATHS:
        if t-STEP < when <= t:
            killer = name(9 if victim < 5 else 4, rnd)
            hit = dict(attacker_name=killer, user_name=name(victim, rnd))
            for offset in (20, 15, 10):
                events.append(dict(event_name="weapon_fire", tick=rnd*ROUND+when-offset, user_name=killer))
            events.append(dict(event_name="player_hurt", tick=rnd*ROUND+when-1, dmg_health=100, **hit))
            events.append(dict(event_name="player_death", tick=rnd*ROUND+when, **hit))
    players = list(roster(tick-8)) if t else []
    return dict(tick=tick, players=players+list(roster(tick)), events=events)


def timings(values):
    data = sorted(values)
    return {key: round(data[math.ceil(p*len(data))-1]*1000, 3)
            for key, p in (("p50", .5), ("p95", .95), ("p99", .99), ("max", 1))}


async def run(rounds, horizon, emit=None):
    if rounds < 1:
        raise ValueError("at least one round required")
    now = 0.
    session = LiveSession("synthetic-5v5", horizon, clock=lambda: now)
    history = deque()
    send, plan, total = [], [], []
    trace = hashlib.sha256()
    changes = high_water = 0
    last = None
    async with await listen(session, 0) as server:
        port = server.sockets[0].getsockname()[1]
        sender = Sender(port, session.match)
        if emit:
            emit(dict(status="ready", match=session.match, port=port, horizon=horizon))
        try:
            for tick in range(0, rounds*ROUND+DELAY, STEP):
                now = tick/RATE
                packet = snapshot(tick)
                history.append({p["player_id"] for p in packet["players"]
                                if p["tick"] == tick and p["health"]})
                start = time.perf_counter()
                ack = await asyncio.to_thread(sender.send, packet)
                mid = time.perf_counter()
                row = session.poll()
                end = time.perf_counter()
                if ack["next_tick"] != tick+STEP:
                    raise RuntimeError("non-contiguous ACK")
                high_water = max(high_water, len(session.relay.queue))
                publish = tick-DELAY
                if publish < 0:
                    if row is not None:
                        raise RuntimeError("early publication")
                    continue
                if (not row or row["status"] != "decision" or row["tick"] != publish
                        or row["round"] != 1+publish//ROUND or row["skipped"]
                        or not publish <= row["support"] <= row["cutoff"] == publish+horizon*RATE
                        or row["target_player_id"] not in history.popleft()):
                    raise RuntimeError(f"invalid publication at {publish}: {row}")
                if emit:
                    emit(row)
                send.append(mid-start)
                plan.append(end-mid)
                total.append(end-start)
                target = row["target_player_id"]
                changes += int(bool(publish % ROUND) and target != last)
                last = target
                trace.update(f"{publish}/{target}\n".encode())
        finally:
            sender.close()
    return dict(rounds=rounds, horizon=horizon, decisions=len(total), within_round_switches=changes,
                trace_sha256=trace.hexdigest(), max_relay_queue_after_poll=high_water,
                send_ack_ms=timings(send), plan_ms=timings(plan), total_ms=timings(total),
                over_step=sum(t >= STEP/RATE for t in total))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--horizon", choices=HORIZONS, type=int, default=10)
    parser.add_argument("--emit", action="store_true", help="Stream JSON lines to stdout, summary to stderr")
    args = parser.parse_args()
    output = (lambda row: print(json.dumps(row), flush=True)) if args.emit else None
    result = asyncio.run(run(args.rounds, args.horizon, output))
    print(json.dumps(result, indent=2), file=sys.stderr if args.emit else sys.stdout)
