import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import sys, time
from curl_cffi import requests
def dl(demo_id, out):
    for imp in ["chrome131","chrome124","firefox133","edge101","safari17_0"]:
        try:
            with requests.Session(impersonate=imp) as s:
                r = s.get(f"https://www.hltv.org/download/demo/{demo_id}", stream=True, timeout=1800, allow_redirects=True)
                print(demo_id, imp, r.status_code, r.url, r.headers.get("content-length"), r.headers.get("content-type"), flush=True)
                if r.status_code != 200 or "text/html" in (r.headers.get("content-type") or ""):
                    r.close(); time.sleep(3); continue
                n=0
                with open(out,"wb") as f:
                    for chunk in r.iter_content():
                        f.write(chunk); n+=len(chunk)
                print(demo_id, "done", n, r.url, flush=True)
                return True
        except Exception as e:
            print(demo_id, imp, "ERR", e, flush=True)
    return False
for did in sys.argv[1:]:
    dl(did, f"raw/hltv-demo-{did}.rar")
