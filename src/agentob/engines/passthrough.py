"""Passthrough engine — always KEEP current POV or first alive (sanity)."""

from __future__ import annotations

from agentob.models import Decision, GameState


class PassthroughEngine:
    name = "passthrough"

    def reset(self) -> None:
        return None

    def decide(self, state: GameState) -> Decision:
        target = state.current_pov
        if target is None or state.player_by_id(target) is None or not state.player_by_id(target).alive:
            alive = state.alive_players()
            target = alive[0].id if alive else (state.players[0].id if state.players else "UNKNOWN")
        action = "KEEP" if target == state.current_pov else "SWITCH"
        return Decision(
            tick=state.tick,
            t_sec=state.t_sec,
            action=action,
            target_player_id=target,
            reason_codes=["PASSTHROUGH"],
            confidence=1.0,
            story_id=state.story.story_id if state.story else None,
        )
