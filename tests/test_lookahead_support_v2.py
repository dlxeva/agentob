"""Only the raw death flash-assist flag extends the immutable input whitelist."""

from dataclasses import FrozenInstanceError, asdict
from hashlib import sha256
from pathlib import Path

import pytest

from agentob.engines.lookahead_input import EventObservation as BaseObservation
from agentob.engines.lookahead_input import EventWindowSource as BaseSource, FutureWindow
from agentob.engines.lookahead_support_v2 import (
    BASE_INPUT_SOURCE_SHA256, EventObservation, EventWindowSource, normalize_event,
)


def raw(tick, kind="player_death", **extra):
    return {"tick":tick, "event_name":kind, "attacker_name":"K", "user_name":"V",
            "assister_name":"H", "weapon":"ak47", **extra}


def test_frozen_input_is_unchanged_and_window_methods_are_inherited():
    path = Path(__file__).resolve().parents[1]/"src/agentob/engines/lookahead_input.py"
    assert sha256(path.read_bytes()).hexdigest() == BASE_INPUT_SOURCE_SHA256
    assert EventWindowSource.window is BaseSource.window
    assert EventWindowSource.observed is BaseSource.observed


@pytest.mark.parametrize("flag", [True, False, None])
def test_raw_death_flag_keeps_true_false_and_unknown_distinct(flag):
    event = normalize_event(raw(10, assistedflash=flag))
    assert isinstance(event, BaseObservation)
    assert event.assistedflash is flag
    assert (event.actor,event.other,event.assister) == ("K","V","H")
    missing = normalize_event(raw(10))
    assert missing.assistedflash is None


@pytest.mark.parametrize("bad", ["true", "false", 0, 1, 0.0, 1.0, float("nan"), [], {}])
def test_invalid_raw_death_flag_type_is_rejected(bad):
    with pytest.raises(ValueError, match="raw bool"):
        normalize_event(raw(10, assistedflash=bad))
    with pytest.raises(ValueError, match="raw bool"):
        EventObservation(10, "player_death", assistedflash=bad)


@pytest.mark.parametrize("kind", ["player_hurt", "weapon_fire", "round_end", "bomb_planted"])
def test_other_kinds_do_not_copy_a_union_schema_flag(kind):
    event = normalize_event(raw(10, kind, assistedflash=True))
    assert event.assistedflash is None
    # This field is outside these kinds' whitelist, even when its type is bad.
    assert normalize_event(raw(10, kind, assistedflash="derived")).assistedflash is None
    with pytest.raises(ValueError, match="only for raw player_death"):
        EventObservation(10, kind, assistedflash=True)


def test_derived_flag_fields_and_outcomes_cannot_supply_missing_raw_evidence():
    event = normalize_event(raw(10, assisted_flash=True, verified_flash_assist=True,
        inferred_assistedflash=True, future_winner="K", posthoc_labels={"assistedflash":True}))
    assert event.assistedflash is None
    assert set(asdict(event)) == {"tick","kind","actor","other","assister","weapon","damage","event_id","assistedflash"}
    assert normalize_event({"event_name":"derived_flash_support", "tick":10, "assistedflash":True}) is None


def test_window_boundaries_partial_tail_and_snapshot_use_v2_events():
    rows = [raw(100, assistedflash=False), raw(101, assistedflash=True),
            raw(420, assistedflash=False), raw(421, assistedflash=True)]
    source = EventWindowSource(rows, 420)
    w = source.window(100, 320)
    assert isinstance(w, FutureWindow)
    assert [event.tick for event in w.events] == [101,420]
    assert [event.assistedflash for event in w.events] == [True,False]
    assert w.max_support_tick == w.cutoff_tick == 420
    rows[1]["assistedflash"] = False
    rows[1]["tick"] = 999
    rows.append(raw(110, assistedflash=True))
    assert source.window(100, 320) == w
    assert source.window(100, 1000).cutoff_tick == 420
    assert source.window(100, 320, 419).events == (w.events[0],)
    assert source.window(100, 0).events == ()
    assert [event.tick for event in source.observed(100, 0)] == [100]
    assert source.observed(100, 0)[0].assistedflash is False
    with pytest.raises(FrozenInstanceError):
        w.events[0].assistedflash = False


def test_window_stable_order_and_audit_support_do_not_invent_availability():
    source = EventWindowSource([raw(110, assistedflash=True),raw(105, assistedflash=None),
                               raw(110, assistedflash=False)], 200)
    w = source.window(100, 50)
    assert [event.assistedflash for event in w.events] == [None,True,False]
    assert w.max_support_tick == 110 and w.cutoff_tick == 150
    assert source.window(120, 10).max_support_tick is None


def test_v2_retains_illegal_tick_availability_and_window_rejection():
    source = EventWindowSource([], 200)
    for bad in (-1, True, float("nan"), 1.5):
        with pytest.raises(ValueError): source.window(100, bad)
        with pytest.raises(ValueError): source.observed(bad, 5)
    with pytest.raises(ValueError): source.window(100, 10, 99)
    with pytest.raises(ValueError): source.window(201, 0)
    with pytest.raises(ValueError): FutureWindow(100, 20, 120, (EventObservation(121, "player_death", assistedflash=True),),121)
