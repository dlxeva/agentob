"""Credibility metrics for Rule vs Jev compare directories.

Agreement, candidate-layer counts, and DEFAULT_KEEP are diagnostics.
They are not quality scores.

Post-plant clutch adherence is scored only from independent global 1vX
facts: alive counts on a causal timeline (``global_clutch_player``), or an
explicit clutch-facts file produced from that timeline. Reason codes and
the most frequent POV are not facts. Missing inputs stay ``unknown``
(never a zero that looks like success). No 1vX window is ``not_applicable``.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# User-facing notes must not claim a live compare succeeded when inputs are missing.
FORBIDDEN_WHEN_INCOMPLETE = (
    "live compare OK",
    "本地实况对照",
    "实况对照成功",
)

_PLACEHOLDER_POVS = {"", "UNKNOWN", "unknown", "None", "none", "null"}


@dataclass
class ClutchWindow:
    """Closed tick interval where one global singleton is the 1 in a 1vX."""

    start_tick: int
    end_tick: int
    singleton_id: str
    ct_alive: int
    t_alive: int

    def contains(self, tick: int) -> bool:
        return self.start_tick <= int(tick) <= self.end_tick

    def as_dict(self) -> dict[str, Any]:
        return {
            "start_tick": self.start_tick,
            "end_tick": self.end_tick,
            "singleton_id": self.singleton_id,
            "ct_alive": self.ct_alive,
            "t_alive": self.t_alive,
        }


@dataclass
class RoundClutchFacts:
    """Independent 1vX facts for one round.

    ``scanned`` is False when no fact source was read. Empty ``windows``
    with ``scanned`` True means the timeline was read and no global 1vX
    occurred. ``points`` maps an observed tick to the singleton id, or
    None when that tick was observed and is not a global 1vX. When
    ``points`` is set it is authoritative for POV checks; windows are the
    merged view of those samples.
    """

    scanned: bool
    windows: list[ClutchWindow] = field(default_factory=list)
    plant_tick: int | None = None
    plant_known: bool = False
    source: str = "missing"
    detail: str = ""
    points: dict[int, str | None] | None = None
    freeze: int | None = None
    end: int | None = None

    def as_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "scanned": self.scanned,
            "plant_tick": self.plant_tick,
            "plant_known": self.plant_known,
            "source": self.source,
            "detail": self.detail,
            "freeze": self.freeze,
            "end": self.end,
            "windows": [window.as_dict() for window in self.windows],
        }
        if self.points is not None:
            payload["points"] = {str(tick): singleton for tick, singleton in sorted(self.points.items())}
        return payload


def windows_from_samples(
    samples: list[tuple[int, str | None, int, int]],
) -> list[ClutchWindow]:
    """Merge consecutive samples that share one singleton.

    Each sample is ``(tick, singleton_or_None, ct_alive, t_alive)``.
    A None singleton closes the current window.
    """
    windows: list[ClutchWindow] = []
    current: ClutchWindow | None = None
    for tick, singleton, ct_alive, t_alive in sorted(samples, key=lambda item: item[0]):
        if not singleton:
            if current is not None:
                windows.append(current)
                current = None
            continue
        if current is not None and current.singleton_id == singleton:
            current = ClutchWindow(
                start_tick=current.start_tick,
                end_tick=int(tick),
                singleton_id=singleton,
                ct_alive=int(ct_alive),
                t_alive=int(t_alive),
            )
        else:
            if current is not None:
                windows.append(current)
            current = ClutchWindow(int(tick), int(tick), singleton, int(ct_alive), int(t_alive))
    if current is not None:
        windows.append(current)
    return windows


def unknown_clutch(reason: str) -> dict[str, Any]:
    return {
        "status": "unknown",
        "pov": None,
        "povs": [],
        "keep": None,
        "total": None,
        "windows": [],
        "reason": reason,
    }


def not_applicable_clutch(reason: str, windows: list[ClutchWindow] | None = None) -> dict[str, Any]:
    return {
        "status": "not_applicable",
        "pov": None,
        "povs": [],
        "keep": None,
        "total": None,
        "windows": [window.as_dict() for window in (windows or [])],
        "reason": reason,
    }


def postplant_clutch_report(
    decisions: list[dict[str, Any]] | None,
    facts: RoundClutchFacts | None,
) -> dict[str, Any]:
    """Score post-plant POV against the global singleton.

    Decisions contribute only as the camera under test. They never identify
    who the singleton is.
    """
    if facts is None or not facts.scanned:
        return unknown_clutch(
            "no independent 1vX facts; reason codes and mode-POV are not used"
        )
    if decisions is None:
        return unknown_clutch("decisions_rule.jsonl missing; clutch POV was not scored as zero")
    if not facts.plant_known:
        return unknown_clutch("plant tick unknown; post-plant clutch cannot be scored")
    if facts.plant_tick is None:
        return not_applicable_clutch("no bomb plant; post-plant clutch is not applicable")

    plant = int(facts.plant_tick)
    post_windows = [window for window in facts.windows if window.end_tick >= plant]
    if facts.points is not None:
        observed_post = {tick: singleton for tick, singleton in facts.points.items() if tick >= plant}
        if not observed_post:
            return unknown_clutch("no post-plant state samples")
        clutch_points = {tick: singleton for tick, singleton in observed_post.items() if singleton}
        if not clutch_points:
            return not_applicable_clutch("no global 1vX after plant", post_windows)
        matched = _match_points(decisions, clutch_points, plant)
        if not matched:
            return unknown_clutch("1vX samples do not overlap decision ticks")
        return _score_matches(matched, post_windows)

    if not post_windows:
        return not_applicable_clutch("no global 1vX window after plant")
    matched = _match_windows(decisions, post_windows, plant)
    if not matched:
        return unknown_clutch("1vX window does not overlap decision ticks")
    return _score_matches(matched, post_windows)


def _match_points(
    decisions: list[dict[str, Any]],
    clutch_points: dict[int, str],
    plant: int,
) -> list[tuple[dict[str, Any], str]]:
    matched: list[tuple[dict[str, Any], str]] = []
    for row in decisions:
        tick = int(row["tick"])
        if tick < plant or tick not in clutch_points:
            continue
        matched.append((row, clutch_points[tick]))
    return matched


def _match_windows(
    decisions: list[dict[str, Any]],
    windows: list[ClutchWindow],
    plant: int,
) -> list[tuple[dict[str, Any], str]]:
    matched: list[tuple[dict[str, Any], str]] = []
    for row in decisions:
        tick = int(row["tick"])
        if tick < plant:
            continue
        hits = [window for window in windows if window.contains(tick)]
        if not hits:
            continue
        matched.append((row, hits[-1].singleton_id))
    return matched


def _score_matches(
    matched: list[tuple[dict[str, Any], str]],
    windows: list[ClutchWindow],
) -> dict[str, Any]:
    keep = sum(1 for row, singleton in matched if row.get("target_player_id") == singleton)
    povs: list[str] = []
    for _, singleton in matched:
        if singleton not in povs:
            povs.append(singleton)
    return {
        "status": "measured",
        "pov": povs[0] if len(povs) == 1 else None,
        "povs": povs,
        "keep": keep,
        "total": len(matched),
        "windows": [window.as_dict() for window in windows],
        "reason": None,
    }


def facts_from_builder(
    builder: Any,
    round_number: int,
    decision_ticks: list[int] | None = None,
) -> RoundClutchFacts:
    """Detect global 1vX windows from causal alive counts.

    The singleton is ``global_clutch_player`` at each sampled tick. Decision
    ticks are sampled too, so the POV check does not interpolate across a
    gap. Plant comes from ``bomb_planted`` inside the round, not from a
    hardcoded table.
    """
    from agentob.candidates import global_clutch_player
    from agentob.r1_compare import round_tick_bounds

    bounds = round_tick_bounds(builder, round_number)
    if bounds is None:
        return RoundClutchFacts(
            scanned=False,
            source="game_state",
            detail="round bounds missing in derived ticks/events",
        )
    freeze, end = bounds
    event_types = _event_types(builder)
    plant_known = bool(event_types)
    plant: int | None = None
    if plant_known:
        plants = [tick for tick in builder._collect_event_ticks("bomb_planted") if freeze <= tick <= end]
        plant = plants[0] if plants else None

    ticks: set[int] = set()
    frame = getattr(builder, "ticks", None)
    if frame is not None and not frame.is_empty() and "tick" in frame.columns:
        scoped = frame
        if "round" in frame.columns:
            import polars as pl

            scoped = frame.filter(pl.col("round") == round_number)
        for raw in scoped["tick"].to_list():
            tick = int(raw)
            if freeze <= tick <= end:
                ticks.add(tick)
    for raw in decision_ticks or []:
        tick = int(raw)
        if freeze <= tick <= end:
            ticks.add(tick)
    if not ticks:
        return RoundClutchFacts(
            scanned=False,
            plant_tick=plant if plant_known else None,
            plant_known=plant_known,
            source="game_state",
            detail="no tick samples inside round bounds",
            freeze=freeze,
            end=end,
        )

    samples: list[tuple[int, str | None, int, int]] = []
    points: dict[int, str | None] = {}
    for tick in sorted(ticks):
        state = builder.at(tick)
        lone = global_clutch_player(state)
        ct_alive, t_alive = state.alive_counts()
        singleton = lone.id if lone is not None else None
        samples.append((tick, singleton, ct_alive, t_alive))
        points[tick] = singleton
    return RoundClutchFacts(
        scanned=True,
        windows=windows_from_samples(samples),
        plant_tick=plant,
        plant_known=plant_known,
        source="game_state",
        detail=(
            "singleton from StateBuilder alive counts via global_clutch_player "
            "(one side exactly 1 alive, the other at least 2)"
        ),
        points=points,
        freeze=freeze,
        end=end,
    )


def _event_types(builder: Any) -> set[str]:
    events = builder.events
    if events is None or events.is_empty():
        return set()
    column = "type" if "type" in events.columns else ("event_name" if "event_name" in events.columns else None)
    if column is None:
        return set()
    return {str(value) for value in events[column].to_list()}


def load_clutch_facts_file(path: Path) -> dict[str, RoundClutchFacts]:
    """Load explicit per-round 1vX facts.

    Top-level object is either ``{"rounds": {"1": {...}}}`` or a single
    round object with ``windows`` / ``points``. A round that omits both
    ``windows`` and ``points`` is not scanned.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} must be a JSON object")
    if "rounds" in data and isinstance(data["rounds"], dict):
        raw_rounds = data["rounds"]
    elif "windows" in data or "points" in data or "scanned" in data:
        raw_rounds = {"1": data}
    else:
        raw_rounds = data
    loaded: dict[str, RoundClutchFacts] = {}
    for key, raw in raw_rounds.items():
        if isinstance(raw, dict):
            loaded[str(key)] = _facts_from_mapping(raw, source=f"explicit:{path.name}")
    return loaded


