"""Golden check for the R1–R6 audit CSVs, plus a decisions-jsonl scorer.

The CSV baseline is the pre-Candidate-Set Rule review. It is not a target
for CLEAR_P0. No .dem and no TYPESAFE_API_KEY.
"""

from __future__ import annotations

from agentob.eval_preroll import (
    FIRST_BLOOD_BASELINE,
    Death,
    default_audit_dir,
    evaluate_preroll,
    golden_mismatches,
    load_csv,
    pov_at,
    summarize_precontact_csv,
    summarize_preroll_csv,
)


def test_audit_csv_matches_published_first_blood_and_nearest_pair_tables():
    audit = default_audit_dir()
    preroll = summarize_preroll_csv(load_csv(audit / "rule_kill_preroll_eval.csv"))
    precontact = summarize_precontact_csv(load_csv(audit / "oracle_kill_precontact.csv"))
    assert golden_mismatches(preroll, precontact) == []
    assert preroll.rounds == [1, 2, 3, 4, 5, 6]
    by_lead = {item.seconds: (item.hits, item.total) for item in preroll.first_blood}
    assert by_lead == FIRST_BLOOD_BASELINE
    assert by_lead[3] == (0, 6)
    assert by_lead[2] == (3, 6)
    assert by_lead[1] == (3, 6)
    kills = {item.seconds: item for item in preroll.kills}
    assert kills[3].hits == 19 and kills[3].total == 47
    assert kills[2].hits == 23
    assert kills[1].hits == 24
    assert precontact["horizons"]["1"]["pair_hit_pct"] == 42.6
    assert precontact["horizons"]["1"]["median_actual_rank"] == 3


def test_evaluate_preroll_from_decisions_without_a_demo():
    decisions = [
        {"tick": 1000, "target_player_id": "Spectator"},
        {"tick": 3000, "target_player_id": "Killer"},
    ]
    # Death at 3000+64. −1s lands on tick 3000 (Killer). −2s lands before that.
    deaths = [Death(round=1, tick=3000 + 64, attacker="Killer", victim="Victim")]
    report = evaluate_preroll(decisions, deaths, tick_rate=64)
    scores = {item.seconds: (item.hits, item.total) for item in report.first_blood}
    assert scores[1] == (1, 1)
    assert scores[2] == (0, 1)
    assert scores[3] == (0, 1)
    assert pov_at(decisions, 3000) == "Killer"
    assert pov_at(decisions, 2999) == "Spectator"
    assert report.kills[0].total == 1
