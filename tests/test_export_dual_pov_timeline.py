"""Dual-POV timeline export. Tiny jsonl only; no demo and no network."""

from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from export_dual_pov_timeline import (  # noqa: E402
    build_rows,
    collapse_shots,
    export_compare_dir,
    format_clock,
    load_jsonl,
    main,
)


FIXTURE = ROOT / "tests" / "fixtures" / "dual_pov"


def test_clock_formats_match_time():
    assert format_clock(10.0) == "00:10.000"
    assert format_clock(79.75) == "01:19.750"


def test_fixture_pairs_pov_events_and_shots():
    rule = load_jsonl(FIXTURE / "decisions_rule.jsonl")
    jev = load_jsonl(FIXTURE / "decisions_jev.jsonl")
    assert rule is not None and jev is not None
    rows = build_rows(rule, jev)
    by_tick = {row.tick: row for row in rows}

    assert by_tick[100].agree == "yes"
    assert by_tick[100].rule_pov == "Grim"
    assert by_tick[100].jev_pov == "Grim"
    assert by_tick[100].clock == "00:10.000"
    assert by_tick[100].event_ids == "clutch-1; clutch-extra"
    assert by_tick[100].events == "global_clutch:Grim"
    assert by_tick[100].rule_reasons == "CLUTCH"

    # Same camera, different KEEP/SWITCH: the picture agrees; the action does not.
    assert by_tick[164].agree == "yes"
    assert by_tick[164].rule_action == "KEEP"
    assert by_tick[164].jev_action == "SWITCH"
    assert by_tick[164].jev_reasons == "CLUTCH,JEV_NOUL"

    assert by_tick[228].agree == "no"
    assert by_tick[228].rule_pov == "nitr0"
    assert by_tick[228].jev_pov == "JT"
    assert by_tick[228].event_ids == "anchor-9"
    assert by_tick[228].events == "early_round:nitr0; local_anchor:JT"

    assert by_tick[292].agree == "n/a"
    assert by_tick[292].jev_pov == ""
    assert by_tick[292].rule_reasons == "DEFAULT_KEEP"

    assert by_tick[400].agree == "n/a"
    assert by_tick[400].rule_pov == ""
    assert by_tick[400].jev_pov == "malbsMd"
    assert by_tick[400].events == "plant:malbsMd"
    assert by_tick[400].event_ids == ""
    assert by_tick[400].clock == "00:16.500"

    shots = collapse_shots(rows)
    assert [shot.start.tick for shot in shots] == [100, 164, 228, 292, 400]
    assert shots[0].end.tick == 100
    assert shots[2].start.agree == "no"


def test_export_writes_markdown_and_csv(tmp_path: Path):
    out = tmp_path / "out"
    written = export_compare_dir(FIXTURE, out=out, fmt="both")
    md_path, csv_path = written
    assert md_path.name == "dual_pov_timeline.md"
    assert csv_path.name == "dual_pov_timeline.csv"

    text = md_path.read_text(encoding="utf-8")
    assert "## Shots" in text
    assert "## Ticks" in text
    assert "POV agree: 2 / 3" in text
    assert "nitr0" in text and "JT" in text
    assert "先说出两边镜头" in text

    with csv_path.open(encoding="utf-8", newline="") as handle:
        table = list(csv.DictReader(handle))
    assert table[0]["tick"] == "100"
    assert table[0]["agree"] == "yes"
    assert table[0]["event_ids"] == "clutch-1; clutch-extra"
    assert table[2]["agree"] == "no"
    assert table[2]["rule_reasons"] == "EARLY_ROUND_T_BIAS"


