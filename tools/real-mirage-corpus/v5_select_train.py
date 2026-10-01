"""Pre-registered train-only threshold selection for A and B (prereg-v5-frozen.md)."""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json, sys
from pathlib import Path
sys.path.insert(0, TOOLS)
from v5_eval import V5, contrast, limits, per_map

cal_path = Path(REPO + "/models/contact_ranker_pair_gbdt_v3a.calibration.json")
cal = json.loads(cal_path.read_text())
man = json.load(open(CORPUS + "/manifest-v2.json"))
grid = cal["threshold_grid"]
arms = ["off"] + [f"{v}_{q}" for v in "AB" for q in grid]
maps = []
for e in man["entries"]:
    if e["split"] != "train":
        continue
    d = e["ticks_path"].rsplit("/", 1)[0]; name = d.split("/")[-1]
    maps.append(per_map(d, {a: V5 / "train" / a / name / "decisions.jsonl" for a in arms}))
    print("done", name, flush=True)
out = {"grid": grid, "configs": {}}
for v in "AB":
    cands = []
    for q, tau in grid.items():
        arm = f"{v}_{q}"
        c = contrast(maps, "off", arm)
        lim = limits(c["totals"]["off"], c["totals"][arm])
        out["configs"][arm] = {"tau": tau, "fb3_off": c["fb"][3]["a"], "fb3": c["fb"][3]["b"], "rounds": c["rounds"],
                               "fb3_delta": c["fb"][3]["delta"], "fb3_ci95": c["fb"][3]["ci95"],
                               "kill3": c["kills"][3]["b"], "kill3_off": c["kills"][3]["a"], "kills": c["kills"][3]["n"],
                               "limits": lim, "totals": c["totals"][arm], "totals_off": c["totals"]["off"]}
        cands.append((lim["all_ok"], c["fb"][3]["b"], c["kills"][3]["b"], tau, q))
    feasible = [x for x in cands if x[0]]
    if feasible:
        best = max(feasible, key=lambda x: (x[1], x[2], x[3]))
        flag = None
    else:
        best = max(cands, key=lambda x: x[3]); flag = "no feasible threshold; highest tau used"
    out[f"selected_{v}"] = {"tau": best[3], "grid_point": best[4], "flag": flag}
(V5 / "train_selection.json").write_text(json.dumps(out, indent=1, default=str))
print(json.dumps({k: {kk: vv for kk, vv in v.items() if kk not in ("totals", "totals_off")} if isinstance(v, dict) and "tau" in v and "limits" in v else v
                  for k, v in {**out["configs"], "selected_A": out["selected_A"], "selected_B": out["selected_B"]}.items()}, indent=1, default=str))
