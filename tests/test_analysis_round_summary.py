"""Opening economy uses the frozen snapshot, not the best gun picked up later."""
import json
from pathlib import Path
import sys

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools" / "analysis-desk"))
from build_summary import build
from pick_key_rounds import analyze_round, build_rounds, headline


def match(tmp_path, winner="T"):
    rows = []
    for tick in (16, 80):
        for name, sid, side in (("Alpha", "1", "TERRORIST"), ("Bravo", "2", "TERRORIST"), ("Victim", "3", "CT")):
            rows.append({"tick": tick, "round": 1, "name": name, "steamid": sid, "team_name": side,
                         "is_alive": True, "active_weapon_name": "AWP" if tick == 80 else "Glock-18",
                         "has_defuser": True, "armor_value": 100})
    ticks = pl.DataFrame(rows)
    e = []
    for kind, tick, attacker, aid, victim, vid, rnd in (
            ("round_start", 10, None, None, None, None, 1),
            ("player_death", 20, "Bravo", "2", "Victim", "3", None),
            ("player_death", 30, "Alpha", "1", "Victim", "3", None),
            ("round_end", 90, None, None, None, None, 1),
            ("player_death", 100, "Bravo", "2", "Victim", "3", None)):
        e.append({"event_name": kind, "tick": tick, "round": rnd,
                  "attacker_name": attacker, "attacker_steamid": aid, "user_steamid": vid,
                  "weapon": "ak47", "headshot": False,
                  "winner": winner if kind == "round_end" else None,
                  "reason": "bomb_exploded" if kind == "round_end" else None})
    events = pl.DataFrame(e)
    loadout = {"1": {"Alpha": {"team": "T", "weapons": ["Glock-18"], "armor": 0, "defuser": False},
                     "Bravo": {"team": "T", "weapons": ["Desert Eagle"], "armor": 100, "defuser": False},
                     "Victim": {"team": "CT", "weapons": ["AWP"], "armor": 100, "defuser": True}}}
    ticks.write_parquet(tmp_path / "ticks.parquet")
    events.write_parquet(tmp_path / "events.parquet")
    (tmp_path / "parse_meta.json").write_text(json.dumps({"map_name": "de_mirage"}))
    (tmp_path / "loadout.json").write_text(json.dumps(loadout))
    return ticks, events, loadout


def test_economy_uses_opening_inventory_and_actual_armor_not_future_awp(tmp_path):
    ticks, events, loadout = match(tmp_path)
    metric = analyze_round(build_rounds(events, ticks)[0], ticks, events, loadout)
    assert metric["equipment_by_side"] == {"CT": 5800, "TERRORIST": 1550}
    assert metric["eco_win"] is True
    assert "炸弹爆炸" in headline(metric, ["弱装备取胜"])
    assert "bomb_exploded" not in headline(metric, ["弱装备取胜"])


def test_missing_inventory_does_not_estimate_from_round_active_weapons(tmp_path):
    ticks, events, _ = match(tmp_path)
    metric = analyze_round(build_rounds(events, ticks)[0], ticks, events)
    assert metric["equipment_by_side"] == {"CT": None, "TERRORIST": None}
    assert metric["eco_ratio"] is None and not metric["eco_win"]


def test_summary_excludes_post_end_kill_and_breaks_top_tie_by_name(tmp_path):
    match(tmp_path)
    summary = build(tmp_path)
    rnd = summary["rounds"][0]
    assert rnd["kills"] == 2
    assert rnd["top_player"] == {"name": "Alpha", "kills": 1}
    assert rnd["equipment_by_side"] == {"CT": 5800, "T": 1550}
    assert set(summary["sources"]) == {"ticks", "events", "loadout", "demo"}
    assert summary["sources"]["loadout"]["sha256"]
    assert summary["sources"]["demo"]["sha256"] is None


def test_unknown_winner_is_preserved_and_not_called_t_win(tmp_path):
    match(tmp_path, winner=None)
    summary = build(tmp_path)
    rnd = summary["rounds"][0]
    assert rnd["winner_side"] is None
    assert "胜方未知" in rnd["headline"]
    assert "T 方拿下" not in rnd["headline"]
    assert "弱装备取胜" not in rnd["reasons"]
