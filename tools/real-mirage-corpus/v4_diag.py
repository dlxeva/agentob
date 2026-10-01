"""POST-HOC diagnostics (not pre-registered): where the pair-ranking gain goes at the FB -3s sample."""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import bisect, json, sys
from collections import Counter
from pathlib import Path
import polars as pl
sys.path.insert(0, REPO + "/src"); sys.path.insert(0, TOOLS)
from fb_rounds import v4_deaths
from v4_eval import SPLITS, V4
from agentob.eval_preroll import first_bloods, load_decisions_jsonl

out = {}
for split in ("test", "validation", "dev_liquid_nrg"):
    c = Counter()
    for d in SPLITS[split]:
        name = Path(d).name
        fbs = first_bloods(v4_deaths(d))
        arms = {a: load_decisions_jsonl(V4 / a / name / "decisions.jsonl") for a in ("off", "on")}
        ticks = {a: [int(r["tick"]) for r in rows] for a, rows in arms.items()}
        dead_target_rows = []
        for f in fbs:
            sample = f.tick - 192
            want = {f.attacker, f.victim}
            c["fb"] += 1
            for a, rows in arms.items():
                i = bisect.bisect_right(ticks[a], sample) - 1
                if i < 0:
                    continue
                r = rows[i]
                ed = r["meta"].get("editorial") or {}
                gens = [g for g in r["meta"].get("generated_candidates") or [] if g["type"] == "approaching_contact"]
                c[f"{a}_unit_{ed.get('winning_unit')}"] += 1
                in_set = any(set(g["participants"]) == want for g in gens)
                c[f"{a}_true_pair_in_contact_set"] += int(in_set)
                ordered = sorted(gens, key=lambda g: g["extra"].get("set_index", 0))
                c[f"{a}_true_pair_set_index0"] += int(bool(ordered) and set(ordered[0]["participants"]) == want)
                c[f"{a}_contact_set_nonempty"] += int(bool(gens))
                c[f"{a}_hit"] += int(r["target_player_id"] in want)
                c[f"{a}_action_{r['action']}"] += 1
                if ed.get("winning_unit") == "approaching_contact":
                    c[f"{a}_contact_wins_and_hit"] += int(r["target_player_id"] in want)
            # any FB pair within 1200 at sample (gate ceiling) from OFF row's state is not stored; use ON/OFF union
        out_rows = None
    out[split] = dict(sorted(c.items()))
json.dump(out, open(V4 / "v4_diag.json", "w"), indent=1)
print(json.dumps(out, indent=1))
