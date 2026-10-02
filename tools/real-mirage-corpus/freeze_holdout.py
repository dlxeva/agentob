"""冻结留出集：HF 数据集里 de_mirage & stars>=1 & 未进 v2 清单的全部比赛。

判定依据（可复算）：
- 全集 = hf/blanchon/data/*.parquet（137 个 metadata）
- 筛 de_mirage & stars>=1
- 排除 hf-selection-v2.json 里已用的 hltv_demo_id **和 match_id**
  （后者防止同一场比赛的其他地图泄漏进留出）
- 结果全部落在同一 patch（14141），与开发集一致

选完即冻结：这份清单一旦写出，留出集上不再挑方案。
"""
import glob, json
from pathlib import Path
import polars as pl

C = Path("/Volumes/ORICO/Projects/agentob-corpus")
OUT = C / "hf-holdout-v2.json"
cols = ['file_name', 'meta_file_name', 'match_id', 'hltv_demo_id', 'match_url', 'event',
        'team1', 'team2', 'score1', 'score2', 'format', 'stars', 'match_date',
        'map_index', 'map_name', 'patch_version', 'rounds_played', 'demo_bytes']

df = pl.concat([pl.read_parquet(f, columns=cols)
                for f in glob.glob(str(C / "hf/blanchon/data/*.parquet"))], how="diagonal_relaxed")
mirage = df.filter((pl.col("map_name") == "de_mirage") & (pl.col("stars") >= 1))
sel = json.loads((C / "hf-selection-v2.json").read_text())
used_ids = {r["hltv_demo_id"] for r in sel}
used_matches = {r["match_id"] for r in sel}

cand = (mirage.filter(~pl.col("hltv_demo_id").is_in(list(used_ids)))
              .filter(~pl.col("match_id").is_in(list(used_matches)))
              .sort("match_date"))
rows = cand.to_dicts()
for r in rows:
    r["split"] = "holdout"
    r["match_date"] = r["match_date"].isoformat()
OUT.write_text(json.dumps(rows, indent=1, default=str), encoding="utf-8")

print(f"留出集冻结: {len(rows)} 场 → {OUT}")
print(f"  日期 {rows[0]['match_date'][:10]} ~ {rows[-1]['match_date'][:10]}")
print(f"  patch: {sorted({r['patch_version'] for r in rows})}")
print(f"  合计 {sum(r['demo_bytes'] for r in rows)/1e9:.1f} GB，"
      f"回合数合计 {sum(r['rounds_played'] for r in rows)}")
print(f"  与开发集是否有队伍重叠: ", end="")
dev_teams = {t for r in sel for t in (r["team1"], r["team2"])}
ho_teams = {t for r in rows for t in (r["team1"], r["team2"])}
print(f"重叠 {sorted(dev_teams & ho_teams)}")
