"""First-blood list per map under the v4 round rule (ticks.parquet round at the latest frame <= death tick)."""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import sys
import polars as pl
sys.path.insert(0, REPO + "/src")
from agentob.eval_preroll import Death, deaths_from_event_rows, first_bloods


def v4_deaths(derived: str) -> list[Death]:
    ticks = pl.read_parquet(f"{derived}/ticks.parquet").select("tick", "round").unique().sort("tick")
    events = pl.read_parquet(f"{derived}/events.parquet")
    deaths = deaths_from_event_rows(events.to_dicts())
    frame_ticks = ticks["tick"].to_list()
    rounds = dict(zip(frame_ticks, ticks["round"].to_list()))
    import bisect
    fe = sorted(events.filter(pl.col("type") == "round_freeze_end")["tick"].to_list())
    out = []
    for d in deaths:
        if not fe or d.tick < fe[0]:
            continue
        i = bisect.bisect_right(frame_ticks, d.tick) - 1
        if i < 0 or rounds[frame_ticks[i]] is None:
            continue
        out.append(Death(tick=d.tick, attacker=d.attacker, victim=d.victim, round=int(rounds[frame_ticks[i]])))
    return out


if __name__ == "__main__":
    for d in sys.argv[1:]:
        fbs = first_bloods(v4_deaths(d))
        print(d.split("/")[-1], len(fbs), [(f.round, f.attacker, f.victim) for f in fbs[:6]])
