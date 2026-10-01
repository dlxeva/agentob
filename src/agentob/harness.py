"""CLI harness: fixtures or derived parquet → decisions.jsonl + readable timeline.

The single-engine path below is not the Rule-vs-Jev experiment. That runner
is ``python -m agentob.r1_compare`` (see ``agentob.r1_compare``). It keeps one
shared world snapshot per tick and lets each arm's camera history diverge.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from agentob.contact_ranker import (
    CONTACT_POLICIES,
    CONTACT_RANKERS,
    DISTANCE_RANKER,
    LOOKBACK_TICKS,
    load_calibration,
    load_contact_ranker,
    policy_taus,
)
from agentob.engines.jev_editorial import JevEditorialEngine
from agentob.engines.passthrough import PassthroughEngine
from agentob.engines.rule_baseline import RuleBaselineEngine
from agentob.models import Decision, GameState
from agentob.state_builder import StateBuilder, load_game_state_json


ENGINES = {
    "rule": RuleBaselineEngine,
    "passthrough": PassthroughEngine,
    "jev": JevEditorialEngine,
}


def format_timeline_line(d: Decision) -> str:
    mm = int(d.t_sec // 60)
    ss = d.t_sec % 60
    reasons = ",".join(d.reason_codes[:3]) if d.reason_codes else "-"
    return f"{mm:02d}:{ss:06.3f}  {d.action:<6}  {d.target_player_id:<12}  {reasons}"


def run_on_states(
    states: list[GameState],
    engine_name: str = "rule",
    *,
    reset_each: bool = True,
) -> list[Decision]:
    """Run engine on states. reset_each=True for independent fixtures."""
    engine_cls = ENGINES[engine_name]
    engine = engine_cls()
    engine.reset()
    decisions: list[Decision] = []
    for state in states:
        if reset_each:
            engine.reset()
        decisions.append(engine.decide(state))
    return decisions


def load_fixture_dir(fixtures_dir: Path) -> list[tuple[str, GameState, dict]]:
    """Load DU fixtures: each *.json with optional expected block."""
    results = []
    for path in sorted(fixtures_dir.glob("du-*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        expected = raw.pop("expected", {})
        # Allow nested {"state": {...}, "expected": {...}}
        state_data = raw.get("state", raw)
        if "expected" in state_data:
            expected = state_data.pop("expected")
        state = GameState.model_validate(state_data)
        results.append((path.stem, state, expected))
    return results


def write_outputs(
    decisions: list[Decision],
    out_dir: Path,
    *,
    prefix: str = "decisions",
    also_timeline_txt: bool = True,
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    jsonl_path = out_dir / f"{prefix}.jsonl"
    timeline_path = out_dir / f"{prefix}_timeline.txt"
    with jsonl_path.open("w", encoding="utf-8") as f:
        for d in decisions:
            f.write(d.model_dump_json() + "\n")
    lines = [format_timeline_line(d) + "\n" for d in decisions]
    with timeline_path.open("w", encoding="utf-8") as f:
        f.writelines(lines)
    if also_timeline_txt:
        # Canonical human-readable name requested by Stage-1 runs
        (out_dir / "timeline.txt").write_text("".join(lines), encoding="utf-8")
    return jsonl_path, timeline_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="AgentOB decision harness")
    parser.add_argument(
        "--fixtures",
        type=Path,
        default=Path("tests/fixtures"),
        help="Directory of Stage 0 JSON GameState fixtures",
    )
    parser.add_argument(
        "--ticks",
        type=Path,
        default=None,
        help="Optional ticks.parquet from parse_demo",
    )
    parser.add_argument(
        "--events",
        type=Path,
        default=None,
        help="Optional events.parquet from parse_demo",
    )
    parser.add_argument(
        "--every-n-ticks",
        type=int,
        default=32,
        help="Decision stride when reading parquet (default 32 ≈ 0.5s @64tick)",
    )
    parser.add_argument(
        "--engine",
        choices=list(ENGINES),
        default="rule",
    )
    parser.add_argument(
        "-o",
        "--out-dir",
        type=Path,
        default=Path("data/derived"),
    )
    parser.add_argument(
        "--map-name",
        type=str,
        default=None,
        help="Override map name (default: parse_meta.json or de_dust2)",
    )
    parser.add_argument(
        "--quiet",
        action="store_true",
        help="Do not print full timeline to stdout (still write files)",
    )
    parser.add_argument(
        "--contact-ranker",
        choices=list(CONTACT_RANKERS),
        default=DISTANCE_RANKER,
        help="Top-K approaching-contact ranking (default distance = unchanged). "
        "pair_gbdt_v3a needs --contact-ranker-model and parquet --ticks.",
    )
    parser.add_argument(
        "--contact-ranker-model",
        type=Path,
        default=None,
        help="Local pair_gbdt_v3a artifact (sha256-checked against models/*.card.json)",
    )
    parser.add_argument(
        "--contact-ranker-sha256",
        default=None,
        help="Research only: pin a non-card artifact (e.g. a train out-of-fold model) by sha256",
    )
    parser.add_argument(
        "--contact-policy",
        choices=list(CONTACT_POLICIES),
        default="off",
        help="v5 opt-in: ladder (A), margin (B), ladder_margin (C). Needs --contact-ranker pair_gbdt_v3a.",
    )
    parser.add_argument("--contact-calibration", type=Path, default=None,
                        help="Calibration JSON (default models/contact_ranker_pair_gbdt_v3a.calibration.json)")
    parser.add_argument("--contact-ladder-tau", type=float, default=None, help="Research override of the A threshold")
    parser.add_argument("--contact-margin-tau", type=float, default=None, help="Research override of the B threshold")
    args = parser.parse_args(argv)
    ranker_on = args.contact_ranker != DISTANCE_RANKER
    policy: dict | None = None
    if args.contact_policy != "off" and not ranker_on:
        print("ERROR: --contact-policy needs --contact-ranker pair_gbdt_v3a", file=sys.stderr)
        return 2
    if ranker_on:
        if args.contact_ranker_model is None or args.ticks is None:
            print("ERROR: --contact-ranker pair_gbdt_v3a needs --contact-ranker-model and --ticks", file=sys.stderr)
            return 2
        load_contact_ranker(args.contact_ranker_model, expected_sha256=args.contact_ranker_sha256)
        if args.contact_policy != "off":
            doc = load_calibration(args.contact_calibration)
            policy = {"policy": args.contact_policy,
                      **policy_taus(args.contact_policy, doc, ladder_tau=args.contact_ladder_tau,
                                    margin_tau=args.contact_margin_tau)}

    decisions: list[Decision] = []
    t0 = time.perf_counter()

    if args.ticks is not None:
        events = args.events
        kwargs = {}
        if args.map_name:
            kwargs["map_name"] = args.map_name
        if ranker_on:
            kwargs["lookback_ticks"] = LOOKBACK_TICKS
        builder = StateBuilder.from_parquet(args.ticks, events, **kwargs)
        if builder.ticks.is_empty() or "tick" not in builder.ticks.columns:
            print("ERROR: ticks.parquet empty or missing tick column", file=sys.stderr)
            return 1
        import polars as pl

        # Prefer decision ticks that exist in the parquet (handles stride sampling)
        uniq = (
            builder.ticks.select("tick")
            .unique()
            .sort("tick")["tick"]
            .to_list()
        )
        # Subsample unique ticks by every_n relative to tick values
        decision_ticks: list[int] = []
        last_kept = None
        for t in uniq:
            ti = int(t)
            if last_kept is None or (ti - last_kept) >= args.every_n_ticks:
                decision_ticks.append(ti)
                last_kept = ti

        engine = ENGINES[args.engine]()
        engine.reset()
        for t in decision_ticks:
            state = builder.at(t)
            if ranker_on:
                state.meta["contact_ranker"] = args.contact_ranker
            if policy is not None:
                state.meta["contact_policy"] = dict(policy)
            # seed pov from previous decision
            if decisions:
                state.current_pov = decisions[-1].target_player_id
            decisions.append(engine.decide(state))
    else:
        fixtures = load_fixture_dir(args.fixtures)
        if not fixtures:
            print(f"No fixtures found in {args.fixtures}", file=sys.stderr)
            return 1
        states = [s for _, s, _ in fixtures]
        decisions = run_on_states(states, args.engine)
        for (name, _, expected), d in zip(fixtures, decisions):
            exp_action = expected.get("action")
            exp_target = expected.get("target_player_id")
            ok = True
            if exp_action and d.action != exp_action:
                ok = False
            if exp_target and d.target_player_id != exp_target:
                ok = False
            mark = "OK" if ok else "DIFF"
            print(f"[{mark}] {name}: {d.action} → {d.target_player_id}  {d.reason_codes}")

    jsonl_path, timeline_path = write_outputs(decisions, args.out_dir)
    elapsed = time.perf_counter() - t0
    print(f"Wrote {jsonl_path} ({len(decisions)} decisions, {elapsed:.2f}s)")
    print(f"Wrote {timeline_path}")
    print(f"Wrote {args.out_dir / 'timeline.txt'}")
    if not args.quiet:
        print("--- timeline ---")
        for d in decisions:
            print(format_timeline_line(d))
    else:
        # Print a short head/tail sample
        print("--- timeline sample (head 15) ---")
        for d in decisions[:15]:
            print(format_timeline_line(d))
        if len(decisions) > 30:
            print("...")
            print("--- timeline sample (tail 10) ---")
            for d in decisions[-10:]:
                print(format_timeline_line(d))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
