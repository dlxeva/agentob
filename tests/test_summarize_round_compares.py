"""Eval-ruler tests: clutch facts, missing compares, Jev ledger.

No demo parquet and no network. Mode-POV must not fill a missing clutch.
"""

from __future__ import annotations

import json
from pathlib import Path

from agentob.eval_metrics import (
    FORBIDDEN_WHEN_INCOMPLETE,
    RoundClutchFacts,
    ClutchWindow,
    facts_from_builder,
    format_clutch,
    jev_contribution_ledger,
    load_clutch_facts_file,
    main,
    postplant_clutch_report,
    render_notes,
    summarize_dir,
)
from agentob.state_builder import StateBuilder


def _decision(tick: int, target: str, *codes: str, engine: str = "rule") -> dict:
    meta: dict = {"suggested_action": {"action": "KEEP", "target": target}}
    if engine == "jev":
        meta["model_distributions"] = {
            "choice": target,
            "probabilities": {target: 1.0},
        }
    return {
        "tick": tick,
        "action": "KEEP",
        "target_player_id": target,
        "reason_codes": list(codes),
        "engine": engine,
        "meta": meta,
    }


def _write_jsonl(path: Path, rows: list[dict]) -> None:
    path.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")


def _compare_md(*, agree: tuple[int, int] = (4, 4), jev: str = "mock") -> str:
    counts = {
        "state": 0,
        "candidate": 1,
        "value": 0,
        "timing": 0,
        "hold": 0,
        "latency": 0,
    }
    lines = [
        "# Round-1 Rule vs Jev",
        "",
        f"- jev: **{jev}** — test",
        "",
        "| 层 | 含义 | 次数 |",
        "| --- | --- | ---: |",
    ]
    for name, count in counts.items():
        lines.append(f"| {name} | meaning | {count} |")
    lines.append("")
    lines.append(f"一致的最终动作: {agree[0]} / {agree[1]}")
    lines.append("")
    return "\n".join(lines)


def test_mode_pov_fallback_is_gone(tmp_path: Path):
    """Every post-plant decision sits on Grim, with no clutch codes and no facts."""
    out = tmp_path / "r1-compare-v2"
    out.mkdir()
    rows = [_decision(tick, "Grim") for tick in (100, 200, 300, 400)]
    _write_jsonl(out / "decisions_rule.jsonl", rows)
    (out / "compare.md").write_text(_compare_md(), encoding="utf-8")

    summary = summarize_dir(out, freeze=0, end=500, facts=None)
    clutch = summary["postplant_clutch"]
    assert clutch["status"] == "unknown"
    assert clutch["pov"] is None
    assert clutch["keep"] is None
    assert clutch["total"] is None
    assert "Grim" not in format_clutch(clutch)

    notes = render_notes([{**summary, "round": 1}])
    assert "Grim" not in notes
    for phrase in FORBIDDEN_WHEN_INCOMPLETE:
        assert phrase not in notes
    assert "most_common" not in Path("scripts/summarize_round_compares.py").read_text(encoding="utf-8")
    assert "most_common" not in Path("src/agentob/eval_metrics.py").read_text(encoding="utf-8")


def test_reason_codes_alone_do_not_name_the_singleton(tmp_path: Path):
    out = tmp_path / "r1-compare-v2"
    out.mkdir()
    rows = [_decision(tick, "Grim", "CLUTCH", "GLOBAL_CLUTCH", "FEW_SIDE_PRIORITY") for tick in (100, 200)]
    _write_jsonl(out / "decisions_rule.jsonl", rows)
    summary = summarize_dir(out, freeze=None, end=None, facts=None)
    clutch = summary["postplant_clutch"]
    assert clutch["status"] == "unknown"
    assert clutch["pov"] is None
    assert clutch["keep"] is None


def test_no_1vx_window_is_not_applicable():
    facts = RoundClutchFacts(
        scanned=True,
        windows=[],
        plant_tick=500,
        plant_known=True,
        source="explicit",
    )
    report = postplant_clutch_report([_decision(800, "Grim")], facts)
    assert report["status"] == "not_applicable"
    assert report["keep"] is None
    assert report["total"] is None
    assert format_clutch(report) == "N/A"

    no_plant = RoundClutchFacts(scanned=True, windows=[], plant_tick=None, plant_known=True)
    assert postplant_clutch_report([_decision(10, "Grim")], no_plant)["status"] == "not_applicable"


