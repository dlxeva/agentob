"""Round-1 Rule vs Jev compare under identical world inputs.

Shared at each decision tick T, before either camera is written on:

- ``StateBuilder.at(T)`` (ticks and events ≤ T only)
- ``build_tree_a`` of that snapshot
- ``generate_candidates`` of that snapshot
- switch-guard version, minimum dwell, and ping-pong window

Independent per arm: ``current_pov``, story, and Jev's watchlist. Each arm's
next POV comes only from its own previous final action. The two arms never
share a ``GameState`` object.

Live Jev needs ``TYPESAFE_API_KEY`` and ``typesafe-sdk``. Without the key the
runner can use a recorded client, a deterministic mock, or skip Jev. Skipping
still writes the Rule log and says so in the compare markdown. The mock is
not an effect report.

Outputs (under ``--out-dir``):

- ``decisions_rule.jsonl``
- ``decisions_jev.jsonl`` (empty when Jev is skipped)
- ``compare.md``
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from agentob.candidates import generate_candidates
from agentob.engines.base import SWITCH_GUARD_VERSION
from agentob.engines.jev_editorial import (
    JevEditorialConfig,
    JevEditorialConfigError,
    JevEditorialEngine,
    JevEditorialError,
)
from agentob.engines.rule_baseline import RuleBaselineConfig, RuleBaselineEngine
from agentob.models import Decision, GameState, Story
from agentob.state_builder import StateBuilder
from agentob.tree_a import TreeAMapError, build_tree_a


DEFAULT_DERIVED = Path("data/derived/liquid-vs-nrg-m2-mirage")
SHARED_MIN_DWELL = 192
SHARED_PING_PONG = 128
TIMING_WINDOW = 3

# Placeholder ``...`` is intentional: do not put a real key in the repo.
LIVE_R1_COMMAND = (
    "TYPESAFE_API_KEY=... python -m agentob.r1_compare "
    "--derived data/derived/liquid-vs-nrg-m2-mirage "
    "--jev-mode live "
    "-o data/derived/liquid-vs-nrg-m2-mirage/r1-compare"
)
MOCK_R1_COMMAND = (
    "python -m agentob.r1_compare "
    "--derived data/derived/liquid-vs-nrg-m2-mirage "
    "--jev-mode mock "
    "-o data/derived/liquid-vs-nrg-m2-mirage/r1-compare"
)

HOLD_CODES = frozenset({"MIN_DWELL", "PING_PONG", "TRADE_WINDOW", "SWITCH_COST", "STORY_HOLD"})
VALUE_CODES = frozenset({"JEV_SCORE", "JEV_NOUL"})
TRIGGER_EVENTS = frozenset(
    {
        "player_death",
        "kill",
        "player_killed",
        "bomb_planted",
        "bomb_begindefuse",
        "bomb_defused",
        "bomb_exploded",
    }
)

SHARED_GUARD = {
    "version": SWITCH_GUARD_VERSION,
    "min_dwell_ticks": SHARED_MIN_DWELL,
    "ping_pong_window_ticks": SHARED_PING_PONG,
}


@dataclass
class ArmCall:
    action: str
    target: str
    suggested_action: str
    suggested_target: str
    blocked_by: list[str]
    reason_codes: list[str]
    latency_ms: float


@dataclass
class TickRow:
    tick: int
    t_sec_rel: float
    fingerprint: str
    fingerprint_equal: bool
    rule_pov_in: str | None
    jev_pov_in: str | None
    rule_story_in: str | None
    jev_story_in: str | None
    rule: ArmCall
    jev: ArmCall | None
    stride_ms: float
    layer: str | None = None
    rule_view: dict[str, Any] = field(default_factory=dict)
    jev_view: dict[str, Any] | None = None


@dataclass
class _ArmMemory:
    pov: str | None = None
    story: Story | None = None


@dataclass
class CompareResult:
    rows: list[TickRow]
    decisions_rule: list[Decision]
    decisions_jev: list[Decision]
    jev_status: str
    jev_detail: str
    out_dir: Path
    exit_code: int
    error: str | None = None


class ScriptedJevClient:
    """Recorded TypeSafe stand-in. ``system_one`` never touches the network."""

    def __init__(
        self,
        specs_by_tick: dict[int, dict[str, Any]] | None = None,
        default: dict[str, Any] | None = None,
    ) -> None:
        self.specs_by_tick = specs_by_tick or {}
        self.default = default
        self.calls: list[dict[str, Any]] = []

    def system_one(self, state: dict[str, Any], questions: dict[str, Any], **kwargs: Any) -> Any:
        tick = int(state["tick"])
        if tick in self.specs_by_tick:
            spec = self.specs_by_tick[tick]
        elif self.default is not None:
            spec = self.default
        else:
            raise JevEditorialConfigError(
                f"No recorded Jev answer for tick {tick}. "
                "Write one JSON object per line with a tick field, or use --jev-mode mock."
            )
        self.calls.append({"tick": tick, "model": kwargs.get("model")})
        return _response_from_spec(spec, questions, kwargs.get("model"))


class MockTreeAClient:
    """Deterministic Choice/Score/Noul from the Tree A contact clock. Not live Jev."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def system_one(self, state: dict[str, Any], questions: dict[str, Any], **kwargs: Any) -> Any:
        spec = spec_from_tree_a(state.get("tree_a") or {}, state.get("current_pov"))
        self.calls.append({"tick": state.get("tick"), "model": kwargs.get("model")})
        return _response_from_spec(spec, questions, kwargs.get("model"))