def _facts_from_mapping(raw: dict[str, Any], *, source: str) -> RoundClutchFacts:
    has_windows = "windows" in raw
    has_points = "points" in raw and raw["points"] is not None
    scanned = bool(raw.get("scanned", has_windows or has_points))
    if scanned and not has_windows and not has_points:
        scanned = False
    windows: list[ClutchWindow] = []
    for item in raw.get("windows") or []:
        singleton = str(item["singleton_id"])
        if singleton in _PLACEHOLDER_POVS:
            raise ValueError("clutch window singleton_id is empty")
        windows.append(
            ClutchWindow(
                start_tick=int(item["start_tick"]),
                end_tick=int(item["end_tick"]),
                singleton_id=singleton,
                ct_alive=int(item.get("ct_alive") or 0),
                t_alive=int(item.get("t_alive") or 0),
            )
        )
    points: dict[int, str | None] | None = None
    if has_points:
        points = {}
        for tick, singleton in raw["points"].items():
            points[int(tick)] = None if singleton is None else str(singleton)
    plant_known = bool(raw.get("plant_known", "plant_tick" in raw))
    detail = str(raw.get("detail") or "explicit clutch-facts file")
    if not scanned:
        detail = str(raw.get("detail") or "clutch facts omitted windows and points")
    return RoundClutchFacts(
        scanned=scanned,
        windows=windows,
        plant_tick=None if raw.get("plant_tick") is None else int(raw["plant_tick"]),
        plant_known=plant_known and scanned,
        source=str(raw.get("source") or source),
        detail=detail,
        points=points,
        freeze=None if raw.get("freeze") is None else int(raw["freeze"]),
        end=None if raw.get("end") is None else int(raw["end"]),
    )


