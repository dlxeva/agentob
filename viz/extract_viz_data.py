"""Extract compact viz data for the AgentOB camera-director visualization.

Reads (read-only):
  data/derived/liquid-vs-nrg-m2-mirage/ticks.parquet      positions/health (stride 8)
  data/derived/liquid-vs-nrg-m2-mirage/events.parquet     kills / hurts / round bounds
  data/derived/liquid-vs-nrg-m2-mirage/viz-rule/decisions.jsonl   Rule engine output (stride 16)

Writes: viz/data.json  (embedded into ob-director.html)

Numbers are computed here, not copied from docs: the First Blood Pre-roll table and the
exact-POV coverage at -3/-2/-1s are recomputed from the real Rule decisions so the page
shows what the engine actually did.
"""
from __future__ import annotations

import json
from pathlib import Path

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
DERIVED = ROOT / "data" / "derived" / "liquid-vs-nrg-m2-mirage"
OUT = Path(__file__).resolve().parent / "data.json"
ROUNDS = (1, 2, 3, 4, 5, 6)
STRIDE = 16
TICK_RATE = 64.0


def main() -> int:
    ticks = pl.read_parquet(DERIVED / "ticks.parquet")
    events = pl.read_parquet(DERIVED / "events.parquet")

    bounds = (
        ticks.group_by("round")
        .agg(pl.col("tick").min().alias("t0"), pl.col("tick").max().alias("t1"))
        .sort("round")
    )
    round_bounds = {int(r): (int(a), int(b)) for r, a, b in bounds.iter_rows()}

    players = sorted(ticks["name"].unique().to_list())
    pidx = {name: i for i, name in enumerate(players)}
    # Sides swap at half time, so team is recorded per round and per frame (0 = CT, 1 = T).
    team_code = {"CT": 0, "TERRORIST": 1}
    teams_by_round = {
        (int(row["round"]), row["name"]): team_code.get(row["team_name"], 0)
        for row in ticks.select(["round", "name", "team_name"]).unique().iter_rows(named=True)
    }
    teams = {
        row["name"]: ("T" if row["team_name"] == "TERRORIST" else "CT")
        for row in ticks.filter(pl.col("round") == ROUNDS[0])
        .select(["name", "team_name"]).unique().iter_rows(named=True)
    }

    # ---- panel positions, stride 16, rounds 1-6 -------------------------------------------
    sel = ticks.filter(pl.col("round").is_in(ROUNDS)).filter(pl.col("tick") % STRIDE == 0)
    frames_map: dict[int, dict] = {}
    weapons: list[str] = []
    for row in sel.iter_rows(named=True):
        fr = frames_map.setdefault(int(row["tick"]), {"r": int(row["round"]), "p": {}})
        weapon = str(row["active_weapon_name"] or "")
        if weapon not in weapons:
            weapons.append(weapon)
        fr["p"][row["name"]] = (
            round(float(row["X"])),
            round(float(row["Y"])),
            int(row["health"]),
            1 if row["is_alive"] else 0,
            round(float(row["yaw"] or 0.0)),
            weapons.index(weapon),
            teams_by_round.get((int(row["round"]), row["name"]), 0),
        )

    # ---- kills ---------------------------------------------------------------------------
    # player_death rows carry a null round; round is assigned from the tick via tick bounds.
    def round_of(tick: int) -> int | None:
        for r, (a, b) in round_bounds.items():
            if a <= tick <= b:
                return r
        return None

    kills = []
    dth = events.filter(pl.col("type") == "player_death")
    for row in dth.sort("tick").iter_rows(named=True):
        atk, vic = row["attacker_name"], row["user_name"]
        rnd = round_of(int(row["tick"]))
        if rnd not in ROUNDS:
            continue
        kills.append({
            "tick": int(row["tick"]),
            "r": rnd,
            "a": atk if atk in pidx else None,
            "v": vic if vic in pidx else None,
            "w": str(row["weapon"] or ""),
            "hs": bool(row["headshot"]),
            "pen": bool(row["penetrated"]),
            "smoke": bool(row["thrusmoke"]),
            "blind": bool(row["attackerblind"]),
            "noscope": bool(row["noscope"]),
            "dist": round(float(row["distance"]), 1) if row["distance"] is not None else None,
            "dmg": int(row["dmg_health"]) if row["dmg_health"] is not None else None,
            "assist": row["assister_name"],
            "aTeam": teams.get(atk),
            "vTeam": teams.get(vic),
        })

    # ---- Rule decisions -> POV timeline ---------------------------------------------------
    # Source: the per-round comparison harness (r{N}-viz-compare), i.e. the arm that keeps its
    # own camera history + story continuity and applies the frozen switch guards
    # (min_dwell=192 / ping_pong=128). The plain `harness` CLI does not carry story continuity
    # and lets EARLY_ROUND_T_BIAS hop across T players within a second.
    decisions = []
    for rnd in ROUNDS:
        part = DERIVED / f"r{rnd}-viz-compare" / "decisions_rule.jsonl"
        if not part.is_file():
            raise SystemExit(f"missing {part}; run agentob.r1_compare for R{ROUNDS[0]}-R{ROUNDS[-1]}")
        t0, t1 = round_bounds[rnd]
        with part.open(encoding="utf-8") as handle:
            for line in handle:
                d = json.loads(line)
                tick = int(d["tick"])
                if not (t0 <= tick <= t1):
                    continue
                decisions.append((tick, d["action"], d.get("target_player_id"),
                                  d.get("reason_codes") or [], d.get("confidence")))

    decisions.sort(key=lambda item: item[0])

    # Does KEEP ever move the camera? (sanity: target under KEEP should equal held player)
    keep_moves = 0
    held = None
    for tick, action, target, _codes, _conf in decisions:
        if action == "SWITCH" and target != held:
            held = target
        elif action == "KEEP" and target != held:
            keep_moves += 1
            held = target

    # POV runs: compress consecutive equal targets, keep the decision that opened each run
    runs: list[dict] = []
    for tick, action, target, codes, conf in decisions:
        if runs and runs[-1]["target"] == target:
            runs[-1]["t1"] = tick
        else:
            runs.append({"t0": tick, "t1": tick, "target": target, "action": action,
                         "codes": codes, "conf": conf})

    def pov_at(tick: int) -> str | None:
        target = None
        for run in runs:
            if run["t0"] <= tick:
                target = run["target"]
            else:
                break
        return target

    # ---- hard metric recomputed here -----------------------------------------------------
    horizons = (3, 2, 1)
    cover = {h: 0 for h in horizons}
    rand = {h: 0.0 for h in horizons}
    first_blood = []
    for rnd in ROUNDS:
        rk = [k for k in kills if k["r"] == rnd]
        if not rk:
            continue
        fb = rk[0]
        row = {"r": rnd, "tick": fb["tick"], "a": fb["a"], "v": fb["v"], "w": fb["w"], "pov": {}}
        for h in horizons:
            tick = fb["tick"] - int(h * TICK_RATE)
            target = pov_at(tick)
            alive = [
                n for n, val in frames_map.get(nearest_frame(frames_map, tick), {"p": {}}).get("p", {}).items() if val[3]
            ]
            hit = target in {fb["a"], fb["v"]}
            row["pov"][str(h)] = {"target": target, "hit": hit,
                                  "random": (len(alive) and 2.0 / len(alive)) or 0.0}
        first_blood.append(row)

    for kill in kills:
        for h in horizons:
            tick = kill["tick"] - int(h * TICK_RATE)
            target = pov_at(tick)
            if target in {kill["a"], kill["v"]}:
                cover[h] += 1
    # totals for the exact-POV coverage metric: all kills in R1-R6
    total_kills = len(kills)

    # random baseline per horizon (mean over kills of alive-count based expectation)
    for kill in kills:
        for h in horizons:
            tick = kill["tick"] - int(h * TICK_RATE)
            frame = frames_map.get(nearest_frame(frames_map, tick), {"p": {}})
            alive = sum(1 for _n, v in frame.get("p", {}).items() if v[3])
            if alive:
                rand[h] += 2.0 / alive

    # first-blood-only hit counts (the hard metric in issue #12)
    fb_cover = {h: sum(1 for row in first_blood if row["pov"][str(h)]["hit"]) for h in horizons}

    # ---- switches (for the director log) --------------------------------------------------
    switches = [{"t0": run["t0"], "t1": run["t1"], "target": run["target"],
                 "action": run["action"], "codes": run["codes"], "conf": run["conf"]} for run in runs]

    # ---- frames payload -------------------------------------------------------------------
    out_frames = []
    for tick in sorted(frames_map):
        fr = frames_map[tick]
        row = [tick]
        for name in players:
            x, y, hp, al, yaw, wi, tc = fr["p"].get(name, (0, 0, 0, 0, 0, 0, 0))
            row += [x, y, hp, al, yaw, wi, tc]
        out_frames.append([fr["r"], row])

    # ---- grenades: throws / trajectories / persistent areas / discrete effects ------------
    def grenade_kind(gt: str) -> str:
        if "Smoke" in gt:
            return "smoke"
        if "Flash" in gt:
            return "flash"
        if "HE" in gt:
            return "he"
        if "Molotov" in gt or "Incendiary" in gt:
            return "fire"
        return "other"

    def in_rounds_mask(df: pl.DataFrame) -> pl.DataFrame:
        mask = pl.lit(False)
        for r, (a, b) in round_bounds.items():
            if r in ROUNDS:
                mask = mask | ((pl.col("tick") >= a) & (pl.col("tick") <= b))
        return df.filter(mask)

    throws: list[dict] = []
    trajs: list[dict] = []
    effects: list[dict] = []
    gr_path = DERIVED / "grenades.parquet"
    ge_path = DERIVED / "grenade_events.parquet"

    if gr_path.is_file():
        gr = pl.read_parquet(gr_path)
        proj = in_rounds_mask(gr.filter(pl.col("grenade_type").str.contains("Projectile")))
        for (_eid,), grp in proj.group_by("grenade_entity_id"):
            grp = grp.sort("tick")
            kind = grenade_kind(grp["grenade_type"][0])
            if kind == "other":
                continue
            t0, t1 = int(grp["tick"].min()), int(grp["tick"].max())
            names = grp["name"].drop_nulls()
            owner = names[0] if names.len() else None
            pts = []
            for row in grp.gather_every(8).iter_rows(named=True):
                pts.append([int(row["tick"]), round(float(row["x"])), round(float(row["y"]))])
            last = grp.tail(1).to_dicts()[0]
            if not pts or pts[-1][0] != int(last["tick"]):
                pts.append([int(last["tick"]), round(float(last["x"])), round(float(last["y"]))])
            throws.append({"tick": t0, "kind": kind, "owner": owner})
            trajs.append({"t0": t0, "t1": t1, "kind": kind, "owner": owner, "pts": pts})

    if ge_path.is_file():
        ge = in_rounds_mask(pl.read_parquet(ge_path))
        for row in ge.sort("tick").iter_rows(named=True):
            ev = row["event_name"]
            kind = ("flash" if "flashbang" in ev else
                    "he" if "hegrenade" in ev else
                    "fire_start" if "startburn" in ev else
                    "fire_end" if "expire" in ev else
                    "smoke" if "smoke" in ev else "other")
            if kind == "other":
                continue
            effects.append({"tick": int(row["tick"]), "kind": kind,
                            "x": round(float(row["x"])), "y": round(float(row["y"]))})

    # ---- C4 / bomb: carrier (pickup/dropped) + planted/defused/exploded -------------------
    def player_xy(name, tick):
        if name is None or name not in pidx:
            return None, None
        fr = frames_map.get(nearest_frame(frames_map, tick), {})
        val = fr.get("p", {}).get(name)
        if val is None:
            return None, None
        return val[0], val[1]

    c4_events: list[dict] = []
    bc_path = DERIVED / "bomb_carrier_events.parquet"
    if bc_path.is_file():
        bc = pl.read_parquet(bc_path)
        for row in bc.sort("tick").iter_rows(named=True):
            tick = int(row["tick"])
            kind = "pickup" if row["event_name"] == "bomb_pickup" else "dropped"
            player = row["user_name"]
            x, y = player_xy(player, tick)
            c4_events.append({"tick": tick, "type": kind, "player": player, "x": x, "y": y})
    for row in events.filter(pl.col("type").is_in(["bomb_planted", "bomb_defused", "bomb_exploded"])).sort("tick").iter_rows(named=True):
        tick = int(row["tick"])
        kind = {"bomb_planted": "planted", "bomb_defused": "defused", "bomb_exploded": "exploded"}[row["type"]]
        player = row["user_name"]
        x, y = player_xy(player, tick)
        c4_events.append({"tick": tick, "type": kind, "player": player, "x": x, "y": y})
    c4_events.sort(key=lambda e: e["tick"])

    # ---- freeze-time loadout + freeze-end ticks --------------------------------------------
    freeze_end: dict[str, int] = {}
    for row in events.filter(pl.col("type") == "round_freeze_end").sort("tick").iter_rows(named=True):
        r = round_of(int(row["tick"]))
        if r in ROUNDS:
            freeze_end[str(r)] = int(row["tick"])
    loadout: dict = {}
    lo_path = DERIVED / "loadout.json"
    if lo_path.is_file():
        loadout = json.loads(lo_path.read_text(encoding="utf-8"))

    payload = {
        "meta": {
            "match": "Liquid vs NRG · iBUYPOWER Masters FML 2026 · de_mirage (13–10)",
            "demoSha": "d619e3c00435cbfa32762c065eea43453b87c66e9efede00b5f5dcb4f716ed1f",
            "rounds": list(ROUNDS),
            "stride": STRIDE,
            "tickRate": TICK_RATE,
            "engine": "RuleBaseline · r1_compare 对照臂 · main@c132f42 · stride 16 (0.25s) · guard v1 min_dwell=192 / ping_pong=128",
            "decisions": len(decisions),
            "keepMoves": keep_moves,
        },
        "players": [{"name": n, "team": teams.get(n)} for n in players],
        "teamNames": {"0": "CT", "1": "T"},
        "weapons": weapons,
        "frames": out_frames,
        "kills": kills,
        "runs": switches,
        "firstBlood": first_blood,
        "metrics": {
            "kills": total_kills,
            "cover": {str(h): cover[h] for h in horizons},
            "coverPct": {str(h): round(100.0 * cover[h] / max(total_kills, 1), 1) for h in horizons},
            "randomPct": {str(h): round(100.0 * rand[h] / max(total_kills, 1), 1) for h in horizons},
            "firstBlood": {str(h): fb_cover[h] for h in horizons},
            "firstBloodN": len(first_blood),
            # values as recorded in docs/oracle-raw-demo-r1-r6 + issue #12, for comparison
            "issueCoverPct": {"3": 40.4, "2": 48.9, "1": 51.1},
            "issueRandomPct": {"3": 31.3, "2": 32.6, "1": 34.3},
            "issueFirstBlood": {"3": 0, "2": 3, "1": 3},
        },
        "roundBounds": {str(r): list(v) for r, v in round_bounds.items() if r in ROUNDS},
        "grenades": {
            "colors": {"smoke": "#B8C0C8", "flash": "#F4E9D2", "he": "#E86D4A",
                       "fire": "#E8A24A"},
            "throws": throws,
            "trajs": trajs,
            "effects": effects,
            "c4_events": c4_events,
            "freeze": {"end_tick": freeze_end, "loadout": loadout},
        },
    }
    OUT.write_text(json.dumps(payload, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    size = OUT.stat().st_size
    print(f"wrote {OUT} ({size/1024:.0f} KB)")
    print("keep-moves (KEEP that changed target):", keep_moves)
    print("coverage exact-POV over", total_kills, "kills:", payload["metrics"]["coverPct"])
    print("random baseline:", payload["metrics"]["randomPct"])
    print("first-blood hits:", payload["metrics"]["firstBlood"], "of", len(first_blood))
    print("grenades R1-R6: throws", len(throws), "| trajs", len(trajs),
          "| effects", len(effects))
    print("c4 events R1-R6:", len(c4_events), "| kinds:",
          {k: sum(1 for e in c4_events if e["type"] == k) for k in
           ("pickup", "dropped", "planted", "defused", "exploded")})
    for row in first_blood:
        print("  R%d first kill %s > %s | pov:" % (row["r"], row["a"], row["v"]),
              {h: (v["target"], "HIT" if v["hit"] else "miss") for h, v in row["pov"].items()})
    return 0


def nearest_frame(frames_map: dict, tick: int) -> int:
    keys = sorted(frames_map)
    lo, hi = 0, len(keys) - 1
    best = keys[0]
    while lo <= hi:
        mid = (lo + hi) // 2
        if keys[mid] <= tick:
            best = keys[mid]
            lo = mid + 1
        else:
            hi = mid - 1
    return best


if __name__ == "__main__":
    raise SystemExit(main())
