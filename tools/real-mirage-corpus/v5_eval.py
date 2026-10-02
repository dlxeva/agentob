"""v5 evaluation: multi-arm FB / kill pre-roll, side effects, unit wins. Pre-registered in prereg-v5-frozen.md."""
import os as _os, sys as _sys  # real-mirage-corpus tool: paths come from env, see tools/real-mirage-corpus/README.md
CORPUS = _os.environ.get("AGENTOB_CORPUS", ".")  # data/output root (was /workspace/agentob-corpus)
REPO = _os.environ.get("AGENTOB_REPO", _os.path.abspath(_os.path.join(_os.path.dirname(_os.path.abspath(__file__)), "..", "..")))
TOOLS = _os.path.dirname(_os.path.abspath(__file__))
import bisect, hashlib, json, math, pickle, sys
from collections import Counter, defaultdict
from pathlib import Path
import numpy as np, polars as pl
sys.path.insert(0, REPO + "/src"); sys.path.insert(0, TOOLS)
from fb_rounds import v4_deaths
from agentob.eval_preroll import first_bloods, load_decisions_jsonl
from agentob.eval_metrics import facts_from_builder, postplant_clutch_report
from agentob.metrics import ping_pong_rate
from agentob.models import Decision

HARD = {"DEAD_POV", "INVALID_POV", "INVALID_TARGET"}
HORIZONS = (3, 2, 1)
V5 = Path(CORPUS + "/v5")


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def facts_for(derived, decisions_path):
    cache = V5 / "facts" / (Path(derived).name + ".pkl")
    v4c = Path(CORPUS + "/v4/facts") / (Path(derived).name + ".pkl")
    for c in (cache, v4c):
        if c.exists():
            return pickle.loads(c.read_bytes())
    from agentob.state_builder import StateBuilder
    b = StateBuilder.from_parquet(f"{derived}/ticks.parquet", f"{derived}/events.parquet")
    dt = [int(r["tick"]) for r in load_decisions_jsonl(decisions_path)]
    rounds = sorted({int(r) for r in b.ticks["round"].drop_nulls().unique().to_list()})
    facts = {r: facts_from_builder(b, r, dt) for r in rounds}
    cache.parent.mkdir(exist_ok=True)
    cache.write_bytes(pickle.dumps(facts))
    return facts


def arm_stats(derived, path, facts, deaths, fbs, ft, fr, alive):
    rows = load_decisions_jsonl(path)
    ticks = [int(r["tick"]) for r in rows]
    pov = lambda t: rows[bisect.bisect_right(ticks, t) - 1]["target_player_id"] if bisect.bisect_right(ticks, t) else None
    row_at = lambda t: rows[bisect.bisect_right(ticks, t) - 1] if bisect.bisect_right(ticks, t) else None
    rnd_of = lambda t: fr[bisect.bisect_right(ft, t) - 1]
    fb = {f.round: {s: int(pov(int(round(f.tick - s * 64))) in {f.attacker, f.victim}) for s in HORIZONS} for f in fbs}
    kills = defaultdict(lambda: {s: [0, 0] for s in HORIZONS})
    for d in deaths:
        for s in HORIZONS:
            kills[d.round][s][0] += int(pov(int(round(d.tick - s * 64))) in {d.attacker, d.victim})
            kills[d.round][s][1] += 1
    fb_units = Counter()
    for f in fbs:
        r = row_at(f.tick - 192)
        if r is not None:
            fb_units[((r["meta"].get("editorial") or {}).get("winning_unit")) or "none"] += 1
    sw_round = defaultdict(int)
    prev_sw = None
    c = Counter()
    units = Counter()
    for r in rows:
        codes = set(r.get("reason_codes") or [])
        t = int(r["tick"])
        ed = (r.get("meta") or {}).get("editorial") or {}
        units[ed.get("winning_unit") or "none"] += 1
        if r["action"] == "SWITCH":
            sw_round[rnd_of(t)] += 1
            if prev_sw is not None and t - prev_sw < 192 and not (codes & HARD):
                c["dwell_violations"] += 1
            prev_sw = t
        c["soft_overrides"] += int(bool(ed.get("soft_overridden")))
        c["dead_pov"] += int("DEAD_POV" in codes)
        c["default_keep"] += int("DEFAULT_KEEP" in codes)
        c["ladder_lifts"] += int("CONTACT_LADDER_OVER_ANCHOR" in codes)
        c["margin_overrides"] += int("CONTACT_P0_OVERRIDE" in codes)
        c["dead_target"] += int(alive.get((t, str(r["target_player_id"]))) is False)
    pp = ping_pong_rate([Decision.model_validate({k: r[k] for k in ("tick", "t_sec", "action", "target_player_id")}) for r in rows])
    ck = ct = 0
    for facts_r in facts.values():
        rep = postplant_clutch_report(rows, facts_r)
        if rep["status"] == "measured":
            ck += rep["keep"]; ct += rep["total"]
    return {"sha256": sha(path), "decisions": len(rows), "fb": fb, "kills": dict(kills), "switch_by_round": dict(sw_round),
            "switches": pp.switches, "ping_pong_pairs": pp.ping_pong_pairs, **{k: c[k] for k in (
                "dwell_violations", "soft_overrides", "dead_pov", "default_keep", "ladder_lifts", "margin_overrides", "dead_target")},
            "clutch_keep": ck, "clutch_total": ct, "fb3_units": dict(fb_units), "units": dict(units)}