def test_real_1vx_checks_decision_pov_not_the_mode():
    facts = RoundClutchFacts(
        scanned=True,
        windows=[ClutchWindow(500, 800, "nitr0", 1, 3)],
        plant_tick=400,
        plant_known=True,
        source="explicit",
    )
    decisions = [
        _decision(200, "Grim"),
        _decision(450, "Grim", "CLUTCH"),
        _decision(500, "Grim"),
        _decision(600, "nitr0"),
        _decision(700, "Grim"),
        _decision(900, "Grim"),
    ]
    report = postplant_clutch_report(decisions, facts)
    assert report["status"] == "measured"
    assert report["pov"] == "nitr0"
    assert report["keep"] == 1
    assert report["total"] == 3
    assert format_clutch(report) == "nitr0 1/3"


def test_window_without_overlapping_decisions_is_unknown():
    facts = RoundClutchFacts(
        scanned=True,
        windows=[ClutchWindow(500, 800, "nitr0", 1, 2)],
        plant_tick=400,
        plant_known=True,
    )
    report = postplant_clutch_report([_decision(100, "nitr0")], facts)
    assert report["status"] == "unknown"
    assert report["keep"] is None
    assert report["total"] is None


def test_explicit_points_override_a_popular_pov():
    facts = RoundClutchFacts(
        scanned=True,
        plant_tick=100,
        plant_known=True,
        points={150: None, 200: "nitr0", 250: "nitr0"},
        windows=[ClutchWindow(200, 250, "nitr0", 1, 2)],
    )
    decisions = [
        _decision(150, "Grim"),
        _decision(200, "Grim"),
        _decision(250, "nitr0"),
        _decision(260, "Grim"),
    ]
    report = postplant_clutch_report(decisions, facts)
    assert report["status"] == "measured"
    assert report["pov"] == "nitr0"
    assert (report["keep"], report["total"]) == (1, 2)


def test_missing_compare_dir_is_error_not_zeros(tmp_path: Path):
    notes = tmp_path / "NOTES.md"
    code = main(
        [
            "--derived",
            str(tmp_path / "empty"),
            "--rounds",
            "1-2",
            "--suffix",
            "compare-v2",
            "-o",
            str(notes),
        ]
    )
    assert code == 2
    text = notes.read_text(encoding="utf-8")
    for phrase in FORBIDDEN_WHEN_INCOMPLETE:
        assert phrase not in text
    assert "unknown" in text
    assert "error" in text
    assert "0/0" not in text
    metrics = json.loads(notes.with_name("metrics.json").read_text(encoding="utf-8"))
    assert len(metrics) == 2
    for row in metrics:
        assert row["agree"] is None
        assert row["layers"] is None
        assert row["postplant_clutch"]["keep"] is None
        assert row["postplant_clutch"]["total"] is None
        assert row["postplant_clutch"]["status"] == "unknown"
        assert row["default_keep_preplant"]["n"] is None
        assert row["jev_ledger"]["choice_multi_option"] is None
        assert row["jev_ledger"]["final_pov_differ"] is None


def test_missing_compare_md_does_not_zero_agree_or_layers(tmp_path: Path):
    out = tmp_path / "r1-compare-v2"
    out.mkdir()
    _write_jsonl(out / "decisions_rule.jsonl", [_decision(10, "Grim", "DEFAULT_KEEP")])
    facts = RoundClutchFacts(scanned=True, windows=[], plant_tick=None, plant_known=True, source="explicit")
    summary = summarize_dir(out, freeze=0, end=100, facts=facts)
    assert summary["agree_status"] == "unknown"
    assert summary["agree"] is None
    assert summary["layers_status"] == "unknown"
    assert summary["layers"] is None
    assert summary["postplant_clutch"]["status"] == "not_applicable"
    assert summary["error"] is None