def spec_from_tree_a(tree_a: dict[str, Any], current_pov: str | None) -> dict[str, Any]:
    """Rank alive players by shorter distance-time proxy. Stable, no network.

    Reads ``distance_time_proxy`` and falls back to the ``t_contact_s`` alias.
    """
    ranked: list[tuple[bool, float, str]] = []
    for player in tree_a.get("players") or []:
        if not isinstance(player, dict) or not player.get("id"):
            continue
        if not player.get("alive", True):
            continue
        raw = player.get("distance_time_proxy")
        if raw is None:
            raw = player.get("t_contact_s")
        missing = raw is None
        ranked.append((missing, float(raw) if raw is not None else 1e9, str(player["id"])))
    ranked.sort()
    ids = [pid for _, _, pid in ranked]
    probabilities: dict[str, float] = {}
    if not ids:
        probabilities["UNKNOWN"] = 1.0
    elif len(ids) == 1:
        probabilities[ids[0]] = 1.0
    elif len(ids) == 2:
        probabilities[ids[0]] = round(0.62 / 0.92, 4)
        probabilities[ids[1]] = round(1.0 - probabilities[ids[0]], 4)
    else:
        share = round(0.08 / (len(ids) - 2), 4)
        probabilities[ids[0]] = 0.62
        probabilities[ids[1]] = 0.30
        for pid in ids[2:]:
            probabilities[pid] = share
        drift = round(1.0 - sum(probabilities.values()), 4)
        probabilities[ids[-1]] = round(probabilities[ids[-1]] + drift, 4)
    contacts = {pid: contact for _, contact, pid in ranked}
    scores = {
        pid: 2.0 if contact <= 4 else 1.0 if contact <= 10 else 0.0
        for pid, contact in contacts.items()
    }
    current = contacts.get(current_pov) if current_pov else None
    nouls: dict[str, float] = {}
    for pid, contact in contacts.items():
        if pid == current_pov:
            continue
        if current is None or contact + 1.0 < current:
            nouls[pid] = 0.9
        else:
            nouls[pid] = 0.4
    return {
        "probabilities": probabilities,
        "scores": scores,
        "nouls": nouls,
        "confidence": 0.62,
    }


def load_recorded_client(path: Path) -> ScriptedJevClient:
    if not path.is_file():
        raise JevEditorialConfigError(f"Recorded Jev file not found: {path}")
    specs: dict[int, dict[str, Any]] = {}
    default: dict[str, Any] | None = None
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        text = line.strip()
        if not text:
            continue
        try:
            obj = json.loads(text)
        except json.JSONDecodeError as exc:
            raise JevEditorialConfigError(f"{path}:{line_no} is not JSON: {exc}") from exc
        if not isinstance(obj, dict):
            raise JevEditorialConfigError(f"{path}:{line_no} must be a JSON object.")
        if obj.get("tick") is None:
            default = obj
        else:
            specs[int(obj["tick"])] = obj
    if not specs and default is None:
        raise JevEditorialConfigError(f"{path} has no Jev answers.")
    return ScriptedJevClient(specs, default)


def round_tick_bounds(
    builder: StateBuilder,
    round_number: int = 1,
) -> tuple[int, int] | None:
    """Return ``(freeze_end_tick, round_end_tick)`` for ``round_number``, or None.

    Prefer the freeze / end that fall inside the tick table's ``round`` column
    span. Fall back to the N-th freeze_end / round_end pair when the column is
    missing (synthetic fixtures often only label round 1).
    """
    if round_number < 1:
        raise ValueError(f"round_number must be >= 1, got {round_number}")
    span_lo: int | None = None
    span_hi: int | None = None
    if not builder.ticks.is_empty() and "tick" in builder.ticks.columns:
        frame = builder.ticks
        if "round" in frame.columns:
            import polars as pl

            scoped = frame.filter(pl.col("round") == round_number)
            if scoped.is_empty():
                return None
            span_lo = int(scoped["tick"].min())
            span_hi = int(scoped["tick"].max())
        else:
            sampled = [int(t) for t in frame["tick"].to_list()]
            if not sampled:
                return None
            span_lo, span_hi = min(sampled), max(sampled)

    freeze: int | None = None
    if span_lo is not None and span_hi is not None:
        in_span = [t for t in builder._freeze_ends if span_lo <= t <= span_hi]
        if in_span:
            freeze = in_span[0]
    if freeze is None:
        if round_number == 1 and builder._freeze_ends:
            freeze = builder._freeze_ends[0]
        elif len(builder._freeze_ends) >= round_number:
            freeze = builder._freeze_ends[round_number - 1]
        elif span_lo is not None:
            freeze = span_lo
        else:
            return None

    end: int | None = None
    if span_hi is not None:
        # Prefer true round_end over officially_ended when both exist.
        true_ends = builder._collect_event_ticks("round_end")
        in_span_true = [t for t in true_ends if freeze < t <= span_hi]
        if in_span_true:
            end = in_span_true[0]
        else:
            in_span_any = [t for t in builder._round_end_ticks if freeze < t <= span_hi]
            if in_span_any:
                end = in_span_any[0]
    if end is None:
        true_ends = builder._collect_event_ticks("round_end")
        later_true = [t for t in true_ends if t > freeze]
        if later_true:
            end = later_true[0]
        else:
            later = [t for t in builder._round_end_ticks if t > freeze]
            end = later[0] if later else span_hi
    if end is None:
        return None
    return freeze, end


