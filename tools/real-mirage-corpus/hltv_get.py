import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import sys, time
from curl_cffi import requests
IMPS = ["chrome131","chrome124","chrome116","firefox133","edge101","safari17_0","chrome"]
def get(url, out=None, stream=False):
    for imp in IMPS:
        try:
            r = requests.get(url, impersonate=imp, timeout=600, allow_redirects=True)
        except Exception as e:
            print("ERR", imp, e, file=sys.stderr); continue
        print(r.status_code, imp, len(r.content), r.url, file=sys.stderr)
        if r.status_code == 200 and b"Just a moment" not in r.content[:2000]:
            if out: open(out,"wb").write(r.content)
            return r
        time.sleep(2)
    return None
if __name__=="__main__":
    get(sys.argv[1], sys.argv[2])
