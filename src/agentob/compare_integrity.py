"""Fail-closed input audit for the public compare-summary CLI.

This checks artifact consistency, not OB quality or whether a live API call
actually occurred. The existing evaluator remains responsible for independent
clutch facts. No engine, threshold, or network client is changed here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

FILES = ("compare.md", "decisions_rule.jsonl", "decisions_jev.jsonl")
MODES = {"live", "mock", "recorded", "skipped", "live-missing-key"}
PLACEHOLDERS = {"", "unknown", "none", "null"}


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-finite JSON constant: {value}")


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _rows(text: str, arm: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    previous = -1
    for line_no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line, parse_constant=_reject_constant, object_pairs_hook=_unique_keys)
            if not isinstance(row, dict):
                raise ValueError("row must be an object")
            tick = row.get("tick")
            if type(tick) is not int or tick < 0:
                raise ValueError("tick must be a non-negative integer")
            if tick <= previous:
                raise ValueError("ticks must be unique and strictly increasing")
            if row.get("action") not in {"KEEP", "SWITCH"}:
                raise ValueError("action must be KEEP or SWITCH")
            target = row.get("target_player_id")
            if not isinstance(target, str) or target.strip().lower() in PLACEHOLDERS:
                raise ValueError("target_player_id must name a real POV")
            if row.get("engine") not in (None, arm):
                raise ValueError("engine does not match its log filename")
            if "t_sec" in row:
                value = row["t_sec"]
                if type(value) not in (int, float) or not math.isfinite(value) or value < 0:
                    raise ValueError("t_sec must be finite and non-negative")
            meta = row.get("meta")
            if meta is not None and not isinstance(meta, dict):
                raise ValueError("meta must be an object")
            final = (meta or {}).get("final_action")
            if final is not None:
                if not isinstance(final, dict):
                    raise ValueError("final_action must be an object")
                for key, expected in (("action", row["action"]), ("target", target)):
                    if key in final and final[key] != expected:
                        raise ValueError("final_action disagrees with the top-level decision")
        except (ValueError, TypeError) as exc:
            # Do not echo the input row: logs might accidentally contain a secret.
            raise ValueError(f"{arm} line {line_no}: {exc}") from exc
        previous = tick
        rows.append(row)
    return rows


def audit_compare_dir(path: Path, *, expected_round: int | None = None) -> dict[str, Any]:
    """Check complete paired logs, producer-declared mode and cached summary."""
    result: dict[str, Any] = {
        "directory": str(path), "round": expected_round, "status": "invalid",
        "declared_mode": None, "mode_verification": "producer_declaration_only",
        "input_sha256": {}, "rule_rows": None, "jev_rows": None,
        "agreement": None, "world_fingerprints_checked": 0,
        "errors": [], "warnings": [],
    }
    errors: list[str] = result["errors"]
    contents: dict[str, str] = {}
    for name in FILES:
        try:
            raw = (path / name).read_bytes()
            result["input_sha256"][name] = hashlib.sha256(raw).hexdigest()
            contents[name] = raw.decode("utf-8")
        except (OSError, UnicodeError) as exc:
            errors.append(f"{name}: unavailable or not UTF-8 ({type(exc).__name__})")
    if errors:
        result["status"] = "incomplete"
        return result

    compare = contents["compare.md"]
    modes = re.findall(r"^- jev: \*\*([^*]+)\*\*", compare, flags=re.MULTILINE)
    if len(modes) != 1 or modes[0] not in MODES:
        errors.append("compare.md must declare exactly one recognized Jev mode")
    else:
        result["declared_mode"] = modes[0]
    if re.search(r"^## 错误\s*$", compare, flags=re.MULTILINE):
        errors.append("compare.md records a failed producer run")
    rounds = re.findall(r"^- round: (\d+)\s*$", compare, flags=re.MULTILINE)
    if not rounds:
        rounds = re.findall(r"^# Round-(\d+) Rule vs Jev\s*$", compare, flags=re.MULTILINE)
    if expected_round is not None:
        if len(rounds) != 1:
            errors.append("compare.md round identity is missing or ambiguous")
        elif int(rounds[0]) != expected_round:
            errors.append("compare.md belongs to a different round")
    try:
        rule = _rows(contents["decisions_rule.jsonl"], "rule")
        jev = _rows(contents["decisions_jev.jsonl"], "jev")
    except ValueError as exc:
        errors.append(str(exc))
        return result
    result.update(rule_rows=len(rule), jev_rows=len(jev))
    if not rule:
        errors.append("Rule log is empty; there is no comparable run")
    skipped = result["declared_mode"] == "skipped"
    if result["declared_mode"] == "live-missing-key":
        errors.append("live-missing-key is an incomplete run, not a live result")
    if skipped and jev:
        errors.append("skipped run contains Jev decisions; possible stale log")
    if not skipped and not jev:
        errors.append("Jev log is empty for a non-skipped run")
    if not skipped and [r["tick"] for r in rule] != [r["tick"] for r in jev]:
        errors.append("Rule/Jev tick sequences differ; refusing intersection-only scoring")

    # Compare the existing producer's final-action definition, not POV-only agreement.
    count = 0
    if not skipped and len(rule) == len(jev) and not errors:
        for r, j in zip(rule, jev):
            rm, jm = r.get("meta") or {}, j.get("meta") or {}
            rf, jf = rm.get("world_fingerprint"), jm.get("world_fingerprint")
            if rf is not None or jf is not None:
                if not isinstance(rf, str) or not rf or rf != jf:
                    errors.append(f"tick {r['tick']}: world fingerprints differ or are incomplete")
                else:
                    result["world_fingerprints_checked"] += 1
            if "shared_guard" in rm or "shared_guard" in jm:
                if rm.get("shared_guard") != jm.get("shared_guard"):
                    errors.append(f"tick {r['tick']}: shared guard metadata differs")
            if "t_sec" in r and "t_sec" in j:
                if not math.isclose(r["t_sec"], j["t_sec"], rel_tol=0, abs_tol=1e-6):
                    errors.append(f"tick {r['tick']}: time coordinates differ")
            count += (r["action"], r["target_player_id"]) == (j["action"], j["target_player_id"])
        if result["world_fingerprints_checked"] < len(rule):
            result["warnings"].append("some world fingerprints are absent; identical world inputs are unverified")
    denominator = 0 if skipped else len(jev)
    reported = re.findall(r"^一致的最终动作: (\d+) / (\d+)\s*$", compare, flags=re.MULTILINE)
    if len(reported) != 1:
        errors.append("compare.md agreement is missing or ambiguous")
    elif not errors and tuple(map(int, reported[0])) != (count, denominator):
        errors.append("compare.md agreement does not match JSONL; possible stale report")
    if not errors:
        result["status"] = "skipped" if skipped else "valid"
        if not skipped:
            result["agreement"] = {"agree": count, "compared": denominator}
    return result


def _rounds(value: str) -> list[int]:
    result: list[int] = []
    for token in value.split(","):
        token = token.strip()
        if not token:
            continue
        if "-" in token:
            low, high = map(int, token.split("-", 1))
            if low < 1 or high < low:
                raise ValueError("rounds must be positive ascending ranges")
            result.extend(range(low, high + 1))
        else:
            number = int(token)
            if number < 1:
                raise ValueError("rounds must be positive")
            result.append(number)
    if not result:
        raise ValueError("empty --rounds")
    if len(set(result)) != len(result):
        raise ValueError("duplicate rounds would double-count the summary")
    return sorted(result)


def _run_summary(argv: list[str]) -> int:
    # Lazy import keeps audit-only checks independent of parquet dependencies.
    from agentob.eval_metrics import main as summarize
    try:
        return summarize(argv)
    except SystemExit as exc:
        return int(exc.code or 0)


def main(argv: list[str] | None = None) -> int:
    """Audit before invoking the existing CLI; --audit-only never scores data."""
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--help" in raw or "-h" in raw:
        print("Input integrity is checked first. Extra option: --audit-only.")
        return _run_summary([arg for arg in raw if arg != "--audit-only"])
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--derived", type=Path, required=True)
    parser.add_argument("--rounds", default="1-6")
    parser.add_argument("--suffix", default="compare-v2")
    parser.add_argument("-o", "--notes", type=Path, required=True)
    parser.add_argument("--audit-only", action="store_true")
    args, _ = parser.parse_known_args(raw)
    try:
        rounds = _rounds(args.rounds)
        if not args.suffix or Path(args.suffix).name != args.suffix:
            raise ValueError("suffix must be one directory-name component")
        checks = [audit_compare_dir(args.derived / f"r{n}-{args.suffix}", expected_round=n) for n in rounds]
        ok = all(check["status"] in {"valid", "skipped"} for check in checks)
        receipt = {
            "schema_version": 1, "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "status": "passed" if ok else "failed", "rounds": checks,
            "scope": "artifact consistency only; no OB quality or API execution verification",
            "summary_exit_code": None,
        }
        path = args.notes.with_name(args.notes.stem + ".input-audit.json")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if not ok:
            for check in checks:
                for message in check["errors"]:
                    print(f"ERROR R{check['round']}: {message}", file=sys.stderr)
            print(f"Summary refused. See {path}. Existing summary files were not updated.", file=sys.stderr)
            return 2
        if args.audit_only:
            print(f"Wrote {path} (input audit only; no quality claim)")
            return 0
        try:
            code = _run_summary([arg for arg in raw if arg != "--audit-only"])
        except (OSError, ValueError, TypeError, KeyError) as exc:
            code = 2
            receipt["summary_error"] = type(exc).__name__
            print(f"ERROR: summary failed ({type(exc).__name__}); see input receipt", file=sys.stderr)
        receipt["summary_exit_code"] = code
        # Detect a concurrent rerun replacing evidence between audit and summary.
        for check in checks:
            after = audit_compare_dir(Path(check["directory"]), expected_round=check["round"])
            if after["input_sha256"] != check["input_sha256"] or after["status"] != check["status"]:
                receipt["status"] = "failed"
                check["errors"].append("input artifacts changed during summary; discard generated summary")
                code = 2
                print("ERROR: input artifacts changed during summary; discard generated summary", file=sys.stderr)
        receipt["command_exit_code"] = code
        if code:
            receipt["status"] = "failed"
        path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"Wrote {path}")
        return code
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
