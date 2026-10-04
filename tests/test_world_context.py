"""Guard against fabricated cross-round utility and future bomb locations."""
from pathlib import Path
import importlib.util
import json

import polars as pl
import pytest

SPEC = importlib.util.spec_from_file_location("world_context", Path(__file__).resolve().parents[1] / "player/world_context.py")
context = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(context)


def source_frames():
    return pl.DataFrame([
        {"tick": 8, "round": 1, "name": "a", "steamid": "1", "X": 10., "Y": 20.},
        {"tick": 16, "round": 1, "name": "a", "steamid": "1", "X": 80., "Y": 90.},
        {"tick": 96, "round": 1, "name": "a", "steamid": "1", "X": 80., "Y": 90.},
        {"tick": 104, "round": 2, "name": "a", "steamid": "1", "X": 30., "Y": 40.},
        {"tick": 196, "round": 2, "name": "a", "steamid": "1", "X": 30., "Y": 40.},
    ])


def source_events():
    return pl.DataFrame([
        {"tick": 1, "type": "round_start", "round": 1},
        {"tick": 12, "type": "round_freeze_end", "round": None},
        {"tick": 80, "type": "round_end", "round": 1},
        {"tick": 100, "type": "round_start", "round": 2},
        {"tick": 110, "type": "round_freeze_end", "round": None},
        {"tick": 180, "type": "round_end", "round": 2},
    ])


def test_exact_round_boundary_covers_ticks_between_frames():
    rounds = context.RoundMap(source_frames(), source_events())
    assert rounds.at(99) == 1
    assert rounds.at(100) == 2
    assert rounds.at(102) == 2
    assert rounds.at(0) is None
    assert rounds.at(197) is None


def test_reused_entity_does_not_draw_cross_round_or_gap_path():
    rounds = context.RoundMap(source_frames(), source_events())
    rows = [{"tick": tick, "grenade_entity_id": 3, "grenade_type": kind,
             "x": x, "y": 2, "name": "a"} for tick, x, kind in [
        (8, 1, "CSmokeGrenadeProjectile"), (9, 2, "CSmokeGrenadeProjectile"),
        (90, 3, "CSmokeGrenadeProjectile"), (102, 4, "CSmokeGrenadeProjectile"),
        (103, 5, "CSmokeGrenadeProjectile"), (104, None, "CSmokeGrenadeProjectile"),
        (105, 9, "CHEGrenadeProjectile"), (106, 10, "CHEGrenadeProjectile")]]
    throws, paths, counts = context.trajectories(rows, rounds)
    assert [(path['t0'], path['t1'], path['round'], path['kind']) for path in paths] == [
        (8, 9, 1, 'smoke'), (90, 90, 1, 'smoke'), (102, 103, 2, 'smoke'), (105, 106, 2, 'he')]
    assert counts['invalid_projectile_rows'] == 1
    assert len(throws) == 4


def test_bomb_coordinate_never_uses_future_or_previous_round_frame():
    positions = context.PastPositions(source_frames())
    assert positions.at("a", 15, 1) == (10, 20, 8)
    assert positions.at("a", 16, 1) == (80, 90, 16)
    assert positions.at("a", 102, 2) == (None, None, None)
    assert positions.at("a", 103, 1) == (80, 90, 96)


def test_expiry_matches_entity_not_global_event_order_and_fallback_clears_round():
    rounds = context.RoundMap(source_frames(), source_events())
    rows = [{"tick": tick, "event_name": event, "entityid": entity, "x": x, "y": 2} for tick, event, entity, x in [
        (20, 'inferno_startburn', 1, 10), (21, 'inferno_startburn', 2, 30),
        (30, 'inferno_expire', 2, 30), (40, 'inferno_expire', 1, 10),
        (50, 'smokegrenade_detonate', 3, 40), (120, 'smokegrenade_expired', 3, 40),
        (55, 'flashbang_detonate', 4, None)]]
    effects, counts = context.effects_from_events(rows, rounds)
    assert [row['end_tick'] for row in effects if row['kind']=='fire_start'] == [40, 30]
    smoke = next(row for row in effects if row['kind']=='smoke')
    assert smoke['end_tick'] == 80
    assert smoke['duration_source'] == 'estimated_duration_capped_round_end'
    assert counts['invalid_effect_rows'] == 1


