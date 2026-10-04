"""Combat totals must not count post-round kills or raw overkill damage."""
from pathlib import Path
import sys

import polars as pl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "player"))
from analysis_stats import combat_rounds, enemy_health_damage, match_sources


def initial_ticks():
    return pl.DataFrame([
        {"tick": 16, "round": 1, "name": "a", "health": 100, "team_name": "TERRORIST"},
        {"tick": 16, "round": 1, "name": "mate", "health": 100, "team_name": "TERRORIST"},
        {"tick": 16, "round": 1, "name": "v", "health": 100, "team_name": "CT"},
    ])


ROUND = [{"r": 1, "start_tick": 10, "end_tick": 100}]


def hurt(tick, attacker, victim, health, dmg=200):
    return {"tick": tick, "type": "player_hurt", "attacker_name": attacker,
            "user_name": victim, "health": health, "dmg_health": dmg}


def test_overkill_uses_health_and_excludes_damage_after_end():
    e = pl.DataFrame([hurt(20, "a", "v", 40, 60), hurt(30, "a", "v", 0, 200),
                      hurt(101, "a", "mate", 0)])
    damage, quality = enemy_health_damage(initial_ticks(), e, ROUND)
    assert damage == {"a": 100}
    assert quality["counts"] == {"credited_enemy_rows": 2}
    assert not quality["official_adr"]


def test_world_self_and_team_hurts_update_hp_before_enemy_credit():
    e = pl.DataFrame([hurt(20, "v", "v", 80, 20), hurt(25, None, "v", 60, 20),
                      hurt(30, "a", "v", 0, 100), hurt(40, "a", "mate", 50, 50),
                      hurt(50, "v", "mate", 0, 150)])
    damage, quality = enemy_health_damage(initial_ticks(), e, ROUND)
    assert damage == {"a": 60, "v": 50}
    assert quality["counts"]["excluded_self_or_team_rows"] == 2


def test_missing_health_increases_and_same_tick_rows_are_explicit_unknown():
    e = pl.DataFrame([hurt(20, "a", "v", None), hurt(30, "a", "v", 60),
                      hurt(40, "a", "v", 70), hurt(50, "a", "v", 40),
                      hurt(50, "mate", "v", 40)])
    damage, quality = enemy_health_damage(initial_ticks(), e, ROUND)
    assert damage == {}
    assert quality["unknown_rows_by_attacker"] == {"a": 4, "mate": 1}
    assert quality["counts"]["same_tick_victim_groups"] == 1
    assert quality["counts"]["missing_event_health"] == 1
    assert quality["counts"]["health_increase_or_invalid"] == 1
    assert quality["fallback_rows"] == 0


def test_first_sample_after_hurt_cannot_be_used_as_pre_hurt_health():
    e = pl.DataFrame([hurt(15, "a", "v", 40)])
    damage, quality = enemy_health_damage(initial_ticks(), e, ROUND)
    assert damage == {}
    assert quality["unknown_rows_by_attacker"] == {"a": 1}
    assert quality["counts"]["opening_sample_not_before_hurt"] == 1


def test_combat_boundaries_keep_unknown_winner_and_latest_formal_start():
    e = pl.DataFrame([
        {"type": "round_start", "tick": 1, "round": 1, "winner": None, "reason": None},
        {"type": "round_start", "tick": 10, "round": 1, "winner": None, "reason": None},
        {"type": "round_end", "tick": 100, "round": 1, "winner": None, "reason": "time_ran_out"},
    ])
    assert combat_rounds(e, initial_ticks()) == [
        {"r": 1, "start_tick": 10, "end_tick": 100, "winner": None, "reason": "time_ran_out"}]


def test_missing_demo_is_unknown_and_existing_sources_are_hashed(tmp_path):
    (tmp_path / "ticks.parquet").write_bytes(b"ticks")
    sources = match_sources(tmp_path, {"demo": str(tmp_path / "missing.dem")})
    assert sources["demo"]["sha256"] is None
    assert sources["ticks"]["sha256"] and sources["ticks"]["bytes"] == 5


def test_extract_retains_post_round_kill_but_excludes_it_from_totals(tmp_path, monkeypatch):
    import extract
    ticks = pl.DataFrame([
        {"tick": tick, "round": rnd, "name": name, "health": 100, "team_name": side,
         "active_weapon_name": "AK-47", "X": 0.0, "Y": 0.0, "is_alive": True, "yaw": 0.0}
        for rnd, tick in ((1, 16), (1, 32), (2, 112), (2, 128))
        for name, side in (("a", "TERRORIST" if rnd == 1 else "CT"),
                           ("v", "CT" if rnd == 1 else "TERRORIST"))
    ])
    fields = dict(attacker_name=None, user_name=None, weapon=None, headshot=None, penetrated=None,
                  thrusmoke=None, attackerblind=None, noscope=None, distance=None, dmg_health=None,
                  assister_name=None, winner=None, reason=None, health=None)
    def event(kind, tick, rnd=None, **kw):
        return {**fields, "type": kind, "tick": tick, "round": rnd, **kw}
    events = pl.DataFrame([
        event("round_start", 10, 1), event("round_end", 24, 1, winner="T"),
        event("round_start", 110, 2), event("round_end", 124, 2, winner="CT"),
        event("player_death", 20, attacker_name="a", user_name="v"),
        event("player_death", 28, attacker_name="a", user_name="v"),
        event("player_death", 120, attacker_name="a", user_name="v"),
    ])
    ticks.write_parquet(tmp_path / "ticks.parquet")
    events.write_parquet(tmp_path / "events.parquet")
    pl.DataFrame(schema={"grenade_type": pl.String, "grenade_entity_id": pl.Int64}).write_parquet(tmp_path / "grenades.parquet")
    pl.DataFrame(schema={"tick": pl.Int64, "event_name": pl.String}).write_parquet(tmp_path / "grenade_events.parquet")
    pl.DataFrame(schema={"tick": pl.Int64, "event_name": pl.String, "user_name": pl.String}).write_parquet(tmp_path / "bomb_carrier_events.parquet")
    monkeypatch.setattr(extract, "DERIVED", tmp_path)
    monkeypatch.setattr(extract, "OUT", tmp_path / "data.json")
    extract.main()
    import json
    data = json.loads(extract.OUT.read_text())
    assert len(data["kills"]) == 3
    assert [r["kills"] for r in data["stats"]["rounds"]] == [1, 1]
    assert data["stats"]["players"][0]["k"] == 2
    assert data["stats"]["players"][0]["k2"] == 0
    assert data["kills"][1]["inCombat"] is False
    assert data["kills"][2]["aTeam"] == "CT" and data["kills"][2]["vTeam"] == "T"
