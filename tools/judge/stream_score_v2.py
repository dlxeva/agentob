"""Benchmark V2. Offline identity and continuity diagnostics on a fixed 32-tick grid."""
from collections import Counter, defaultdict
from itertools import groupby
from statistics import median

from tools.judge.event_window import (
    DEFAULT_EVENT_LOOKBACK, DEFAULT_LEAD_SEARCH, TICK_RATE, _UTILITY_PREFIXES,
)

STEP = 32
MULTI_GAP = 8 * TICK_RATE
CONFLICT_GAP = 2 * TICK_RATE
USEFUL_WINDOW = 3 * TICK_RATE
OBJECTIVES = {"bomb_beginplant", "bomb_planted", "bomb_begindefuse", "bomb_defused"}


def _validate(rows, events):
    if not rows:
        raise ValueError("empty decision grid")
    start = rows[0].get("tick")
    previous_round = -1
    roster = {}
    for i, row in enumerate(rows):
        t, rnd = row.get("tick"), row.get("round")
        if type(t) is not int or t < 0 or t != start + STEP*i:
            raise ValueError("expected a contiguous 32-tick grid")
        if type(rnd) is not int or rnd < 0 or rnd < previous_round:
            raise ValueError("invalid round order")
        teams = row.get("teams")
        if rnd != previous_round:
            if (not isinstance(teams, dict)
                    or any(not isinstance(v, str) or not v.strip() for v in (*teams, *teams.values()))
                    or len(set(teams.values())) != 2):
                raise ValueError("expected a complete two-team roster")
            roster = teams
        elif teams != roster:
            raise ValueError("team mapping changed within round")
        previous_round = rnd
        live = row.get("live")
        if (not isinstance(live, (tuple, list)) or any(not isinstance(p, str) or p not in roster for p in live)
                or len(set(live)) != len(live)):
            raise ValueError("invalid live roster")
        if "target_player_id" not in row:
            raise ValueError("missing camera field")
        if row["target_player_id"] is not None and row["target_player_id"] not in live:
            raise ValueError("inactive target")
    last = start
    by_round = defaultdict(list)
    for event in events:
        t = event.get("tick")
        if type(t) is not int or t < last or t >= start + STEP*len(rows):
            raise ValueError("unordered event or event outside decision grid")
        last = t
        row = rows[(t-start)//STEP]
        if type(event.get("round")) is not int or event["round"] != row["round"]:
            raise ValueError("event and decision round mismatch")
        if event.get("event_name") == "player_death":
            for field in ("attacker_name", "user_name"):
                name = event.get(field)
                if not isinstance(name, str) or name not in row["teams"]:
                    raise ValueError("kill participant not in round roster")
        by_round[event["round"]].append(event)
    return by_round


def _clutches(rows, counts):
    solo = None
    complete = False
    for row in rows:
        live, teams = row["live"], row["teams"]
        team_counts = Counter(teams[p] for p in live)
        if solo is not None and (solo not in live or len(team_counts) < 2):
            counts["clutches_full"] += complete
            solo = None
        if solo is None and len(team_counts) == 2 and len(live) >= 3 and min(team_counts.values()) == 1:
            solo = next(p for p in live if team_counts[teams[p]] == 1)
            complete = True
            counts["clutches"] += 1
        if solo is not None:
            complete &= row["target_player_id"] == solo
    if solo is not None:
        counts["clutches_full"] += complete


def _shots(targets, action, counts):
    i = 0
    for name, group in groupby(targets):
        end = i + sum(1 for _ in group)
        if name is not None:
            counts["shots"] += 1
            counts["watched_steps"] += end-i
            if i and targets[i-1] is not None:
                counts["switches"] += 1
                counts["unproductive_switches"] += not any(action[i:min(end, i+USEFUL_WINDOW//STEP)])
        i = end


def _round(rows, events, counts, leads):
    start = rows[0]["tick"]
    targets = [r["target_player_id"] for r in rows]
    action = [False]*len(rows)
    contacts = defaultdict(list)
    kills = []
    for e in events:
        t = e["tick"]
        i = (t-start)//STEP
        kind = e["event_name"]
        user, attacker = e.get("user_name"), e.get("attacker_name")
        if kind == "weapon_fire" and not (e.get("weapon") or "").startswith(_UTILITY_PREFIXES):
            if user:
                contacts[user].append(t)
        elif kind == "player_hurt":
            for p in (user, attacker):
                if p:
                    contacts[p].append(t)
        elif kind == "player_death":
            if not user or not attacker or user == attacker:
                raise ValueError("expected a distinct killer and victim")
            kills.append((t, i, attacker, user))
            counts["kills"] += 1
        if targets[i] is not None:
            if kind in ("player_hurt", "player_death") and targets[i] in (user, attacker):
                action[i] = True
            elif kind in OBJECTIVES and targets[i] == user:
                action[i] = True
    _shots(targets, action, counts)
    _clutches(rows, counts)

    previous = None
    chains = []
    latest = {}
    for tick, i, killer, victim in kills:
        party = {killer, victim}
        hit = targets[i] in party
        if previous is not None:
            last_tick, last_party, last_hit = previous
            if tick - last_tick <= CONFLICT_GAP and party.isdisjoint(last_party):
                counts["conflicts"] += 1
                counts["conflicts_both"] += hit and last_hit
        previous = tick, party, hit

        if killer not in latest or tick - latest[killer][-1][0] > MULTI_GAP:
            latest[killer] = []
            chains.append((killer, latest[killer]))
        latest[killer].append((tick, i))

        first = min((t for p in party for t in contacts[p]
                     if tick-DEFAULT_EVENT_LOOKBACK <= t <= tick), default=None)
        if first is None:
            counts["fallback_kills"] += 1
            first = tick
        if hit:
            j = i
            while j > 0 and targets[j-1] in party and start + j*STEP > tick-DEFAULT_LEAD_SEARCH:
                j -= 1
            entered = max(start+j*STEP, tick-DEFAULT_LEAD_SEARCH)
            leads.append((first-entered)/TICK_RATE)
            counts["full_action"] += entered <= first

    for killer, chain in chains:
        if len(chain) >= 2:
            counts["multikills"] += 1
            counts["multikills_full"] += all(
                p == killer for p in targets[chain[0][1]:chain[-1][1]+1])


def score_v2(events, rows):
    """Score one contiguous intent track. Never pass these post-hoc metrics to the planner."""
    rows = list(rows)
    by_round = _validate(rows, events)
    counts = Counter()
    leads = []
    for rnd, group in groupby(rows, key=lambda r: r["round"]):
        _round(list(group), by_round[rnd], counts, leads)

    def rate(n, d):
        return n/d if d else None

    return dict(kills=counts["kills"], peak=len(leads), peak_rate=rate(len(leads), counts["kills"]),
                full_action=counts["full_action"], fallback_kills=counts["fallback_kills"],
                median_lead_seconds=median(leads) if leads else None,
                multikills=counts["multikills"], multikills_full=counts["multikills_full"],
                clutches=counts["clutches"], clutches_full=counts["clutches_full"],
                switches=counts["switches"], unproductive_switches=counts["unproductive_switches"],
                unproductive_rate=rate(counts["unproductive_switches"], counts["switches"]),
                mean_dwell_seconds=rate(counts["watched_steps"]*STEP/TICK_RATE, counts["shots"]),
                conflicts=counts["conflicts"], conflicts_both=counts["conflicts_both"])
