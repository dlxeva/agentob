"""Post-run diagnostics only. Never use later GSI packets to credit sampled coverage."""
import argparse
from bisect import bisect_right
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.cs2.compare_stream_runs import compare
from tools.judge.event_window import load_events
from tools.judge.stream_score import digest, score


def records(path):
    with path.open(encoding="utf8") as stream:
        for line in stream:
            yield json.loads(line)


def annotate(rows):
    pending = None
    for r in rows:
        if r["status"] == "proposal_requires_manual_execution":
            pending = dict(name=r["target_name"], sid=r["target_steamid"], packet=r["packet"])
        elif r["status"] == "awaiting_confirmation":
            if not pending:
                raise ValueError("missing request")
        else:
            if pending:
                pending["end"] = r["packet"]
            pending = None
        r["request"] = pending
    if pending:
        raise ValueError("incomplete run")
    return rows


def packets(path):
    result = [None]  # Packet numbering starts at one.
    for r in records(path):
        payload = r["payload"]
        pov = payload.get("player", {})
        hp = {p["name"]: p.get("state", {}).get("health")
              for p in payload.get("allplayers", {}).values() if "name" in p}
        result.append((pov.get("steamid"), pov.get("name"), hp, r["received_monotonic"]))
    return result


def alignment(row, event, stream):
    k = row["packet"]
    edges = [i for i in range(k+1, min(k+4, len(stream)))
             if (stream[i-1][2].get(event.victim) or 0) > 0 and stream[i][2].get(event.victim) == 0]
    if len(edges) != 1:
        raise ValueError(f"ambiguous or missing death packet at {event.tick}")
    death = edges[0]
    req = row["request"]
    result = dict(sample=row["tick"], observed=row["observed_name"], status=row["status"],
                  intent=req["name"] if req else row["observed_name"], death_packet=death,
                  before_death=stream[death-1][1], at_death=stream[death][1])
    if req:
        ack = next((i for i in range(req["packet"]+1, req["end"]+1)
                    if stream[i][0] == req["sid"]), None)
        if ack is not None:
            if stream[ack][1] != req["name"]:
                raise ValueError("inconsistent target identity")
            result.update(first_seen=ack, relative_ms=round(1000*(stream[ack][3]-stream[death][3])),
                          timing="before" if ack < death else "same" if ack == death else "later")
        else:
            result.update(timing="unconfirmed")
    return result


def at(rows, tick):
    i = bisect_right(rows, tick, key=lambda r: r["tick"])
    if not i:
        raise ValueError("query before track")
    return rows[i-1]


def diagnose(derived, h0, h20, offline):
    paired = compare(derived, h0, h20)
    summary = json.loads((offline / "summary.json").read_text(encoding="utf8"))
    events = load_events(derived)
    plan = list(records(offline / "H20.jsonl"))
    if (any(digest(derived / f) != summary["inputs"][f]
            for f in ("events.parquet", "ticks.parquet", "parse_meta.json"))
            or score(events, plan) != summary["metrics"]["H20"]):
        raise ValueError("offline track or input mismatch")
    tracks = [(annotate(list(records(p / "live.jsonl"))), packets(p / "gsi.jsonl")) for p in (h0, h20)]
    counts = Counter()
    rows = []
    for e in events:
        if e.tick in paired["outside_common_grid"]:
            continue
        a, b = [at(t, e.tick) for t, _ in tracks]
        left, right = [alignment(r, e, s) for r, (_, s) in zip((a, b), tracks)]
        exact = at(plan, e.tick)["target_player_id"]
        grid = at(plan, b["publish"])["target_player_id"]
        stages = dict(offline=exact, publish_grid=grid, intent=right["intent"],
                      sampled=right["observed"], h0=left["observed"])
        hit = {key: name in e.party for key, name in stages.items()}
        counts.update(key for key, ok in hit.items() if ok)
        for label, arm in (("H0", left), ("H20", right)):
            for key in ("before_death", "at_death"):
                counts[label+"_"+key] += arm[key] in e.party
        if hit["offline"] and not hit["sampled"]:
            counts["offline_only"] += 1
            if hit["intent"]:
                counts["pending_"+right["timing"]] += 1
            else:
                counts["different_intent" if hit["publish_grid"] else "different_grid"] += 1
        counts["live_only"] += hit["sampled"] and not hit["offline"]
        rows.append(dict(round=b["round_number"], tick=e.tick, killer=e.killer, victim=e.victim,
                         offline=exact, publish=b["publish"], publish_grid=grid, H0=left, H20=right,
                         hit=hit, lost=hit["h0"] and not hit["sampled"]))
    for key, arm in (("h0", "H0"), ("sampled", "H20")):
        if counts[key] != paired["arms"][arm]["sampled_pov"]["peak"]:
            raise ValueError("sampled score mismatch")
    return dict(events_sha256=paired["events_sha256"], excluded=paired["outside_common_grid"],
                kills=len(rows), counts=dict(counts), events=rows)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("derived", "h0", "h20", "offline", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    args = parser.parse_args()
    data = diagnose(args.derived, args.h0, args.h20, args.offline)
    args.output.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf8")
    print(data["counts"])
