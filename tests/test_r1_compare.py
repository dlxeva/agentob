"""Identical-input Round-1 compare. No API key and no network."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentob.r1_compare import (
    LIVE_R1_COMMAND,
    ArmCall,
    TickRow,
    classify_layers,
    main,
    parse_rounds_arg,
    r1_decision_ticks,
    round_tick_bounds,
    run_r1_compare,
)
from agentob.state_builder import StateBuilder


def test_layers_cover_state_candidate_value_timing_hold_and_latency():
    state = [_row(1, _arm("KEEP", "EliGE"), _arm("KEEP", "EliGE"), equal=False)]
    candidate = [
        _row(1, _arm("SWITCH", "EliGE", "SWITCH", "EliGE"), _arm("SWITCH", "JT", "SWITCH", "JT")),
        _row(2, _arm("KEEP", "EliGE"), _arm("KEEP", "NAF")),
    ]
    value = [
        _row(
            1,
            _arm("SWITCH", "JT", "SWITCH", "JT"),
            _arm("KEEP", "Grim", "SWITCH", "JT", blocked=["JEV_NOUL"]),
        )
    ]
    timing = [
        _row(1, _arm("SWITCH", "JT", "SWITCH", "JT"), _arm("KEEP", "EliGE", "SWITCH", "NAF")),
        _row(2, _arm("KEEP", "JT"), _arm("KEEP", "JT")),
    ]
    hold = [
        _row(
            1,
            _arm("SWITCH", "JT", "SWITCH", "JT"),
            _arm("KEEP", "Grim", "SWITCH", "Grim", blocked=["MIN_DWELL", "SWITCH_COST"]),
        )
    ]
    latency = [
        _row(
            1,
            _arm("SWITCH", "malbsMd", "SWITCH", "malbsMd"),
            _arm("KEEP", "NAF", "SWITCH", "EliGE", latency=5000),
            stride_ms=1000,
        )
    ]
    for rows in (state, candidate, value, timing, hold, latency):
        classify_layers(rows)
    assert [row.layer for row in state] == ["state"]
    assert [row.layer for row in candidate] == ["candidate", "candidate"]
    assert [row.layer for row in value] == ["value"]
    assert [row.layer for row in timing] == ["timing", None]
    assert [row.layer for row in hold] == ["hold"]
    assert [row.layer for row in latency] == ["latency"]


def test_mock_arms_share_world_and_diverge_on_their_own_history(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    builder = mirage_r1_builder()
    ticks = r1_decision_ticks(builder, every_n_ticks=128)
    assert 1640 in ticks and 1700 in ticks and 1768 in ticks
    assert all(tick <= 2920 for tick in ticks)
    assert 4000 not in ticks

    result = run_r1_compare(builder, tmp_path, jev_mode="mock", every_n_ticks=128)
    assert result.exit_code == 0
    assert result.jev_status == "mock"
    assert result.error is None
    assert result.rows
    assert all(row.fingerprint_equal for row in result.rows)
    assert all(row.rule_view == row.jev_view for row in result.rows)
    assert result.rows[0].rule_pov_in is None
    assert result.rows[0].jev_pov_in is None
    assert result.rows[1].rule_pov_in == result.rows[0].rule.target
    assert result.rows[1].jev_pov_in == result.rows[0].jev.target
    # Shared clear P0 (e.g. approaching_contact) may align both arms; histories
    # still stay independent. Divergence is allowed but not required.
    assert {row.layer for row in result.rows} <= {"candidate", "value", "timing", "hold", "latency", None}
    assert "state" not in {row.layer for row in result.rows}
    if result.rows[0].rule.target != result.rows[0].jev.target:
        assert result.rows[1].rule_pov_in != result.rows[1].jev_pov_in
        assert any(row.layer == "candidate" for row in result.rows)
    else:
        assert all(row.rule_view == row.jev_view for row in result.rows)

    for row in result.rows:
        for view in (row.rule_view, row.jev_view):
            assert view is not None
            blob = json.dumps(view)
            assert "FUTURE_MARKER" not in blob
            assert "current_pov" not in view
            assert "story" not in view
            for event in view["recent_events"]:
                assert event["tick"] <= row.tick
        assert row.rule.suggested_action
        assert row.jev is not None
        assert row.rule.action == row.rule.target or row.rule.action in {"KEEP", "SWITCH"}

    rule_lines = (tmp_path / "decisions_rule.jsonl").read_text(encoding="utf-8").splitlines()
    jev_lines = (tmp_path / "decisions_jev.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rule_lines) == len(jev_lines) == len(result.rows)
    for rule_line, jev_line in zip(rule_lines, jev_lines):
        rule = json.loads(rule_line)
        jev = json.loads(jev_line)
        assert rule["meta"]["world_fingerprint"] == jev["meta"]["world_fingerprint"]
        assert rule["meta"]["shared_guard"] == jev["meta"]["shared_guard"]
        assert rule["meta"]["suggested_action"]["action"] in {"KEEP", "SWITCH"}
        assert jev["meta"]["suggested_action"]["target"]
        assert jev["meta"]["final_action"]["action"] == jev["action"]
        assert "TYPESAFE" not in rule_line
    report = (tmp_path / "compare.md").read_text(encoding="utf-8")
    assert "identical world snapshots: **yes**" in report
    assert LIVE_R1_COMMAND in report
    assert "这不是实况效果" in report
    fresh = builder.at(1640)
    assert fresh.current_pov is None
    assert fresh.story is None


def test_recorded_client_and_skip_and_missing_key(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    builder = mirage_r1_builder()
    ticks = r1_decision_ticks(builder, every_n_ticks=128)
    recorded = tmp_path / "recorded.jsonl"
    recorded.write_text(
        "\n".join(
            json.dumps(
                {
                    "tick": tick,
                    "probabilities": {"JT": 0.7, "EliGE": 0.3},
                    "score": 1.5,
                    "noul": 0.7,
                }
            )
            for tick in ticks
        ),
        encoding="utf-8",
    )
    recorded_dir = tmp_path / "recorded"
    result = run_r1_compare(
        builder,
        recorded_dir,
        jev_mode="recorded",
        recorded_path=recorded,
        every_n_ticks=128,
    )
    assert result.exit_code == 0
    assert result.jev_status == "recorded"
    assert all(row.fingerprint_equal for row in result.rows)
    assert all(row.rule_view == row.jev_view for row in result.rows)

    skipped = run_r1_compare(builder, tmp_path / "skip", jev_mode="auto", every_n_ticks=128)
    assert skipped.exit_code == 0
    assert skipped.jev_status == "skipped"
    assert skipped.decisions_jev == []
    assert skipped.decisions_rule
    text = (tmp_path / "skip" / "compare.md").read_text(encoding="utf-8")
    assert "not compared (Jev did not run)" in text
    assert "No network request was made" in text
    assert LIVE_R1_COMMAND in text
    assert (tmp_path / "skip" / "decisions_jev.jsonl").read_text(encoding="utf-8") == ""

    missing = run_r1_compare(builder, tmp_path / "live", jev_mode="live", every_n_ticks=128)
    assert missing.exit_code == 2
    assert missing.jev_status == "live-missing-key"
    assert missing.decisions_rule
    assert missing.decisions_jev == []
    assert LIVE_R1_COMMAND in (tmp_path / "live" / "compare.md").read_text(encoding="utf-8")


def test_cli_missing_derived_and_present_parquet(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    assert main(["--derived", str(tmp_path / "missing")]) == 2
    derived = tmp_path / "liquid-vs-nrg-m2-mirage"
    derived.mkdir()
    builder = mirage_r1_builder()
    builder.ticks.write_parquet(derived / "ticks.parquet")
    builder.events.write_parquet(derived / "events.parquet")
    (derived / "parse_meta.json").write_text(json.dumps({"map_name": "de_mirage"}), encoding="utf-8")
    out = derived / "r1-compare"
    code = main(
        [
            "--derived",
            str(derived),
            "--jev-mode",
            "mock",
            "--every-n-ticks",
            "128",
            "-o",
            str(out),
        ]
    )
    assert code == 0
    assert (out / "decisions_rule.jsonl").is_file()
    assert (out / "decisions_jev.jsonl").is_file()
    assert (out / "compare.md").is_file()
    assert "identical world snapshots: **yes**" in (out / "compare.md").read_text(encoding="utf-8")


def test_round_tick_bounds_and_multi_round_cli_parse(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    assert parse_rounds_arg("1-3", None) == [1, 2, 3]
    assert parse_rounds_arg("1,3,5", None) == [1, 3, 5]
    assert parse_rounds_arg(None, None) == [1]
    assert parse_rounds_arg(None, 4) == [4]

    # Two labelled rounds: freeze/end pair per round column span.
    ticks = []
    for tick in (1100, 1500, 1800):
        ticks.extend(_roster(tick, 0.0, round_number=1))
    for tick in (3200, 3500, 3800):
        ticks.extend(_roster(tick, 0.0, round_number=2))
    events = [
        {"tick": 900, "type": "round_start"},
        {"tick": 1000, "type": "round_freeze_end"},
        {"tick": 1600, "type": "player_death", "player_id": "Sonic"},
        {"tick": 2000, "type": "round_end", "winner": "CT"},
        {"tick": 2100, "type": "round_officially_ended"},
        {"tick": 3000, "type": "round_start"},
        {"tick": 3100, "type": "round_freeze_end"},
        {"tick": 3400, "type": "player_death", "player_id": "JT"},
        {"tick": 3900, "type": "round_end", "winner": "T"},
    ]
    builder = StateBuilder.from_frames(ticks, events, map_name="de_mirage", tick_rate=64.0)
    assert round_tick_bounds(builder, 1) == (1000, 2000)
    assert round_tick_bounds(builder, 2) == (3100, 3900)
    assert round_tick_bounds(builder, 9) is None
    r1 = r1_decision_ticks(builder, every_n_ticks=128, round_number=1)
    r2 = r1_decision_ticks(builder, every_n_ticks=128, round_number=2)
    assert 1600 in r1 and all(1000 <= t <= 2000 for t in r1)
    assert 3400 in r2 and all(3100 <= t <= 3900 for t in r2)
    assert not (set(r1) & set(r2))

    derived = tmp_path / "liquid-vs-nrg-m2-mirage"
    derived.mkdir()
    builder.ticks.write_parquet(derived / "ticks.parquet")
    builder.events.write_parquet(derived / "events.parquet")
    (derived / "parse_meta.json").write_text(
        __import__("json").dumps({"map_name": "de_mirage"}), encoding="utf-8"
    )
    code = main(
        [
            "--derived",
            str(derived),
            "--jev-mode",
            "mock",
            "--every-n-ticks",
            "128",
            "--rounds",
            "1-2",
            "--out-root",
            str(derived),
            "--out-suffix",
            "compare-v2",
        ]
    )
    assert code == 0
    assert (derived / "r1-compare-v2" / "compare.md").is_file()
    assert (derived / "r2-compare-v2" / "compare.md").is_file()
    assert "Round-2 Rule vs Jev" in (derived / "r2-compare-v2" / "compare.md").read_text(
        encoding="utf-8"
    )



def mirage_r1_builder() -> StateBuilder:
    """Tiny Mirage round 1. A death and a marker exist only after the round ends."""
    ticks = []
    for tick, nudge in ((1640, 0.0), (1768, 30.0)):
        ticks.extend(_roster(tick, nudge, sonic_alive=tick < 1700))
    ticks.extend(_roster(4000, 0.0, sonic_alive=False, eli_alive=False, round_number=2))
    events = [
        {"tick": 900, "type": "round_start"},
        {"tick": 1000, "type": "round_freeze_end"},
        {"tick": 1700, "type": "player_death", "player_id": "Sonic"},
        {"tick": 2920, "type": "round_end", "winner": "CT"},
        {"tick": 3000, "type": "round_start"},
        {"tick": 4000, "type": "FUTURE_MARKER", "player_id": "EliGE"},
        {"tick": 4000, "type": "player_death", "player_id": "EliGE"},
    ]
    return StateBuilder.from_frames(ticks, events, map_name="de_mirage", tick_rate=64.0)


def _roster(
    tick: int,
    nudge: float,
    *,
    sonic_alive: bool = True,
    eli_alive: bool = True,
    round_number: int = 1,
) -> list[dict]:
    specs = [
        ("EliGE", "T", 1200.0, -200.0, "glock", eli_alive),
        ("JT", "T", -600.0 + nudge, 50.0, "glock", True),
        ("malbsMd", "T", 80.0, -420.0, "glock", True),
        ("NAF", "T", 40.0, -480.0, "glock", True),
        ("Jorko", "T", 120.0, -360.0, "weapon_c4", True),
        ("Grim", "CT", -1167.0, -763.0, "usp_silencer", True),
        ("hallzerk", "CT", -520.0, 80.0, "usp_silencer", True),
        ("nitr0", "CT", -289.0, -2173.0, "usp_silencer", True),
        ("Sonic", "CT", -1050.0, -2306.0, "usp_silencer", sonic_alive),
        ("jeorge", "CT", -710.0, -2120.0, "usp_silencer", True),
    ]
    rows = []
    for pid, team, x, y, weapon, alive in specs:
        rows.append(
            {
                "tick": tick,
                "round": round_number,
                "player_id": pid,
                "team": team,
                "hp": 100 if alive else 0,
                "alive": alive,
                "x": x,
                "y": y,
                "z": -100.0,
                "weapon": weapon,
                "armor": 100,
            }
        )
    return rows


def _arm(
    action: str,
    target: str,
    suggested_action: str | None = None,
    suggested_target: str | None = None,
    blocked: list[str] | None = None,
    latency: float = 1.0,
) -> ArmCall:
    return ArmCall(
        action=action,
        target=target,
        suggested_action=suggested_action or action,
        suggested_target=suggested_target or target,
        blocked_by=list(blocked or []),
        reason_codes=list(blocked or []),
        latency_ms=latency,
    )


def _row(
    tick: int,
    rule: ArmCall,
    jev: ArmCall | None,
    *,
    equal: bool = True,
    stride_ms: float = 1000.0,
) -> TickRow:
    return TickRow(
        tick=tick,
        t_sec_rel=float(tick),
        fingerprint="x",
        fingerprint_equal=equal,
        rule_pov_in=None,
        jev_pov_in=None,
        rule_story_in=None,
        jev_story_in=None,
        rule=rule,
        jev=jev,
        stride_ms=stride_ms,
    )