def merge_bounds_plant(facts: RoundClutchFacts, plant: int | None) -> RoundClutchFacts:
    """Use a bounds-file plant tick only when the fact source did not say."""
    if plant is None or facts.plant_known or not facts.scanned:
        return facts
    return RoundClutchFacts(
        scanned=facts.scanned,
        windows=list(facts.windows),
        plant_tick=int(plant),
        plant_known=True,
        source=facts.source,
        detail=(facts.detail + " | plant_tick from bounds json").strip(),
        points=None if facts.points is None else dict(facts.points),
        freeze=facts.freeze,
        end=facts.end,
    )


def load_jsonl(path: Path) -> list[dict[str, Any]] | None:
    """Return rows, or None when the file is absent.

    An empty file is an empty list, not a missing file.
    """
    if not path.is_file():
        return None
    rows: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            rows.append(json.loads(line))
    return rows


def decision_ticks(rows: list[dict[str, Any]] | None) -> list[int]:
    if not rows:
        return []
    return [int(row["tick"]) for row in rows if row.get("tick") is not None]


def parse_agree(compare_md: str | None) -> dict[str, Any]:
    if compare_md is None:
        return {
            "status": "unknown",
            "agree": None,
            "compared": None,
            "agree_rate": None,
            "reason": "compare.md missing",
        }
    match = re.search(r"一致的最终动作: (\d+) / (\d+)", compare_md)
    if not match:
        return {
            "status": "unknown",
            "agree": None,
            "compared": None,
            "agree_rate": None,
            "reason": "agree line missing from compare.md",
        }
    agree = int(match.group(1))
    compared = int(match.group(2))
    return {
        "status": "measured",
        "agree": agree,
        "compared": compared,
        "agree_rate": (agree / compared) if compared else None,
        "reason": None,
    }


def parse_layers(compare_md: str | None) -> dict[str, Any]:
    names = ("state", "candidate", "value", "timing", "hold", "latency")
    if compare_md is None:
        return {"status": "unknown", "counts": None, "reason": "compare.md missing"}
    counts: dict[str, int] = {}
    missing: list[str] = []
    for name in names:
        match = re.search(rf"\| {name} \| .*? \| (\d+) \|", compare_md)
        if match:
            counts[name] = int(match.group(1))
        else:
            missing.append(name)
    if missing:
        return {
            "status": "unknown",
            "counts": None,
            "reason": "layer rows missing: " + ",".join(missing),
        }
    return {"status": "measured", "counts": counts, "reason": None}


def parse_jev_status(compare_md: str | None) -> str | None:
    if not compare_md:
        return None
    match = re.search(r"- jev: \*\*(.*?)\*\*", compare_md)
    return match.group(1) if match else None


