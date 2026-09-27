"""Editorial ladder: event, then POV, then hard/soft KEEP/SWITCH."""

from __future__ import annotations

import logging
import math

from agentob.candidates import POV_READABILITY_WEIGHTS, generate_candidates
from agentob.engines.jev_editorial import JevEditorialEngine
from agentob.engines.rule_baseline import RuleBaselineEngine
from agentob.models import Bomb, EventRecord, GameState, Player, Story
from tests.test_jev_editorial import SMOKE_NOUL, SMOKE_SCORE, FakeClient, _r1_state, _smoke_spec


def _player(
    pid: str,
    team: str,
    *,
    x: float = 0,
    y: float = 0,
    z: float = 0,
    yaw: float = 0,
    alive: bool = True,
    role: str | None = None,
    tags: list[str] | None = None,
) -> Player:
    return Player(
        id=pid,
        team=team,  # type: ignore[arg-type]
        alive=alive,
        x=x,
        y=y,
        z=z,
        yaw=yaw,
        role=role,
        tags=list(tags or []),
    )


def _anchor_geometry() -> tuple[GameState, float]:
    """Two defenders. A is nearer and looking away; B is farther and aimed at three T."""
    centroid_x = (500.0 + 530.0 + 480.0) / 3.0
    centroid_y = (0.0 + 20.0 - 15.0) / 3.0
    yaw_b = math.degrees(math.atan2(centroid_y - 500.0, centroid_x - 200.0))
    state = GameState(
        tick=1000,
        t_sec=15.0,
        current_pov=None,
        players=[
            _player("A", "CT", x=200, y=0, yaw=180),
            _player("B", "CT", x=200, y=500, yaw=yaw_b),
            _player("T1", "T", x=500, y=0, yaw=0),
            _player("T2", "T", x=530, y=20, yaw=0),
            _player("T3", "T", x=480, y=-15, yaw=0),
        ],
    )
    return state, yaw_b


def test_global_clutch_is_not_a_local_anchor():
    state = GameState(
        tick=50,
        t_sec=1.0,
        players=[
            _player("CT1", "CT", x=100, y=0, role="site_anchor", tags=["site_anchor"]),
            _player("T1", "T", x=180, y=10),
            _player("T2", "T", x=210, y=-20),
            _player("T3", "T", x=160, y=30),
        ],
    )
    found = {item.type: item for item in generate_candidates(state)}
    assert found["clutch"].decision_unit == "global_clutch"
    assert found["clutch"].priority == "P0-1"
    assert found["clutch"].player_id == "CT1"
    assert "local_anchor" not in found

    decision = RuleBaselineEngine().decide(state)
    assert decision.action == "SWITCH"
    assert decision.target_player_id == "CT1"
    assert "CLUTCH" in decision.reason_codes
    assert "FEW_SIDE_PRIORITY" in decision.reason_codes
    assert decision.meta["editorial"]["winning_unit"] == "global_clutch"


def test_local_anchor_uses_facing_not_merely_nearest():
    state, _yaw_b = _anchor_geometry()
    found = {item.type: item for item in generate_candidates(state)}
    assert "clutch" not in found
    anchor = found["local_anchor"]
    assert anchor.decision_unit == "local_anchor"
    assert anchor.priority == "P0-2"
    assert anchor.player_id == "B"
    features = {opt.player_id: opt.features for opt in anchor.pov_options}
    assert set(POV_READABILITY_WEIGHTS) <= set(features["B"])
    assert features["B"]["enemies_in_view"] > features["A"]["enemies_in_view"]
    assert features["A"]["t_contact"] > features["B"]["t_contact"]

    decision = RuleBaselineEngine().decide(state)
    assert decision.action == "SWITCH"
    assert decision.target_player_id == "B"
    assert "LOCAL_ANCHOR" in decision.reason_codes
    assert "CLUTCH" not in decision.reason_codes