def r1_decision_ticks(
    builder: StateBuilder,
    *,
    every_n_ticks: int = 64,
    round_number: int = 1,
) -> list[int]:
    """Decision ticks inside round ``round_number``, from freeze-end through round end.

    Sampled ticks come from the tick table (so a stride-8 parse is honored).
    Kill and bomb events inside the window are added even when they fall
    between samples. Nothing after the round-end tick is included.
    """
    if every_n_ticks < 1:
        raise ValueError(f"every_n_ticks must be >= 1, got {every_n_ticks}")
    if builder.ticks.is_empty() or "tick" not in builder.ticks.columns:
        return []
    bounds = round_tick_bounds(builder, round_number)
    if bounds is None:
        return []
    start_event, end_event = bounds
    frame = builder.ticks
    if "round" in frame.columns:
        import polars as pl

        scoped = frame.filter(pl.col("round") == round_number)
        if scoped.is_empty():
            return []
    else:
        scoped = frame
    sampled = sorted({int(t) for t in scoped["tick"].to_list()})
    if not sampled:
        return []
    window = [t for t in sampled if start_event <= t <= end_event]
    chosen: list[int] = []
    last: int | None = None
    for tick in window:
        if last is None or tick - last >= every_n_ticks:
            chosen.append(tick)
            last = tick
    extra = _trigger_ticks(builder, start_event, end_event)
    return sorted(set(chosen) | set(extra))


def run_r1_compare(
    builder: StateBuilder,
    out_dir: Path,
    *,
    jev_mode: str = "auto",
    recorded_path: Path | None = None,
    every_n_ticks: int = 64,
    match_id: str = "liquid-vs-nrg-m2-mirage",
    model: str | None = None,
    round_number: int = 1,
) -> CompareResult:
    """Run both arms. Writes the three deliverables and returns the rows."""
    out_dir.mkdir(parents=True, exist_ok=True)
    status, detail, exit_code = _resolve_jev_mode(jev_mode)
    jev_engine: JevEditorialEngine | None = None
    error: str | None = None
    try:
        if status == "live":
            jev_engine = JevEditorialEngine(config=_jev_config(), model=model)
        elif status == "mock":
            jev_engine = JevEditorialEngine(client=MockTreeAClient(), config=_jev_config(), model=model)
        elif status == "recorded":
            if recorded_path is None:
                raise JevEditorialConfigError("--jev-recorded is required when --jev-mode recorded.")
            jev_engine = JevEditorialEngine(
                client=load_recorded_client(recorded_path),
                config=_jev_config(),
                model=model,
            )
        ticks = r1_decision_ticks(builder, every_n_ticks=every_n_ticks, round_number=round_number)
        stride_ms = every_n_ticks / (builder.tick_rate or 64.0) * 1000.0
        rows, rule_decisions, jev_decisions, error = _run_ticks(
            builder,
            ticks,
            jev_engine=jev_engine,
            match_id=match_id,
            stride_ms=stride_ms,
        )
        if error and exit_code == 0:
            exit_code = 2
    except (JevEditorialError, TreeAMapError, OSError, ValueError) as exc:
        rows = []
        rule_decisions = []
        jev_decisions = []
        error = str(exc)
        exit_code = 2
    finally:
        if jev_engine is not None:
            jev_engine.close()

    classify_layers(rows)
    _write_jsonl(out_dir / "decisions_rule.jsonl", rule_decisions)
    _write_jsonl(out_dir / "decisions_jev.jsonl", jev_decisions)
    report = render_compare_md(
        rows,
        jev_status=status,
        jev_detail=detail,
        error=error,
        every_n_ticks=every_n_ticks,
        match_id=match_id,
        round_number=round_number,
    )
    (out_dir / "compare.md").write_text(report, encoding="utf-8")
    return CompareResult(
        rows=rows,
        decisions_rule=rule_decisions,
        decisions_jev=jev_decisions,
        jev_status=status,
        jev_detail=detail,
        out_dir=out_dir,
        exit_code=exit_code,
        error=error,
    )


