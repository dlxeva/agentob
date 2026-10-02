"""Parse v2 corpus demos (HF selection + Sept 5 re-parse) with anchor lookback 32."""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json, hashlib, os, sys, time, subprocess
from pathlib import Path
PY=_sys.executable
rows=json.load(open("hf-selection-v2.json"))
jobs=[(f"hltv{r['hltv_demo_id']}", Path("hf/blanchon")/r["file_name"]) for r in rows]
for name, dem in json.load(open("sept-demos.json")):
    jobs.append((name, Path(dem)))
for name, dem in jobs:
    out=Path(CORPUS + "/derived-v2")/name; dem=dem.resolve()
    if (out/"parse_meta.json").exists():
        print("skip", name, flush=True); continue
    while not dem.exists():
        time.sleep(15)
    time.sleep(2)
    h=hashlib.sha256()
    with open(dem,"rb") as f:
        for b in iter(lambda: f.read(1<<24), b""): h.update(b)
    t=time.time()
    r=subprocess.run([PY,"-m","agentob.parse_demo",str(dem),"-o",str(out),"--tick-stride","32",
                      "--anchor-horizons","3","--anchor-tick-rate","64","--anchor-lookback-ticks","32"],
                     cwd=REPO, capture_output=True, text=True,
                     env={**os.environ,"PYTHONPATH":REPO + "/src"})
    (out).mkdir(parents=True, exist_ok=True)
    (out/"sha256.txt").write_text(h.hexdigest()+"\n")
    print(name, "rc", r.returncode, round(time.time()-t,1), h.hexdigest()[:12], r.stderr[-300:].replace("\n"," "), flush=True)
print("DONE", flush=True)