def test_plant_pov_stays_on_the_clutch_planter():
    state = GameState(
        tick=800,
        t_sec=20.0,
        current_pov="CT1",
        bomb=Bomb(state="planted", carrier_id="T1", site="A", plant_tick=700),
        players=[
            _player("T1", "T", x=10, y=10),
            _player("CT1", "CT", x=400, y=0),
            _player("CT2", "CT", x=420, y=20),
            _player("CT3", "CT", x=380, y=-10),
        ],
        story=Story(story_id="retake", started_tick=100, protagonist="CT1"),
        meta={"pov_started_tick": 100},
    )
    found = {item.type: item for item in generate_candidates(state)}
    assert found["clutch"].player_id == "T1"
    assert found["plant"].player_id == "T1"
    assert "pov=global_clutch" in found["plant"].evidence
    assert "local_anchor" not in found

    decision = RuleBaselineEngine().decide(state)
    assert decision.action == "SWITCH"
    assert decision.target_player_id == "T1"
    assert decision.meta["editorial"]["winning_unit"] == "global_clutch"


def test_engagement_lock_keep_is_not_a_soft_min_dwell():
    base = dict(
        tick=900,
        t_sec=14.0,
        current_pov="CT1",
        tags=["early_round"],
        meta={"round_phase": "early", "pov_started_tick": 900},
        story=Story(story_id="s", started_tick=900, protagonist="CT1"),
        players=[
            _player("CT1", "CT"),
            _player("CT2", "CT"),
            _player("T_entry", "T", x=400, y=0, role="entry", tags=["entry"]),
            _player("T2", "T"),
        ],
    )
    locked = GameState(
        **base,
        recent_events=[
            EventRecord(
                tick=880,
                type="player_death",
                player_id="T9",
                extra={"attacker_id": "CT1"},
            )
        ],
    )
    decision = RuleBaselineEngine().decide(locked)
    assert decision.action == "KEEP"
    assert decision.target_player_id == "CT1"
    assert "ENGAGEMENT_LOCK" in decision.reason_codes
    assert "MIN_DWELL" not in decision.reason_codes
    assert decision.meta["suggested_action"] == {"action": "KEEP", "target": "CT1"}
    assert decision.meta["editorial"]["winning_unit"] == "engagement_lock"

    unrelated = GameState(
        **base,
        recent_events=[
            EventRecord(
                tick=880,
                type="player_death",
                player_id="T9",
                extra={"attacker_id": "T2"},
            )
        ],
    )
    held = RuleBaselineEngine().decide(unrelated)
    assert held.action == "KEEP"
    assert "ENGAGEMENT_LOCK" not in held.reason_codes
    assert "MIN_DWELL" in held.reason_codes
    assert held.meta["suggested_action"]["action"] == "SWITCH"
    assert held.meta["suggested_action"]["target"] == "T_entry"


def test_clear_p0_overrides_soft_guard_and_logs(caplog):
    state = GameState(
        tick=300,
        t_sec=5.0,
        current_pov="T1",
        players=[
            _player("CT1", "CT", x=0, y=0),
            _player("T1", "T", x=200, y=0),
            _player("T2", "T", x=240, y=10),
        ],
        meta={"ping_pong_risk": True, "pov_started_tick": 0},
        story=Story(story_id="many", started_tick=0, protagonist="T1"),
    )
    with caplog.at_level(logging.INFO, logger="agentob.editorial"):
        decision = RuleBaselineEngine().decide(state)
    assert decision.action == "SWITCH"
    assert decision.target_player_id == "CT1"
    assert "CLUTCH" in decision.reason_codes
    assert "PING_PONG" not in decision.reason_codes
    assert "MIN_DWELL" not in decision.reason_codes
    assert "PING_PONG" in decision.meta["editorial"]["soft_overridden"]
    assert any("P0 overrode soft guard" in rec.message for rec in caplog.records)


def test_soft_guard_blocking_a_p0_switch_is_logged(caplog):
    state = GameState(
        tick=1000,
        t_sec=16.0,
        current_pov="C2",
        players=[
            _player("D", "CT", x=50, y=0, yaw=180),
            _player("C2", "CT"),
            _player("C3", "CT"),
            _player("C4", "CT"),
            _player("C5", "CT"),
            _player("T1", "T", x=300, y=0, yaw=0),
            _player("T2", "T", x=320, y=40, yaw=0),
            _player("T3", "T"),
            _player("T4", "T"),
            _player("T5", "T"),
        ],
        meta={"pov_started_tick": 1000},
        story=Story(story_id="elsewhere", started_tick=1000, protagonist="C2"),
    )
    generated = {item.type: item for item in generate_candidates(state)}
    assert "clutch" not in generated
    assert generated["local_anchor"].clear_p0 is False

    with caplog.at_level(logging.INFO, logger="agentob.editorial"):
        decision = RuleBaselineEngine().decide(state)
    assert decision.action == "KEEP"
    assert decision.target_player_id == "C2"
    assert "SOFT_BLOCKED_P0" in decision.reason_codes
    assert "MIN_DWELL" in decision.reason_codes
    assert decision.meta["editorial"]["winning_unit"] == "local_anchor"
    assert decision.meta["editorial"]["soft_blocked_p0"]
    assert any("soft guard blocked P0 switch" in rec.message for rec in caplog.records)