def default_keep_rate(rows: list[dict[str, Any]] | None, *, reason: str | None = None) -> dict[str, Any]:
    if rows is None:
        return {"status": "unknown", "n": None, "d": None, "reason": reason or "decisions missing"}
    if not rows:
        return {
            "status": "not_applicable",
            "n": None,
            "d": None,
            "reason": reason or "no decisions in this slice",
        }
    kept = sum(1 for row in rows if "DEFAULT_KEEP" in (row.get("reason_codes") or []))
    return {"status": "measured", "n": kept, "d": len(rows), "reason": None}


def _is_real_pov(player_id: Any, probability: Any = 1) -> bool:
    if player_id is None or str(player_id) in _PLACEHOLDER_POVS:
        return False
    try:
        return float(probability) > 0
    except (TypeError, ValueError):
        return False


def choice_options(decision: dict[str, Any]) -> tuple[list[str] | None, str]:
    """Real Choice POV options, or (None, source) when the log lacks them."""
    meta = decision.get("meta") or {}
    distributions = meta.get("model_distributions") or {}
    probabilities = distributions.get("probabilities")
    if isinstance(probabilities, dict) and probabilities:
        options = [str(pid) for pid, prob in probabilities.items() if _is_real_pov(pid, prob)]
        return options, "model_distributions.probabilities"
    events = decision.get("candidate_events") or []
    from_events = [
        str(event.get("player_id"))
        for event in events
        if isinstance(event, dict)
        and event.get("type") == "jev_choice"
        and _is_real_pov(event.get("player_id"), event.get("score", 1))
    ]
    if from_events:
        return from_events, "candidate_events.jev_choice"
    return None, "missing"


def raw_jev_pov(decision: dict[str, Any]) -> tuple[str | None, str]:
    """Model Choice before guards, else suggested_action with a limited source tag."""
    meta = decision.get("meta") or {}
    distributions = meta.get("model_distributions") or {}
    choice = distributions.get("choice")
    if _is_real_pov(choice):
        return str(choice), "model_distributions.choice"
    suggested = (meta.get("suggested_action") or {}).get("target")
    if _is_real_pov(suggested):
        return str(suggested), "suggested_action.target"
    return None, "missing"


def raw_rule_pov(decision: dict[str, Any]) -> str | None:
    target = ((decision.get("meta") or {}).get("suggested_action") or {}).get("target")
    if _is_real_pov(target):
        return str(target)
    return None


