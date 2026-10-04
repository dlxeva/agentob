"""Research-only target replacement from a previously frozen causal player rank.

This does not train a switch policy. Protected Rule choices remain intact;
ordinary replacements bind to their own current event/POV scores. The regressor
score only orders players. Explicit legacy mode preserves the old diagnostic.
No default engine registration is changed.
"""
from __future__ import annotations

from dataclasses import replace
import math
from typing import Any, Mapping

from agentob.candidates import GeneratedCandidate, rank_contact_set
from agentob.engines.rule_baseline import RuleBaselineConfig, RuleBaselineEngine, _Choice, _from_event
from agentob.models import Decision, GameState

MENU_LEVELS = ("pid", "contact", "engine")
ARMS = ("frozen_menu_guarded", "own_menu_guarded")
SELECTION_POLICIES = ("event_preserving", "legacy_target_replace")


def ordinary_choice(state: GameState, generated: list[GeneratedCandidate],
                    player: str, base: _Choice) -> tuple[_Choice, dict[str, Any]] | None:
    """Bind a ranked player to its own current, ordinary event and score.

    Participants alone do not certify a POV. An alternative must be an explicit
    POV option; its expression score replaces the primary player's score.
    """
    matches = []
    for event in generated:
        if event.priority != "P1" or event.decision_unit not in {"early_round", "initiative"}:
            continue
        if not event.valid_from_tick <= state.tick <= event.valid_until_tick:
            continue
        choice = _from_event(event)
        if choice.p0 or choice.clear_p0 or choice.contact_override:
            continue
        option = next((opt for opt in event.pov_options if opt.player_id == player), None)
        if event.player_id != player and option is None:
            continue
        score = choice.score if event.player_id == player else option.expression
        if not math.isfinite(score) or not 0 <= score <= 1:
            continue
        matches.append((event, replace(choice, player_id=player, score=score), option))
    if not matches:
        return None
    # Keep the Rule unit when possible, then choose a stable supported event.
    matches.sort(key=lambda item: (item[0].decision_unit != base.unit, -item[1].score,
                                   item[0].decision_unit, item[0].type, item[0].player_id or ""))
    event, choice, option = matches[0]
    return replace(choice, reasons=[*choice.reasons, "FROZEN_VALUE_TARGET"]), {
        "type": event.type, "unit": event.decision_unit, "priority": event.priority,
        "primary_player": event.player_id, "target": player,
        "valid_from_tick": event.valid_from_tick, "valid_until_tick": event.valid_until_tick,
        "score_source": "event_primary_score" if event.player_id == player else "target_pov_expression",
        "score": choice.score, "evidence": list(option.evidence if option else event.evidence),
    }


def own_menus(generated: list[GeneratedCandidate], rule_desired: str) -> dict[str, list[str]]:
    """Same three menu definitions as the frozen exporter, using this arm's history."""
    contacts = rank_contact_set(generated)

    def options(items: list[GeneratedCandidate]) -> set[str]:
        out: set[str] = set()
        for item in items:
            ids = {opt.player_id for opt in item.pov_options if opt.player_id}
            out.update(ids or set(item.participants))
            if not ids and item.player_id:
                out.add(item.player_id)
        return out

    target = {rule_desired} if rule_desired else set()
    # Frozen menus are explicitly unknown if there are no generated candidates.
    if not generated:
        return {"pid": [], "contact": [], "engine": []}
    pid = {item.player_id for item in contacts if item.player_id} | target
    contact = options(contacts) | target
    engine = options(generated) | contact | target
    return {key: sorted(value) for key, value in
            (("pid", pid), ("contact", contact), ("engine", engine))}