def classify_layers(rows: list[TickRow], *, timing_window: int = TIMING_WINDOW) -> None:
    """Tag each disagreement. See ``render_compare_md`` for the layer order."""
    for index, row in enumerate(rows):
        row.layer = _layer_at(rows, index, timing_window)


def world_view(state: GameState) -> dict[str, Any]:
    """World fields shared by both arms. Camera and story are not part of this."""
    raw = state.model_dump()
    raw.pop("current_pov", None)
    raw.pop("story", None)
    return raw


def render_compare_md(
    rows: list[TickRow],
    *,
    jev_status: str,
    jev_detail: str,
    error: str | None,
    every_n_ticks: int,
    match_id: str,
    round_number: int = 1,
) -> str:
    counts = {name: 0 for name in ("state", "candidate", "value", "timing", "hold", "latency")}
    for row in rows:
        if row.layer in counts:
            counts[row.layer] += 1
    agreements = sum(
        1
        for row in rows
        if row.jev is not None
        and row.rule.action == row.jev.action
        and row.rule.target == row.jev.target
    )
    compared = sum(1 for row in rows if row.jev is not None)
    mismatches = sum(1 for row in rows if not row.fingerprint_equal)
    over_budget = sum(
        1 for row in rows if row.jev is not None and row.jev.latency_ms > row.stride_ms
    )
    if compared == 0:
        identical_text = "not compared (Jev did not run)"
    elif mismatches == 0 and error is None and compared == len(rows):
        identical_text = "yes"
    else:
        identical_text = "no"
    lines = [
        f"# Round-{round_number} Rule vs Jev",
        "",
        f"- match: `{match_id}`",
        f"- round: {round_number}",
        f"- decision ticks: {len(rows)}",
        f"- stride: every {every_n_ticks} ticks",
        f"- switch guard: `{SHARED_GUARD['version']}` "
        f"min_dwell={SHARED_GUARD['min_dwell_ticks']} "
        f"ping_pong={SHARED_GUARD['ping_pong_window_ticks']}",
        f"- jev: **{jev_status}** — {jev_detail}",
        f"- identical world snapshots: **{identical_text}** "
        f"({mismatches} mismatched ticks)",
        "",
        "两边在写镜头之前共用同一个 `StateBuilder.at(T)`、同一份自动树 A、同一份 "
        "`generate_candidates`、同一套守卫版本和阈值。`current_pov` / story / watchlist "
        "只来自该臂自己的上一条最终动作。",
        "",
        "## 分歧层",
        "",
        "主层按这个顺序取第一个成立的：state，hold，value，timing，candidate，latency。",
        "动作一致的 tick 不进下表。latency 超时另计，可以和别的主层重叠。",
        "",
        "| 层 | 含义 | 次数 |",
        "| --- | --- | ---: |",
        f"| state | 世界快照、候选键或守卫阈值不一致 | {counts['state']} |",
        f"| candidate | 守卫前建议的人不同，且随后没有汇合 | {counts['candidate']} |",
        f"| value | 建议的是同一个人，分值或 Noul 门槛不同 | {counts['value']} |",
        f"| timing | 这一拍镜头不同，但 {TIMING_WINDOW} 拍内汇合到同一人 | {counts['timing']} |",
        f"| hold | 最短停留、乒乓或普通故事延续拦住切镜；当前 POV 的交战锁定不算 hold | {counts['hold']} |",
        f"| latency | 上面都不是，且 Jev 耗时超过步长 | {counts['latency']} |",
        "",
        f"一致的最终动作: {agreements} / {compared}",
        f"Jev 耗时超过步长的 tick: {over_budget}",
        "",
    ]
    if jev_status in {"skipped", "live-missing-key"} or (
        jev_status == "live" and error and not compared
    ):
        lines.extend(
            [
                "## Jev 没有跑实况",
                "",
                "这里没有实况效果报告。mock 只证明实验链，不能当作 Jev 的效果。",
                "本机已经解析出 derived，并且环境里有 `TYPESAFE_API_KEY` 时，这条命令写出效果报告：",
                "",
                "```bash",
                LIVE_R1_COMMAND,
                "```",
                "",
                "没有密钥、只想把链条跑通时：",
                "",
                "```bash",
                MOCK_R1_COMMAND,
                "```",
                "",
            ]
        )
    if error:
        lines.extend(["## 错误", "", f"`{error}`", ""])
    lines.extend(["## 逐 tick", "", "| tick | t_rel | rule 建议 → 最终 | jev 建议 → 最终 | 层 |", "| ---: | ---: | --- | --- | --- |"])
    for row in rows:
        if row.layer is None and row.fingerprint_equal:
            continue
        jev_cell = "—" if row.jev is None else (
            f"{row.jev.suggested_action} {row.jev.suggested_target} → "
            f"{row.jev.action} {row.jev.target}"
        )
        lines.append(
            f"| {row.tick} | {row.t_sec_rel:.3f} | "
            f"{row.rule.suggested_action} {row.rule.suggested_target} → "
            f"{row.rule.action} {row.rule.target} | {jev_cell} | {row.layer or 'agree'} |"
        )
    if all(row.layer is None for row in rows):
        lines.append("| — | — | — | — | 无分歧 |")
    lines.append("")
    if jev_status in {"mock", "recorded"}:
        lines.extend(
            [
                "## 这不是实况效果",
                "",
                "上面的 Jev 列来自 mock 或录像，用来检查实验链。实况效果报告用：",
                "",
                "```bash",
                LIVE_R1_COMMAND,
                "```",
                "",
            ]
        )
    return "\n".join(lines)