def test_game_state_1vx_ignores_majority_pov(tmp_path: Path):
    ticks = []
    events = [
        {"tick": 50, "type": "round_start"},
        {"tick": 100, "type": "round_freeze_end"},
        {"tick": 400, "type": "bomb_planted", "player_id": "B"},
        {"tick": 1000, "type": "round_end", "winner": "T"},
    ]
    # 200: 2 CT vs 3 T, not a global clutch. 500 and 600: lone CT "B" vs 3 T.
    # 800: 1v1, not a global clutch.
    roster = {
        200: {"A": True, "B": True, "C": True, "D": True, "E": True},
        450: {"A": True, "B": True, "C": True, "D": True, "E": True},
        500: {"A": False, "B": True, "C": True, "D": True, "E": True},
        600: {"A": False, "B": True, "C": True, "D": True, "E": True},
        800: {"A": False, "B": True, "C": True, "D": False, "E": False},
    }
    for tick, alive in roster.items():
        for pid, team in (("A", "CT"), ("B", "CT"), ("C", "T"), ("D", "T"), ("E", "T")):
            ticks.append(
                {
                    "tick": tick,
                    "round": 1,
                    "player_id": pid,
                    "team": team,
                    "hp": 100 if alive[pid] else 0,
                    "alive": alive[pid],
                    "x": 0.0,
                    "y": 0.0,
                    "z": 0.0,
                }
            )
    builder = StateBuilder.from_frames(ticks, events, map_name="de_mirage", tick_rate=64.0)
    decisions = [
        _decision(200, "Grim"),
        _decision(450, "Grim", "CLUTCH"),
        _decision(500, "Grim"),
        _decision(600, "B"),
        _decision(800, "Grim"),
    ]
    facts = facts_from_builder(builder, 1, decision_ticks=[row["tick"] for row in decisions])
    assert facts.scanned is True
    assert facts.plant_known is True
    assert facts.plant_tick == 400
    assert [window.singleton_id for window in facts.windows] == ["B"]
    assert facts.points[450] is None
    assert facts.points[500] == "B"
    assert facts.points[800] is None

    out = tmp_path / "r1-compare-v2"
    out.mkdir()
    _write_jsonl(out / "decisions_rule.jsonl", decisions)
    (out / "compare.md").write_text(_compare_md(agree=(2, 5), jev="skipped"), encoding="utf-8")
    summary = summarize_dir(out, freeze=None, end=None, facts=facts)
    clutch = summary["postplant_clutch"]
    assert clutch["status"] == "measured"
    assert clutch["pov"] == "B"
    assert (clutch["keep"], clutch["total"]) == (1, 2)
    assert summary["default_keep_preplant"]["status"] == "measured"
    assert summary["default_keep_preplant"]["d"] == 1


def test_one_vs_one_from_game_state_is_not_applicable():
    ticks = []
    for tick in (200, 500):
        for pid, team in (("A", "CT"), ("C", "T")):
            ticks.append(
                {
                    "tick": tick,
                    "round": 1,
                    "player_id": pid,
                    "team": team,
                    "alive": True,
                    "hp": 100,
                }
            )
    events = [
        {"tick": 100, "type": "round_freeze_end"},
        {"tick": 300, "type": "bomb_planted", "player_id": "C"},
        {"tick": 900, "type": "round_end", "winner": "T"},
    ]
    builder = StateBuilder.from_frames(ticks, events, map_name="de_mirage")
    facts = facts_from_builder(builder, 1, decision_ticks=[500])
    report = postplant_clutch_report([_decision(500, "A")], facts)
    assert facts.windows == []
    assert report["status"] == "not_applicable"


def test_jev_ledger_counts_multi_option_raw_and_final():
    rule = [
        _decision(1, "EliGE"),
        _decision(2, "JT"),
        _decision(3, "NAF"),
    ]
    jev = []
    for tick, choice, final, options in (
        (1, "JT", "JT", {"JT": 0.6, "EliGE": 0.4}),
        (2, "JT", "NAF", {"JT": 0.7, "NAF": 0.3}),
        (3, "NAF", "NAF", {"NAF": 1.0}),
    ):
        row = _decision(tick, final, engine="jev")
        row["meta"]["model_distributions"] = {"choice": choice, "probabilities": options}
        row["meta"]["suggested_action"] = {"action": "SWITCH", "target": choice}
        jev.append(row)
    ledger = jev_contribution_ledger(rule, jev)
    assert ledger["status"] == "measured"
    assert ledger["choice_multi_option"] == 2
    assert ledger["choice_options_known"] == 3
    assert ledger["raw_pov_differ_on_multi"] == 1
    assert ledger["raw_multi_comparable"] == 2
    assert ledger["final_pov_differ"] == 2
    assert ledger["final_comparable"] == 3
    assert ledger["raw_jev_source"] == "model_distributions.choice"
    assert ledger["limitation"] is None


