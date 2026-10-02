"""POST-HOC: paired round bootstrap for 'true FB pair is contact-set index 0 at the FB -3 s decision'."""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import bisect, json, sys
from pathlib import Path
import numpy as np
sys.path.insert(0, REPO + "/src"); sys.path.insert(0, TOOLS)
from fb_rounds import v4_deaths
from v4_eval import SPLITS, V4, boot
from agentob.eval_preroll import first_bloods, load_decisions_jsonl
res = {}
for split in ("test", "validation", "dev_liquid_nrg"):
    units = []
    for d in SPLITS[split]:
        name = Path(d).name
        arms = {a: load_decisions_jsonl(V4 / a / name / "decisions.jsonl") for a in ("off", "on")}
        tk = {a: [int(r["tick"]) for r in rows] for a, rows in arms.items()}
        for f in first_bloods(v4_deaths(d)):
            want = {f.attacker, f.victim}; u = []
            for a in ("off", "on"):
                r = arms[a][bisect.bisect_right(tk[a], f.tick - 192) - 1]
                gens = sorted([g for g in r["meta"].get("generated_candidates") or [] if g["type"] == "approaching_contact"],
                              key=lambda g: g["extra"].get("set_index", 0))
                u.append(int(bool(gens) and set(gens[0]["participants"]) == want))
            units.append(u)
    stat = lambda us: float(np.mean([b - a for a, b in us]))
    res[split] = {"rounds": len(units), "off": sum(a for a, _ in units), "on": sum(b for _, b in units),
                  "delta": stat(units), "ci95": boot(units, stat)}
print(json.dumps(res, indent=1)); json.dump(res, open(V4 / "v4_diag_ci.json", "w"), indent=1)
