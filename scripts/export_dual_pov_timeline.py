#!/usr/bin/env python3
"""Export a watchable Rule vs Jev dual-POV timeline from a compare directory.

Reads ``decisions_rule.jsonl`` and ``decisions_jev.jsonl``. Writes a shot list
(camera pairing held across consecutive decisions) plus a tick table. Does not
encode video and does not change editorial policy or thresholds.

See ``docs/watchable-dual-pov-v0.md``.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from io import StringIO
from pathlib import Path
from typing import Any, Iterable


class ExportError(Exception):
    """The compare directory cannot be turned into a timeline."""


@dataclass(frozen=True)
class DualRow:
    tick: int
    t_sec: float | None
    rule_pov: str
    rule_action: str
    jev_pov: str
    jev_action: str
    agree: str
    event_ids: str
    events: str
    rule_reasons: str
    jev_reasons: str

    @property
    def clock(self) -> str:
        if self.t_sec is None:
            return ""
        return format_clock(self.t_sec)

    def cells(self) -> list[str]:
        t_sec = "" if self.t_sec is None else f"{self.t_sec:.3f}"
        return [
            str(self.tick),
            t_sec,
            self.clock,
            self.rule_pov,
            self.rule_action,
            self.jev_pov,
            self.jev_action,
            self.agree,
            self.event_ids,
            self.events,
            self.rule_reasons,
            self.jev_reasons,
        ]


@dataclass(frozen=True)
class Shot:
    index: int
    start: DualRow
    end: DualRow
    event_ids: str
    events: str
    rule_reasons: str
    jev_reasons: str

    def cells(self) -> list[str]:
        return [
            str(self.index),
            str(self.start.tick),
            str(self.end.tick),
            self.start.clock,
            self.end.clock,
            self.start.rule_pov,
            self.start.rule_action,
            self.start.jev_pov,
            self.start.jev_action,
            self.start.agree,
            self.event_ids,
            self.events,
            self.rule_reasons,
            self.jev_reasons,
        ]


TICK_FIELDS = (
    "tick",
    "t_sec",
    "clock",
    "rule_pov",
    "rule_action",
    "jev_pov",
    "jev_action",
    "agree",
    "event_ids",
    "events",
    "rule_reasons",
    "jev_reasons",
)

SHOT_FIELDS = (
    "shot",
    "start_tick",
    "end_tick",
    "start_clock",
    "end_clock",
    "rule_pov",
    "rule_action",
    "jev_pov",
    "jev_action",
    "agree",
    "event_ids",
    "events",
    "rule_reasons",
    "jev_reasons",
)


def format_clock(t_sec: float) -> str:
    """``MM:SS.mmm`` from a decision ``t_sec``. Minutes may exceed 59."""
    negative = t_sec < 0
    total = abs(float(t_sec))
    minutes = int(total // 60)
    seconds = total - minutes * 60
    if seconds >= 59.9995:
        minutes += 1
        seconds = 0.0
    text = f"{minutes:02d}:{seconds:06.3f}"
    return f"-{text}" if negative else text


def load_jsonl(path: Path) -> list[dict[str, Any]] | None:
    """Return rows, or None when the file is absent.

    An empty file is an empty list. Blank lines are skipped.
    """
    if not path.is_file():
        return None
    rows: list[dict[str, Any]] = []
    for line_no, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ExportError(f"{path}:{line_no}: invalid JSON ({exc.msg})") from exc
        if not isinstance(item, dict):
            raise ExportError(f"{path}:{line_no}: expected a JSON object")
        rows.append(item)
    return rows


def build_rows(
    rule_rows: list[dict[str, Any]] | None,
    jev_rows: list[dict[str, Any]] | None,
) -> list[DualRow]:
    """Pair decisions by tick. Missing side stays blank and agree is ``n/a``."""
    rule_buckets = _bucket(rule_rows or [])
    jev_buckets = _bucket(jev_rows or [])
    paired: list[DualRow] = []
    for tick in sorted(set(rule_buckets) | set(jev_buckets)):
        rules = rule_buckets.get(tick) or [None]
        jevs = jev_buckets.get(tick) or [None]
        width = max(len(rules), len(jevs))
        for index in range(width):
            rule = rules[index] if index < len(rules) else None
            jev = jevs[index] if index < len(jevs) else None
            paired.append(_pair(tick, rule, jev))
    return paired


def collapse_shots(rows: list[DualRow]) -> list[Shot]:
    """Group consecutive decisions that keep the same cameras and actions."""
    shots: list[Shot] = []
    block: list[DualRow] = []
    for row in rows:
        if block and _shot_key(block[-1]) != _shot_key(row):
            shots.append(_make_shot(len(shots) + 1, block))
            block = []
        block.append(row)
    if block:
        shots.append(_make_shot(len(shots) + 1, block))
    return shots


def render_csv(rows: list[DualRow]) -> str:
    buffer = StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(TICK_FIELDS)
    for row in rows:
        writer.writerow(row.cells())
    return buffer.getvalue()


def render_markdown(
    rows: list[DualRow],
    shots: list[Shot],
    *,
    compare_dir: Path,
    jev_status: str,
    rule_count: int,
    jev_count: int,
) -> str:
    paired = [row for row in rows if row.agree != "n/a"]
    agreed = sum(1 for row in paired if row.agree == "yes")
    lines = [
        "# Dual POV timeline",
        "",
        f"- compare: `{compare_dir.as_posix()}`",
        f"- rule rows: {rule_count}",
        f"- jev rows: {jev_count} ({jev_status})",
        f"- timeline rows: {len(rows)}",
        f"- POV agree: {agreed} / {len(paired)}" if paired else "- POV agree: n/a",
        "",
        "`agree` compares final `target_player_id` (the camera). "
        "KEEP/SWITCH is its own column. "
        "`compare.md` also requires the action to match; this sheet does not.",
        "",
        "Manual replay: walk **Shots** in order. At `start_clock`, picture Rule's POV "
        "and Jev's POV before reading reasons or event ids. "
        "Drop to **Ticks** when a shot needs a closer look. "
        "Steps and the review checklist: `docs/watchable-dual-pov-v0.md`.",
        "",
        "人工回放：按镜头段从上到下看。在 `start_clock` 先说出两边镜头在看谁，再读理由和 event id。"
        "细查再用逐 tick 表。清单见 `docs/watchable-dual-pov-v0.md`。",
        "",
    ]
    if jev_status == "missing":
        lines.extend(
            [
                "Jev log is missing (`decisions_jev.jsonl`). "
                "This sheet is Rule only; dual POV is not reviewable yet.",
                "",
            ]
        )
    elif jev_status == "empty":
        lines.extend(
            [
                "Jev log is empty. Jev produced no decisions "
                "(often `--jev-mode auto` with no API key). "
                "This sheet is Rule only; dual POV is not reviewable yet.",
                "",
            ]
        )
    lines.extend(
        [
            "## Shots",
            "",
            "A shot is a run of decisions with the same Rule POV, Rule action, "
            "Jev POV, and Jev action. `start_tick` / `end_tick` are the first and last "
            "logged decisions in that run. The last shot ends at the last logged decision; "
            "round end is not in the jsonl.",
            "",
            _table(SHOT_FIELDS, (shot.cells() for shot in shots)),
            "",
            "## Ticks",
            "",
            _table(TICK_FIELDS, (row.cells() for row in rows)),
            "",
        ]
    )
    return "\n".join(lines)


def export_compare_dir(
    compare_dir: Path,
    *,
    out: Path | None = None,
    fmt: str = "md",
) -> list[Path]:
    """Read one compare directory and write markdown and/or CSV."""
    if fmt not in {"md", "csv", "both"}:
        raise ExportError(f"unknown format {fmt!r}")
    if not compare_dir.is_dir():
        raise ExportError(f"compare directory missing: {compare_dir}")
    rule_path = compare_dir / "decisions_rule.jsonl"
    jev_path = compare_dir / "decisions_jev.jsonl"
    rule_rows = load_jsonl(rule_path)
    if rule_rows is None:
        raise ExportError(
            f"{rule_path} missing. Regenerate with python -m agentob.r1_compare "
            "(see docs/watchable-dual-pov-v0.md)."
        )
    jev_rows = load_jsonl(jev_path)
    if jev_rows is None:
        jev_status = "missing"
    elif not jev_rows:
        jev_status = "empty"
    else:
        jev_status = "present"
    rows = build_rows(rule_rows, jev_rows)
    shots = collapse_shots(rows)
    written: list[Path] = []
    for kind, path in _output_paths(compare_dir, out, fmt):
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "md":
            text = render_markdown(
                rows,
                shots,
                compare_dir=compare_dir,
                jev_status=jev_status,
                rule_count=len(rule_rows),
                jev_count=0 if jev_rows is None else len(jev_rows),
            )
        else:
            text = render_csv(rows)
        path.write_text(text, encoding="utf-8")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export a Rule vs Jev dual-POV timeline from a compare directory."
    )
    parser.add_argument(
        "--compare-dir",
        type=Path,
        required=True,
        help="Directory with decisions_rule.jsonl and decisions_jev.jsonl",
    )
    parser.add_argument(
        "-o",
        "--out",
        type=Path,
        default=None,
        help="Output file, or a directory. Default: <compare-dir>/dual_pov_timeline.md "
        "(and .csv when --format both).",
    )
    parser.add_argument(
        "--format",
        choices=("md", "csv", "both"),
        default="md",
        help="md (default), csv, or both",
    )
    args = parser.parse_args(argv)
    try:
        paths = export_compare_dir(args.compare_dir, out=args.out, fmt=args.format)
    except ExportError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    for path in paths:
        print(f"Wrote {path}")
    return 0


def _bucket(rows: list[dict[str, Any]]) -> dict[int, list[dict[str, Any]]]:
    buckets: dict[int, list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("tick") is None:
            continue
        tick = int(row["tick"])
        buckets.setdefault(tick, []).append(row)
    return buckets


def _pair(tick: int, rule: dict[str, Any] | None, jev: dict[str, Any] | None) -> DualRow:
    rule_pov = _pov(rule)
    jev_pov = _pov(jev)
    if rule_pov and jev_pov:
        agree = "yes" if rule_pov == jev_pov else "no"
    else:
        agree = "n/a"
    return DualRow(
        tick=tick,
        t_sec=_t_sec(rule, jev),
        rule_pov=rule_pov,
        rule_action=_action(rule),
        jev_pov=jev_pov,
        jev_action=_action(jev),
        agree=agree,
        event_ids=_join(_event_ids(rule) + _event_ids(jev)),
        events=_join(_event_labels(rule) + _event_labels(jev)),
        rule_reasons=_reasons(rule),
        jev_reasons=_reasons(jev),
    )


def _shot_key(row: DualRow) -> tuple[str, str, str, str, str]:
    return (row.rule_pov, row.rule_action, row.jev_pov, row.jev_action, row.agree)


def _make_shot(index: int, block: list[DualRow]) -> Shot:
    return Shot(
        index=index,
        start=block[0],
        end=block[-1],
        event_ids=_join(part for row in block for part in _split(row.event_ids)),
        events=_join(part for row in block for part in _split(row.events)),
        rule_reasons=_join(part for row in block for part in _split_reasons(row.rule_reasons)),
        jev_reasons=_join(part for row in block for part in _split_reasons(row.jev_reasons)),
    )


def _pov(row: dict[str, Any] | None) -> str:
    if not row:
        return ""
    target = row.get("target_player_id")
    if target is None:
        return ""
    return str(target)


def _action(row: dict[str, Any] | None) -> str:
    if not row:
        return ""
    action = row.get("action")
    if action is None:
        return ""
    return str(action)


def _t_sec(rule: dict[str, Any] | None, jev: dict[str, Any] | None) -> float | None:
    for row in (rule, jev):
        if not row or row.get("t_sec") is None:
            continue
        try:
            return float(row["t_sec"])
        except (TypeError, ValueError):
            continue
    return None


def _reasons(row: dict[str, Any] | None) -> str:
    if not row:
        return ""
    codes = row.get("reason_codes") or []
    if isinstance(codes, str):
        return codes
    if not isinstance(codes, list):
        return str(codes)
    return ",".join(str(code) for code in codes if code not in (None, ""))


def _event_ids(row: dict[str, Any] | None) -> list[str]:
    if not row:
        return []
    found: list[str] = []
    raw_ids = row.get("event_ids")
    if isinstance(raw_ids, list):
        found.extend(str(item) for item in raw_ids if item not in (None, ""))
    elif row.get("event_id") not in (None, ""):
        found.append(str(row["event_id"]))
    for event in row.get("candidate_events") or []:
        found.extend(_ids_in_mapping(event))
    meta = row.get("meta") or {}
    if isinstance(meta, dict):
        for cand in meta.get("generated_candidates") or []:
            found.extend(_ids_in_mapping(cand))
            if isinstance(cand, dict):
                found.extend(_ids_in_mapping(cand.get("extra")))
    return found


def _ids_in_mapping(value: Any) -> list[str]:
    if not isinstance(value, dict):
        return []
    found: list[str] = []
    for key in ("event_id", "id"):
        item = value.get(key)
        if item not in (None, ""):
            found.append(str(item))
            break
    return found


def _event_labels(row: dict[str, Any] | None) -> list[str]:
    if not row:
        return []
    labels: list[str] = []
    events = row.get("candidate_events") or []
    if isinstance(events, list):
        for event in events:
            label = _label(event)
            if label:
                labels.append(label)
    return labels


def _label(event: Any) -> str:
    if not isinstance(event, dict):
        return ""
    kind = event.get("type")
    if not kind:
        return ""
    player = event.get("player_id")
    if player in (None, ""):
        return str(kind)
    return f"{kind}:{player}"


def _join(parts: Iterable[str]) -> str:
    seen: set[str] = set()
    ordered: list[str] = []
    for part in parts:
        if not part or part in seen:
            continue
        seen.add(part)
        ordered.append(part)
    return "; ".join(ordered)


def _split(text: str) -> list[str]:
    return [part.strip() for part in text.split(";") if part.strip()]


def _split_reasons(text: str) -> list[str]:
    return [part.strip() for part in text.split(",") if part.strip()]


def _table(headers: tuple[str, ...], body: Iterable[list[str]]) -> str:
    rows = [list(headers)]
    rows.extend(body)
    escaped = [[_md_cell(cell) for cell in row] for row in rows]
    width = len(headers)
    lines = [
        "| " + " | ".join(escaped[0]) + " |",
        "| " + " | ".join("---" for _ in range(width)) + " |",
    ]
    for row in escaped[1:]:
        padded = row + [""] * (width - len(row))
        lines.append("| " + " | ".join(padded[:width]) + " |")
    return "\n".join(lines)


def _md_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ")


def _output_paths(compare_dir: Path, out: Path | None, fmt: str) -> list[tuple[str, Path]]:
    if out is None:
        return _paths_in_dir(compare_dir, fmt)
    if out.exists() and out.is_dir():
        return _paths_in_dir(out, fmt)
    suffix = out.suffix.lower()
    if fmt == "both" and suffix not in {".md", ".csv"}:
        return _paths_in_dir(out, fmt)
    if fmt == "md":
        return [("md", out)]
    if fmt == "csv":
        return [("csv", out)]
    if suffix == ".csv":
        return [("csv", out), ("md", out.with_suffix(".md"))]
    return [("md", out), ("csv", out.with_suffix(".csv"))]


def _paths_in_dir(base: Path, fmt: str) -> list[tuple[str, Path]]:
    md = base / "dual_pov_timeline.md"
    csv_path = base / "dual_pov_timeline.csv"
    if fmt == "md":
        return [("md", md)]
    if fmt == "csv":
        return [("csv", csv_path)]
    return [("md", md), ("csv", csv_path)]


if __name__ == "__main__":
    raise SystemExit(main())
