import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json, sys
from pathlib import Path
sys.path.insert(0, TOOLS)
from v5_eval import V5, contrast, limits, per_map, sha

V4 = Path(CORPUS + "/v4")
D2 = CORPUS + "/derived-v2"
LNRG = CORPUS + "/derived-v4/liquid-vs-nrg-m2-mirage-s8"
SPLITS = {
    "test": [f"{D2}/sept-{n}" for n in ("m80-vs-bestia-m1-mirage", "bestia-vs-voca-m2-mirage", "m80-vs-dendele-m1-mirage",
                                         "wildcard-vs-nrg-m1-mirage", "dendele-vs-wildcard-m1-mirage")],
    "validation": [f"{D2}/hltv{n}" for n in (107140, 107149, 107153, 107157, 107158, 107160, 107159, 107175, 107195, 107215)],
    "dev_liquid_nrg": [LNRG],
}
ARMS = ("off", "R", "A", "B", "C")
per = {}
identity = {}
for d in sum(SPLITS.values(), []):
    n = Path(d).name
    paths = {"off": V5 / "eval/off" / n / "decisions.jsonl", "R": V4 / "on" / n / "decisions.jsonl",
             **{a: V5 / "eval" / a / n / "decisions.jsonl" for a in "ABC"}}
    identity[n] = {"v5_off_eq_v4_off": sha(paths["off"]) == sha(V4 / "off" / n / "decisions.jsonl"),
                   "v5_off_eq_f94eb1e": sha(paths["off"]) == sha(V4 / "pre" / n / "decisions.jsonl")}
    per[n] = per_map(d, paths)
    print(n, identity[n], flush=True)
res = {"prereg_sha256": sha(CORPUS + "/prereg-v5-frozen.md"),
       "calibration_sha256": sha(REPO + "/models/contact_ranker_pair_gbdt_v3a.calibration.json"),
       "identity": identity, "splits": {}}
groups = {**SPLITS, "validation+test": SPLITS["validation"] + SPLITS["test"]}
for g, dirs in groups.items():
    maps = [per[Path(d).name] for d in dirs]
    res["splits"][g] = {}
    for b in ("R", "A", "B", "C"):
        c = contrast(maps, "off", b)
        c["limits"] = limits(c["totals"]["off"], c["totals"][b])
        res["splits"][g][f"{b}-off"] = c
        if b != "R":
            res["splits"][g][f"{b}-R"] = contrast(maps, "R", b)
res["splits"]["dev_liquid_nrg_r1_r6"] = {f"{b}-off": contrast([per[Path(LNRG).name]], "off", b, rounds_filter=set(range(1, 7)))
                                         for b in ("R", "A", "B", "C")}
(V5 / "v5_results.json").write_text(json.dumps(res, indent=1, default=str))
for g, cs in res["splits"].items():
    print("==", g)
    for k, c in cs.items():
        f = c["fb"]
        lim = c.get("limits", {}).get("all_ok")
        print(f"  {k:6s} rounds {c['rounds']}  FB3 {f[3]['a']}->{f[3]['b']} d={f[3]['delta']:+.3f} ci={[round(x,3) for x in f[3]['ci95']] if f[3]['ci95'] else None} "
              f"(b_only {f[3]['b_only']} a_only {f[3]['a_only']} p={f[3]['sign_p']:.3f}) | FB2 {f[2]['a']}->{f[2]['b']} {f[2]['delta']:+.3f} {[round(x,3) for x in f[2]['ci95']] if f[2]['ci95'] else None}"
              f" | FB1 {f[1]['a']}->{f[1]['b']} {f[1]['delta']:+.3f} {[round(x,3) for x in f[1]['ci95']] if f[1]['ci95'] else None}"
              f" | K3 {c['kills'][3]['a']}->{c['kills'][3]['b']}/{c['kills'][3]['n']} {c['kills'][3]['delta']:+.3f} {[round(x,3) for x in c['kills'][3]['ci95']] if c['kills'][3]['ci95'] else None} | limits_ok={lim}")
