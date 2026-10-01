import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json, sys
from multiprocessing import Pool
sys.path.insert(0, TOOLS)
from v5_eval import V5, facts_for

def run(d):
    name = d.split("/")[-1]
    facts_for(d, V5 / "train" / "off" / name / "decisions.jsonl")
    return name

if __name__ == "__main__":
    man = json.load(open(CORPUS + "/manifest-v2.json"))
    ds = [e["ticks_path"].rsplit("/", 1)[0] for e in man["entries"] if e["split"] == "train"]
    with Pool(6) as p:
        for n in p.imap_unordered(run, ds):
            print(n, flush=True)
