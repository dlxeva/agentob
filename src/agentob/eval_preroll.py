"""First Blood Pre-roll and kill pre-roll.

Hard predictive metric for Tree A. ``agree(Rule↔Jev)`` is a diagnostic, not
this score. R1–R6 are development rounds: the committed CSVs freeze the
pre-Candidate-Set Rule baseline. Do not retune ``CLEAR_P0`` to chase them.

Runnable without a ``.dem`` when the audit CSVs (or an events parquet plus
decisions jsonl) are present. Regenerating those inputs from the Release
demo is documented in ``docs/first-blood-preroll-v0.md``.
"""

from __future__ import annotations

import argparse
import csv
import json
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


TICK_RATE = 64.0
HORIZONS_S = (3, 2, 1)
PRECONTACT_HORIZONS_S = (1, 2, 3, 5)

# Published R1–R6 oracle table. Exact fractions are recomputed from the CSVs;
# these one-decimal percents are what the review states.
KILL_PREROLL_RULE_PCT = {3: 40.4, 2: 48.9, 1: 51.1}
KILL_PREROLL_RANDOM_PCT = {3: 31.3, 2: 32.6, 1: 34.3}
FIRST_BLOOD_BASELINE = {3: (0, 6), 2: (3, 6), 1: (3, 6)}
NEAREST_PAIR_HIT_PCT = {5: 14.9, 3: 27.7, 2: 36.2, 1: 42.6}
NEAREST_PAIR_POV_PCT = {5: 29.8, 3: 48.9, 2: 44.7, 1: 48.9}
NEAREST_PAIR_MEDIAN_RANK = {5: 4, 3: 3, 2: 3, 1: 3}

# Geometry-only false early cut. Do not "fix" by threshold knobs.
# distance/250 ≈ 4.4s; real first damage is ~14s later.
R4_TICK_21080 = {
    "tick": 21080,
    "pair": ("NAF", "Grim"),
    "distance_units": 1094.0,
    "first_damage_tick": 21977,
    "first_blood_attacker": "EliGE",
    "first_blood_victim": "Grim",
}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[2]


def default_audit_dir() -> Path:
    return repo_root() / "docs" / "oracle-raw-demo-r1-r6"


@dataclass
class Death:
    tick: int
    attacker: str
    victim: str
    round: int | None = None


@dataclass
class HorizonScore:
    seconds: int
    hits: int
    total: int

    @property
    def pct(self) -> float | None:
        if self.total <= 0:
            return None
        return round(100.0 * self.hits / self.total, 1)

    def as_dict(self) -> dict[str, Any]:
        return {
            "seconds": self.seconds,
            "hits": self.hits,
            "total": self.total,
            "pct": self.pct,
        }


@dataclass
class PrerollReport:
    """Coverage of killer or victim at each lead, plus the first-blood subset."""

    kills: list[HorizonScore] = field(default_factory=list)
    first_blood: list[HorizonScore] = field(default_factory=list)
    rounds: list[int] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "kills": [item.as_dict() for item in self.kills],
            "first_blood": [item.as_dict() for item in self.first_blood],
            "rounds": list(self.rounds),
        }


def _truth(value: Any) -> bool:
    return str(value).strip().lower() in {"true", "1", "yes"}


def _pct(hits: int, total: int) -> float | None:
    if total <= 0:
        return None
    return round(100.0 * hits / total, 1)


def load_csv(path: str | Path) -> list[dict[str, str]]:
    with Path(path).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def summarize_preroll_csv(rows: Sequence[Mapping[str, str]]) -> PrerollReport:
    """First Blood and kill pre-roll from ``rule_kill_preroll_eval.csv``."""
    kills = list(rows)
    first = _first_rows_by_round(kills)
    return PrerollReport(
        kills=[_score_rows(kills, seconds) for seconds in HORIZONS_S],
        first_blood=[_score_rows(first, seconds) for seconds in HORIZONS_S],
        rounds=sorted({int(row["r"]) for row in kills}),
    )