def parse_rounds_arg(raw: str | None, single: int | None) -> list[int]:
    """Parse ``--rounds 1-6`` / ``1,2,3`` or fall back to ``--round N``."""
    if raw:
        rounds: list[int] = []
        for part in raw.split(","):
            part = part.strip()
            if not part:
                continue
            if "-" in part:
                lo_s, hi_s = part.split("-", 1)
                lo, hi = int(lo_s), int(hi_s)
                if hi < lo:
                    raise ValueError(f"bad rounds range {part!r}")
                rounds.extend(range(lo, hi + 1))
            else:
                rounds.append(int(part))
        if not rounds:
            raise ValueError("empty --rounds")
        return sorted(set(rounds))
    return [1 if single is None else single]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rule vs Jev compare on a derived demo directory (per round)."
    )
    parser.add_argument(
        "--derived",
        type=Path,
        default=DEFAULT_DERIVED,
        help="Directory with ticks.parquet and events.parquet",
    )
    parser.add_argument(
        "-o",
        "--out-dir",
        type=Path,
        default=None,
        help="Single-round out dir. Default: <derived>/r{N}-compare. "
        "With --rounds, ignored unless --out-root is unset; prefer --out-root.",
    )
    parser.add_argument(
        "--out-root",
        type=Path,
        default=None,
        help="Multi-round root. Writes <out-root>/r{N}-compare-v2/ per round.",
    )
    parser.add_argument(
        "--out-suffix",
        default="compare-v2",
        help="Directory name suffix under --out-root (default: compare-v2 → r1-compare-v2).",
    )
    parser.add_argument(
        "--jev-mode",
        choices=("auto", "live", "recorded", "mock", "skip"),
        default="auto",
        help="auto = live if TYPESAFE_API_KEY is set, otherwise skip",
    )
    parser.add_argument("--jev-recorded", type=Path, default=None)
    parser.add_argument("--every-n-ticks", type=int, default=64)
    parser.add_argument("--match-id", default=None)
    parser.add_argument("--model", default=None)
    parser.add_argument("--round", dest="round_number", type=int, default=None)
    parser.add_argument(
        "--rounds",
        default=None,
        help="Comma list or range, e.g. 1-6 or 1,2,3. Overrides --round.",
    )
    args = parser.parse_args(argv)

    ticks_path = args.derived / "ticks.parquet"
    events_path = args.derived / "events.parquet"
    if not ticks_path.is_file() or not events_path.is_file():
        print(_missing_derived_message(args.derived), file=sys.stderr)
        return 2
    try:
        rounds = parse_rounds_arg(args.rounds, args.round_number)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    builder = StateBuilder.from_parquet(ticks_path, events_path)
    match_id = args.match_id or args.derived.name
    exit_code = 0
    for round_number in rounds:
        bounds = round_tick_bounds(builder, round_number)
        if bounds is None:
            print(f"SKIP R{round_number}: no tick/event bounds in derived data", file=sys.stderr)
            exit_code = max(exit_code, 2)
            continue
        if args.out_root is not None or (args.rounds and args.out_dir is None):
            root = args.out_root or args.derived
            out_dir = root / f"r{round_number}-{args.out_suffix}"
        elif args.out_dir is not None and len(rounds) == 1:
            out_dir = args.out_dir
        elif args.out_dir is not None:
            out_dir = args.out_dir / f"r{round_number}-{args.out_suffix}"
        else:
            out_dir = args.derived / f"r{round_number}-compare"
        freeze, end = bounds
        print(f"=== R{round_number}: freeze={freeze} end={end} → {out_dir}")
        result = run_r1_compare(
            builder,
            out_dir,
            jev_mode=args.jev_mode,
            recorded_path=args.jev_recorded,
            every_n_ticks=args.every_n_ticks,
            match_id=match_id,
            model=args.model,
            round_number=round_number,
        )
        print(
            f"Wrote {out_dir / 'decisions_rule.jsonl'} ({len(result.decisions_rule)} rows)"
        )
        print(
            f"Wrote {out_dir / 'decisions_jev.jsonl'} ({len(result.decisions_jev)} rows, {result.jev_status})"
        )
        print(f"Wrote {out_dir / 'compare.md'}")
        if result.error:
            print(f"ERROR R{round_number}: {result.error}", file=sys.stderr)
        exit_code = max(exit_code, result.exit_code)
    return exit_code


