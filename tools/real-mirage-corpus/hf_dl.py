import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json, time, random
from huggingface_hub import hf_hub_download
rows=json.load(open("hf-selection-v2.json"))
for r in rows:
    for attempt in range(3):
        try:
            p=hf_hub_download("blanchon/cs2_dataset_demo", r["file_name"], repo_type="dataset", local_dir="hf/blanchon")
            hf_hub_download("blanchon/cs2_dataset_demo", r["meta_file_name"], repo_type="dataset", local_dir="hf/blanchon")
            print("ok", r["hltv_demo_id"], p, flush=True); break
        except Exception as e:
            print("err", r["hltv_demo_id"], type(e).__name__, str(e)[:200], flush=True); time.sleep(10)
    time.sleep(random.uniform(1,3))
print("DONE", flush=True)
