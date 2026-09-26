"""Pydantic models for GameState and Decision (schema v0)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


Team = Literal["CT", "T"]
Phase = Literal["freeze", "live", "planted", "over", "warmup"]
BombState = Literal["carried", "dropped", "planted", "defusing", "exploded", "defused"]
Action = Literal["KEEP", "SWITCH"]


class Player(BaseModel):
    id: str
    steamid: str | None = None
    name: str | None = None
    team: Team
    alive: bool = True
    hp: float = 100.0
    armor: float = 0.0
    helmet: bool = False
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0
    pitch: float = 0.0
    yaw: float = 0.0
    weapon: str | None = None
    has_defuser: bool = False
    is_defusing: bool = False
    flash_duration: float = 0.0
    money: int = 0
    inventory: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    role: str | None = None


class Bomb(BaseModel):
    state: BombState = "carried"
    carrier_id: str | None = None
    site: str | None = None
    plant_tick: int | None = None
    defuser_id: str | None = None


class Story(BaseModel):
    story_id: str
    started_tick: int
    protagonist: str


class EventRecord(BaseModel):
    tick: int
    type: str
    player_id: str | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class Score(BaseModel):
    ct: int = 0
    t: int = 0


class GameState(BaseModel):
    """Causal snapshot at a decision tick (must only contain info ≤ tick)."""

    tick: int
    t_sec: float
    map: str = "de_dust2"
    round: int = 1
    phase: Phase = "live"
    round_clock: float | None = None
    bomb: Bomb = Field(default_factory=Bomb)
    score: Score = Field(default_factory=Score)
    players: list[Player] = Field(default_factory=list)
    recent_events: list[EventRecord] = Field(default_factory=list)
    current_pov: str | None = None
    story: Story | None = None
    tags: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)

    def player_by_id(self, player_id: str) -> Player | None:
        for p in self.players:
            if p.id == player_id:
                return p
        return None

    def alive_players(self, team: Team | None = None) -> list[Player]:
        out = [p for p in self.players if p.alive]
        if team is not None:
            out = [p for p in out if p.team == team]
        return out

    def alive_counts(self) -> tuple[int, int]:
        """Return (ct_alive, t_alive)."""
        return len(self.alive_players("CT")), len(self.alive_players("T"))

    def pov_is_live(self, pov: str | None) -> bool:
        """True when this POV names a player who is still in the state and alive."""
        if not pov:
            return False
        player = self.player_by_id(pov)
        return player is not None and player.alive


class CandidateEvent(BaseModel):
    type: str
    score: float = 0.0
    player_id: str | None = None


class Decision(BaseModel):
    tick: int
    t_sec: float
    action: Action
    target_player_id: str
    candidate_events: list[CandidateEvent] = Field(default_factory=list)
    reason_codes: list[str] = Field(default_factory=list)
    confidence: float = 0.5
    story_id: str | None = None
    # Set by engines that need an id in decisions.jsonl (JevEditorial uses "jev").
    engine: str | None = None
    # Explainability. Jev keeps rule_priority, model distributions, spectator
    # scores, and final_action separate. confidence is the Choice model's
    # own confidence, not a spectator score.
    meta: dict[str, Any] = Field(default_factory=dict)