def _resolve_jev_mode(mode: str) -> tuple[str, str, int]:
    key = os.environ.get("TYPESAFE_API_KEY", "").strip()
    if mode == "auto":
        if key:
            return "live", "TYPESAFE_API_KEY is set; calling TypeSafe.", 0
        return (
            "skipped",
            "TYPESAFE_API_KEY is not set. No network request was made.",
            0,
        )
    if mode == "skip":
        return "skipped", "Skipped by --jev-mode skip. No network request was made.", 0
    if mode == "live":
        if not key:
            return (
                "live-missing-key",
                "live was requested but TYPESAFE_API_KEY is not set. No network request was made.",
                2,
            )
        return "live", "TYPESAFE_API_KEY is set; calling TypeSafe.", 0
    if mode in {"mock", "recorded"}:
        return mode, f"Jev client is {mode}. No network request was made.", 0
    raise ValueError(f"Unknown jev mode {mode!r}")


def _jev_config() -> JevEditorialConfig:
    return JevEditorialConfig(
        min_dwell_ticks=SHARED_MIN_DWELL,
        ping_pong_window_ticks=SHARED_PING_PONG,
    )


def _rule_engine() -> RuleBaselineEngine:
    return RuleBaselineEngine(
        RuleBaselineConfig(
            min_dwell_ticks=SHARED_MIN_DWELL,
            ping_pong_window_ticks=SHARED_PING_PONG,
        )
    )


def _run_ticks(
    builder: StateBuilder,
    ticks: list[int],
    *,
    jev_engine: JevEditorialEngine | None,
    match_id: str,
    stride_ms: float,
) -> tuple[list[TickRow], list[Decision], list[Decision], str | None]:
    rule_engine = _rule_engine()
    rule_engine.reset()
    if jev_engine is not None:
        jev_engine.reset()
    rule_mem = _ArmMemory()
    jev_mem = _ArmMemory()
    rows: list[TickRow] = []
    rule_out: list[Decision] = []
    jev_out: list[Decision] = []
    error: str | None = None
    for tick in ticks:
        world = builder.at(tick)
        if world.current_pov is not None or world.story is not None:
            error = f"StateBuilder.at({tick}) already had a camera; refusing to share it."
            break
        tree_a = build_tree_a(world, match_id=match_id, tick_rate=builder.tick_rate)
        shared_keys = [(item.type, item.player_id) for item in generate_candidates(world)]
        rule_state = _arm_state(world, tree_a, rule_mem)
        jev_state = _arm_state(world, tree_a, jev_mem) if jev_engine is not None else None
        if jev_state is not None and jev_state is rule_state:
            raise RuntimeError("Rule and Jev were given the same GameState object.")
        rule_view = world_view(rule_state)
        jev_view = world_view(jev_state) if jev_state is not None else None
        equal = jev_view is not None and rule_view == jev_view
        fingerprint = _fingerprint(rule_view, shared_keys)
        if jev_view is not None and _fingerprint(jev_view, shared_keys) != fingerprint:
            equal = False
        rule_pov_before = rule_state.current_pov
        rule_decision, rule_ms = _timed_decide(rule_engine, rule_state)
        if rule_state.current_pov != rule_pov_before:
            equal = False
        if _candidate_keys(rule_decision) != shared_keys or not _guard_matches(rule_decision):
            equal = False
        rule_logged = _stamp(
            rule_decision,
            fingerprint=fingerprint,
            arm_input={"current_pov": rule_mem.pov, "story_id": _story_id(rule_mem.story)},
            latency_ms=rule_ms,
            engine="rule",
        )
        rule_out.append(rule_logged)
        jev_call: ArmCall | None = None
        if jev_engine is not None and jev_state is not None:
            jev_pov_before = jev_state.current_pov
            try:
                jev_decision, jev_ms = _timed_decide(jev_engine, jev_state)
            except (JevEditorialError, TreeAMapError) as exc:
                error = str(exc)
                rows.append(
                    _row(
                        tick,
                        tree_a,
                        fingerprint,
                        equal,
                        rule_mem,
                        jev_mem,
                        rule_logged,
                        None,
                        rule_ms,
                        stride_ms,
                        rule_view,
                        jev_view,
                    )
                )
                break
            if jev_state.current_pov != jev_pov_before:
                equal = False
            if _candidate_keys(jev_decision) != shared_keys or not _guard_matches(jev_decision):
                equal = False
            jev_logged = _stamp(
                jev_decision,
                fingerprint=fingerprint,
                arm_input={"current_pov": jev_mem.pov, "story_id": _story_id(jev_mem.story)},
                latency_ms=jev_ms,
                engine="jev",
            )
            jev_out.append(jev_logged)
            jev_call = _arm_call(jev_logged, jev_ms)
        row = _row(
            tick,
            tree_a,
            fingerprint,
            equal if jev_engine is not None else True,
            rule_mem,
            jev_mem,
            rule_logged,
            jev_call,
            rule_ms,
            stride_ms,
            rule_view,
            jev_view,
        )
        # POV inputs were captured above, before _advance(rule).
        rows.append(row)
        _advance(rule_mem, rule_logged)
        if jev_call is not None:
            _advance(jev_mem, jev_out[-1])
        if error:
            break
    return rows, rule_out, jev_out, error


