"""v4 director offline metric: FB / kill pre-roll + side effects, flag OFF vs ON (pre-registered in prereg-v4-frozen.md)."""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import bisect, hashlib, json, math, sys
from collections import defaultdict
from pathlib import Path
import numpy as np, polars as pl
sys.path.insert(0, REPO + "/src")
sys.path.insert(0, TOOLS)
from fb_rounds import v4_deaths
from agentob.eval_preroll import first_bloods, pov_at, load_decisions_jsonl, evaluate_preroll, load_deaths_from_events
from agentob.metrics import ping_pong_rate
from agentob.models import Decision

V4 = Path(CORPUS + "/v4")
HARD = {"DEAD_POV", "INVALID_POV", "INVALID_TARGET"}
D2 = CORPUS + "/derived-v2"
LNRG = CORPUS + "/derived-v4/liquid-vs-nrg-m2-mirage-s8"
SPLITS = {
    "test": [f"{D2}/sept-m80-vs-bestia-m1-mirage", f"{D2}/sept-bestia-vs-voca-m2-mirage", f"{D2}/sept-m80-vs-dendele-m1-mirage",
             f"{D2}/sept-wildcard-vs-nrg-m1-mirage", f"{D2}/sept-dendele-vs-wildcard-m1-mirage"],
    "validation": [f"{D2}/hltv{n}" for n in (107140, 107149, 107153, 107157, 107158, 107160, 107159, 107175, 107195, 107215)],
    "dev_liquid_nrg": [LNRG],
}
HORIZONS = (3, 2, 1)


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


class Pov:
    """pov_at semantics (latest decision tick <= sample) via bisect."""
    def __init__(self, rows):
        self.ticks = [int(r["tick"]) for r in rows]
        self.tg = [r.get("target_player_id") for r in rows]
        assert self.ticks == sorted(self.ticks)

    def at(self, tick):
        i = bisect.bisect_right(self.ticks, tick) - 1
        return None if i < 0 else self.tg[i]


def per_map(derived, clutch_facts):
    name = Path(derived).name
    ticks = pl.read_parquet(f"{derived}/ticks.parquet")
    frames = ticks.select("tick", "round").unique().sort("tick")
    ft, fr = frames["tick"].to_list(), frames["round"].to_list()
    alive = {(int(t), str(p)): bool(a) for t, p, a in ticks.select("tick", "player_id", "is_alive").iter_rows()}
    deaths = v4_deaths(derived)
    fbs = first_bloods(deaths)
    out = {"map": name, "arms": {}}
    for arm in ("off", "on"):
        path = V4 / arm / name / "decisions.jsonl"
        rows = load_decisions_jsonl(path)
        pov = Pov(rows)
        rnd_of = lambda t: fr[bisect.bisect_right(ft, t) - 1]
        fb = {f.round: {s: int(pov.at(int(round(f.tick - s * 64))) in {f.attacker, f.victim}) for s in HORIZONS} for f in fbs}
        kills = defaultdict(lambda: {s: [0, 0] for s in HORIZONS})
        for d in deaths:
            for s in HORIZONS:
                kills[d.round][s][0] += int(pov.at(int(round(d.tick - s * 64))) in {d.attacker, d.victim})
                kills[d.round][s][1] += 1
        sw_round = defaultdict(int)
        prev_sw = None
        viol = soft = dead_pov = dead_target = dk = 0
        for r in rows:
            codes = set(r.get("reason_codes") or [])
            t = int(r["tick"])
            if r["action"] == "SWITCH":
                sw_round[rnd_of(t)] += 1
                if prev_sw is not None and t - prev_sw < 192 and not (codes & HARD):
                    viol += 1
                prev_sw = t
            ed = (r.get("meta") or {}).get("editorial") or {}
            if ed.get("soft_overridden"):
                soft += 1
            if "DEAD_POV" in codes:
                dead_pov += 1
            if "DEFAULT_KEEP" in codes:
                dk += 1
            if alive.get((t, str(r["target_player_id"]))) is False:
                dead_target += 1
        pp = ping_pong_rate([Decision.model_validate({k: r[k] for k in ("tick", "t_sec", "action", "target_player_id")}) for r in rows])
        clutch_keep = clutch_total = 0
        from agentob.eval_metrics import postplant_clutch_report
        for rnd, facts in clutch_facts.items():
            rep = postplant_clutch_report(rows, facts)
            if rep["status"] == "measured":
                clutch_keep += rep["keep"]; clutch_total += rep["total"]
        stock = evaluate_preroll(rows, load_deaths_from_events(f"{derived}/events.parquet"))
        out["arms"][arm] = {
            "decisions_sha256": sha(path), "decisions": len(rows), "fb": fb, "kills": {k: v for k, v in kills.items()},
            "switch_by_round": dict(sw_round), "switches": pp.switches, "ping_pong_pairs": pp.ping_pong_pairs,
            "dwell_violations": viol, "soft_overrides": soft, "dead_pov": dead_pov, "dead_target": dead_target,
            "default_keep": dk, "clutch_keep": clutch_keep, "clutch_total": clutch_total,
            "stock_cli": {"fb": {h.seconds: [h.hits, h.total] for h in stock.first_blood},
                          "kills": {h.seconds: [h.hits, h.total] for h in stock.kills}},
        }
        if arm == "off":
            pre = V4 / "pre" / name / "decisions.jsonl"
            out["off_equals_f94eb1e"] = sha(pre) == sha(path)
    return out


