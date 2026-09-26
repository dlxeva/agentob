"""JevEditorial unit tests. No TYPESAFE_API_KEY and no network."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from agentob.engines.base import DecisionEngine
from agentob.engines.jev_editorial import (
    DEFAULT_MODEL,
    InstallError,
    JevEditorialConfigError,
    JevEditorialEngine,
    game_state_from_tree_a,
    main,
)
from agentob.models import EventRecord, GameState

ROOT = Path(__file__).resolve().parents[1]
FIXTURE_DIR = ROOT / "data" / "fixtures" / "liquid-nrg-mirage-r1"
TREE_A_PATH = FIXTURE_DIR / "tree_a_t10.json"
TREE_B_PATH = FIXTURE_DIR / "tree_b_questions_t10.json"

# Soft regression from a prior live jev-1.13.0 smoke. Tests replay these numbers
# through a mock client; they must pass with no API key.
SMOKE_PROBS = {"malbsMd": 0.56, "JT": 0.43, "NAF": 0.01, "Grim": 0.0}
SMOKE_SCORE = 1.56
SMOKE_NOUL = 0.66


class FakeClient:
    """Stand-in for typesafe_sdk.TypeSafeClient.system_one."""

    def __init__(self, specs: dict | list[dict]) -> None:
        self.specs = specs if isinstance(specs, list) else [specs]
        self.calls: list[dict] = []
        self._i = 0

    def system_one(self, state, questions, **kwargs):
        self.calls.append({"state": state, "questions": questions, "model": kwargs.get("model")})
        spec = self.specs[min(self._i, len(self.specs) - 1)]
        self._i += 1
        probabilities = dict(spec["probabilities"])
        choice = max(probabilities, key=probabilities.get)
        choices = {}
        scores = {}
        nouls = {}
        for qid, question in questions.items():
            kind = question.get("type")
            if kind == "choice":
                choices[qid] = SimpleNamespace(
                    choice=choice,
                    confidence=spec.get("confidence", 0.62),
                    probabilities=probabilities,
                )
            elif kind == "score":
                pid = qid.split("__", 1)[-1]
                per = spec.get("scores") or {}
                scores[qid] = SimpleNamespace(
                    score=per.get(pid, spec.get("score", SMOKE_SCORE)),
                    confidence=0.8,
                    probabilities={},
                    legend={},
                )
            elif kind == "noul":
                pid = qid.split("__", 1)[-1]
                per = spec.get("nouls") or {}
                nouls[qid] = SimpleNamespace(noul=per.get(pid, spec.get("noul", SMOKE_NOUL)))
        return SimpleNamespace(
            model=kwargs.get("model") or DEFAULT_MODEL,
            choices=choices,
            scores=scores,
            nouls=nouls,
        )


def _load_pair() -> tuple[dict, dict]:
    tree_a = json.loads(TREE_A_PATH.read_text(encoding="utf-8"))
    tree_b = json.loads(TREE_B_PATH.read_text(encoding="utf-8"))
    return tree_a, tree_b


def _r1_state(**kwargs) -> GameState:
    tree_a, tree_b = _load_pair()
    return game_state_from_tree_a(tree_a, tree_b=tree_b, **kwargs)


def _smoke_spec(**overrides) -> dict:
    spec = {"probabilities": dict(SMOKE_PROBS), "score": SMOKE_SCORE, "noul": SMOKE_NOUL}
    spec.update(overrides)
    return spec


def test_fixtures_and_question_sheet_present():
    assert (ROOT / "docs" / "question-sheet-v0.md").is_file()
    assert "dual_story" in (ROOT / "docs" / "question-sheet-v0.md").read_text(encoding="utf-8")
    schema = json.loads((ROOT / "schemas" / "tree_a_snapshot.schema.json").read_text(encoding="utf-8"))
    tree_a, tree_b = _load_pair()
    for key in schema["required"]:
        assert key in tree_a
    assert tree_b["current_pov"] == "Grim"
    assert tree_b["questions"][0]["primitive"] == "Choice"
    assert tree_a["players"][3]["id"] == "JT"
    assert tree_a["players"][3]["t_contact_s"] < next(
        p["t_contact_s"] for p in tree_a["players"] if p["id"] == "malbsMd"
    )


def test_engine_is_selectable_decision_engine():
    engine = JevEditorialEngine(client=FakeClient(_smoke_spec()))
    assert engine.name == "jev"
    assert isinstance(engine, DecisionEngine)
    from agentob.engines import JevEditorialEngine as Exported
    from agentob.harness import ENGINES

    assert Exported is JevEditorialEngine
    assert ENGINES["jev"] is JevEditorialEngine


def test_dual_story_switches_to_shorter_contact(monkeypatch):
    """Choice favors malbsMd, JT is within 0.15 and contacts sooner → SWITCH JT."""
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    client = FakeClient(_smoke_spec())
    engine = JevEditorialEngine(client=client)
    state = _r1_state(pov_started_tick=0)
    decision = engine.decide(state)

    assert state.current_pov == "Grim"
    assert decision.action == "SWITCH"
    assert decision.target_player_id == "JT"
    assert decision.engine == "jev"
    for code in ("JEV_CHOICE", "DUAL_STORY", "JEV_NOUL"):
        assert code in decision.reason_codes
    distributions = decision.meta["model_distributions"]
    assert distributions["choice"] == "malbsMd"
    assert distributions["probabilities"]["malbsMd"] == pytest.approx(0.56)
    assert distributions["probabilities"]["JT"] == pytest.approx(0.43)
    assert distributions["nouls"]["JT"] == pytest.approx(SMOKE_NOUL)
    assert distributions["choice_confidence"] == pytest.approx(0.62)
    assert decision.confidence == pytest.approx(0.62)
    assert decision.meta["spectator_score"]["selected_target"] == "JT"
    assert decision.meta["spectator_score"]["selected_score"] == pytest.approx(SMOKE_SCORE)
    assert decision.confidence != decision.meta["spectator_score"]["selected_score"]
    assert decision.meta["final_action"]["action"] == "SWITCH"
    assert decision.meta["final_action"]["target"] == "JT"
    assert decision.meta["rule_priority"]["min_dwell"] is False
    assert decision.meta["dual_story"] is True
    assert decision.meta["dual_story_basis"] == "shorter_t_contact"
    assert distributions["editorial_pov"] == "JT"
    assert decision.meta["watchlist"][0]["pov"] == "malbsMd"
    assert "line_overtake" in decision.meta["watchlist"][0]["upgrade_conditions"]
    assert decision.meta["story"]["committed"] is True
    assert decision.meta["story"]["pov"] == "JT"
    assert decision.meta["story"]["alt_story"]["pov"] == "malbsMd"
    assert decision.meta["model_distributions"]["model"] == DEFAULT_MODEL

    call = client.calls[0]
    assert call["model"] == DEFAULT_MODEL
    questions = call["questions"]
    assert questions["B1_pov_choice"]["type"] == "choice"
    assert list(questions["B1_pov_choice"]["criteria"]) == ["malbsMd", "JT", "NAF", "Grim"]
    assert "t_contact_s=5.0" in questions["B1_pov_choice"]["criteria"]["JT"]
    assert "B2_spectator_value" not in questions
    assert "B3_switch_from_current" not in questions
    for pid in ("malbsMd", "JT", "NAF", "Grim"):
        score_q = questions[f"B2_score__{pid}"]
        assert score_q["type"] == "score"
        assert pid in score_q["instructions"]
        assert score_q["criteria"][0].startswith("Quiet")
    assert "B3_noul_to__Grim" not in questions
    jt_noul = questions["B3_noul_to__JT"]["instructions"]
    assert "LEAVE Grim" in jt_noul
    assert "follow JT" in jt_noul
    assert "malbsMd" not in jt_noul
    assert call["state"]["tree_a"]["match_id"] == "liquid-vs-nrg-m2-mirage"
    assert "does not see the Choice" in call["state"]["question_binding"]
    assert any(ev.type == "jev_choice" and ev.player_id == "JT" for ev in decision.candidate_events)


def test_low_noul_keeps_current_pov():
    class DictClient:
        def system_one(self, state, questions, **kwargs):
            answers = {}
            for qid, question in questions.items():
                if question["type"] == "choice":
                    answers[qid] = {
                        "type": "choice",
                        "choice": "malbsMd",
                        "confidence": 0.4,
                        "probabilities": dict(SMOKE_PROBS),
                    }
                elif question["type"] == "score":
                    answers[qid] = {
                        "type": "score",
                        "score": SMOKE_SCORE,
                        "confidence": 0.5,
                        "probabilities": {},
                        "legend": {},
                    }
                elif question["type"] == "noul":
                    answers[qid] = {"type": "noul", "noul": 0.2}
            return {"model": DEFAULT_MODEL, "answers": answers}

    engine = JevEditorialEngine(client=DictClient())
    decision = engine.decide(_r1_state(pov_started_tick=0))
    assert decision.action == "KEEP"
    assert decision.target_player_id == "Grim"
    assert "JEV_NOUL" in decision.reason_codes
    assert "MIN_DWELL" not in decision.reason_codes
    assert "DUAL_STORY" in decision.reason_codes
    assert decision.meta["model_distributions"]["editorial_pov"] == "JT"
    assert decision.meta["model_distributions"]["nouls"]["JT"] == pytest.approx(0.2)
    assert decision.meta["story"]["committed"] is False
    assert decision.confidence == pytest.approx(0.4)


def test_min_dwell_keeps_even_when_noul_is_high():
    engine = JevEditorialEngine(client=FakeClient(_smoke_spec()))
    state = _r1_state(pov_started_tick=0)
    state.meta["pov_started_tick"] = state.tick - 10
    decision = engine.decide(state)
    assert decision.action == "KEEP"
    assert decision.target_player_id == "Grim"
    assert "MIN_DWELL" in decision.reason_codes
    assert "SWITCH_COST" in decision.reason_codes
    assert "JEV_NOUL" not in decision.reason_codes
    assert decision.meta["model_distributions"]["nouls"]["JT"] == pytest.approx(SMOKE_NOUL)
    assert decision.meta["model_distributions"]["editorial_pov"] == "JT"
    assert "MIN_DWELL" in decision.meta["rule_priority"]["codes"]
    assert decision.meta["final_action"]["desired_target"] == "JT"


def test_low_score_suppresses_switch():
    engine = JevEditorialEngine(client=FakeClient(_smoke_spec(score=0.4, noul=0.9)))
    decision = engine.decide(_r1_state(pov_started_tick=0))
    assert decision.action == "KEEP"
    assert "JEV_SCORE" in decision.reason_codes
    assert decision.target_player_id == "Grim"


def test_clear_choice_winner_skips_dual_story():
    probs = {"malbsMd": 0.80, "JT": 0.10, "NAF": 0.05, "Grim": 0.05}
    engine = JevEditorialEngine(
        client=FakeClient(_smoke_spec(probabilities=probs, noul=0.8))
    )
    decision = engine.decide(_r1_state(pov_started_tick=0))
    assert decision.action == "SWITCH"
    assert decision.target_player_id == "malbsMd"
    assert "DUAL_STORY" not in decision.reason_codes
    assert decision.meta["dual_story"] is False
    assert decision.meta["dual_story_basis"] == "choice"
    assert decision.meta["watchlist"] == []


def test_line_overtake_prefers_hotter_line_inside_dual_story():
    tree_a, tree_b = _load_pair()
    for line in tree_a["lines"]:
        if line["line_id"] == "mid":
            line["p_first_contact"] = 0.90
        if line["line_id"] == "B_apps":
            line["p_first_contact"] = 0.20
    state = game_state_from_tree_a(tree_a, tree_b=tree_b, pov_started_tick=0)
    engine = JevEditorialEngine(client=FakeClient(_smoke_spec()))
    decision = engine.decide(state)
    assert decision.action == "SWITCH"
    assert decision.target_player_id == "malbsMd"
    assert decision.meta["dual_story"] is True
    assert decision.meta["dual_story_basis"] == "line_overtake"
    assert decision.meta["watchlist"][0]["pov"] == "JT"


def test_gunfire_breaks_the_shorter_contact_default():
    state = _r1_state(pov_started_tick=0)
    state.recent_events.append(
        EventRecord(tick=state.tick - 5, type="weapon_fire", player_id="malbsMd")
    )
    engine = JevEditorialEngine(client=FakeClient(_smoke_spec()))
    decision = engine.decide(state)
    assert decision.target_player_id == "malbsMd"
    assert decision.action == "SWITCH"
    assert decision.meta["dual_story_basis"] == "gunfire"


def test_clutch_overrides_noul_and_dwell():
    state = _r1_state(pov_started_tick=0)
    state.meta["pov_started_tick"] = state.tick
    for player in state.players:
        player.alive = player.id in {"malbsMd", "Grim", "nitr0"}
    engine = JevEditorialEngine(client=FakeClient(_smoke_spec(noul=0.1, score=0.2)))
    decision = engine.decide(state)
    assert decision.action == "SWITCH"
    assert decision.target_player_id == "malbsMd"
    assert "CLUTCH" in decision.reason_codes
    assert "MIN_DWELL" not in decision.reason_codes
    assert decision.meta["rule_priority"]["clutch"] is True
    assert decision.meta["final_action"]["target"] == "malbsMd"
    assert decision.meta["story"]["why"] == "clutch"


def test_trade_window_and_ping_pong_flag_keep():
    engine = JevEditorialEngine(client=FakeClient(_smoke_spec()))
    traded = _r1_state(pov_started_tick=0)
    traded.meta["trade_window"] = True
    kept = engine.decide(traded)
    assert kept.action == "KEEP"
    assert "TRADE_WINDOW" in kept.reason_codes

    engine.reset()
    bouncing = _r1_state(pov_started_tick=0)
    bouncing.meta["ping_pong_risk"] = True
    kept = engine.decide(bouncing)
    assert kept.action == "KEEP"
    assert "PING_PONG" in kept.reason_codes
    assert "SWITCH_COST" in kept.reason_codes


def test_ping_pong_history_blocks_return_switch():
    specs = [
        _smoke_spec(probabilities={"JT": 0.80, "Grim": 0.20}),
        _smoke_spec(probabilities={"Grim": 0.80, "JT": 0.20}),
        _smoke_spec(probabilities={"JT": 0.80, "Grim": 0.20}),
    ]
    engine = JevEditorialEngine(client=FakeClient(specs))
    first = _r1_state(current_pov="Grim", pov_started_tick=0)
    first.tick = 1000
    d1 = engine.decide(first)
    assert d1.action == "SWITCH"
    assert d1.target_player_id == "JT"

    second = _r1_state(current_pov="JT", pov_started_tick=0)
    second.tick = 1040
    d2 = engine.decide(second)
    assert d2.action == "SWITCH"
    assert d2.target_player_id == "Grim"

    third = _r1_state(current_pov="Grim", pov_started_tick=0)
    third.tick = 1080
    d3 = engine.decide(third)
    assert d3.action == "KEEP"
    assert d3.target_player_id == "Grim"
    assert "PING_PONG" in d3.reason_codes

    engine.reset()
    d4 = engine.decide(third)
    assert d4.action == "SWITCH"
    assert d4.target_player_id == "JT"


def test_dual_story_does_not_alternate_inside_the_band():
    """Close probabilities must not bounce the camera off the committed story."""
    flipped = {"malbsMd": 0.52, "JT": 0.48, "NAF": 0.0, "Grim": 0.0}
    engine = JevEditorialEngine(
        client=FakeClient(
            [
                _smoke_spec(),
                _smoke_spec(probabilities=flipped, nouls={"malbsMd": 0.99, "JT": 0.99, "NAF": 0.99}),
            ]
        )
    )
    first = engine.decide(_r1_state(pov_started_tick=0))
    assert first.action == "SWITCH"
    assert first.target_player_id == "JT"

    second_state = _r1_state(current_pov="JT", pov_started_tick=0)
    second_state.tick = first.tick + 32
    second = engine.decide(second_state)
    assert second.action == "KEEP"
    assert second.target_player_id == "JT"
    assert "STORY_HOLD" in second.reason_codes
    assert "PING_PONG" not in second.reason_codes
    assert second.meta["story"]["pov"] == "JT"
    assert second.meta["story"]["alt_story"]["pov"] == "malbsMd"
    assert second.meta["watchlist"][0]["pov"] == "malbsMd"
    assert "next_recheck" in second.meta["story"]


def test_dead_pov_ignores_dwell_and_low_noul():
    engine = JevEditorialEngine(client=FakeClient(_smoke_spec(noul=0.1, score=0.2)))
    state = _r1_state(pov_started_tick=0)
    state.meta["pov_started_tick"] = state.tick
    state.meta["trade_window"] = True
    grim = state.player_by_id("Grim")
    assert grim is not None
    grim.alive = False
    decision = engine.decide(state)
    assert decision.action == "SWITCH"
    assert decision.target_player_id != "Grim"
    assert "DEAD_POV" in decision.reason_codes
    assert "MIN_DWELL" not in decision.reason_codes
    assert "TRADE_WINDOW" not in decision.reason_codes


def test_missing_tree_a_does_not_call_client():
    class Boom:
        def system_one(self, *args, **kwargs):
            raise AssertionError("client should not be called")

    state = GameState(tick=1, t_sec=0.0, current_pov="Grim", meta={})
    engine = JevEditorialEngine(client=Boom())
    with pytest.raises(JevEditorialConfigError, match="tree_a"):
        engine.decide(state)


def test_missing_api_key_does_not_touch_network(monkeypatch):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    engine = JevEditorialEngine()
    with pytest.raises(JevEditorialConfigError, match="TYPESAFE_API_KEY"):
        engine.decide(_r1_state())


def test_missing_sdk_raises_install_error(monkeypatch):
    monkeypatch.setenv("TYPESAFE_API_KEY", "local-test-key")
    monkeypatch.setitem(sys.modules, "typesafe_sdk", None)
    engine = JevEditorialEngine()
    with pytest.raises(InstallError, match="typesafe-sdk"):
        engine.decide(_r1_state())


def test_smoke_cli_without_key_exits_cleanly(monkeypatch, capsys):
    monkeypatch.delenv("TYPESAFE_API_KEY", raising=False)
    code = main(["--tree-a", str(TREE_A_PATH), "--tree-b", str(TREE_B_PATH)])
    captured = capsys.readouterr()
    assert code == 2
    assert "TYPESAFE_API_KEY" in captured.err
    assert captured.out == ""
