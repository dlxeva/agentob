"""Frozen v2 selection: HF blanchon/cs2_dataset_demo, de_mirage, stars>=1, latest 30 by match_date."""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import polars as pl, glob, json
cols=['file_name','meta_file_name','match_id','hltv_demo_id','match_url','event','team1','team2','score1','score2','format','stars','match_date','map_index','map_name','patch_version','rounds_played','demo_bytes']
df=pl.concat([pl.read_parquet(f, columns=cols) for f in glob.glob("hf/blanchon/data/*.parquet")], how="diagonal_relaxed")
s=df.filter((pl.col("map_name")=="de_mirage")&(pl.col("stars")>=1)).sort("match_date").tail(30)
rows=s.to_dicts()
for i,r in enumerate(rows):
    r["split"]="train" if i<20 else "validation"
    r["match_date"]=r["match_date"].isoformat()
json.dump(rows, open("hf-selection-v2.json","w"), indent=1, default=str)
print(len(rows), rows[0]["match_date"], rows[19]["match_date"], rows[20]["match_date"], rows[-1]["match_date"])
print(sorted({r["event"] for r in rows if r["split"]=="train"}), sorted({r["event"] for r in rows if r["split"]=="validation"}))
