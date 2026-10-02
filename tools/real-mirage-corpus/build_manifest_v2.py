import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json, polars as pl
from pathlib import Path
D=Path(CORPUS + "/derived-v2")
sel=json.load(open("hf-selection-v2.json"))
v1=json.load(open("manifest-v1.json"))["entries"]
entries=[]; checks=[]
def rounds_of(ev):
    e=pl.read_parquet(ev)
    col="event_name" if "event_name" in e.columns else "event"
    return e.filter((pl.col(col)=="round_end") & pl.col("winner").is_not_null()).height
for r in sel:
    name=f"hltv{r['hltv_demo_id']}"; d=D/name
    meta=json.loads((d/"parse_meta.json").read_text())
    sha=(d/"sha256.txt").read_text().strip()
    slug=Path(r["file_name"]).stem
    nre=rounds_of(d/"events.parquet")
    ok = meta.get("map_name")=="de_mirage" and all(v.get("ok") for v in meta["event_parse"].values())
    checks.append({"name":name,"slug":slug,"split":r["split"],"event":r["event"],"date":r["match_date"],
                   "rounds_played_meta":r["rounds_played"],"round_end_events":nre,"map_header":meta.get("map_name"),
                   "event_parse_ok":ok,"sha256":sha,"bytes":r["demo_bytes"],"stars":r["stars"],
                   "patch":r["patch_version"],"hltv_demo_id":r["hltv_demo_id"],"hltv_match_id":r["match_id"]})
    entries.append({"match_id":f"hltv-{r['match_id']}-{slug}","series_id":f"hltv-series-{r['match_id']}",
        "demo_sha256":sha,"map":"de_mirage","played_at":r["match_date"],"split":r["split"],"source_kind":"real",
        "tick_rate":64,"ticks_path":str(d/"ticks.parquet"),"events_path":str(d/"events.parquet"),
        "parse_meta_path":str(d/"parse_meta.json"),"anchor_ticks_path":str(d/"anchor_ticks.parquet"),
        "source_uri":f"hf://datasets/blanchon/cs2_dataset_demo/{r['file_name']}","patch_version":r["patch_version"],
        "hltv_demo_id":r["hltv_demo_id"]})
for e in v1:
    if e["split"] not in ("train","validation"): continue
    slug=Path(e["ticks_path"]).parent.name; d=D/f"sept-{slug}"
    sha=(d/"sha256.txt").read_text().strip(); assert sha==e["demo_sha256"], (slug, sha)
    meta=json.loads((d/"parse_meta.json").read_text())
    checks.append({"name":d.name,"split":"test","round_end_events":rounds_of(d/"events.parquet"),"sha256":sha,
                   "map_header":meta.get("map_name"),"event_parse_ok":all(v.get("ok") for v in meta["event_parse"].values())})
    entries.append({**e,"split":"test","ticks_path":str(d/"ticks.parquet"),"events_path":str(d/"events.parquet"),
        "parse_meta_path":str(d/"parse_meta.json"),"anchor_ticks_path":str(d/"anchor_ticks.parquet")})
shas=[e["demo_sha256"] for e in entries]; assert len(set(shas))==len(shas), "dup sha"
assert len({e["match_id"] for e in entries})==len(entries)
json.dump({"schema_version":1,"note":"v2: 30 HF-mirror (HLTV) Mirage maps patch 14141 (train 20 / validation 10) + 5 Sept FML maps as test","entries":entries},open("manifest-v2.json","w"),indent=1)
json.dump(checks,open("corpus-v2-checks.json","w"),indent=1)
for c in checks: print(c["name"], c.get("split"), c.get("rounds_played_meta"), c["round_end_events"], c["map_header"], c["event_parse_ok"], c["sha256"][:12])