def per_map(derived, arms):
    """arms: {arm: decisions.jsonl path}"""
    ticks = pl.read_parquet(f"{derived}/ticks.parquet")
    frames = ticks.select("tick", "round").unique().sort("tick")
    ft, fr = frames["tick"].to_list(), frames["round"].to_list()
    alive = {(int(t), str(p)): bool(a) for t, p, a in ticks.select("tick", "player_id", "is_alive").iter_rows()}
    deaths = v4_deaths(derived)
    fbs = first_bloods(deaths)
    facts = facts_for(derived, next(iter(arms.values())))
    return {arm: arm_stats(derived, p, facts, deaths, fbs, ft, fr, alive) for arm, p in arms.items()}


def boot(units, stat, reps=2000, seed=0):
    rng = np.random.default_rng(seed)
    n = len(units)
    vals = [stat([units[i] for i in rng.integers(0, n, n)]) for _ in range(reps)]
    return [float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))]


def sign_p(a, b):
    n = a + b
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(0, min(a, b) + 1)) / 2 ** n)


SIDE = ("decisions", "switches", "ping_pong_pairs", "dwell_violations", "soft_overrides", "dead_pov", "dead_target",
        "default_keep", "clutch_keep", "clutch_total", "ladder_lifts", "margin_overrides")


def contrast(maps, a, b, rounds_filter=None):
    """b - a over paired rounds pooled across maps (maps: list of per_map dicts)."""
    fbu, ku, swu = [], [], []
    for m in maps:
        A, B = m[a], m[b]
        for rnd in A["fb"]:
            if rounds_filter and int(rnd) not in rounds_filter:
                continue
            fbu.append((A["fb"][rnd], B["fb"][rnd]))
        for rnd in A["kills"]:
            if rounds_filter and int(rnd) not in rounds_filter:
                continue
            ku.append((A["kills"][rnd], B["kills"][rnd]))
        for rnd in set(A["kills"]) | set(A["fb"]):
            if rounds_filter and int(rnd) not in rounds_filter:
                continue
            swu.append((A["switch_by_round"].get(rnd, 0), B["switch_by_round"].get(rnd, 0)))
    res = {"rounds": len(fbu), "fb": {}, "kills": {}}
    for s in HORIZONS:
        x = [u[0][s] for u in fbu]; y = [u[1][s] for u in fbu]
        on_only = sum(1 for p, q in zip(x, y) if q and not p); off_only = sum(1 for p, q in zip(x, y) if p and not q)
        st = lambda us, s=s: float(np.mean([u[1][s] - u[0][s] for u in us]))
        res["fb"][s] = {"a": sum(x), "b": sum(y), "n": len(x), "delta": st(fbu) if fbu else None,
                        "ci95": boot(fbu, st) if len(fbu) > 1 else None, "b_only": on_only, "a_only": off_only,
                        "sign_p": sign_p(on_only, off_only)}
        kst = lambda us, s=s: (sum(u[1][s][0] for u in us) - sum(u[0][s][0] for u in us)) / max(1, sum(u[0][s][1] for u in us))
        res["kills"][s] = {"a": sum(u[0][s][0] for u in ku), "b": sum(u[1][s][0] for u in ku), "n": sum(u[0][s][1] for u in ku),
                           "delta": kst(ku) if ku else None, "ci95": boot(ku, kst) if len(ku) > 1 else None}
    swst = lambda us: float(np.mean([u[1] - u[0] for u in us]))
    res["switches_per_round"] = {"a": float(np.mean([u[0] for u in swu])), "b": float(np.mean([u[1] for u in swu])),
                                 "delta": swst(swu), "ci95": boot(swu, swst)}
    res["totals"] = {arm: {k: sum(m[arm][k] for m in maps) for k in SIDE} for arm in (a, b)}
    res["fb3_units"] = {arm: dict(sum((Counter(m[arm]["fb3_units"]) for m in maps), Counter())) for arm in (a, b)}
    res["units"] = {arm: dict(sum((Counter(m[arm]["units"]) for m in maps), Counter())) for arm in (a, b)}
    return res


def limits(tot_a, tot_b):
    """Pre-registered side-effect limits, b vs a."""
    rel = lambda k: (tot_b[k] - tot_a[k]) / tot_a[k] if tot_a[k] else (0.0 if tot_b[k] == 0 else float("inf"))
    checks = {f"{k}_le_20pct": rel(k) <= 0.20 for k in ("switches", "ping_pong_pairs", "dwell_violations", "dead_pov")}
    checks["dead_target_not_up"] = tot_b["dead_target"] <= tot_a["dead_target"]
    checks["default_keep_not_up"] = tot_b["default_keep"] <= tot_a["default_keep"]
    ca = tot_a["clutch_keep"] / tot_a["clutch_total"] if tot_a["clutch_total"] else None
    cb = tot_b["clutch_keep"] / tot_b["clutch_total"] if tot_b["clutch_total"] else None
    checks["clutch_not_down"] = ca is None or (cb is not None and cb >= ca)
    return {"rel": {k: rel(k) for k in ("switches", "ping_pong_pairs", "dwell_violations", "dead_pov", "soft_overrides")},
            "checks": checks, "all_ok": all(checks.values())}
