"""Automatic Mirage Tree A uses only the causal snapshot it is given."""

from __future__ import annotations

import json

import pytest

from agentob.models import EventRecord
from agentob.state_builder import CausalLeakError
from agentob.tree_a import (
    TreeAMapError,
    _A_SITE,
    _B_APPS,
    _WINDOW,
    T_SPAWN,
    assign_line,
    build_tree_a,
)
from tests.test_r1_compare import mirage_r1_builder


def test_assign_line_uses_sourced_anchors_and_leaves_spawn_uncommitted():
    assert assign_line(*_B_APPS) == "B_apps"
    assert assign_line(*_WINDOW) == "mid"
    assert assign_line(*_A_SITE) == "A_palace_ramp"
    assert assign_line(*T_SPAWN) is None
    assert assign_line(0.0, 0.0) is None


def test_tree_a_refuses_a_future_event_and_a_non_mirage_map():
    state = mirage_r1_builder().at(1640)
    leaked = state.model_copy(deep=True)
    leaked.recent_events.append(EventRecord(tick=leaked.tick + 1, type="FUTURE_MARKER"))
    with pytest.raises(CausalLeakError):
        build_tree_a(leaked)
    dust = state.model_copy(deep=True)
    dust.map = "de_dust2"
    with pytest.raises(TreeAMapError):
        build_tree_a(dust)


def test_tree_a_at_t_does_not_see_the_later_death():
    builder = mirage_r1_builder()
    early = build_tree_a(builder.at(1640), match_id="liquid-vs-nrg-m2-mirage")
    late = build_tree_a(builder.at(1768), match_id="liquid-vs-nrg-m2-mirage")
    blob = json.dumps(early)
    assert "FUTURE_MARKER" not in blob
    assert "4000" not in blob
    assert early["tick"] == 1640
    assert early["t_sec_rel"] == 10.0
    assert early["round"] == 1
    assert early["map"] == "de_mirage"
    assert early["builder"] == "auto_mirage_r1"
    by_id = {player["id"]: player for player in early["players"]}
    assert by_id["EliGE"]["alive"] is True
    assert by_id["Sonic"]["alive"] is True
    assert by_id["JT"]["line_id"] == "B_apps"
    assert by_id["JT"]["t_contact_s"] < by_id["EliGE"]["t_contact_s"]
    assert by_id["JT"]["distance_time_proxy"] == by_id["JT"]["t_contact_s"]
    assert by_id["EliGE"]["distance_time_proxy"] == by_id["EliGE"]["t_contact_s"]
    assert by_id["Jorko"]["is_c4_carrier"] is True
    assert early["economy_class"] == "pistol"
    assert abs(sum(line["p_first_contact"] for line in early["lines"]) - 1.0) < 1e-3
    kinds = {item["type"] for item in early["candidate_events_for_tree_b"]}
    assert "approaching_contact" in kinds or "first_contact_line" in kinds
    late_blob = json.dumps(late)
    assert "FUTURE_MARKER" not in late_blob
    dumped_events = [ev for ev in late["evidence"] if ev.startswith("event ")]
    assert all("tick=4000" not in ev for ev in dumped_events)
    assert any("player_death" in ev for ev in dumped_events)