def _row(
    tick: int,
    tree_a: dict[str, Any],
    fingerprint: str,
    equal: bool,
    rule_mem: _ArmMemory,
    jev_mem: _ArmMemory,
    rule_decision: Decision,
    jev_call: ArmCall | None,
    rule_ms: float,
    stride_ms: float,
    rule_view: dict[str, Any],
    jev_view: dict[str, Any] | None,
) -> TickRow:
    return TickRow(
        tick=tick,
        t_sec_rel=float(tree_a.get("t_sec_rel") or 0.0),
        fingerprint=fingerprint,
        fingerprint_equal=equal,
        rule_pov_in=rule_mem.pov,
        jev_pov_in=jev_mem.pov if jev_call is not None or jev_view is not None else None,
        rule_story_in=_story_id(rule_mem.story),
        jev_story_in=_story_id(jev_mem.story) if jev_view is not None else None,
        rule=_arm_call(rule_decision, rule_ms),
        jev=jev_call,
        stride_ms=stride_ms,
        rule_view=rule_view,
        jev_view=jev_view,
    )


def _arm_state(world: GameState, tree_a: dict[str, Any], arm: _ArmMemory) -> GameState:
    state = world.model_copy(deep=True)
    state.current_pov = arm.pov
    state.story = arm.story.model_copy(deep=True) if arm.story is not None else None
    state.meta["tree_a"] = json.loads(json.dumps(tree_a))
    return state


def _advance(arm: _ArmMemory, decision: Decision) -> None:
    target = decision.target_player_id
    story_meta = decision.meta.get("story") or {}
    if story_meta.get("committed") and story_meta.get("current_story") and story_meta.get("pov"):
        arm.story = Story(
            story_id=str(story_meta["current_story"]),
            started_tick=int(story_meta.get("started_tick") or decision.tick),
            protagonist=str(story_meta["pov"]),
        )
    elif arm.story is None or arm.story.protagonist != target:
        started = arm.story.started_tick if arm.story and arm.story.protagonist == target else decision.tick
        arm.story = Story(story_id=f"cam:{target}", started_tick=started, protagonist=target)
    arm.pov = target


def _timed_decide(engine: Any, state: GameState) -> tuple[Decision, float]:
    t0 = time.perf_counter()
    decision = engine.decide(state)
    return decision, (time.perf_counter() - t0) * 1000.0


def _stamp(
    decision: Decision,
    *,
    fingerprint: str,
    arm_input: dict[str, Any],
    latency_ms: float,
    engine: str,
) -> Decision:
    logged = decision.model_copy(deep=True)
    logged.engine = decision.engine or engine
    logged.meta["world_fingerprint"] = fingerprint
    logged.meta["arm_input"] = arm_input
    logged.meta["latency_ms"] = round(latency_ms, 3)
    logged.meta["shared_guard"] = dict(SHARED_GUARD)
    return logged


def _arm_call(decision: Decision, latency_ms: float) -> ArmCall:
    suggested = decision.meta.get("suggested_action") or {}
    final = decision.meta.get("final_action") or {}
    return ArmCall(
        action=str(final.get("action") or decision.action),
        target=str(final.get("target") or decision.target_player_id),
        suggested_action=str(suggested.get("action") or decision.action),
        suggested_target=str(suggested.get("target") or decision.target_player_id),
        blocked_by=[str(item) for item in (final.get("blocked_by") or [])],
        reason_codes=list(decision.reason_codes),
        latency_ms=latency_ms,
    )


def _candidate_keys(decision: Decision) -> list[tuple[str, str | None]]:
    return [
        (str(item.get("type")), item.get("player_id"))
        for item in (decision.meta.get("generated_candidates") or [])
    ]


def _guard_matches(decision: Decision) -> bool:
    guard = decision.meta.get("switch_guard") or {}
    return (
        guard.get("version") == SHARED_GUARD["version"]
        and int(guard.get("min_dwell_ticks", -1)) == SHARED_GUARD["min_dwell_ticks"]
        and int(guard.get("ping_pong_window_ticks", -1)) == SHARED_GUARD["ping_pong_window_ticks"]
    )


def _fingerprint(view: dict[str, Any], candidate_keys: list[tuple[str, str | None]]) -> str:
    payload = {
        "candidates": candidate_keys,
        "guard": SHARED_GUARD,
        "view": view,
    }
    raw = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _story_id(story: Story | None) -> str | None:
    return None if story is None else story.story_id


