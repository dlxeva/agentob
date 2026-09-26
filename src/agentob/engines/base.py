"""DecisionEngine protocol — Rule / Jev / Learned share this contract."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from agentob.models import Decision, GameState


@runtime_checkable
class DecisionEngine(Protocol):
    """decide(state_≤T) -> Decision. Engines must not peek at future state."""

    name: str

    def decide(self, state: GameState) -> Decision:
        """Produce KEEP/SWITCH for the given causal GameState."""
        ...

    def reset(self) -> None:
        """Clear engine-local dwell / ping-pong memory between rounds or fixtures."""
        ...