def test_time_travel_is_a_hard_guard():
    engine = RuleBaselineEngine()
    first = GameState(
        tick=500,
        t_sec=8.0,
        current_pov="CT1",
        players=[
            _player("CT1", "CT"),
            _player("CT2", "CT"),
            _player("T1", "T"),
            _player("T2", "T"),
        ],
    )
    engine.decide(first)
    second = GameState(
        tick=100,
        t_sec=1.0,
        current_pov="T1",
        players=[
            _player("CT2", "CT"),
            _player("T1", "T"),
            _player("T2", "T"),
        ],
    )
    decision = engine.decide(second)
    assert decision.action == "KEEP"
    assert decision.target_player_id == "T1"
    assert "TIME_TRAVEL" in decision.reason_codes
    assert "CLUTCH" not in decision.reason_codes


def test_jev_choice_is_bound_to_the_event_and_score_is_not_kill_density():
    state, _yaw = _anchor_geometry()
    state.current_pov = "CAM"
    state.players.append(_player("CAM", "CT", x=5000, y=-5000))
    state.players.append(_player("LURKER", "T", x=5000, y=5000))
    state.tick = 2000
    state.meta["tree_a"] = {
        "tick": state.tick,
        "players": [
            {"id": player.id, "team": player.team, "alive": True}
            for player in state.players
        ],
    }
    state.meta["pov_started_tick"] = 0
    client = FakeClient(
        _smoke_spec(
            probabilities={"LURKER": 0.99, "T1": 0.55, "B": 0.20, "A": 0.05, "CAM": 0.01},
            score=SMOKE_SCORE,
            noul=0.9,
        )
    )
    decision = JevEditorialEngine(client=client).decide(state)
    criteria = client.calls[0]["questions"]["B1_pov_choice"]["criteria"]
    assert "LURKER" not in criteria
    assert "B" in criteria
    assert "event=local_anchor" in criteria["B"]
    assert "P0-2" in criteria["B"]
    assert decision.target_player_id in {"A", "B", "T1", "T2", "T3"}
    assert decision.target_player_id != "LURKER"
    score_q = client.calls[0]["questions"]["B2_score__B"]
    text = " ".join(score_q["criteria"]) + " " + score_q["instructions"]
    assert "expected viewing value" in text
    assert "not kill-density alone" in text.lower()
    assert "cause" in text.lower()


def test_jev_engagement_lock_is_not_min_dwell_and_p0_override_is_logged(caplog):
    engine = JevEditorialEngine(client=FakeClient(_smoke_spec()))
    locked = _r1_state(pov_started_tick=0)
    locked.meta["pov_started_tick"] = locked.tick
    locked.meta["trade_window"] = True
    kept = engine.decide(locked)
    assert kept.action == "KEEP"
    assert kept.target_player_id == "Grim"
    assert "ENGAGEMENT_LOCK" in kept.reason_codes
    assert "TRADE_WINDOW" in kept.reason_codes
    assert "MIN_DWELL" not in kept.reason_codes
    assert kept.meta["suggested_action"]["action"] == "KEEP"

    engine.reset()
    clutch = _r1_state(pov_started_tick=0)
    clutch.meta["pov_started_tick"] = clutch.tick
    clutch.meta["ping_pong_risk"] = True
    for player in clutch.players:
        player.alive = player.id in {"malbsMd", "Grim", "nitr0"}
    with caplog.at_level(logging.INFO, logger="agentob.editorial"):
        switched = engine.decide(clutch)
    assert switched.action == "SWITCH"
    assert switched.target_player_id == "malbsMd"
    assert "CLUTCH" in switched.reason_codes
    assert "MIN_DWELL" not in switched.reason_codes
    assert "PING_PONG" not in switched.reason_codes
    assert "PING_PONG" in switched.meta["rule_priority"]["soft_overridden"]
    assert "MIN_DWELL" in switched.meta["rule_priority"]["soft_overridden"]
    assert any("P0 overrode soft guard" in rec.message for rec in caplog.records)