def _layer_at(rows: list[TickRow], index: int, timing_window: int) -> str | None:
    row = rows[index]
    if not row.fingerprint_equal:
        return "state"
    if row.jev is None:
        return None
    if row.rule.action == row.jev.action and row.rule.target == row.jev.target:
        return None
    if _held(row):
        return "hold"
    if row.rule.suggested_target == row.jev.suggested_target:
        return "value"
    if _converges(rows, index, timing_window):
        return "timing"
    if row.jev.latency_ms > row.stride_ms:
        return "latency"
    return "candidate"


def _held(row: TickRow) -> bool:
    if row.jev is None:
        return False
    for arm in (row.rule, row.jev):
        codes = set(arm.blocked_by) | set(arm.reason_codes)
        blocked_switch = arm.suggested_action == "SWITCH" and arm.action == "KEEP" and bool(codes & HOLD_CODES)
        story_hold = "STORY_HOLD" in codes and arm.action == "KEEP"
        if blocked_switch or story_hold:
            return True
    return False


def _converges(rows: list[TickRow], index: int, timing_window: int) -> bool:
    current = rows[index]
    if current.jev is None:
        return False
    wanted = {current.rule.target, current.jev.target}
    for nxt in rows[index + 1 : index + 1 + timing_window]:
        if nxt.jev is None:
            continue
        later = {nxt.rule.target, nxt.jev.target}
        if later <= wanted and len(later) == 1:
            return True
    return False


def _trigger_ticks(builder: StateBuilder, start: int, end: int) -> list[int]:
    if builder.events.is_empty() or "tick" not in builder.events.columns:
        return []
    found: list[int] = []
    for row in builder.events.to_dicts():
        kind = str(row.get("type") or row.get("event_name") or "")
        tick = int(row["tick"])
        if kind in TRIGGER_EVENTS and start <= tick <= end:
            found.append(tick)
    return found


def _response_from_spec(spec: dict[str, Any], questions: dict[str, Any], model: str | None) -> Any:
    probabilities = {str(key): float(value) for key, value in (spec.get("probabilities") or {}).items()}
    if not probabilities:
        raise JevEditorialConfigError("Jev answer has no Choice probabilities.")
    choice = max(probabilities, key=lambda name: (probabilities[name], name))
    choices: dict[str, Any] = {}
    scores: dict[str, Any] = {}
    nouls: dict[str, Any] = {}
    for qid, question in questions.items():
        kind = question.get("type")
        if kind == "choice":
            choices[qid] = SimpleNamespace(
                choice=choice,
                confidence=float(spec.get("confidence") or 0.62),
                probabilities=probabilities,
            )
        elif kind == "score":
            pid = qid.split("__", 1)[-1]
            per = spec.get("scores") or {}
            scores[qid] = SimpleNamespace(
                score=float(per.get(pid, spec.get("score", 0.0))),
                confidence=0.8,
                probabilities={},
                legend={},
            )
        elif kind == "noul":
            pid = qid.split("__", 1)[-1]
            per = spec.get("nouls") or {}
            nouls[qid] = SimpleNamespace(noul=float(per.get(pid, spec.get("noul", 0.0))))
    return SimpleNamespace(
        model=model or spec.get("model") or "jev-recorded",
        choices=choices,
        scores=scores,
        nouls=nouls,
    )


def _write_jsonl(path: Path, decisions: list[Decision]) -> None:
    with path.open("w", encoding="utf-8") as handle:
        for decision in decisions:
            handle.write(decision.model_dump_json() + "\n")


def _missing_derived_message(path: Path) -> str:
    return (
        f"ERROR: derived round data not found under {path}\n"
        "Expected ticks.parquet and events.parquet "
        "(for example data/derived/liquid-vs-nrg-m2-mirage/).\n"
        "The Liquid–NRG Mirage .dem is a GitHub Release asset, not a git blob.\n"
        "Download it into data/demos/ (see data/demos/MANIFEST.md), then parse:\n"
        "\n"
        "  curl -L -o data/demos/liquid-vs-nrg-m2-mirage.dem \\\n"
        "    https://github.com/dlxeva/agentob/releases/download/"
        "demo-liquid-nrg-m2-mirage-v0/liquid-vs-nrg-m2-mirage.dem\n"
        "\n"
        "  python -m agentob.parse_demo data/demos/liquid-vs-nrg-m2-mirage.dem \\\n"
        "    -o data/derived/liquid-vs-nrg-m2-mirage --tick-stride 8\n"
        "\n"
        f"  {MOCK_R1_COMMAND}\n"
        "\n"
        "Effect report (needs the key and typesafe-sdk; mock is not that report):\n"
        "\n"
        f"  {LIVE_R1_COMMAND}\n"
    )


if __name__ == "__main__":
    raise SystemExit(main())