def _first_rows_by_round(rows: Sequence[Mapping[str, str]]) -> list[Mapping[str, str]]:
    best: dict[int, Mapping[str, str]] = {}
    for row in rows:
        rnd = int(row["r"])
        tick = int(row["tick"])
        current = best.get(rnd)
        if current is None or tick < int(current["tick"]):
            best[rnd] = row
    return [best[rnd] for rnd in sorted(best)]


def _score_rows(rows: Sequence[Mapping[str, str]], seconds: int) -> HorizonScore:
    col = f"hit_{seconds}s"
    hits = sum(1 for row in rows if _truth(row.get(col, "")))
    return HorizonScore(seconds=seconds, hits=hits, total=len(rows))


def summarize_precontact_csv(rows: Sequence[Mapping[str, str]]) -> dict[str, Any]:
    """Nearest-pair ceiling from ``oracle_kill_precontact.csv``.

    ``t1`` is 1 second before the kill, ``t5`` is 5 seconds.
    """
    out: dict[str, Any] = {"kills": len(rows), "horizons": {}}
    for seconds in PRECONTACT_HORIZONS_S:
        hit_col = f"t{seconds}_pair_hit"
        pov_col = f"t{seconds}_event_pov_hit"
        rank_col = f"t{seconds}_actual_rank"
        hits = sum(1 for row in rows if _truth(row.get(hit_col, "")))
        pov_hits = sum(1 for row in rows if _truth(row.get(pov_col, "")))
        ranks: list[float] = []
        for row in rows:
            raw = str(row.get(rank_col, "") or "").strip()
            if not raw:
                continue
            ranks.append(float(raw))
        median = statistics.median(ranks) if ranks else None
        out["horizons"][str(seconds)] = {
            "pair_hit_pct": _pct(hits, len(rows)),
            "pair_hits": hits,
            "event_pov_pct": _pct(pov_hits, len(rows)),
            "event_pov_hits": pov_hits,
            "median_actual_rank": None if median is None else int(median) if median == int(median) else median,
            "rank_samples": len(ranks),
        }
    return out


def golden_mismatches(
    preroll: PrerollReport,
    precontact: Mapping[str, Any],
) -> list[str]:
    """Compare a CSV summary to the published R1–R6 table. Empty means match."""
    problems: list[str] = []
    by_s = {item.seconds: item for item in preroll.kills}
    fb = {item.seconds: item for item in preroll.first_blood}
    for seconds, pct in KILL_PREROLL_RULE_PCT.items():
        got = by_s.get(seconds)
        if got is None or got.pct != pct:
            problems.append(f"kill -{seconds}s rule pct {None if got is None else got.pct} != {pct}")
    for seconds, (hits, total) in FIRST_BLOOD_BASELINE.items():
        got = fb.get(seconds)
        if got is None or (got.hits, got.total) != (hits, total):
            actual = None if got is None else (got.hits, got.total)
            problems.append(f"first blood -{seconds}s {actual} != {(hits, total)}")
    horizons = precontact.get("horizons") or {}
    for seconds, pct in NEAREST_PAIR_HIT_PCT.items():
        got = (horizons.get(str(seconds)) or {}).get("pair_hit_pct")
        if got != pct:
            problems.append(f"nearest-pair -{seconds}s {got} != {pct}")
    for seconds, pct in NEAREST_PAIR_POV_PCT.items():
        got = (horizons.get(str(seconds)) or {}).get("event_pov_pct")
        if got != pct:
            problems.append(f"nearest-pair POV -{seconds}s {got} != {pct}")
    for seconds, median in NEAREST_PAIR_MEDIAN_RANK.items():
        got = (horizons.get(str(seconds)) or {}).get("median_actual_rank")
        if got != median:
            problems.append(f"median rank -{seconds}s {got} != {median}")
    return problems


def pov_at(decisions: Sequence[Mapping[str, Any]], tick: int) -> str | None:
    """Latest ``target_player_id`` whose decision tick is ≤ ``tick``."""
    best_tick: int | None = None
    best: str | None = None
    for row in decisions:
        try:
            row_tick = int(row["tick"])
        except (KeyError, TypeError, ValueError):
            continue
        if row_tick > tick:
            continue
        if best_tick is None or row_tick >= best_tick:
            best_tick = row_tick
            target = row.get("target_player_id")
            best = None if target is None else str(target)
    return best


