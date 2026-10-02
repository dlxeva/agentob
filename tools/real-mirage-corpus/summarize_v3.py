import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json,sys
def f(x): return "None" if x is None else f"{x:+.3f}"
def ci(c): return "None" if c is None else f"[{c[0]:+.3f}, {c[1]:+.3f}]"
def cc(c): return "None" if c is None else f"[{c[0]:+.0f}, {c[1]:+.0f}]"
for sp in sys.argv[1:]:
    r=json.load(open(f"scorer-v3-{sp}.json"))
    print("=====",sp)
    a=r["event_anchored_pair_recall"]["recall_at_k"]; fb=r["first_death_pair_at_minus_h"]; bc=r["bootstrap"]["contrasts"]
    for n in ("distance","gbdt_full","gbdt_full_nodmg","gbdt_full_kin","gbdt_move"):
        k=f"{n}_vs_distance" if n!="gbdt_full" else "primary_gbdt_full_vs_distance"
        c=bc.get(k)
        print(f"ALL {n:16s} R3 {a[n]['3']:.3f}", "" if c is None else f"d {f(c['anchored_r3']['point'])} {ci(c['anchored_r3']['ci95'])} | FBtop3 {fb['top3'][n]} d {c['first_death_top3_count']['point']:+.0f} {cc(c['first_death_top3_count']['ci95'])}")
    for k in ("ablation_gbdt_full_vs_nodmg","ablation_nodmg_vs_kin"):
        c=bc[k]; print(k, f(c['anchored_r3']['point']), ci(c['anchored_r3']['ci95']), "FB", c['first_death_top3_count']['point'], cc(c['first_death_top3_count']['ci95']))
    st=r["strata"]; print("FB composition", st["first_death_composition"], "FB rounds", fb["rounds"])
    for s in ("cold","warm","hot","pair_hot5"):
        x=st[s]; print(f"-- {s}: events {x['anchored_events']} FB {x['first_death_rounds']} random R3 {x['recall_at_3']['random']:.3f}")
        for n in ("distance","gbdt_full","gbdt_full_nodmg","gbdt_full_kin","gbdt_move"):
            d=x["anchored_r3_vs_distance"].get(n); fd=x["first_death_top3_vs_distance"].get(n)
            print(f"   {n:16s} R3 {x['recall_at_3'][n]:.3f}", "" if d is None else f"d {f(d['point'])} {ci(d['ci95'])} | FBtop3 {x['first_death_top3'][n]} d {fd['point']} {cc(fd['ci95'])}")
        for k in ("anchored_r3_gbdt_full_minus_gbdt_full_nodmg","anchored_r3_gbdt_full_nodmg_minus_gbdt_full_kin"):
            print("  ",k, f(x[k]['point']), ci(x[k]['ci95']))
    p=r["pov_preroll_proxy"]; print("POV rounds", p["rounds"])
    for n,v in p["rate"].items(): print("  ",n, {k:round(val,3) for k,val in v.items()})
    for n,v in p["vs_distance"].items(): print("  vs dist",n, {k:(round(c['point'],3), None if c['ci95'] is None else [round(c['ci95'][0],3),round(c['ci95'][1],3)]) for k,c in v.items()})
