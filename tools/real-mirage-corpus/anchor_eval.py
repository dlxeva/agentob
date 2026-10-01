"""Local-only: exact −H anchor snapshots for validation kills (not committed).

Train samples = the fixed-cadence primary run (unchanged). Validation samples =
one snapshot at exactly death_tick − H*tick_rate per validation kill, built with
the same StateBuilder / zone / weapon / make_sample path as the adapter, from a
re-parse whose tick_list = stride-32 grid ∪ anchor ticks.
"""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import json, sys
from pathlib import Path
sys.path.insert(0, REPO + "/src")
from agentob import map_event_prior_adapter as A
from agentob.map_event_prior import make_sample, validate_samples, FrequencyPrior, _orders
from agentob.parse_demo import parse_demo
from agentob.state_builder import StateBuilder

C = Path(CORPUS)
R = C / "runs"
H = 3
import os
PFX = os.environ.get("PFX", "primary")
APFX = "anchor" if PFX == "primary" else PFX + "-anchor"
VAL = {
    "hltv-2398291-wildcard-vs-nrg-m1-mirage": "hltv-demo-112013/wildcard-vs-nrg-m1-mirage",
    "hltv-2398298-dendele-vs-wildcard-m1-mirage": "hltv-demo-112032/dendele-vs-wildcard-m1-mirage",
}
manifest = {e["match_id"]: e for e in json.loads((C / "manifest-primary.json").read_text())["entries"]}
primary_events = [json.loads(l) for l in (R / f"{PFX}-events.jsonl").read_text().splitlines() if l.strip()]

def anchor_samples(match_id, rel):
    entry = manifest[match_id]
    rate = entry["tick_rate"]
    deaths = [e for e in primary_events if e["match_id"] == match_id and e["type"] == "player_death"]
    anchors = sorted({e["tick"] - H * rate for e in deaths})
    meta0 = json.loads(Path(entry["parse_meta_path"]).read_text())
    grid = list(range(0, meta0["tick_max"] + 1, 32))
    out_dir = C / "derived-anchor" / Path(rel).name
    if not (out_dir / "parse_meta.json").exists():
        parse_demo(C / "demos" / f"{rel}.dem", out_dir, tick_list=sorted(set(grid) | {a for a in anchors if a >= 0}))
    meta = json.loads((out_dir / "parse_meta.json").read_text())
    ticks = A.load_table(out_dir / "ticks.parquet")
    events = A.load_table(out_dir / "events.parquet")
    context = A._context_from_entry({k: v for k, v in entry.items()})
    receipt_ok = A.events_complete_from_receipt(meta.get("event_parse"))
    builder = StateBuilder.from_frames(ticks, events, map_name=A.MAP_NAME, tick_rate=float(rate))
    windows = A._round_windows(events)
    for w in windows:
        w["round"] = builder.at(w["live_start"]).round
    duels, attr_ok = A.normalize_duels(events, windows, {})
    mine = sorted((d["round"], d["tick"], d["type"], d["attacker_id"], d["victim_id"]) for d in duels)
    theirs = sorted((d["round"], d["tick"], d["type"], d["attacker_id"], d["victim_id"]) for d in primary_events if d["match_id"] == match_id)
    assert mine == theirs, "duel tables differ between parses"
    complete = receipt_ok and attr_ok
    observed_until = A._observed_until(ticks, events)
    tickset = {int(r["tick"]) for r in ticks}
    samples, notes = [], {"anchors": len(anchors), "no_frame": 0, "outside_live": 0, "bad_roster": 0}
    for a in anchors:
        if a not in tickset:
            notes["no_frame"] += 1; continue
        win = next((w for w in windows if w["live_start"] <= a <= w["round_end"]), None)
        if win is None:
            notes["outside_live"] += 1; continue
        state = builder.at(a)
        current, _ = builder._current_and_prev(a)
        by_pid = {A._row_pid(r): r for r in current.to_dicts()}
        players, alive = [], {"T": 0, "CT": 0}
        for p in state.players:
            row = by_pid.get(p.id)
            sid = A._stable_id(p, row)
            x, y, z = A._coords(row)
            zone = A.label_zone(x, y, z) if None not in (x, y, z) else None
            if p.alive:
                alive[p.team] += 1
            players.append({"id": sid, "team": p.team, "alive": p.alive, "x": x, "y": y, "z": z,
                            "zone_id": zone, "weapon_class": A.weapon_class(p.weapon)})
        if not all(1 <= alive[s] <= 5 for s in ("T", "CT")):
            notes["bad_roster"] += 1; continue
        snap = {"round": win["round"], "tick": a, "as_of_tick": a,
                "round_elapsed_s": (a - win["live_start"]) / rate, "phase": state.phase or "live", "players": players}
        samples.append(make_sample(context, snap, duels, target="kill", horizon_s=H, tick_rate=rate,
                                   observed_until_tick=observed_until, round_end_tick=win["round_end"],
                                   events_complete=complete))
    return samples, notes