def clutch_facts_for(derived):
    import pickle
    cache = V4 / "facts" / (Path(derived).name + ".pkl")
    if cache.exists():
        return pickle.loads(cache.read_bytes())
    from agentob.eval_metrics import facts_from_builder
    from agentob.state_builder import StateBuilder
    b = StateBuilder.from_parquet(f"{derived}/ticks.parquet", f"{derived}/events.parquet")
    rows = load_decisions_jsonl(V4 / "off" / Path(derived).name / "decisions.jsonl")
    dt = [int(r["tick"]) for r in rows]
    rounds = sorted({int(r) for r in b.ticks["round"].drop_nulls().unique().to_list()})
    facts = {r: facts_from_builder(b, r, dt) for r in rounds}
    cache.parent.mkdir(exist_ok=True)
    cache.write_bytes(pickle.dumps(facts))
    return facts


def boot(units, stat, reps=2000, seed=0):
    rng = np.random.default_rng(seed)
    n = len(units)
    vals = [stat([units[i] for i in rng.integers(0, n, n)]) for _ in range(reps)]
    return [float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))]


def sign_p(a, b):
    n = a + b
    if n == 0:
        return 1.0
    k = min(a, b)
    p = sum(math.comb(n, i) for i in range(0, k + 1)) / 2 ** n
    return min(1.0, 2 * p)