def jev_contribution_ledger(
    rule_rows: list[dict[str, Any]] | None,
    jev_rows: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Count multi-option Choice ticks, pre-guard POV gaps, and final POV gaps.

    Empty or missing Jev logs stay unknown. They are not a zero contribution.
    """
    empty = {
        "status": "unknown",
        "ticks_paired": None,
        "choice_options_known": None,
        "choice_multi_option": None,
        "raw_comparable": None,
        "raw_pov_differ": None,
        "raw_multi_comparable": None,
        "raw_pov_differ_on_multi": None,
        "final_comparable": None,
        "final_pov_differ": None,
        "final_pov_differ_on_multi": None,
        "raw_jev_source": None,
        "limitation": None,
        "reason": None,
    }
    if not jev_rows:
        reason = "decisions_jev.jsonl missing or empty; ledger is not zero"
        if jev_rows is None:
            reason = "decisions_jev.jsonl missing; ledger is not zero"
        elif jev_rows == []:
            reason = "decisions_jev.jsonl empty; Jev did not produce decisions; ledger is not zero"
        empty["reason"] = reason
        empty["limitation"] = reason
        return empty
    if not rule_rows:
        empty["reason"] = "decisions_rule.jsonl missing; cannot compare POV"
        empty["limitation"] = empty["reason"]
        return empty

    by_tick = {int(row["tick"]): row for row in rule_rows if row.get("tick") is not None}
    paired = 0
    options_known = 0
    multi = 0
    raw_comparable = 0
    raw_differ = 0
    raw_multi_comparable = 0
    raw_differ_multi = 0
    final_comparable = 0
    final_differ = 0
    final_differ_multi = 0
    sources: set[str] = set()
    saw_choice_field = False
    saw_suggested_fallback = False

    for jev in jev_rows:
        if jev.get("tick") is None:
            continue
        rule = by_tick.get(int(jev["tick"]))
        if rule is None:
            continue
        paired += 1
        options, option_source = choice_options(jev)
        is_multi = False
        if options is not None:
            options_known += 1
            is_multi = len(options) >= 2
            if is_multi:
                multi += 1
            if option_source == "model_distributions.probabilities":
                saw_choice_field = True
        raw_j, raw_source = raw_jev_pov(jev)
        raw_r = raw_rule_pov(rule)
        if raw_source == "model_distributions.choice":
            saw_choice_field = True
        elif raw_source == "suggested_action.target":
            saw_suggested_fallback = True
        sources.add(raw_source)
        if raw_j is not None and raw_r is not None:
            raw_comparable += 1
            differs = raw_j != raw_r
            if differs:
                raw_differ += 1
            if is_multi:
                raw_multi_comparable += 1
                if differs:
                    raw_differ_multi += 1
        final_j = jev.get("target_player_id")
        final_r = rule.get("target_player_id")
        if _is_real_pov(final_j) and _is_real_pov(final_r):
            final_comparable += 1
            differs = str(final_j) != str(final_r)
            if differs:
                final_differ += 1
            if is_multi:
                if differs:
                    final_differ_multi += 1

    limitation = None
    if saw_suggested_fallback and not saw_choice_field:
        limitation = (
            "TODO: meta.model_distributions.choice was not logged. "
            "raw comparison used suggested_action.target, which is after editorial "
            "priority and before switch guards, not the raw Choice."
        )
    elif saw_suggested_fallback and saw_choice_field:
        limitation = (
            "Some ticks lack meta.model_distributions.choice; those used "
            "suggested_action.target (post-editorial, pre-switch-guard)."
        )
    elif options_known == 0:
        limitation = (
            "TODO: Choice probabilities are not in the jsonl, so multi-option "
            "ticks cannot be counted. final POV differ still uses target_player_id."
        )

    if not sources or sources == {"missing"}:
        raw_source = "missing"
    elif len(sources - {"missing"}) == 1:
        raw_source = next(iter(sources - {"missing"}))
    else:
        raw_source = "mixed"

    status = "measured"
    if options_known == 0 or (raw_comparable == 0 and final_comparable == 0):
        status = "partial" if final_comparable or raw_comparable else "unknown"

    return {
        "status": status,
        "ticks_paired": paired,
        "choice_options_known": options_known,
        "choice_multi_option": multi if options_known else None,
        "raw_comparable": raw_comparable,
        "raw_pov_differ": raw_differ if raw_comparable else None,
        "raw_multi_comparable": raw_multi_comparable if options_known else None,
        "raw_pov_differ_on_multi": raw_differ_multi if raw_multi_comparable else None,
        "final_comparable": final_comparable,
        "final_pov_differ": final_differ if final_comparable else None,
        "final_pov_differ_on_multi": final_differ_multi if options_known and final_comparable else None,
        "raw_jev_source": raw_source,
        "limitation": limitation,
        "reason": None,
    }


def summarize_dir(
    out_dir: Path,
    *,
    freeze: int | None,
    end: int | None,
    facts: RoundClutchFacts | None,
) -> dict[str, Any]:
    """Summarize one compare directory. Missing artifacts are errors, not zeros."""
    compare_path = out_dir / "compare.md"
    rule_path = out_dir / "decisions_rule.jsonl"
    jev_path = out_dir / "decisions_jev.jsonl"
    if not out_dir.is_dir():
        return _error_row(
            out_dir,
            freeze=freeze,
            end=end,
            facts=facts,
            error=f"compare directory missing: {out_dir}",
        )
    if not compare_path.is_file() and not rule_path.is_file() and not jev_path.is_file():
        return _error_row(
            out_dir,
            freeze=freeze,
            end=end,
            facts=facts,
            error=f"no compare.md or decision logs in {out_dir}",
        )

    compare_md = compare_path.read_text(encoding="utf-8") if compare_path.is_file() else None
    rule = load_jsonl(rule_path)
    jev = load_jsonl(jev_path)
    agree = parse_agree(compare_md)
    layers = parse_layers(compare_md)
    plant_tick = facts.plant_tick if facts is not None and facts.plant_known else None
    plant_known = bool(facts is not None and facts.plant_known)

    if rule is None:
        pre_keep = default_keep_rate(None, reason="decisions_rule.jsonl missing")
        all_keep = default_keep_rate(None, reason="decisions_rule.jsonl missing")
    elif not plant_known:
        pre_keep = default_keep_rate(None, reason="plant tick unknown; pre-plant slice is unknown")
        all_keep = default_keep_rate(rule)
    elif plant_tick is None:
        pre_keep = default_keep_rate(rule, reason="no bomb plant; whole round is pre-plant")
        all_keep = default_keep_rate(rule)
    else:
        pre = [row for row in rule if int(row["tick"]) < plant_tick]
        pre_keep = default_keep_rate(pre, reason="no decisions before plant")
        all_keep = default_keep_rate(rule)

    clutch = postplant_clutch_report(rule, facts)
    ledger = jev_contribution_ledger(rule, jev)
    resolved_freeze = freeze if freeze is not None else (facts.freeze if facts else None)
    resolved_end = end if end is not None else (facts.end if facts else None)
    return {
        "dir": str(out_dir),
        "missing": False,
        "error": None,
        "agree": agree["agree"],
        "compared": agree["compared"],
        "agree_rate": agree["agree_rate"],
        "agree_status": agree["status"],
        "agree_reason": agree["reason"],
        "layers": layers["counts"],
        "layers_status": layers["status"],
        "layers_reason": layers["reason"],
        "rule_rows": None if rule is None else len(rule),
        "jev_rows": None if jev is None else len(jev),
        "freeze": resolved_freeze,
        "end": resolved_end,
        "plant_tick": plant_tick,
        "plant_known": plant_known,
        "default_keep_preplant": pre_keep,
        "default_keep_all": all_keep,
        "postplant_clutch": clutch,
        "clutch_source": None if facts is None else facts.source,
        "jev_ledger": ledger,
        "jev_status": parse_jev_status(compare_md),
    }


def _error_row(
    out_dir: Path,
    *,
    freeze: int | None,
    end: int | None,
    facts: RoundClutchFacts | None,
    error: str,
) -> dict[str, Any]:
    return {
        "dir": str(out_dir),
        "missing": True,
        "error": error,
        "agree": None,
        "compared": None,
        "agree_rate": None,
        "agree_status": "error",
        "agree_reason": error,
        "layers": None,
        "layers_status": "error",
        "layers_reason": error,
        "rule_rows": None,
        "jev_rows": None,
        "freeze": freeze if freeze is not None else (facts.freeze if facts else None),
        "end": end if end is not None else (facts.end if facts else None),
        "plant_tick": facts.plant_tick if facts is not None and facts.plant_known else None,
        "plant_known": bool(facts is not None and facts.plant_known),
        "default_keep_preplant": default_keep_rate(None, reason=error),
        "default_keep_all": default_keep_rate(None, reason=error),
        "postplant_clutch": unknown_clutch(error),
        "clutch_source": None if facts is None else facts.source,
        "jev_ledger": jev_contribution_ledger(None, None),
        "jev_status": None,
    }


def format_clutch(clutch: dict[str, Any]) -> str:
    status = clutch.get("status")
    if status == "not_applicable":
        return "N/A"
    if status == "measured":
        povs = clutch.get("povs") or []
        label = clutch.get("pov") or (",".join(povs) if povs else "?")
        return f"{label} {clutch['keep']}/{clutch['total']}"
    if status == "error":
        return "error"
    return "unknown"


def format_rate(rate: dict[str, Any] | None) -> str:
    if not rate or rate.get("status") in {None, "unknown", "error"}:
        return "unknown"
    if rate.get("status") == "not_applicable":
        return "N/A"
    return f"{rate['n']}/{rate['d']}"


def format_agree(row: dict[str, Any]) -> str:
    if row.get("agree_status") != "measured":
        return "error" if row.get("agree_status") == "error" else "unknown"
    agree = row.get("agree")
    compared = row.get("compared")
    rate = row.get("agree_rate")
    if compared:
        return f"{agree}/{compared} ({rate:.0%})"
    return f"{agree}/{compared}"


def format_layer(row: dict[str, Any], name: str) -> str:
    if row.get("layers_status") != "measured" or not row.get("layers"):
        return "unknown"
    return str(row["layers"][name])


def format_ledger_cell(ledger: dict[str, Any], key: str, denom_key: str | None = None) -> str:
    if ledger.get("status") == "unknown" or ledger.get(key) is None:
        return "unknown"
    value = ledger[key]
    if denom_key and ledger.get(denom_key) is not None:
        return f"{value}/{ledger[denom_key]}"
    return str(value)


def render_notes(rows: list[dict[str, Any]]) -> str:
    """Chinese rollup. Incomplete rounds are errors, not a live-compare success."""
    lines = [
        "# Rule vs Jev 对照汇总",
        "",
        "由 `scripts/summarize_round_compares.py` 生成。",
        "一致率、candidate 计数、DEFAULT_KEEP 只是诊断，不是质量分。",
        "post-plant clutch 只对照独立的全局 1vX 事实（存活人数里的单人方）。",
        "不用 reason code，也不用下包后出现最多的 POV。",
        "compare 目录或日志缺失时，指标为 unknown / error，不记成 0，也不表示实况对照已经成功。",
        "",
        "## 回合边界",
        "",
        "| 回合 | freeze | end | plant | 决策 tick | 状态 |",
        "| ---: | ---: | ---: | ---: | ---: | --- |",
    ]
    for row in rows:
        plant = _format_plant(row)
        decision_n = "—" if row.get("rule_rows") is None else str(row["rule_rows"])
        status = "error" if row.get("error") else "ok"
        lines.append(
            f"| R{row['round']} | {_cell(row.get('freeze'))} | {_cell(row.get('end'))} | "
            f"{plant} | {decision_n} | {status} |"
        )

    lines.extend(
        [
            "",
            "## 指标表（诊断）",
            "",
            "| 回合 | 一致率 | state | candidate | value | hold | timing | latency | "
            "pre-plant DEFAULT_KEEP | post-plant clutch | jev |",
            "| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |",
        ]
    )
    for row in rows:
        if row.get("error") and row.get("layers_status") != "measured":
            lines.append(
                f"| R{row['round']} | error | — | — | — | — | — | — | unknown | unknown | "
                f"missing |"
            )
            continue
        jev = row.get("jev_status") or "unknown"
        lines.append(
            f"| R{row['round']} | {format_agree(row)} | {format_layer(row, 'state')} | "
            f"{format_layer(row, 'candidate')} | {format_layer(row, 'value')} | "
            f"{format_layer(row, 'hold')} | {format_layer(row, 'timing')} | "
            f"{format_layer(row, 'latency')} | {format_rate(row.get('default_keep_preplant'))} | "
            f"{format_clutch(row['postplant_clutch'])} | {jev} |"
        )

    lines.extend(
        [
            "",
            "## 失败模式 / 主题（仅已测到的分歧层）",
            "",
        ]
    )
    measured = [row for row in rows if row.get("layers_status") == "measured" and row.get("layers")]
    if not measured:
        lines.append("没有可用的 compare.md 分歧层计数。不把缺失记成 0。")
    else:
        candidate = sum(row["layers"]["candidate"] for row in measured)
        value = sum(row["layers"]["value"] for row in measured)
        hold = sum(row["layers"]["hold"] for row in measured)
        lines.append(
            f"已读取 {len(measured)} 个回合的 compare.md。"
            f"candidate 合计 {candidate}，value 合计 {value}，hold 合计 {hold}。"
            "这些计数只说明 Rule 与 Jev 在哪一层分叉，不是导播质量。"
        )

    lines.extend(
        [
            "",
            "## Jev 贡献账本",
            "",
            "在能从 jsonl 读到的字段上计数：",
            "",
            "- 多选项 Choice：`meta.model_distributions.probabilities` 里至少两个真实 POV（概率 > 0，不含 UNKNOWN）。",
            "- raw POV 不同：Jev 的 `meta.model_distributions.choice`（守卫前的模型选择）"
            "对比 Rule 的 `meta.suggested_action.target`（守卫前）。分母是两边都写了守卫前 POV 的 tick。",
            "- raw ≠ 且多选项：上面的 raw 差，再限制在有至少两个真实 Choice 选项的 tick。",
            "- 最终 POV 不同：两边的 `target_player_id`。",
            "",
            "日志没有 Choice 字段时不把 raw 差记成 0，说明写在该行。",
            "",
            "| 回合 | 多选项 Choice | raw POV 不同 | raw ≠ 且多选项 | 最终 POV 不同 | 说明 |",
            "| ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    for row in rows:
        ledger = row.get("jev_ledger") or {}
        note = ledger.get("limitation") or ledger.get("reason") or "—"
        lines.append(
            f"| R{row['round']} | {format_ledger_cell(ledger, 'choice_multi_option', 'choice_options_known')} | "
            f"{format_ledger_cell(ledger, 'raw_pov_differ', 'raw_comparable')} | "
            f"{format_ledger_cell(ledger, 'raw_pov_differ_on_multi', 'raw_multi_comparable')} | "
            f"{format_ledger_cell(ledger, 'final_pov_differ', 'final_comparable')} | {note} |"
        )

    lines.extend(["", "## 错误与缺口", ""])
    problems = [row for row in rows if row.get("error") or row["postplant_clutch"].get("status") == "unknown"]
    if not problems:
        lines.append("没有缺失的 compare 目录。clutch 要么已测量，要么是 N/A（没有下包或没有全局 1vX）。")
    for row in rows:
        if row.get("error"):
            lines.append(f"- R{row['round']}: error — {row['error']}")
        elif row["postplant_clutch"].get("status") == "unknown":
            lines.append(
                f"- R{row['round']}: post-plant clutch unknown — {row['postplant_clutch'].get('reason')}"
            )
    lines.extend(
        [
            "",
            "## 事实从哪来",
            "",
            "全局 1vX 与 `global_clutch_player` 同一条定义：一方恰好 1 人存活，另一方至少 2 人。",
            "单人方是那一个存活的人。局部人数优势不是全局 clutch。",
            "",
            "优先读 `--derived` 下的 `ticks.parquet` 与 `events.parquet`，用 `StateBuilder.at` 的存活人数。",
            "没有 parquet 时读 `--clutch-facts`（或该回合目录里的 `clutch_facts.json`）。",
            "两套都没有则 clutch 为 unknown。",
            "",
            "在本机 derived 上再生事实文件（不要提交 demo、parquet 或大 dump）：",
            "",
            "```bash",
            "python scripts/summarize_round_compares.py \\",
            "  --derived data/derived/liquid-vs-nrg-m2-mirage \\",
            "  --rounds 1-6 --suffix compare-v2 \\",
            "  --emit-clutch-facts data/derived/liquid-vs-nrg-m2-mirage/clutch_facts.json \\",
            "  -o data/derived/liquid-vs-nrg-m2-mirage/NOTES-r1-r6.md",
            "```",
            "",
            "CI 或没有 demo 时，把上面写出的 `clutch_facts.json` 传给 `--clutch-facts`。",
            "文件里 `windows: []` 且 `plant_known: true` 表示扫过时间线、没有 1vX（N/A），不是未知。",
            "口径说明见 `docs/eval-metrics-v0.md`。",
            "",
        ]
    )
    return "\n".join(lines)


def _format_plant(row: dict[str, Any]) -> str:
    if not row.get("plant_known"):
        return "unknown"
    if row.get("plant_tick") is None:
        return "none"
    return str(row["plant_tick"])


def _cell(value: Any) -> str:
    return "—" if value is None else str(value)


def clutch_facts_document(facts_by_round: dict[str, RoundClutchFacts]) -> dict[str, Any]:
    return {
        "version": 1,
        "definition": (
            "global 1vX: one side has exactly one alive player and the other has at least two. "
            "The singleton is that player. Not derived from reason codes or the most frequent POV."
        ),
        "rounds": {key: facts.as_dict() for key, facts in facts_by_round.items()},
    }


def parse_rounds(raw: str) -> list[int]:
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
    return rounds


def resolve_round_facts(
    *,
    round_number: int,
    out_dir: Path,
    builder: Any | None,
    explicit: dict[str, RoundClutchFacts],
    bounds_plant: int | None,
) -> RoundClutchFacts | None:
    """Parquet game state wins. Otherwise an explicit clutch-facts file."""
    facts: RoundClutchFacts | None = None
    if builder is not None:
        rule_rows = load_jsonl(out_dir / "decisions_rule.jsonl")
        facts = facts_from_builder(builder, round_number, decision_ticks(rule_rows))
    if facts is None or not facts.scanned:
        facts = explicit.get(str(round_number)) or explicit.get(str(int(round_number))) or facts
        if (facts is None or not facts.scanned) and (out_dir / "clutch_facts.json").is_file():
            local = load_clutch_facts_file(out_dir / "clutch_facts.json")
            facts = (
                local.get(str(round_number))
                or local.get("1")
                or next(iter(local.values()), facts)
            )
    if facts is None:
        return None
    return merge_bounds_plant(facts, bounds_plant)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Summarize Rule vs Jev compare dirs. "
            "Clutch POV uses independent 1vX facts only."
        )
    )
    parser.add_argument("--derived", type=Path, required=True)
    parser.add_argument("--rounds", default="1-6")
    parser.add_argument("--suffix", default="compare-v2")
    parser.add_argument("--bounds-json", type=Path, default=None)
    parser.add_argument(
        "--clutch-facts",
        type=Path,
        default=None,
        help="Explicit 1vX facts JSON. Used when ticks/events parquet is absent.",
    )
    parser.add_argument("--ticks", type=Path, default=None)
    parser.add_argument("--events", type=Path, default=None)
    parser.add_argument("-o", "--notes", type=Path, required=True)
    parser.add_argument(
        "--emit-clutch-facts",
        type=Path,
        default=None,
        help="Write the resolved clutch-facts JSON (small; not a demo dump).",
    )
    args = parser.parse_args(argv)

    try:
        rounds = parse_rounds(args.rounds)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    bounds: dict[str, Any] = {}
    if args.bounds_json is not None:
        if not args.bounds_json.is_file():
            print(f"ERROR: bounds json not found: {args.bounds_json}", file=sys.stderr)
            return 2
        bounds = json.loads(args.bounds_json.read_text(encoding="utf-8"))

    explicit: dict[str, RoundClutchFacts] = {}
    if args.clutch_facts is not None:
        if not args.clutch_facts.is_file():
            print(f"ERROR: clutch facts not found: {args.clutch_facts}", file=sys.stderr)
            return 2
        try:
            explicit = load_clutch_facts_file(args.clutch_facts)
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2

    ticks_path = args.ticks or (args.derived / "ticks.parquet")
    events_path = args.events or (args.derived / "events.parquet")
    builder = None
    if ticks_path.is_file() and events_path.is_file():
        from agentob.state_builder import StateBuilder

        builder = StateBuilder.from_parquet(ticks_path, events_path)
    elif ticks_path.is_file() or events_path.is_file():
        print(
            f"ERROR: need both ticks and events parquet, got ticks={ticks_path.is_file()} events={events_path.is_file()}",
            file=sys.stderr,
        )
        return 2

    rows: list[dict[str, Any]] = []
    used: dict[str, RoundClutchFacts] = {}
    errors = 0
    for round_number in rounds:
        out_dir = args.derived / f"r{round_number}-{args.suffix}"
        bound = bounds.get(str(round_number)) or bounds.get(round_number) or {}
        if not isinstance(bound, dict):
            bound = {}
        try:
            facts = resolve_round_facts(
                round_number=round_number,
                out_dir=out_dir,
                builder=builder,
                explicit=explicit,
                bounds_plant=None if bound.get("plant") is None else int(bound["plant"]),
            )
        except (OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
            print(f"ERROR R{round_number}: {exc}", file=sys.stderr)
            facts = None
            errors += 1
        if facts is not None:
            if bound.get("freeze") is not None and facts.freeze is None:
                facts.freeze = int(bound["freeze"])
            if bound.get("end") is not None and facts.end is None:
                facts.end = int(bound["end"])
            used[str(round_number)] = facts
        row = summarize_dir(
            out_dir,
            freeze=None if bound.get("freeze") is None else int(bound["freeze"]),
            end=None if bound.get("end") is None else int(bound["end"]),
            facts=facts,
        )
        row["round"] = round_number
        if row.get("error"):
            errors += 1
        rows.append(row)

    notes = render_notes(rows)
    args.notes.parent.mkdir(parents=True, exist_ok=True)
    args.notes.write_text(notes, encoding="utf-8")
    print(f"Wrote {args.notes}")
    metrics_path = args.notes.with_name("metrics.json")
    metrics_path.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    print(f"Wrote {metrics_path}")
    if args.emit_clutch_facts is not None:
        args.emit_clutch_facts.parent.mkdir(parents=True, exist_ok=True)
        payload = clutch_facts_document(used)
        args.emit_clutch_facts.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        print(f"Wrote {args.emit_clutch_facts}")
    if errors:
        print(f"ERROR: {errors} round(s) missing compare artifacts or facts input", file=sys.stderr)
        return 2
    return 0
