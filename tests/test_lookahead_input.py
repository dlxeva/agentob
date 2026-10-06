"""Real event identity, bounded support and immutable delayed-directing inputs."""

from dataclasses import FrozenInstanceError, asdict

import pytest

from agentob.engines.lookahead_input import (
    EventObservation, EventWindowSource, FutureWindow, normalize_event,
)


def raw(tick, kind="weapon_fire", **fields):
    return {"tick": tick, "event_name": kind, "type": kind, "user_name": "shooter", **fields}


def test_window_is_open_at_publish_and_closed_at_exact_cutoff():
    source = EventWindowSource([raw(t) for t in [99, 100, 101, 420, 421]], 1000)
    window = source.window(100, 320)
    assert window.publish_tick == 100
    assert window.requested_horizon_ticks == 320
    assert window.cutoff_tick == 420
    assert [e.tick for e in window.events] == [101, 420]
    assert window.max_support_tick == 420


def test_partial_tail_and_available_boundary_are_real_support_limits():
    source = EventWindowSource([raw(t) for t in [101, 110, 111, 120, 121]], 120)
    tail = source.window(100, 200)
    assert tail.cutoff_tick == 120
    assert [e.tick for e in tail.events] == [101, 110, 111, 120]
    available = source.window(100, 200, available_until_tick=110)
    assert available.cutoff_tick == available.max_support_tick == 110
    assert [e.tick for e in available.events] == [101, 110]
    # A larger caller availability never extends past the parsed source tail.
    assert source.window(100, 200, 999).cutoff_tick == 120


def test_no_event_does_not_invent_support_tick():
    source = EventWindowSource([raw(110)], 500)
    window = source.window(100, 5)
    assert window.cutoff_tick == 105
    assert window.events == ()
    assert window.max_support_tick is None


def test_zero_horizon_and_zero_available_future_have_no_future_events():
    source = EventWindowSource([raw(100), raw(101)], 200)
    for window in (source.window(100, 0), source.window(100, 100, 100)):
        assert window.events == ()
        assert window.cutoff_tick == 100
        assert window.max_support_tick is None
    assert source.window(200, 100).events == ()


def test_available_before_publish_or_publish_after_tail_raises():
    source = EventWindowSource([], 200)
    with pytest.raises(ValueError, match="before publish_tick"):
        source.window(100, 100, 99)
    with pytest.raises(ValueError, match="beyond data_end_tick"):
        source.window(201, 0)


@pytest.mark.parametrize("bad", [-1, 0.5, float("nan"), float("inf"), True, False, "100", None])
def test_tick_arguments_reject_negative_noninteger_nonfinite_and_bool(bad):
    source = EventWindowSource([], 200)
    with pytest.raises(ValueError, match="nonnegative integer"):
        EventWindowSource([], bad)
    with pytest.raises(ValueError, match="nonnegative integer"):
        source.window(bad, 0)
    with pytest.raises(ValueError, match="nonnegative integer"):
        source.window(100, bad)
    if bad is not None:  # None explicitly means parsed-source availability.
        with pytest.raises(ValueError, match="nonnegative integer"):
            source.window(100, 10, bad)
    with pytest.raises(ValueError, match="nonnegative integer"):
        source.observed(bad, 0)
    with pytest.raises(ValueError, match="nonnegative integer"):
        source.observed(100, bad)


def test_known_raw_field_identity_maps_attacker_and_victim_correctly():
    death = normalize_event(raw(120, "player_death", attacker_name="XANTARES",
        user_name="Brollan", player_id="Brollan", assister_name="Wicadia",
        weapon="ak47", dmg_health=101))
    assert death.actor == "XANTARES"
    assert death.other == "Brollan"
    assert death.assister == "Wicadia"
    assert death.weapon == "ak47" and death.damage == 101
    hurt = normalize_event(raw(121, "player_hurt", attacker_name="A", user_name="B",
        assister_name="not-a-hurt-field", dmg_health=20))
    assert hurt.actor == "A" and hurt.other == "B" and hurt.assister is None
    # A missing attacker must never become the victim via normalized player_id.
    missing = normalize_event(raw(122, "player_death", player_id="victim"))
    assert missing.actor is None and missing.other == "shooter"


@pytest.mark.parametrize("kind", ["weapon_fire", "grenade_throw", "flashbang_detonate",
    "bomb_beginplant", "bomb_planted", "bomb_begindefuse", "bomb_defused", "bomb_exploded"])