class FrozenValueEngine(RuleBaselineEngine):
    """Opt-in event-bound ranking under unchanged Rule guards."""

    def __init__(self, rankings: Mapping[int, dict[str, Any]], *,
                 arm: str, menu_level: str = "pid",
                 selection_policy: str = "event_preserving",
                 config: RuleBaselineConfig | None = None) -> None:
        if arm not in ARMS or menu_level not in MENU_LEVELS or selection_policy not in SELECTION_POLICIES:
            raise ValueError("Invalid frozen replay arm or menu level")
        super().__init__(config)
        self.rankings = rankings
        self.arm = arm
        self.menu_level = menu_level
        self.selection_policy = selection_policy
        self._trace: dict[str, Any] = {}

    def reset(self) -> None:
        super().reset()
        self._trace = {}

    def _choose(self, state: GameState, generated: list[GeneratedCandidate]) -> _Choice:
        base = super()._choose(state, generated)
        record = self.rankings.get(state.tick)
        if record is None or record.get("tick") != state.tick:
            raise ValueError(f"Missing exact frozen ranking at tick {state.tick}")
        base_desired = base.player_id or self._fallback_target(state)
        dynamic = own_menus(generated, base_desired)
        frozen = record.get("menus") or {}
        known = bool(record.get("menu_known"))
        reference = {level: sorted(frozen.get(level) or []) for level in MENU_LEVELS}
        selected_menu = reference[self.menu_level] if self.arm == ARMS[0] else dynamic[self.menu_level]
        menu_known = known if self.arm == ARMS[0] else bool(generated)
        menu_set = set(selected_menu)
        ranking = record.get("ranking") or []
        rejected = [row["player"] for row in ranking
                    if row["player"] in menu_set and not state.pov_is_live(row["player"])]
        eligible = [row for row in ranking
                    if row["player"] in menu_set and state.pov_is_live(row["player"])]
        selected = eligible[0] if menu_known and eligible else None
        proposal = selected
        protected = bool(base.p0 or base.clear_p0 or base.contact_override)
        binding = None
        applied = base
        rejected_unsupported = []
        block_reason = None
        if self.selection_policy == "event_preserving":
            if protected:
                selected = None
                block_reason = "protected_rule_event"
            elif selected:
                selected = None
                for row in eligible:
                    if row["player"] == base_desired:
                        selected = row
                        break
                    supported = ordinary_choice(state, generated, row["player"], base)
                    if supported is not None:
                        applied, binding = supported
                        selected = row
                        break
                    rejected_unsupported.append(row["player"])
                if selected is None:
                    block_reason = "no_supported_ordinary_event"
        elif selected:
            applied = replace(base, player_id=selected["player"],
                              reasons=[*base.reasons, "FROZEN_VALUE_TARGET"])
        fallback = ("unknown_menu" if not menu_known else
                    "no_feature_players" if not ranking else
                    "no_live_ranked_menu_player" if not proposal else None)
        self._trace = {
            "arm": self.arm, "menu_level": self.menu_level,
            "selection_policy": self.selection_policy,
            "frozen_status": record.get("status"), "menu_known": menu_known,
            "reference_menu_known": known, "reference_menus": reference,
            "own_menus": dynamic, "selected_menu": selected_menu,
            "menu_differences": {
                level: {
                    "own_only": sorted(set(dynamic[level]) - set(reference[level])),
                    "reference_only": sorted(set(reference[level]) - set(dynamic[level])),
                } for level in MENU_LEVELS
            },
            "rule_desired_on_own_history": base_desired,
            "original_choice": {
                "target": base.player_id, "desired": base_desired, "unit": base.unit,
                "p0": base.p0, "clear_p0": base.clear_p0,
                "contact_override": base.contact_override,
            },
            "learned_deviates_from_original_p0_target": bool(
                selected and base.p0 and base.player_id and selected["player"] != base.player_id),
            "p0_semantic_boundary": ("Protected Rule choices retained whole; replacements bind to a live ordinary event POV. Visual expression unverified."
                                     if self.selection_policy == "event_preserving" else
                                     "Legacy target replacement inherits Rule event semantics; unverified."),
            "proposal_target": proposal["player"] if proposal else None,
            "proposal_deviates_from_original_p0_target": bool(
                proposal and base.p0 and base.player_id and proposal["player"] != base.player_id),
            "p0_protected": protected and self.selection_policy == "event_preserving",
            "replacement_applied": applied.player_id != base.player_id,
            "replacement_block_reason": block_reason,
            "rejected_unsupported_ordinary_players": rejected_unsupported,
            "applied_choice": {"target": applied.player_id, "score": applied.score,
                               "unit": applied.unit, "p0": applied.p0,
                               "clear_p0": applied.clear_p0, "contact_override": applied.contact_override,
                               "reasons": list(applied.reasons)},
            "ordinary_event_binding": binding,
            "learned_selected": selected["player"] if selected else None,
            "learned_score": selected["score"] if selected else None,
            "learned_rank": selected["rank"] if selected else None,
            "rejected_nonlive_ranked_players": rejected,
            "fallback_reason": fallback,
            "heuristic_choice_score": base.score,
            "applied_heuristic_choice_score": applied.score,
            "heuristic_current_score": self._current_story_score(state),
            "score_boundary": ("GBDT orders targets only; protected Rule choices or bound target-specific P1 scores drive unchanged guards."
                               if self.selection_policy == "event_preserving" else
                               "Legacy: GBDT orders targets only; original Rule heuristic scores and P0 flags drive guards."),
            "ranking_kind": "frozen_causal_player_ranking",
        }
        return applied

    def decide(self, state: GameState) -> Decision:
        decision = super().decide(state)
        decision.engine = self.arm
        original = self._trace["original_choice"]
        self._trace["final_deviates_from_original_p0_target"] = bool(
            original["p0"] and original["target"]
            and decision.target_player_id != original["target"])
        self._trace["final_p0_deviation_guard_reasons"] = (
            list(decision.meta["final_action"]["blocked_by"])
            if self._trace["final_deviates_from_original_p0_target"] else [])
        if self.selection_policy == "event_preserving":
            # Input story belongs to the current camera and must remain intact
            # while guards run. Commit the output story to the actual target.
            story = state.story
            new_story = story is None or story.protagonist != decision.target_player_id
            if new_story:
                story_id = f"cam:{decision.target_player_id}"
                started_tick = state.tick
            else:
                story_id, started_tick = story.story_id, story.started_tick
            decision.story_id = story_id
            decision.meta["story"] = {
                "committed": new_story, "current_story": story_id,
                "started_tick": started_tick, "pov": decision.target_player_id,
                "boundary": "Actual camera continuity only; no claim of visible event expression",
            }
        decision.meta["frozen_value"] = dict(self._trace)
        return decision