class Parser:
    def parse_grenades(self): return pl.DataFrame()
    def parse_events(self, _):
        return [('bomb_dropped', pl.DataFrame([{'tick': 15, 'user_name': 'a', 'user_steamid': '1'}]))]
    def parse_ticks(self, props, *, ticks):
        return pl.DataFrame([{'tick': tick, 'name': 'a', 'steamid': '1', 'balance': 800,
                             'armor_value': 0, 'has_defuser': False,
                             'inventory': ['C4 Explosive', 'Glock-18'],
                             'team_name': 'TERRORIST', 'active_weapon_name': 'Glock-18'} for tick in ticks])


def test_receipt_source_validation_and_causal_snapshot(tmp_path):
    demo = tmp_path / 'x.dem'; demo.write_bytes(b'demo')
    source_frames().write_parquet(tmp_path / 'ticks.parquet')
    source_events().write_parquet(tmp_path / 'events.parquet')
    result = context.parse_context(demo, tmp_path, parser=Parser())
    assert result['grenades']['freeze']['causal_carrier']
    assert result['grenades']['freeze']['snapshot_tick'] == {'1': 12, '2': 110}
    assert result['grenades']['freeze']['loadout']['1']['a']['weapons'][0] == 'C4 Explosive'
    dropped = next(row for row in result['grenades']['c4_events'] if row['type']=='dropped')
    assert dropped['x'] == 10 and dropped['position_tick'] == 8
    snapshots = [row for row in result['grenades']['c4_events'] if row['source']=='inventory_snapshot']
    assert [row['tick'] for row in snapshots] == [8, 12, 104, 110]
    assert context.read_context(tmp_path, demo_sha=result['sources']['demo']['sha256']) == result
    with pytest.raises(ValueError, match='SHA mismatch'): context.read_context(tmp_path, demo_sha='wrong')
    demo.write_bytes(b'changed')
    with pytest.raises(ValueError, match='source changed'): context.read_context(tmp_path)


def test_missing_expiry_does_not_borrow_next_reused_entity_expiry():
    rounds = context.RoundMap(source_frames(), source_events())
    rows = [{"tick": tick, "event_name": event, "entityid": 7, "x": 10, "y": 20} for tick, event in [
        (20, 'smokegrenade_detonate'), (40, 'smokegrenade_detonate'), (60, 'smokegrenade_expired')]]
    effects, _ = context.effects_from_events(rows, rounds)
    starts = [row for row in effects if row['kind']=='smoke']
    assert [row['end_tick'] for row in starts] == [40, 60]
    assert starts[0]['duration_source'].startswith('estimated')
    assert starts[1]['duration_source'] == 'expiry_event'


class MissingInventoryParser(Parser):
    def parse_ticks(self, props, *, ticks):
        if 'inventory' in props: raise ValueError('unsupported inventory property')
        return super().parse_ticks(props, ticks=ticks).select(['tick', 'name', 'steamid', *props])


def test_optional_inventory_failure_is_explicit_and_does_not_invent_c4(tmp_path):
    demo = tmp_path / 'x.dem'; demo.write_bytes(b'demo')
    source_frames().write_parquet(tmp_path / 'ticks.parquet')
    source_events().write_parquet(tmp_path / 'events.parquet')
    result = context.parse_context(demo, tmp_path, parser=MissingInventoryParser())
    assert result['equipment_parse']['missing_fields'] == ['inventory']
    assert not result['equipment_parse']['complete']
    assert result['grenades']['freeze']['loadout']['1']['a']['weapons'] == []
    assert len(result['grenades']['c4_events']) == 1
    assert result['grenades']['c4_events'][0]['source'] == 'bomb_dropped'
    assert result['warnings']


def test_pandas_empty_grenade_frame_and_missing_optional_columns(tmp_path):
    import pandas as pd
    class Empty(Parser):
        def parse_grenades(self): return pd.DataFrame()
        def parse_events(self, _): return []
        def parse_ticks(self, props, *, ticks):
            return pd.DataFrame([{'tick': tick, 'name': 'a', 'steamid': '1', 'inventory': []} for tick in ticks])
    demo = tmp_path / 'x.dem'; demo.write_bytes(b'demo')
    source_frames().write_parquet(tmp_path / 'ticks.parquet')
    source_events().write_parquet(tmp_path / 'events.parquet')
    result = context.parse_context(demo, tmp_path, parser=Empty())
    assert result['grenades']['trajs'] == []
    assert result['grenades']['effects'] == []
    assert result['equipment_parse']['missing_fields'] == ['active_weapon_name', 'armor_value', 'balance', 'has_defuser', 'team_name']
    assert result['grenades']['freeze']['loadout']['1']['a']['team'] is None
    assert result['grenades']['freeze']['loadout']['1']['a']['defuser'] is None
