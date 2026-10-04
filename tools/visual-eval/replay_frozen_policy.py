#!/usr/bin/env python3
"""Replay frozen causal player ranking through unchanged Rule switch guards.

Baseline is first reproduced field-for-field; only then run two research arms.
No fitting, posthoc-label reads, default changes, renderer or quality claim.
"""
from __future__ import annotations

import argparse
import bisect
from collections import Counter
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys
from typing import Any

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
from agentob.candidates import candidate_log_rows  # noqa: E402
from agentob.engines.frozen_value import ARMS, MENU_LEVELS, SELECTION_POLICIES, FrozenValueEngine  # noqa: E402
from agentob.engines.rule_baseline import RuleBaselineConfig, RuleBaselineEngine  # noqa: E402
from agentob.r1_compare import _ArmMemory, _advance, _arm_state  # noqa: E402
from agentob.state_builder import StateBuilder  # noqa: E402
from agentob.tree_a import build_tree_a  # noqa: E402

LIVENESS_CONTROL = "rule_liveness_control"
REPLAY_ARMS = (LIVENESS_CONTROL, *ARMS)

BASELINE_FIELDS = ("tick", "t_sec", "action", "target_player_id", "reason_codes",
                   "winning_unit", "blocked_by", "desired_target", "candidates", "all_candidates")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def fingerprint(path: Path) -> dict[str, Any]:
    return {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": sha256(path)}


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def validate_rankings(rows: list[dict[str, Any]], baseline: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
    expected = [row["tick"] for row in baseline]
    ticks = [row.get("tick") for row in rows]
    if not expected or expected != sorted(set(expected)) or ticks != expected:
        raise ValueError("Frozen ranking and baseline must contain the same sorted unique ticks")
    match_ids = {row.get("match") for row in rows}
    if len(match_ids) != 1 or not next(iter(match_ids)):
        raise ValueError("Expected one explicit match identity")
    for row, rule in zip(rows, baseline):
        if row.get("ranking_kind") != "fixed_snapshot_ranking":
            raise ValueError("Unexpected ranking provenance")
        if row.get("rule_target") != rule.get("target_player_id") or row.get("rule_action") != rule.get("action"):
            raise ValueError("Ranking baseline reference differs")
        if row.get("snapshot_tick") is not None and row["snapshot_tick"] > row["tick"]:
            raise ValueError("Future snapshot in ranking")
        ranking = row.get("ranking") or []
        players = [r.get("player") for r in ranking]
        if len(set(players)) != len(players) or any(not isinstance(p, str) or not p for p in players):
            raise ValueError("Duplicate or invalid ranked player")
        scores = [r.get("score") for r in ranking]
        if any(not isinstance(s, (int, float)) or not math.isfinite(s) for s in scores):
            raise ValueError("Nonfinite frozen score")
        if ranking != sorted(ranking, key=lambda r: (-r["score"], r["player"])):
            raise ValueError("Frozen tie-break/order differs")
        if [r.get("rank") for r in ranking] != list(range(1, len(ranking) + 1)):
            raise ValueError("Noncontiguous ranking")
        menus = row.get("menus") or {}
        if row.get("menu_known"):
            if any(not isinstance(menus.get(level), list) for level in MENU_LEVELS):
                raise ValueError("Partially known frozen menu")
            pid, contact, engine = (set(menus[level]) for level in MENU_LEVELS)
            if not pid <= contact <= engine:
                raise ValueError("Frozen menus are not nested")
        elif any(menus.get(level) is not None for level in MENU_LEVELS):
            raise ValueError("Unknown frozen menu must remain null")
    return {row["tick"]: row for row in rows}


def validate_manifest(manifest: dict[str, Any]) -> None:
    """Accept only the actual frozen-input contract, including its capture boundary."""
    if (manifest.get("kind") != "frozen_causal_snapshot_ranking_inputs"
            or type(manifest.get("schema_version")) is not int
            or manifest["schema_version"] != 1
            or manifest.get("status") != "complete_inputs_native_capture_pending"):
        raise ValueError("Unknown frozen ranking manifest kind/schema/status")


def baseline_module() -> Any:
    spec = importlib.util.spec_from_file_location(
        "agentob_frozen_baseline_runner", REPO / "tools/tree-b-attribution/ab_runner.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("Cannot load actual frozen baseline generator")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def assert_baseline_equal(actual: list[dict[str, Any]], expected: list[dict[str, Any]]) -> dict[str, Any]:
    if len(actual) != len(expected):
        raise ValueError("Baseline record count differs")
    for current, frozen in zip(actual, expected):
        for key in BASELINE_FIELDS:
            if current.get(key) != frozen.get(key):
                raise ValueError(f"Baseline differs at tick {frozen.get('tick')} field {key}")
    return {"status": "accepted", "records": len(actual), "fields": list(BASELINE_FIELDS),
            "comparison": "Exact parsed JSON field equality, no tolerance; serialization not compared"}


class DeathIndex:
    """Queries reveal only deaths at/before T in the player's current round."""
    def __init__(self, events: list[dict[str, Any]], tick_rounds: list[tuple[int, int]]) -> None:
        self.deaths: dict[tuple[int, str], list[int]] = {}
        tick_rounds = sorted(set(tick_rounds))
        times = [t for t, _ in tick_rounds]
        for event in events:
            if (event.get("event_name") or event.get("type")) != "player_death":
                continue
            tick = int(event["tick"])
            victim = event.get("user_name") or event.get("victim")
            round_id = event.get("round")
            if round_id is None:
                pos = bisect.bisect_right(times, tick) - 1
                round_id = tick_rounds[pos][1] if pos >= 0 else None
            if victim and round_id is not None:
                self.deaths.setdefault((int(round_id), str(victim)), []).append(tick)
        for ticks in self.deaths.values():
            ticks.sort()

    def known(self, round_id: int, tick: int) -> dict[str, int]:
        out = {}
        for (rid, player), ticks in self.deaths.items():
            if rid != round_id:
                continue
            index = bisect.bisect_right(ticks, tick) - 1
            if index >= 0:
                out[player] = ticks[index]
        return out

    def apply(self, state: Any) -> list[dict[str, Any]]:
        corrections = []
        for player, death in self.known(state.round, state.tick).items():
            holder = state.player_by_id(player)
            if holder is not None and holder.alive:
                corrections.append({"player": player, "known_death_tick": death,
                                    "sampled_alive": True, "corrected_alive": False})
                holder.alive = False
                holder.hp = 0
        return corrections


def decision_row(decision: Any) -> dict[str, Any]:
    meta = decision.meta or {}
    editorial = meta.get("editorial") or {}
    final = meta.get("final_action") or {}
    return {
        "tick": decision.tick, "t_sec": decision.t_sec, "action": decision.action,
        "target_player_id": decision.target_player_id,
        "reason_codes": list(decision.reason_codes), "winning_unit": editorial.get("winning_unit"),
        "blocked_by": final.get("blocked_by") or [], "desired_target": final.get("desired_target"),
        "candidates": candidate_log_rows(editorial.get("candidate_event_set")),
        "all_candidates": candidate_log_rows(meta.get("generated_candidates")),
        "engine": decision.engine, "meta": meta,
    }


def replay_arm(builder: StateBuilder, rankings: dict[int, dict[str, Any]], *,
               arm: str, menu_level: str, match_id: str, deaths: DeathIndex,
               selection_policy: str = "event_preserving") -> list[dict[str, Any]]:
    config = RuleBaselineConfig(min_dwell_ticks=192, ping_pong_window_ticks=128)
    engine = (RuleBaselineEngine(config) if arm == LIVENESS_CONTROL else
              FrozenValueEngine(rankings, arm=arm, menu_level=menu_level, config=config,
                                selection_policy=selection_policy))
    engine.reset()
    memory = _ArmMemory()
    out = []
    for tick in rankings:
        world = builder.at(tick)
        corrections = deaths.apply(world)
        tree_a = build_tree_a(world, match_id=match_id, tick_rate=builder.tick_rate)
        state = _arm_state(world, tree_a, memory)
        input_pov = state.current_pov
        decision = engine.decide(state)
        if arm == LIVENESS_CONTROL:
            decision.engine = LIVENESS_CONTROL
            decision.meta["liveness_control"] = {
                "target_replacement": False,
                "boundary": "Original Rule selection and guards with identical <=T death overlay and independent history",
            }
        row = decision_row(decision)
        target = state.player_by_id(decision.target_player_id)
        row["causal_liveness"] = {
            "boundary": "Known player_death <= T overlays research arm state only; frozen baseline unchanged",
            "corrected_sampled_alive": corrections,
            "target_known_death_tick": deaths.known(state.round, tick).get(decision.target_player_id),
            "target_live": bool(target and target.alive),
            "any_live_players": bool(state.alive_players()),
        }
        row["input_pov"] = input_pov
        row["input_story"] = memory.story.model_dump() if memory.story is not None else None
        row["round"] = state.round
        if state.alive_players() and not state.pov_is_live(decision.target_player_id):
            raise ValueError(f"{arm} emitted invalid/dead target at {tick}")
        _advance(memory, decision)
        out.append(row)
    return out


def arm_summary(rows: list[dict[str, Any]], baseline: list[dict[str, Any]]) -> dict[str, Any]:
    traces = [row["meta"]["frozen_value"] for row in rows if "frozen_value" in row["meta"]]
    def p0_units(flag: str | None = None) -> dict[str, int]:
        return dict(Counter(
            t["original_choice"]["unit"] or "unknown"
            for t in traces if t["original_choice"]["p0"] and (flag is None or t[flag])))
    return {
        "records": len(rows), "same_tick_grid": [r["tick"] for r in rows] == [r["tick"] for r in baseline],
        "switch_actions": sum(r["action"] == "SWITCH" for r in rows),
        "camera_changes_excluding_initial": sum(rows[i]["target_player_id"] != rows[i - 1]["target_player_id"]
                                               for i in range(1, len(rows))),
        "target_differs_from_baseline": sum(r["target_player_id"] != b["target_player_id"]
                                           for r, b in zip(rows, baseline)),
        "action_differs_from_baseline": sum(r["action"] != b["action"] for r, b in zip(rows, baseline)),
        "menu_difference_ticks": sum(any(v["own_only"] or v["reference_only"]
                                        for v in t["menu_differences"].values()) for t in traces),
        "fallback_reasons": dict(Counter(t["fallback_reason"] for t in traces if t["fallback_reason"])),
        "original_p0_choice_ticks": sum(t["original_choice"]["p0"] for t in traces),
        "learned_deviates_from_original_p0_target_ticks": sum(
            t["learned_deviates_from_original_p0_target"] for t in traces),
        "final_deviates_from_original_p0_target_ticks": sum(
            t["final_deviates_from_original_p0_target"] for t in traces),
        "original_p0_choices_by_unit": p0_units(),
        "learned_p0_target_deviations_by_unit": p0_units("learned_deviates_from_original_p0_target"),
        "final_p0_target_deviations_by_unit": p0_units("final_deviates_from_original_p0_target"),
        "ranking_diagnostics_applicable": bool(traces),
        "selection_policies": sorted({t["selection_policy"] for t in traces}),
        "protected_event_ticks": sum(t["p0_protected"] for t in traces),
        "proposal_p0_target_deviation_ticks": sum(t["proposal_deviates_from_original_p0_target"] for t in traces),
        "ordinary_replacement_ticks": sum(t["replacement_applied"] for t in traces),
        "replacement_block_reasons": dict(Counter(t["replacement_block_reason"] for t in traces
                                                  if t["replacement_block_reason"])),
        "p0_semantic_quality_verified": False,
        "rejected_nonlive_ranking_ticks": sum(bool(t["rejected_nonlive_ranked_players"]) for t in traces),
        "death_overlay_ticks": sum(bool(r["causal_liveness"]["corrected_sampled_alive"]) for r in rows),
        "dead_or_invalid_targets_when_live_players": sum(not r["causal_liveness"]["target_live"]
                                                        and r["causal_liveness"]["any_live_players"] for r in rows),
        "no_live_players_ticks": sum(not r["causal_liveness"]["any_live_players"] for r in rows),
        "quality_claim": None,
    }


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n")


def checked(path: Path, fact: dict[str, Any]) -> dict[str, Any]:
    actual = fingerprint(path)
    if actual["sha256"] != fact.get("sha256") or actual["bytes"] != fact.get("bytes"):
        raise ValueError(f"Input fingerprint differs: {path}")
    return actual


def run(args: argparse.Namespace) -> dict[str, Any]:
    manifest_path = args.frozen / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    validate_manifest(manifest)
    inputs = {"frozen_manifest": fingerprint(manifest_path)}
    for name in ("model.joblib", "features.parquet", "predictions.parquet", "predictions.jsonl"):
        inputs[name] = checked(args.frozen / name, manifest["outputs"][name])
    for name in ("ticks", "events"):
        inputs[name] = checked(args.derived / f"{name}.parquet", manifest["target_inputs"][name])
    inputs["rule_decisions"] = checked(args.rule_decisions, manifest["target_inputs"]["decisions"])
    if args.out.exists():
        raise ValueError("Output directory must be new; frozen artifacts are never overwritten")
    baseline = read_jsonl(args.rule_decisions)
    rankings = validate_rankings(read_jsonl(args.frozen / "predictions.jsonl"), baseline)
    if len(rankings) != manifest["counts"]["target_decision_ticks"]:
        raise ValueError("Frozen decision count differs")
    match_id = next(iter(rankings.values()))["match"]
    builder = StateBuilder.from_parquet(args.derived / "ticks.parquet", args.derived / "events.parquet")
    print(f"Reproducing baseline at {len(rankings)} frozen ticks", flush=True)
    reproduced = baseline_module().run_arm(False, None, list(rankings), builder, match_id)
    baseline_acceptance = assert_baseline_equal(reproduced, baseline)
    print("Baseline exact parsed field comparison accepted", flush=True)
    tick_rounds = [(int(r["tick"]), int(r["round"])) for r in
                   builder.ticks.select("tick", "round").unique().to_dicts()]
    deaths = DeathIndex(builder.events.to_dicts(), tick_rounds)
    outputs = {"baseline": reproduced}
    for arm in REPLAY_ARMS:
        print(f"Running {arm}, menu={args.menu_level}", flush=True)
        outputs[arm] = replay_arm(builder, rankings, arm=arm, menu_level=args.menu_level,
                                 match_id=match_id, deaths=deaths, selection_policy=args.selection_policy)
        print(f"Completed {arm}: {len(outputs[arm])} records", flush=True)
    args.out.mkdir(parents=True)
    files = {}
    for arm, rows in outputs.items():
        path = args.out / f"decisions_{arm}.jsonl"
        write_jsonl(path, rows)
        files[arm] = fingerprint(path)
    summaries = {arm: arm_summary(outputs[arm], baseline) for arm in REPLAY_ARMS}
    for arm in ARMS:
        summaries[arm]["controlled_reference_differences"] = {
            "reference": LIVENESS_CONTROL,
            "same_tick_grid": [row["tick"] for row in outputs[arm]] ==
                              [row["tick"] for row in outputs[LIVENESS_CONTROL]],
            "target_difference_ticks": sum(
                row["target_player_id"] != ref["target_player_id"]
                for row, ref in zip(outputs[arm], outputs[LIVENESS_CONTROL])),
            "action_difference_ticks": sum(
                row["action"] != ref["action"]
                for row, ref in zip(outputs[arm], outputs[LIVENESS_CONTROL])),
        }
    result = {
        "kind": "controlled_frozen_value_continuous_replay", "schema_version": 1,
        "status": "completed", "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "match": match_id, "menu_level": args.menu_level,
        "selection_policy": args.selection_policy,
        "boundary": "Opt-in frozen ranking diagnostic under unchanged Rule guards; selection_policy identifies event binding or legacy replacement. "
                    "No learned score margin, model training, posthoc label reads, default change, native video or quality claim.",
        "reference_menu_boundary": "Frozen menus include baseline camera history; own menus recomputed with each arm history",
        "p0_semantic_boundary": ("Protected choices retained whole; ordinary replacements bind to supported P1 target-specific evidence. Visual expression unverified."
                                 if args.selection_policy == "event_preserving" else
                                 "Legacy target replacement inherits unrelated event score/flags; expression unverified."),
        "liveness_boundary": "Identical known <=T death overlay in all research arms, including Rule liveness control; original baseline sampled liveness unchanged.",
        "comparison_reference": "baseline",
        "controlled_reference": LIVENESS_CONTROL,
        "controlled_reference_boundary": "Rule with shared death correction; independent camera/history; no target replacement",
        "not_isolated_target_only_when_death_overlay": True,
        "guard_config": {"min_dwell_ticks": 192, "ping_pong_window_ticks": 128, "switch_margin": 0.15,
                         "p0_hardened_units": []},
        "baseline_acceptance": baseline_acceptance, "inputs": inputs, "outputs": files,
        "summaries": summaries, "human_review": None, "native_pov_rendering": False,
        "continuous_picture_quality_verified": False, "D_complete": False,
        "code": [fingerprint(path) for path in
                 [Path(__file__), REPO / "src/agentob/engines/frozen_value.py",
                  REPO / "src/agentob/engines/rule_baseline.py", REPO / "src/agentob/candidates.py",
                  REPO / "src/agentob/state_builder.py", REPO / "src/agentob/r1_compare.py",
                  REPO / "tools/tree-b-attribution/ab_runner.py"]],
    }
    (args.out / "manifest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frozen", type=Path, required=True)
    parser.add_argument("--rule-decisions", type=Path, required=True)
    parser.add_argument("--derived", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--menu-level", choices=MENU_LEVELS, default="pid")
    parser.add_argument("--selection-policy", choices=SELECTION_POLICIES, default="event_preserving")
    args = parser.parse_args()
    try:
        result = run(args)
    except (ValueError, KeyError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result["summaries"], ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
