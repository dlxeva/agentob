import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json, hashlib
from pathlib import Path
V5 = Path(CORPUS + "/v5")
r = json.load(open(V5 / "v5_results.json"))
print("prereg", r["prereg_sha256"], "calib", r["calibration_sha256"])
for g in ("test", "validation", "validation+test", "dev_liquid_nrg"):
    print("==", g)
    for b in "RABC":
        c = r["splits"][g][f"{b}-off"]
        t = c["totals"]; L = c["limits"]
        print(f" {b}: off {t['off']}\n    {b} {t[b]}\n    rel {({k: round(v,3) for k,v in L['rel'].items()})} checks_failed {[k for k,v in L['checks'].items() if not v]}")
        s = c["switches_per_round"]
        print(f"    sw/round {s['a']:.3f}->{s['b']:.3f} d={s['delta']:+.3f} ci={[round(x,3) for x in s['ci95']]}")
        print(f"    fb3 units off {c['fb3_units']['off']}\n    fb3 units {b} {c['fb3_units'][b]}")
        print(f"    all units {b} {c['units'][b]}")
    print("    all units off", r["splits"][g]["B-off"]["units"]["off"])
same = []
for d in sorted((V5 / "eval/R").iterdir()):
    if d.is_dir() and (d / "decisions.jsonl").exists():
        a = hashlib.sha256((d / "decisions.jsonl").read_bytes()).hexdigest()
        b = hashlib.sha256(Path(CORPUS + f"/v4/on/{d.name}/decisions.jsonl").read_bytes()).hexdigest()
        same.append((d.name, a == b))
print("R rerun identical to v4/on:", len(same), all(s for _, s in same), [s for s in same if not s[1]])