def load_decisions_jsonl(path: str | Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with Path(path).open(encoding="utf-8") as handle:
        for line in handle:
            text = line.strip()
            if not text:
                continue
            rows.append(json.loads(text))
    return rows


def deaths_from_event_rows(rows: Iterable[Mapping[str, Any]]) -> list[Death]:
    """``player_death`` rows. Round comes from the row or from ``round_start``."""
    pending: list[tuple[int, str, str, int | None]] = []
    starts: list[int] = []
    for row in rows:
        etype = str(row.get("type") or row.get("event_name") or "")
        if "tick" not in row or row.get("tick") is None:
            continue
        tick = int(row["tick"])
        if etype == "round_start":
            starts.append(tick)
            continue
        if etype not in {"player_death", "kill", "player_killed"}:
            continue
        extra = row.get("extra") if isinstance(row.get("extra"), Mapping) else {}
        attacker = (
            row.get("attacker_name")
            or row.get("attacker_id")
            or extra.get("attacker_name")
            or extra.get("attacker_id")
        )
        victim = row.get("user_name") or row.get("player_id") or extra.get("user_name")
        if not attacker or not victim:
            continue
        rnd_raw = row.get("round")
        rnd = None if rnd_raw in (None, "") else int(rnd_raw)
        pending.append((tick, str(attacker), str(victim), rnd))
    starts.sort()
    deaths: list[Death] = []
    for tick, attacker, victim, rnd in pending:
        if rnd is None and starts:
            rnd = _round_from_starts(tick, starts)
        deaths.append(Death(tick=tick, attacker=attacker, victim=victim, round=rnd))
    return deaths


def load_deaths_from_events(path: str | Path) -> list[Death]:
    """Parquet events table, or a JSON list / jsonl of event dicts."""
    path = Path(path)
    if path.suffix == ".parquet":
        import polars as pl

        frame = pl.read_parquet(path)
        return deaths_from_event_rows(frame.to_dicts())
    text = path.read_text(encoding="utf-8").strip()
    if not text:
        return []
    if text.startswith("["):
        payload = json.loads(text)
        return deaths_from_event_rows(payload)
    rows = [json.loads(line) for line in text.splitlines() if line.strip()]
    return deaths_from_event_rows(rows)


def _round_from_starts(tick: int, starts: Sequence[int]) -> int | None:
    idx = 0
    for start in starts:
        if start <= tick:
            idx += 1
        else:
            break
    if idx <= 0:
        return None
    return idx


def first_bloods(deaths: Sequence[Death]) -> list[Death]:
    best: dict[int, Death] = {}
    for death in deaths:
        if death.round is None:
            continue
        current = best.get(death.round)
        if current is None or death.tick < current.tick:
            best[death.round] = death
    return [best[rnd] for rnd in sorted(best)]


def evaluate_preroll(
    decisions: Sequence[Mapping[str, Any]],
    deaths: Sequence[Death],
    *,
    horizons_s: Sequence[int] = HORIZONS_S,
    tick_rate: float = TICK_RATE,
) -> PrerollReport:
    """Is the Rule POV on the killer or the victim this many seconds earlier?

    The sample tick is ``death.tick - seconds * tick_rate``. The POV is the
    latest decision at or before that tick. This matches a harness jsonl; it
    does not reproduce the audit CSV's own snap grid.
    """
    labeled = [death for death in deaths if death.round is not None]
    rounds = sorted({death.round for death in labeled if death.round is not None})
    return PrerollReport(
        kills=[_score_deaths(decisions, deaths, seconds, tick_rate) for seconds in horizons_s],
        first_blood=[
            _score_deaths(decisions, first_bloods(deaths), seconds, tick_rate) for seconds in horizons_s
        ],
        rounds=[int(rnd) for rnd in rounds],
    )


def _score_deaths(
    decisions: Sequence[Mapping[str, Any]],
    deaths: Sequence[Death],
    seconds: int,
    tick_rate: float,
) -> HorizonScore:
    hits = 0
    for death in deaths:
        sample = int(round(death.tick - seconds * tick_rate))
        pov = pov_at(decisions, sample)
        if pov and pov in {death.attacker, death.victim}:
            hits += 1
    return HorizonScore(seconds=seconds, hits=hits, total=len(deaths))


def format_report(preroll: PrerollReport, precontact: Mapping[str, Any] | None = None) -> str:
    lines = ["First Blood Pre-roll (POV on killer or victim)"]
    for item in preroll.first_blood:
        lines.append(f"  -{item.seconds}s  {item.hits}/{item.total}")
    lines.append("Kill pre-roll (all kills)")
    for item in preroll.kills:
        pct = "n/a" if item.pct is None else f"{item.pct:.1f}%"
        lines.append(f"  -{item.seconds}s  {item.hits}/{item.total}  {pct}")
    lines.append(
        "Random-alive expected (audit, not recomputed here): "
        + ", ".join(f"-{s}s {KILL_PREROLL_RANDOM_PCT[s]:.1f}%" for s in HORIZONS_S)
    )
    lines.append("agree(Rule↔Jev) is diagnostics only; it is not this metric.")
    if precontact is not None:
        lines.append("Global nearest pair vs true kill pair")
        horizons = precontact.get("horizons") or {}
        for seconds in PRECONTACT_HORIZONS_S:
            row = horizons.get(str(seconds)) or {}
            lines.append(
                f"  -{seconds}s  pair {row.get('pair_hit_pct')}%  "
                f"POV-in-pair {row.get('event_pov_pct')}%  "
                f"median rank {row.get('median_actual_rank')}"
            )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="First Blood Pre-roll / kill pre-roll. No .dem required for the audit CSVs."
    )
    parser.add_argument(
        "--preroll-csv",
        type=Path,
        default=None,
        help="rule_kill_preroll_eval.csv (default: docs/oracle-raw-demo-r1-r6/)",
    )
    parser.add_argument(
        "--precontact-csv",
        type=Path,
        default=None,
        help="oracle_kill_precontact.csv (default: same audit dir)",
    )
    parser.add_argument("--decisions", type=Path, default=None, help="Rule decisions jsonl")
    parser.add_argument(
        "--events",
        type=Path,
        default=None,
        help="events parquet or json/jsonl with player_death rows",
    )
    parser.add_argument(
        "--check-golden",
        action="store_true",
        help="Exit 1 when the audit CSVs disagree with the published R1–R6 table",
    )
    parser.add_argument("--tick-rate", type=float, default=TICK_RATE)
    args = parser.parse_args(argv)

    audit = default_audit_dir()
    preroll_path = args.preroll_csv or (audit / "rule_kill_preroll_eval.csv")
    precontact_path = args.precontact_csv or (audit / "oracle_kill_precontact.csv")

    wrote = False
    if args.decisions and args.events:
        decisions = load_decisions_jsonl(args.decisions)
        deaths = load_deaths_from_events(args.events)
        report = evaluate_preroll(decisions, deaths, tick_rate=args.tick_rate)
        print(format_report(report))
        print(f"source=decisions+events deaths={len(deaths)} decisions={len(decisions)}")
        wrote = True

    if preroll_path.exists() and (args.check_golden or not wrote or args.preroll_csv):
        preroll = summarize_preroll_csv(load_csv(preroll_path))
        precontact = (
            summarize_precontact_csv(load_csv(precontact_path)) if precontact_path.exists() else None
        )
        print(format_report(preroll, precontact))
        print(f"source=audit-csv preroll={preroll_path}")
        if args.check_golden or not wrote:
            problems = golden_mismatches(preroll, precontact or {"horizons": {}})
            if precontact is None:
                problems.append(f"missing precontact csv {precontact_path}")
            if problems:
                print("GOLDEN MISMATCH", file=sys.stderr)
                for problem in problems:
                    print(f"  {problem}", file=sys.stderr)
                return 1
            print("golden=ok")
        wrote = True

    if not wrote:
        print("No decisions/events and no audit CSV found.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