def test_identical_cameras_collapse_to_one_shot(tmp_path: Path):
    compare = tmp_path / "r6-compare-v5"
    compare.mkdir()
    rule = []
    jev = []
    for tick, event_id in ((100, "plant-1"), (164, "plant-1"), (228, "plant-2")):
        rule.append(
            {
                "tick": tick,
                "t_sec": tick / 64,
                "action": "KEEP",
                "target_player_id": "Grim",
                "reason_codes": ["PLANT"],
                "candidate_events": [
                    {"type": "plant", "player_id": "Grim", "event_id": event_id}
                ],
            }
        )
        jev.append(
            {
                "tick": tick,
                "t_sec": tick / 64,
                "action": "KEEP",
                "target_player_id": "Grim" if tick < 228 else "JT",
                "reason_codes": ["PLANT"] if tick < 228 else ["LOCAL_ANCHOR"],
                "candidate_events": [],
            }
        )
    (compare / "decisions_rule.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rule),
        encoding="utf-8",
    )
    (compare / "decisions_jev.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in jev),
        encoding="utf-8",
    )
    rows = build_rows(
        load_jsonl(compare / "decisions_rule.jsonl"),
        load_jsonl(compare / "decisions_jev.jsonl"),
    )
    shots = collapse_shots(rows)
    assert len(shots) == 2
    assert shots[0].start.tick == 100
    assert shots[0].end.tick == 164
    assert shots[0].event_ids == "plant-1"
    assert shots[0].start.agree == "yes"
    assert shots[1].start.tick == 228
    assert shots[1].start.agree == "no"
    assert shots[1].event_ids == "plant-2"
    assert shots[1].jev_reasons == "LOCAL_ANCHOR"


def test_missing_rule_log_exits_2(tmp_path: Path):
    compare = tmp_path / "r1-compare-v5"
    compare.mkdir()
    assert main(["--compare-dir", str(compare)]) == 2


def test_missing_jev_is_rule_only(tmp_path: Path):
    compare = tmp_path / "r1-compare-v5"
    compare.mkdir()
    (compare / "decisions_rule.jsonl").write_text(
        json.dumps(
            {
                "tick": 64,
                "t_sec": 1.0,
                "action": "KEEP",
                "target_player_id": "Grim",
                "reason_codes": ["DEFAULT_KEEP"],
            }
        )
        + "\n",
        encoding="utf-8",
    )
    dest = tmp_path / "timeline.md"
    export_compare_dir(compare, out=dest, fmt="md")
    text = dest.read_text(encoding="utf-8")
    assert "jev rows: 0 (missing)" in text
    assert "dual POV is not reviewable" in text
    assert "| 64 | 1.000 | 00:01.000 | Grim | KEEP |  |  | n/a |" in text


def test_empty_jev_file_is_not_a_crash(tmp_path: Path):
    compare = tmp_path / "r4-compare-v5"
    compare.mkdir()
    (compare / "decisions_rule.jsonl").write_text(
        '{"tick": 8, "t_sec": 0.5, "action": "KEEP", "target_player_id": "JT", "reason_codes": []}\n',
        encoding="utf-8",
    )
    (compare / "decisions_jev.jsonl").write_text("", encoding="utf-8")
    dest = tmp_path / "timeline.md"
    export_compare_dir(compare, out=dest, fmt="md")
    text = dest.read_text(encoding="utf-8")
    assert "jev rows: 0 (empty)" in text
    assert "n/a" in text


def test_cli_missing_dir_exits_2(tmp_path: Path):
    code = main(["--compare-dir", str(tmp_path / "nope")])
    assert code == 2


def test_cli_writes_default_name_beside_logs(tmp_path: Path, capsys):
    compare = tmp_path / "r4-compare-v5"
    compare.mkdir()
    (compare / "decisions_rule.jsonl").write_text(
        '{"tick": 1, "t_sec": 0.0, "action": "KEEP", "target_player_id": "Grim"}\n',
        encoding="utf-8",
    )
    (compare / "decisions_jev.jsonl").write_text(
        '{"tick": 1, "t_sec": 0.0, "action": "KEEP", "target_player_id": "Grim"}\n',
        encoding="utf-8",
    )
    code = main(["--compare-dir", str(compare), "--format", "csv"])
    assert code == 0
    assert (compare / "dual_pov_timeline.csv").is_file()
    captured = capsys.readouterr()
    assert "Wrote" in captured.out
    assert captured.err == ""


def test_doc_points_at_v5_rounds_and_checklist():
    text = (ROOT / "docs" / "watchable-dual-pov-v0.md").read_text(encoding="utf-8")
    for phrase in (
        "r1-compare-v5",
        "r4-compare-v5",
        "r6-compare-v5",
        "--rounds 1,4",
        "--out-suffix compare-v5",
        "lead-in",
        "coverage",
        "early cut",
        "empty wait",
        "picture first",
        "铺垫 lead-in",
        "覆盖 coverage",
        "切早 early cut",
        "空等 empty wait",
        "先看画面，再看日志",
        "decisions_rule.jsonl",
        "decisions_jev.jsonl",
    ):
        assert phrase in text
