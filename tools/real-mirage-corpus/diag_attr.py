import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import sys, json
sys.path.insert(0, REPO + "/src")
from pathlib import Path
from agentob import map_event_prior_adapter as A
from agentob.state_builder import StateBuilder
for d in sys.argv[1:]:
    ev = A.load_table(Path(d)/"events.parquet")
    wins = A._round_windows(ev)
    for i,w in enumerate(wins): w["round"]=i+1
    bad = []
    for row in ev:
        et = A._event_type(row)
        if et not in {"player_death","player_hurt"}: continue
        tick = int(row["tick"])
        victim = A._first_text(row, ("victim_id","user_steamid","user_name","player_id"))
        attacker = A._first_text(row, ("attacker_steamid","attacker_id","attacker_name"))
        dmg = row.get("damage") if row.get("damage") is not None else row.get("dmg_health")
        reason=None
        if not victim: reason="no_victim"
        elif et=="player_hurt" and dmg is None: reason="no_damage"
        elif not attacker or attacker==victim: continue
        else:
            rnd = row["round"] if row.get("round") is not None else A._round_of(tick, wins)
            if rnd is None or rnd<1: reason="outside_round_window"
        if reason:
            # where is it relative to windows
            prev=[w for w in wins if w["round_end"]<tick]
            nxt=[w for w in wins if w["live_start"]>tick]
            bad.append((reason, et, tick, (tick-prev[-1]["round_end"]) if prev else None, (nxt[0]["live_start"]-tick) if nxt else None, row.get("weapon")))
    from collections import Counter
    print(Path(d).name, "windows", len(wins), "bad", len(bad), Counter((b[0],b[1]) for b in bad))
    for b in bad[:6]: print("   ", b)
