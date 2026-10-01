"""Empirical occupancy overlap: does Sept (14184/14185) movement live on the same walkable space as April (14141)?"""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json, polars as pl, numpy as np
m=json.load(open("manifest-v2.json"))["entries"]
def cells(split, cell=64, zc=96):
    out=[]
    for e in m:
        if e["split"]!=split: continue
        t=pl.read_parquet(e["ticks_path"], columns=["X","Y","Z","is_alive"]).filter(pl.col("is_alive")).drop_nulls()
        out.append(np.column_stack([(t["X"].to_numpy()//cell),(t["Y"].to_numpy()//cell),(t["Z"].to_numpy()//zc)]).astype(np.int64))
    return np.vstack(out)
tr, va, te = cells("train"), cells("validation"), cells("test")
S=set(map(tuple,tr))
def cov(a): return float(np.mean([tuple(r) in S for r in a]))
# equal-size subsample to avoid size effects
rng=np.random.default_rng(0)
va_s=va[rng.choice(len(va), min(len(va),len(te)), replace=False)]
res={"cell_units_xy":64,"cell_units_z":96,"train_points":len(tr),"validation_points":len(va),"test_points":len(te),
     "share_in_train_cells":{"validation_apr_14141":cov(va_s),"test_sept_14184_85":cov(te)},
     "bbox":{k:{"min":v.min(axis=0).tolist(),"max":v.max(axis=0).tolist()} for k,v in (("train",tr),("test",te))}}
# cells visited in test but never in train, with counts
tc={}
for r in map(tuple,te):
    if r not in S: tc[r]=tc.get(r,0)+1
res["test_cells_not_in_train_top10"]=[[int(c[0])*64,int(c[1])*64,int(c[2])*96,n] for c,n in sorted(tc.items(),key=lambda x:-x[1])[:10]]
json.dump(res,open("runs-v2/geometry-occupancy-check.json","w"),indent=1); print(json.dumps(res,indent=1))