def test_jev_time_travel_beats_clutch():
    engine = JevEditorialEngine(client=FakeClient(_smoke_spec(noul=SMOKE_NOUL)))
    first = _r1_state(pov_started_tick=0)
    engine.decide(first)
    second = _r1_state(current_pov="Grim", pov_started_tick=0)
    second.tick = first.tick - 50
    for player in second.players:
        player.alive = player.id in {"malbsMd", "Grim", "nitr0"}
    decision = engine.decide(second)
    assert decision.action == "KEEP"
    assert decision.target_player_id == "Grim"
    assert "TIME_TRAVEL" in decision.reason_codes


def test_approaching_contact_picks_facing_defender_over_blind_attacker():
    """1v1 pre-plant: event is the contact; POV is whoever can show it."""
    state = GameState(
        tick=4000,
        t_sec=60.0,
        current_pov="CAM",
        players=[
            _player("CAM", "T", x=5000, y=5000, yaw=0),
            _player("T_push", "T", x=10, y=0, yaw=180),  # looking away
            _player("CT_hold", "CT", x=310, y=0, yaw=180),  # looking at T
            _player("T2", "T", x=4000, y=4000, yaw=0),
            _player("CT2", "CT", x=-4000, y=-4000, yaw=0),
        ],
    )
    found = {item.type: item for item in generate_candidates(state)}
    assert "local_anchor" not in found
    contact = found["approaching_contact"]
    assert contact.decision_unit == "approaching_contact"
    assert contact.player_id == "CT_hold"
    assert {opt.player_id for opt in contact.pov_options} == {"T_push", "CT_hold"}
    by_id = {opt.player_id: opt.expression for opt in contact.pov_options}
    assert by_id["CT_hold"] > by_id["T_push"]

    decision = RuleBaselineEngine().decide(state)
    assert decision.action == "SWITCH"
    assert decision.target_player_id == "CT_hold"
    assert "APPROACHING_CONTACT" in decision.reason_codes
    assert decision.meta["editorial"]["winning_unit"] == "approaching_contact"


def test_global_clutch_still_beats_approaching_contact():
    state = GameState(
        tick=4500,
        t_sec=70.0,
        current_pov="T2",
        bomb=Bomb(state="planted", carrier_id="T1", site="A", plant_tick=4400),
        players=[
            _player("T1", "T", x=10, y=10, yaw=0),
            _player("CT1", "CT", x=200, y=0, yaw=180),
            _player("CT2", "CT", x=220, y=20, yaw=180),
            _player("CT3", "CT", x=180, y=-10, yaw=180),
            _player("T2", "T", x=5000, y=0, yaw=0, alive=False),
        ],
    )
    found = {item.type: item for item in generate_candidates(state)}
    assert found["clutch"].player_id == "T1"
    assert "approaching_contact" in found
    decision = RuleBaselineEngine().decide(state)
    assert decision.target_player_id == "T1"
    assert decision.meta["editorial"]["winning_unit"] == "global_clutch"
    assert "CLUTCH" in decision.reason_codes


def test_initiative_fills_mid_round_default_keep():
    """Separated mid-round sides: tip of T push, not DEFAULT_KEEP."""
    state = GameState(
        tick=5000,
        t_sec=80.0,
        current_pov="CAM",
        bomb=Bomb(state="carried"),
        players=[
            _player("CAM", "CT", x=-5000, y=100, yaw=0),
            _player("T_tip", "T", x=100, y=0, yaw=0),
            _player("T_back", "T", x=-800, y=50, yaw=0),
            _player("CT_site", "CT", x=2000, y=0, yaw=180),
            _player("CT2", "CT", x=2200, y=100, yaw=180),
        ],
    )
    found = {item.type: item for item in generate_candidates(state)}
    assert "approaching_contact" not in found
    assert "local_anchor" not in found
    init = found["initiative"]
    assert init.decision_unit == "initiative"
    assert init.priority == "P1"
    assert init.player_id == "T_tip"
    assert init.clear_p0 is False
    assert "T_tip" in {opt.player_id for opt in init.pov_options}

    decision = RuleBaselineEngine().decide(state)
    assert decision.action == "SWITCH"
    assert decision.target_player_id == "T_tip"
    assert "INITIATIVE" in decision.reason_codes
    assert "DEFAULT_KEEP" not in decision.reason_codes
    assert decision.meta["editorial"]["winning_unit"] == "initiative"
    assert decision.meta["editorial"]["clear_p0"] is False


