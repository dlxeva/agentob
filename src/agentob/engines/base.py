"""DecisionEngine protocol — Rule / Jev / Learned share this contract."""

from __future__ import annotations

from typing import Protocol, runtime_checkable

from agentob.models import Decision, GameState

# Shared legality layer for a Rule-vs-Jev run. Bump when hard/soft semantics
# change. v1: dead POV, invalid target, and time travel are hard; min-dwell
# and ping-pong are soft and a clear P0 may override them. Jev-only score/noul
# blocks are not part of this version; they show up as suggested vs final.
SWITCH_GUARD_VERSION = "v1"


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
