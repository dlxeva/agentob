"""Isolated Rule evidence probe; never enabled by the production pipeline.

Use only in a single-process offline diagnostic. Utility remains in the input
log, but cannot masquerade as firearm evidence inside these two selectors.
"""
from contextlib import contextmanager

import agentob.candidates as candidates
import agentob.engines.rule_baseline as rule

NON_GUNFIRE_WEAPONS = frozenset({
    "flashbang", "smokegrenade", "hegrenade", "molotov", "incgrenade",
    "decoy", "c4", "bayonet",
})


def is_gunfire(event):
    if event.type != "weapon_fire":
        return False
    weapon = str((event.extra or {}).get("weapon") or "").lower().removeprefix("weapon_")
    # Preserve fixtures/old inputs whose weapon field is unavailable.
    return weapon not in NON_GUNFIRE_WEAPONS and not weapon.startswith("knife")


def gunfire_only_state(state):
    return state.model_copy(update={"recent_events": [
        event for event in state.recent_events
        if event.type != "weapon_fire" or is_gunfire(event)
    ]})


@contextmanager
def enabled():
    """Temporarily substitute two Rule selectors and restore even on failure."""
    lock = candidates.engagement_lock_pov
    pair = candidates._pair_combat
    rule_lock = rule.engagement_lock_pov

    def strict_lock(state, **kwargs):
        return lock(gunfire_only_state(state), **kwargs)

    def strict_pair(state, attacker, defender):
        return pair(gunfire_only_state(state), attacker, defender)

    try:
        candidates.engagement_lock_pov = strict_lock
        candidates._pair_combat = strict_pair
        rule.engagement_lock_pov = strict_lock
        yield
    finally:
        candidates.engagement_lock_pov = lock
        candidates._pair_combat = pair
        rule.engagement_lock_pov = rule_lock