train = [json.loads(l) for l in (R / f"{PFX}-kill3-samples.jsonl").read_text().splitlines() if l.strip()]
train = [s for s in train if s["split"] == "train"]
val, notes = [], {}
for mid, rel in VAL.items():
    s, n = anchor_samples(mid, rel)
    val += s; notes[mid] = n
validate_samples(train + val)
out = R / f"{APFX}-kill3-samples.jsonl"
if not out.exists():
    out.write_text("".join(json.dumps(s, allow_nan=False) + "\n" for s in train + val))
ev = R / f"{APFX}-val-events.jsonl"
if not ev.exists():
    ev.write_text("".join(json.dumps(e) + "\n" for e in primary_events if e["match_id"] in VAL))

# First-blood −3s (validation): first attributed death per round.
fb = {}
for e in primary_events:
    if e["match_id"] in VAL and e["type"] == "player_death":
        key = (e["match_id"], e["round"])
        if key not in fb or e["tick"] < fb[key]["tick"]:
            fb[key] = e
index = {(s["match_id"], s["round"], s["tick"]): s for s in val}
fb_res = {}
for mm in (3, 2, 1):
    prior = FrequencyPrior(mm).fit(train)
    hits = {"distance": {1: 0, 3: 0}, "map_prior": {1: 0, 3: 0}}
    n = missing = censored = absent = fallback = 0
    rows = []
    for (mid, rnd), e in sorted(fb.items()):
        s = index.get((mid, rnd, e["tick"] - H * 64))
        if s is None: missing += 1; continue
        if s["pairs"][0]["label"] is None: censored += 1; continue
        want = frozenset((e["attacker_id"], e["victim_id"]))
        found = [i for i, p in enumerate(s["pairs"]) if frozenset((p["t_id"], p["ct_id"])) == want]
        if len(found) != 1: absent += 1; continue
        preds = [prior.predict(s, p) for p in s["pairs"]]
        if any(p["probability_estimate"] is None for p in preds): fallback += 1
        d, m = _orders(s["pairs"], preds)
        n += 1
        rd, rm = d.index(found[0]) + 1, m.index(found[0]) + 1
        rows.append({"match_id": mid, "round": rnd, "kill_tick": e["tick"], "n_pairs": len(s["pairs"]),
                     "distance_rank": rd, "map_prior_rank": rm})
        for k in (1, 3):
            hits["distance"][k] += rd <= k; hits["map_prior"][k] += rm <= k
    fb_res[mm] = {"rounds": len(fb), "anchored": n, "no_anchor_sample": missing, "censored": censored,
                  "pair_absent": absent, "snapshots_fully_fallback_to_distance": fallback,
                  "top1": {k: v[1] for k, v in hits.items()}, "top3": {k: v[3] for k, v in hits.items()},
                  "per_round": rows}
json.dump({"anchor_notes": notes, "first_blood_minus3s": fb_res}, open(R / f"{APFX}-firstblood.json", "w"), indent=1)
print(json.dumps({"anchor_notes": notes, **{f"fb_mm{k}": {kk: vv for kk, vv in v.items() if kk != "per_round"} for k, v in fb_res.items()}}, indent=1))