def test_early_round_still_beats_initiative():
    state = GameState(
        tick=100,
        t_sec=1.0,
        current_pov=None,
        bomb=Bomb(state="carried"),
        tags=["early_round"],
        meta={"round_phase": "early"},
        players=[
            _player("T_entry", "T", x=-500, y=0, role="entry", tags=["entry"]),
            _player("T_tip", "T", x=100, y=0),
            _player("T3", "T", x=-600, y=40),
            _player("CT1", "CT", x=2000, y=0),
            _player("CT2", "CT", x=2100, y=50),
            _player("CT3", "CT", x=2200, y=-40),
        ],
    )
    found = {item.type: item for item in generate_candidates(state)}
    assert "initiative" in found
    assert "early_round" in found
    assert found["early_round"].player_id == "T_entry"
    assert found["initiative"].player_id == "T_tip"
    decision = RuleBaselineEngine().decide(state)
    assert decision.target_player_id == "T_entry"
    assert decision.meta["editorial"]["winning_unit"] == "early_round"
    assert "EARLY_ROUND_T_BIAS" in decision.reason_codes


def test_early_round_without_entry_uses_initiative_tip():
    """Live demos lack role tags; shared focus must match tip, not list-order first T."""
    state = GameState(
        tick=100,
        t_sec=1.0,
        current_pov=None,
        bomb=Bomb(state="carried"),
        tags=["early_round"],
        meta={"round_phase": "early"},
        players=[
            _player("T_back", "T", x=-800, y=0),
            _player("T_tip", "T", x=100, y=0),
            _player("T3", "T", x=-600, y=40),
            _player("CT1", "CT", x=2000, y=0),
            _player("CT2", "CT", x=2100, y=50),
            _player("CT3", "CT", x=2200, y=-40),
        ],
    )
    found = {item.type: item for item in generate_candidates(state)}
    assert found["early_round"].player_id == "T_tip"
    assert found["initiative"].player_id == "T_tip"
    decision = RuleBaselineEngine().decide(state)
    assert decision.target_player_id == "T_tip"
    assert decision.meta["editorial"]["winning_unit"] == "early_round"
    assert "EARLY_ROUND_T_BIAS" in decision.reason_codes


def test_approaching_contact_still_beats_initiative():
    state = GameState(
        tick=5000,
        t_sec=80.0,
        current_pov="CAM",
        bomb=Bomb(state="carried"),
        players=[
            _player("CAM", "T", x=5000, y=5000, yaw=0),
            _player("T_push", "T", x=10, y=0, yaw=0),
            _player("CT_hold", "CT", x=400, y=0, yaw=180),
            _player("T2", "T", x=4000, y=4000, yaw=0),
            _player("CT2", "CT", x=-4000, y=-4000, yaw=0),
        ],
    )
    found = {item.type: item for item in generate_candidates(state)}
    assert "approaching_contact" in found
    assert "initiative" in found
    decision = RuleBaselineEngine().decide(state)
    assert decision.meta["editorial"]["winning_unit"] == "approaching_contact"
    assert "INITIATIVE" not in decision.reason_codes


def test_initiative_absent_post_plant_clutch():
    state = GameState(
        tick=5000,
        t_sec=80.0,
        current_pov="CT1",
        bomb=Bomb(state="planted", carrier_id="T1", site="A", plant_tick=4900),
        players=[
            _player("T1", "T", x=10, y=10),
            _player("CT1", "CT", x=400, y=0),
            _player("CT2", "CT", x=420, y=20),
        ],
    )
    found = {item.type: item for item in generate_candidates(state)}
    assert "initiative" not in found
    decision = RuleBaselineEngine().decide(state)
    assert decision.target_player_id == "T1"
    assert decision.meta["editorial"]["winning_unit"] == "global_clutch"