def test_action_actor_is_raw_user_and_unrelated_fields_are_discarded(kind):
    event = normalize_event(raw(10, kind, user_name="actor", attacker_name="wrong",
        assister_name="wrong", dmg_health=500, weapon="flashbang"))
    assert event.actor == "actor" and event.other is None and event.assister is None
    assert event.damage is None
    assert event.weapon == (None if kind.startswith("bomb_") else "flashbang")


@pytest.mark.parametrize("kind", ["round_start", "round_end"])
def test_round_boundaries_do_not_leak_winner_or_summary(kind):
    event = normalize_event(raw(10, kind, winner=3, reason="elimination", user_name="winner",
        round_summary={"later_kills": [50]}, round_end_tick=999, future_value=100))
    assert event.actor is None and event.other is None and event.weapon is None
    assert set(asdict(event)) == {"tick", "kind", "actor", "other", "assister", "weapon", "damage", "event_id"}


def test_unknown_derived_fields_never_survive_or_change_output():
    original = raw(10, "player_death", attacker_name="A", user_name="B", event_id="raw:10")
    polluted = {**original, "event_start_tick": 1, "future_winner": "C", "death_tick": 999,
                "posthoc_labels": {"predict": True}, "round_end_tick": 9000, "damage": 5000}
    assert normalize_event(original) == normalize_event(polluted)
    assert normalize_event(polluted).damage is None
    assert normalize_event({"event_name": "derived_future_outcome", "tick": -1}) is None


def test_missing_names_can_use_the_corresponding_raw_steam_ids():
    event = normalize_event(raw(10, "player_death", attacker_name=None, attacker_steamid=123,
        user_name=None, user_steamid="456", assister_name=None, assister_steamid=789))
    assert (event.actor, event.other, event.assister) == ("123", "456", "789")
    unicode = normalize_event(raw(10, user_name="选手 α"))
    assert unicode.actor == "选手 α"


def test_source_mutation_and_window_mutation_cannot_rewrite_observations():
    rows = [raw(120, user_name="A", extra={"future": 10})]
    source = EventWindowSource(rows, 500)
    window = source.window(100, 50)
    rows[0]["tick"] = 900
    rows[0]["user_name"] = "B"
    rows.append(raw(130, user_name="C"))
    assert source.window(100, 50) == window
    assert window.events[0].tick == 120 and window.events[0].actor == "A"
    with pytest.raises(FrozenInstanceError):
        window.cutoff_tick = 900
    with pytest.raises(FrozenInstanceError):
        window.events[0].actor = "B"
    with pytest.raises(TypeError):
        window.events[0] = normalize_event(raw(110))


def test_stable_sort_preserves_source_order_for_equal_ticks():
    source = EventWindowSource([raw(120, user_name="first"), raw(110, user_name="early"),
                               raw(120, user_name="second")], 500)
    assert [e.actor for e in source.window(100, 100).events] == ["early", "first", "second"]


def test_observed_inclusive_start_and_publish_with_no_future_overlap():
    source = EventWindowSource([raw(t) for t in [0, 49, 50, 99, 100, 101]], 200)
    assert [e.tick for e in source.observed(100, 50)] == [50, 99, 100]
    assert [e.tick for e in source.observed(100, 0)] == [100]
    assert [e.tick for e in source.observed(50, 100)] == [0, 49, 50]
    assert set(source.observed(100, 50)).isdisjoint(source.window(100, 100).events)
    with pytest.raises(ValueError, match="beyond data_end_tick"):
        source.observed(201, 50)


@pytest.mark.parametrize("bad", [float("nan"), -1, True, "20"])
def test_invalid_raw_damage_is_rejected(bad):
    with pytest.raises(ValueError, match="dmg_health"):
        normalize_event(raw(10, "player_hurt", dmg_health=bad))


def test_invalid_supported_event_rows_are_rejected():
    for row in ([], {}, raw(-1), raw(10, type="player_death"), raw(10, user_name=["A"]), raw(10, event_id=[])):
        with pytest.raises(ValueError):
            normalize_event(row)


def test_future_window_constructor_rejects_out_of_bounds_or_false_audit():
    event = EventObservation(11, "weapon_fire", "A")
    for args in [(10, 0, 11, (event,), 11), (10, 10, 20, (event,), 20),
                 (10, 10, 10, (event,), 11), (10, 10, 20, [event], 11),
                 (10, 10, 20, (), 20), (10, 10, 20, (event,), True)]:
        with pytest.raises(ValueError):
            FutureWindow(*args)
