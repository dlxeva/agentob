"""Source weapon_fire includes utility and melee, not just firearm shots."""
import pytest

import importlib.util
from pathlib import Path
import agentob.candidates as candidates
from agentob.candidates import generate_candidates
from agentob.models import EventRecord, GameState, Player


SPEC = importlib.util.spec_from_file_location("gunfire_probe", Path(__file__).resolve().parents[1] / "tools/visual-eval/gunfire_semantics_probe.py")
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)

@pytest.fixture
def isolated_probe():
    with probe.enabled():
        yield


def state_with(event):
    return GameState(
        tick=500, t_sec=500 / 64, current_pov="T",
        players=[Player(id="T", team="T", alive=True, x=100, y=100, yaw=0),
                 Player(id="CT", team="CT", alive=True, x=500, y=100, yaw=180)],
        recent_events=[event],
    )


@pytest.mark.parametrize("weapon", [
    "weapon_flashbang", "smokegrenade", "weapon_hegrenade", "weapon_molotov",
    "weapon_incgrenade", "decoy", "weapon_c4",
    "weapon_knife", "weapon_knife_butterfly", "bayonet",
])
def test_utility_and_melee_alone_do_not_claim_gunfire_or_lock(weapon, isolated_probe):
    state = state_with(EventRecord(tick=490, type="weapon_fire", player_id="T",
                                  extra={"weapon": weapon}))
    assert candidates.engagement_lock_pov(state) is None
    contact = next(c for c in generate_candidates(state) if c.type == "approaching_contact")
    assert contact.extra["recent_weapon_fire"] is False
    assert contact.extra["recent_player_hurt"] is False


@pytest.mark.parametrize("weapon", ["weapon_ak47", "awp", "weapon_glock", "weapon_taser", None])
def test_firearm_or_legacy_missing_weapon_keeps_combat_evidence(weapon, isolated_probe):
    state = state_with(EventRecord(tick=490, type="weapon_fire", player_id="T",
                                  extra={"weapon": weapon}))
    assert candidates.engagement_lock_pov(state) == "T"
    contact = next(c for c in generate_candidates(state) if c.type == "approaching_contact")
    assert contact.extra["recent_weapon_fire"] is True


def test_actual_grenade_damage_still_counts_as_combat(isolated_probe):
    state = state_with(EventRecord(tick=490, type="player_hurt", player_id="T",
                                  extra={"weapon": "hegrenade", "attacker_id": "CT"}))
    assert candidates.engagement_lock_pov(state) == "T"
    contact = next(c for c in generate_candidates(state) if c.type == "approaching_contact")
    assert contact.extra["recent_player_hurt"] is True
    assert contact.extra["recent_weapon_fire"] is False


def test_future_fire_cannot_create_a_current_lock(isolated_probe):
    state = state_with(EventRecord(tick=501, type="weapon_fire", player_id="T",
                                  extra={"weapon": "weapon_ak47"}))
    assert candidates.engagement_lock_pov(state) is None
    contact = next(c for c in generate_candidates(state) if c.type == "approaching_contact")
    assert contact.extra["recent_weapon_fire"] is False



def test_probe_does_not_mutate_source_events(isolated_probe):
    state = state_with(EventRecord(tick=490, type="weapon_fire", player_id="T",
                                  extra={"weapon": "weapon_flashbang"}))
    before = state.model_dump()
    assert candidates.engagement_lock_pov(state) is None
    assert state.model_dump() == before


def test_probe_restores_selectors_on_failure(isolated_probe):
    lock = candidates.engagement_lock_pov
    pair = candidates._pair_combat
    with pytest.raises(RuntimeError):
        with probe.enabled():
            raise RuntimeError("diagnostic interrupted")
    assert candidates.engagement_lock_pov is lock
    assert candidates._pair_combat is pair


def test_accepted_default_remains_unchanged():
    state = state_with(EventRecord(tick=490, type="weapon_fire", player_id="T",
                                  extra={"weapon": "weapon_flashbang"}))
    assert candidates.engagement_lock_pov(state) == "T"
    contact = next(c for c in generate_candidates(state) if c.type == "approaching_contact")
    assert contact.extra["recent_weapon_fire"] is True
