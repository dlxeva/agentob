"""Rule frozen before any demo download or score. Uses only map, date, stars, match id, teams."""
import polars as pl,sys,glob,json,re,subprocess
meta,repo,out=sys.argv[1:]
c=["file_name","match_id","event","team1","team2","stars","match_date","map_name","patch_version","rounds_played","demo_bytes"]
d=pl.concat([pl.read_parquet(f,columns=c) for f in glob.glob(meta+"/*.parquet")],how="vertical_relaxed").unique("file_name")
seen=set(re.findall(r"\b239\d{4}\b",subprocess.check_output(["git","-C",repo,"grep","-hE","239[0-9]{4}"],text=True)))
rows=[]; used=set()
for m in ("de_dust2","de_inferno","de_nuke"):
    teams=set()
    for tier,cond in (("star",pl.col("stars")>=1),("nostar",pl.col("stars")==0)):
        n=0; res=[]
        for r in d.filter((pl.col("map_name")==m)&cond).sort(["match_date","file_name"],descending=True).iter_rows(named=True):
            if r["match_id"] in seen|used or {r["team1"],r["team2"]}&teams: continue
            r["match_date"]=r["match_date"].isoformat(); r["tier"]=tier
            r["role"]="selected" if n<2 else "reserve"
            rows.append(r); n+=1; used.add(r["match_id"]); teams|={r["team1"],r["team2"]}
            if n==3: break
json.dump(dict(dataset_rev="912a363098feec3f220e41d68634d2f71676c28b",excluded_seen=len(seen),rows=rows),open(out,"w"),indent=1,ensure_ascii=False)
for r in rows: print(r["role"],r["tier"],r["map_name"],r["match_id"],r["team1"],"v",r["team2"],r["stars"],r["match_date"][:10],r["rounds_played"],r["demo_bytes"]>>20,r["file_name"])
