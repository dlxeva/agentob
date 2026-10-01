"""v5 opt-in contact policies: A ladder (contact may outrank Local Anchor only), B soft-guard override, C both."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from agentob import contact_ranker as cr
from agentob.candidates import GeneratedCandidate, select_primary_event
from agentob.engines import rule_baseline as rb
from agentob.engines.rule_baseline import RuleBaselineEngine, _from_event
from agentob.models import GameState, Player

ROOT = Path(__file__).resolve().parents[1]


def _cand(unit: str, pid: str, *, rank_extra: dict | None = None, clear: bool = False, score: float = 0.6):
    return GeneratedCandidate(type=unit if unit != "approaching_contact" else "approaching_contact", player_id=pid,
                              participants=[pid], area=None, evidence=[], valid_from_tick=0, valid_until_tick=128,
                              score=score, extra=dict(rank_extra or {}), decision_unit=unit, priority="P0-2",
                              probability=0.5, impact=0.55, clear_p0=clear)


def _contact(p_cal: float | None, ladder_tau: float | None = None, margin_tau: float | None = None, pid: str = "c1"):
    extra = {"reason_codes": ["APPROACHING_CONTACT"], "contact_rank_score": 0.5}
    if p_cal is not None:
        extra["contact_rank_p_cal"] = p_cal
    if ladder_tau is not None:
        extra["contact_ladder_tau"] = ladder_tau
    if margin_tau is not None:
        extra["contact_margin_tau"] = margin_tau
    return _cand("approaching_contact", pid, rank_extra=extra)


# --------------------------------------------------------------------------- calibration
def test_calibration_is_train_only_isotonic_and_interpolates_like_sklearn():
    doc = json.loads(cr.CALIBRATION.read_text(encoding="utf-8"))
    assert doc["calibrator"].startswith("isotonic") and len(doc["folds"]) == 6
    assert all(m.startswith("hltv-") for f in doc["folds"] for m in f["held_out_matches"])
    import numpy as np

    ranker = cr.ContactRanker(name="x", model=None, spec={}, sha256="x",
                              calibration_x=doc["isotonic_x"], calibration_y=doc["isotonic_y"])
    for p in [0.0, 1e-4, 0.003, 0.01, 0.05, 0.2, 0.5, 0.9, 1.0]:
        assert ranker.calibrate(p) == pytest.approx(float(np.interp(p, doc["isotonic_x"], doc["isotonic_y"])), abs=1e-12)
    ys = [ranker.calibrate(p / 1000) for p in range(1001)]
    assert ys == sorted(ys)


def test_policy_taus_requires_thresholds():
    with pytest.raises(ValueError):
        cr.policy_taus("ladder", {"selected": None})
    assert cr.policy_taus("margin", {"selected": None}, margin_tau=0.2) == {"ladder_tau": None, "margin_tau": 0.2}
    assert cr.policy_taus("ladder_margin", {"selected": {"ladder_tau": 0.3, "margin_tau": 0.1}}) == {
        "ladder_tau": 0.3, "margin_tau": 0.1}
    with pytest.raises(ValueError):
        cr.policy_taus("bogus", {})


# --------------------------------------------------------------------------- A: ladder
def test_ladder_lifts_contact_over_local_anchor_only_above_tau():
    anchor = _cand("local_anchor", "a1", clear=True)
    assert select_primary_event([anchor, _contact(0.30, ladder_tau=0.2)]).decision_unit == "approaching_contact"
    lifted = select_primary_event([anchor, _contact(0.30, ladder_tau=0.2)])
    assert "CONTACT_LADDER_OVER_ANCHOR" in lifted.extra["reason_codes"] and lifted.extra["contact_ladder_lift"]
    assert select_primary_event([anchor, _contact(0.10, ladder_tau=0.2)]).decision_unit == "local_anchor"
    assert select_primary_event([anchor, _contact(0.90)]).decision_unit == "local_anchor"  # flag off: no tau
    assert select_primary_event([anchor, _cand("approaching_contact", "c9")]).decision_unit == "local_anchor"


@pytest.mark.parametrize("unit", ["global_clutch", "defuse", "execute_handoff", "plant"])
def test_ladder_never_outranks_other_units(unit):
    other = _cand(unit, "x1", clear=True)
    assert select_primary_event([other, _contact(0.99, ladder_tau=0.01)]).decision_unit == unit
    # anchor + plant ahead of the contact: plant is not local_anchor, so no lift
    if unit == "plant":
        anchor = _cand("local_anchor", "a1", clear=True)
        assert select_primary_event([anchor, other, _contact(0.99, ladder_tau=0.01)]).decision_unit == "local_anchor"


def _state(current: str | None, *, alive_current: bool = True, tick: int = 1000) -> GameState:
    players = [Player(id="c1", team="T", alive=True, hp=100, x=100, y=100, z=0),
               Player(id="ct1", team="CT", alive=True, hp=100, x=400, y=100, z=0),
               Player(id="cur", team="CT", alive=alive_current, hp=100 if alive_current else 0, x=-900, y=-900, z=0)]
    return GameState(tick=tick, t_sec=tick / 64, map="de_mirage", round=1, phase="live", players=players,
                     current_pov=current, meta={"tick_rate": 64.0})


def test_engagement_lock_still_beats_a_lifted_contact(monkeypatch):
    monkeypatch.setattr(rb, "engagement_lock_pov", lambda state: "cur")
    eng = RuleBaselineEngine()
    choice = eng._choose(_state("cur"), [_cand("local_anchor", "a1", clear=True), _contact(0.9, ladder_tau=0.1)])
    assert choice.unit == "engagement_lock"


# --------------------------------------------------------------------------- B: soft-guard override
def test_from_event_sets_override_only_above_margin_tau():
    assert _from_event(_contact(0.30, margin_tau=0.2)).contact_override is True
    assert _from_event(_contact(0.10, margin_tau=0.2)).contact_override is False
    assert _from_event(_contact(0.99)).contact_override is False
    anchor = _cand("local_anchor", "a1", rank_extra={"contact_margin_tau": 0.0, "contact_rank_p_cal": 1.0})
    assert _from_event(anchor).contact_override is False


def _engine_on(current: str, started: int) -> RuleBaselineEngine:
    eng = RuleBaselineEngine()
    eng._hist.pov_started_tick = started
    eng._hist.last_tick = started
    return eng


def test_override_beats_min_dwell_but_not_without_flag():
    st = _state("cur")
    blocked = _engine_on("cur", 990)._apply_switch_guards(st, "c1", 0.55, 0.5, clear_p0=False, p0_event="approaching_contact")
    assert blocked.action == "KEEP" and "MIN_DWELL" in blocked.reasons
    over = _engine_on("cur", 990)._apply_switch_guards(st, "c1", 0.55, 0.5, clear_p0=False,
                                                       p0_event="approaching_contact", contact_override=True)
    assert over.action == "SWITCH" and over.target == "c1"
    assert "MIN_DWELL" in over.overridden and "CONTACT_P0_OVERRIDE" in over.reasons


def test_hard_guards_are_never_overridable():
    # dead current POV: DEAD_POV switch to preferred (hard guard path, not the override)
    g = _engine_on("cur", 990)._apply_switch_guards(_state("cur", alive_current=False), "c1", 0.55, 0.5, clear_p0=False,
                                                    p0_event="approaching_contact", contact_override=True)
    assert g.reasons == ["DEAD_POV"] and g.overridden == []
    # invalid preferred target: INVALID_TARGET keeps the live current POV
    g = _engine_on("cur", 990)._apply_switch_guards(_state("cur"), "ghost", 0.55, 0.5, clear_p0=False,
                                                    p0_event="approaching_contact", contact_override=True)
    assert g.action == "KEEP" and g.reasons == ["INVALID_TARGET"]
    # stale (time travel): state older than the last decision keeps the current POV
    eng = _engine_on("cur", 990)
    eng._hist.last_tick = 5000
    g = eng._apply_switch_guards(_state("cur", tick=1000), "c1", 0.55, 0.5, clear_p0=False,
                                 p0_event="approaching_contact", contact_override=True)
    assert g.action == "KEEP" and g.reasons == ["TIME_TRAVEL"]


# --------------------------------------------------------------------------- harness wiring
def test_policy_flag_requires_ranker():
    from agentob.harness import main

    assert main(["--contact-policy", "margin", "--quiet"]) == 2


def test_default_golden_untouched_by_policy_code():
    import sys

    sys.path.insert(0, str(ROOT / "tests"))
    from default_output_golden import GOLDEN, compute_outputs

    assert compute_outputs() == json.loads(GOLDEN.read_text(encoding="utf-8"))