def summarize(maps, rounds_filter=None):
    fb_units, kill_units, sw_units = [], [], []
    tot = defaultdict(lambda: defaultdict(int))
    for m in maps:
        off, on = m["arms"]["off"], m["arms"]["on"]
        for rnd in off["fb"]:
            if rounds_filter and rnd not in rounds_filter:
                continue
            fb_units.append((off["fb"][rnd], on["fb"][rnd]))
        for rnd in off["kills"]:
            if rounds_filter and rnd not in rounds_filter:
                continue
            kill_units.append((off["kills"][rnd], on["kills"][rnd]))
        rset = set(off["kills"]) | set(off["fb"])
        for rnd in rset:
            if rounds_filter and rnd not in rounds_filter:
                continue
            sw_units.append((off["switch_by_round"].get(rnd, 0), on["switch_by_round"].get(rnd, 0)))
        for arm in ("off", "on"):
            for k in ("decisions", "switches", "ping_pong_pairs", "dwell_violations", "soft_overrides", "dead_pov",
                      "dead_target", "default_keep", "clutch_keep", "clutch_total"):
                tot[arm][k] += m["arms"][arm][k]
    res = {"rounds": len(fb_units), "fb": {}, "kills": {}}
    for s in HORIZONS:
        a = [u[0][s] for u in fb_units]; b = [u[1][s] for u in fb_units]
        on_only = sum(1 for x, y in zip(a, b) if y and not x); off_only = sum(1 for x, y in zip(a, b) if x and not y)
        stat = lambda us, s=s: float(np.mean([u[1][s] - u[0][s] for u in us]))
        res["fb"][s] = {"off": [sum(a), len(a)], "on": [sum(b), len(b)], "off_rate": sum(a) / len(a), "on_rate": sum(b) / len(b),
                        "delta": stat(fb_units), "ci95": boot(fb_units, stat) if len(fb_units) > 1 else None,
                        "on_only": on_only, "off_only": off_only, "sign_test_p": sign_p(on_only, off_only)}
        kstat = lambda us, s=s: (sum(u[1][s][0] for u in us) - sum(u[0][s][0] for u in us)) / max(1, sum(u[0][s][1] for u in us))
        ko = sum(u[0][s][0] for u in kill_units); kn = sum(u[1][s][0] for u in kill_units); kt = sum(u[0][s][1] for u in kill_units)
        res["kills"][s] = {"off": [ko, kt], "on": [kn, kt], "delta": (kn - ko) / max(1, kt),
                           "ci95": boot(kill_units, kstat) if len(kill_units) > 1 else None}
    swstat = lambda us: float(np.mean([u[1] - u[0] for u in us]))
    res["switches_per_round"] = {"off": float(np.mean([u[0] for u in sw_units])), "on": float(np.mean([u[1] for u in sw_units])),
                                 "delta": swstat(sw_units), "ci95": boot(sw_units, swstat) if len(sw_units) > 1 else None}
    res["totals"] = {arm: dict(v) for arm, v in tot.items()}
    return res


if __name__ == "__main__":
    if sys.argv[1:2] == ["--facts-only"]:
        for d in sum(SPLITS.values(), []):
            if (V4 / "off" / Path(d).name / "decisions.jsonl").exists():
                clutch_facts_for(d); print("facts", Path(d).name, flush=True)
        sys.exit(0)
    cache = V4 / "per_map.json"
    per = json.loads(cache.read_text()) if cache.exists() else {}
    for split, dirs in SPLITS.items():
        for d in dirs:
            name = Path(d).name
            if name in per:
                continue
            facts = clutch_facts_for(d)
            per[name] = per_map(d, facts)
            print(name, "off==f94eb1e:", per[name]["off_equals_f94eb1e"], flush=True)
            cache.write_text(json.dumps(per, default=str))
    per = json.loads(cache.read_text())
    # json round-trip turned int keys into str; normalise
    for m in per.values():
        for arm in m["arms"].values():
            arm["fb"] = {int(r): {int(s): v for s, v in d.items()} for r, d in arm["fb"].items()}
            arm["kills"] = {int(r): {int(s): v for s, v in d.items()} for r, d in arm["kills"].items()}
            arm["switch_by_round"] = {int(r): v for r, v in arm["switch_by_round"].items()}
    result = {"prereg_sha256": sha(CORPUS + "/prereg-v4-frozen.md"),
              "artifact_sha256": sha(CORPUS + "/models/pair_gbdt_v3a.pkl"),
              "off_equals_f94eb1e_all": all(m["off_equals_f94eb1e"] for m in per.values()), "splits": {}}
    for split, dirs in SPLITS.items():
        maps = [per[Path(d).name] for d in dirs]
        result["splits"][split] = summarize(maps)
    result["splits"]["validation+test"] = summarize([per[Path(d).name] for d in SPLITS["validation"] + SPLITS["test"]])
    result["splits"]["dev_liquid_nrg_r1_r6"] = summarize([per[Path(LNRG).name]], rounds_filter=set(range(1, 7)))
    result["per_map"] = {k: {"off_equals_f94eb1e": v["off_equals_f94eb1e"],
                             **{arm: {kk: vv for kk, vv in v["arms"][arm].items() if kk not in ("fb", "kills", "switch_by_round")}
                                for arm in ("off", "on")}} for k, v in per.items()}
    (V4 / "v4_results.json").write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps({k: {"rounds": v["rounds"], "fb3": v["fb"][3], "sw": v["switches_per_round"]} for k, v in result["splits"].items()}, indent=1, default=str))