def test_jev_ledger_missing_choice_is_not_a_zero(tmp_path: Path):
    assert jev_contribution_ledger([], None)["status"] == "unknown"
    assert jev_contribution_ledger([_decision(1, "A")], [])["choice_multi_option"] is None

    rule = [_decision(1, "EliGE"), _decision(2, "JT")]
    jev = []
    for tick, suggested, final in ((1, "JT", "JT"), (2, "JT", "JT")):
        row = {
            "tick": tick,
            "target_player_id": final,
            "reason_codes": [],
            "meta": {"suggested_action": {"action": "SWITCH", "target": suggested}},
        }
        jev.append(row)
    ledger = jev_contribution_ledger(rule, jev)
    assert ledger["choice_multi_option"] is None
    assert ledger["raw_jev_source"] == "suggested_action.target"
    assert ledger["limitation"]
    assert "TODO" in ledger["limitation"]
    assert ledger["raw_pov_differ"] == 1
    assert ledger["final_pov_differ"] == 1

    out = tmp_path / "r1-compare-v2"
    out.mkdir()
    _write_jsonl(out / "decisions_rule.jsonl", rule)
    _write_jsonl(out / "decisions_jev.jsonl", jev)
    (out / "compare.md").write_text(_compare_md(), encoding="utf-8")
    notes = render_notes([{**summarize_dir(out, freeze=0, end=10, facts=None), "round": 1}])
    assert "TODO" in notes
    assert "unknown" in notes


def test_cli_explicit_facts_and_emit(tmp_path: Path):
    derived = tmp_path / "derived"
    out = derived / "r6-compare-v2"
    out.mkdir(parents=True)
    _write_jsonl(
        out / "decisions_rule.jsonl",
        [_decision(100, "Popular"), _decision(200, "nitr0"), _decision(300, "Popular")],
    )
    _write_jsonl(out / "decisions_jev.jsonl", [])
    (out / "compare.md").write_text(_compare_md(agree=(1, 3), jev="live"), encoding="utf-8")
    facts_path = tmp_path / "clutch_facts.json"
    facts_path.write_text(
        json.dumps(
            {
                "version": 1,
                "rounds": {
                    "6": {
                        "scanned": True,
                        "plant_known": True,
                        "plant_tick": 150,
                        "windows": [
                            {
                                "start_tick": 180,
                                "end_tick": 320,
                                "singleton_id": "nitr0",
                                "ct_alive": 1,
                                "t_alive": 2,
                            }
                        ],
                    }
                },
            }
        ),
        encoding="utf-8",
    )
    notes = tmp_path / "NOTES.md"
    emitted = tmp_path / "emitted.json"
    code = main(
        [
            "--derived",
            str(derived),
            "--rounds",
            "6",
            "--suffix",
            "compare-v2",
            "--clutch-facts",
            str(facts_path),
            "--emit-clutch-facts",
            str(emitted),
            "-o",
            str(notes),
        ]
    )
    assert code == 0
    text = notes.read_text(encoding="utf-8")
    assert "nitr0 1/2" in text
    metric_rows = [line for line in text.splitlines() if "nitr0 1/2" in line]
    assert metric_rows
    assert all("Popular" not in line for line in metric_rows)
    for phrase in FORBIDDEN_WHEN_INCOMPLETE:
        assert phrase not in text
    loaded = load_clutch_facts_file(emitted)
    assert loaded["6"].windows[0].singleton_id == "nitr0"
    assert loaded["6"].scanned is True


def test_cli_rejects_a_missing_facts_path(tmp_path: Path):
    code = main(
        [
            "--derived",
            str(tmp_path),
            "--rounds",
            "1",
            "--clutch-facts",
            str(tmp_path / "nope.json"),
            "-o",
            str(tmp_path / "NOTES.md"),
        ]
    )
    assert code == 2
