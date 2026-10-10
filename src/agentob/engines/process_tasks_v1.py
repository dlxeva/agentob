"""Opt-in causal process/task experiment; proximity never implies visibility.

No tick, player-name or match-specific policy. The engine receives a causal
snapshot, proposes a camera, and credits only subsequent observed exposure.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import asdict, dataclass
from math import hypot

from agentob.engines.rule_baseline import RuleBaselineConfig, RuleBaselineEngine, _Choice, _Guard
from agentob.models import Decision, EventRecord, GameState, Player


@dataclass
class ProcessTaskConfig:
    hard_floor_ticks: int = 128
    shown_goal_ticks: int = 128
    defense_ttl_ticks: int = 256
    handoff_ttl_ticks: int = 192
    wait_ticks: int = 512
    signal_window_ticks: int = 128
    context_window_ticks: int = 640
    enemy_range: float = 1200.0
    teammate_range: float = 1000.0
    ambiguity_distance: float = 32.0


@dataclass
class _Task:
    id: str
    kind: str
    participants: list[str]
    target: str
    goal: str
    entered_tick: int
    expires_tick: int
    evidence: list[dict]
    max_support_tick: int
    status: str = "pending"
    shown_ticks: int = 0
    completed_tick: int | None = None


_UTILITIES = frozenset({"flashbang", "smokegrenade", "hegrenade", "incgrenade", "molotov"})


def _weapon(value: object) -> str:
    return str(value or "").lower().removeprefix("weapon_").replace(" ", "")


def _distance(a: Player, b: Player) -> float:
    return hypot(a.x - b.x, a.y - b.y)


def _gun(player: Player) -> bool:
    weapon = _weapon(player.weapon)
    return bool(weapon) and weapon not in _UTILITIES and not any(
        item in weapon for item in ("knife", "c4", "bomb", "grenade", "flashbang")
    )


class ProcessTaskEngine(RuleBaselineEngine):
    """Two arms sharing the same hard floor, with optional observable tasks."""
    name = "process_tasks_v1"

    def __init__(self, recipe: str = "tasks", config: ProcessTaskConfig | None = None) -> None:
        if recipe not in {"control", "tasks"}:
            raise ValueError("recipe must be control or tasks")
        super().__init__(RuleBaselineConfig())
        self.recipe = recipe
        self.task_config = config or ProcessTaskConfig()
        self.reset()

    def reset(self) -> None:
        super().reset()
        self._previous_tick: int | None = None
        self._round: int | None = None
        self._observed: str | None = None
        self._observed_started: int | None = None
        self._exposures: list[tuple[int, int, str]] = []
        self._task: _Task | None = None
        self._closed: list[dict] = []
        self._seen_events: set[tuple] = set()
        self._anchor: tuple[float, float, float] | None = None
        self._progress_tick: int | None = None
        self._audit: dict = {}
        self._sequence = 0

    def decide(self, state: GameState) -> Decision:
        if any(event.tick > state.tick for event in state.recent_events):
            raise ValueError("future recent_events are not causal")
        reset_reason = None
        if self._round is not None and state.round != self._round:
            reset_reason = "round_changed"
        elif self._previous_tick is not None and state.tick < self._previous_tick:
            reset_reason = "time_backwards"
        if reset_reason:
            self.reset()
        self._round = state.round
        self._audit = {
            "recipe": self.recipe, "branch": "rule", "observed_facts": [],
            "derived_process": [], "transitions": [], "fulfilled_goals": [],
            "deferred_reason": None, "max_support_tick": state.tick,
            "viewer_quality_verified": False, "visibility": "unknown",
            "reset_reason": reset_reason,
        }
        self._observe(state)
        if self.recipe == "tasks":
            self._update_process(state)
        # RuleBaseline updates its history when it proposes a switch. Preserve
        # the history anchored to actual observations instead of that proposal.
        observed_history = deepcopy(self._hist)
        result = super().decide(state)
        self._hist = observed_history
        self._hist.last_tick = state.tick
        self._previous_tick = state.tick
        self._audit["task"] = asdict(self._task) if self._task else None
        self._audit["fulfilled_goals"] = deepcopy([row for row in self._closed if row["status"] == "fulfilled"][-8:])
        self._audit["hard_floor_ticks"] = self.task_config.hard_floor_ticks
        self._audit["observed_pov"] = state.current_pov
        self._audit["observed_dwell_ticks"] = state.tick - (self._observed_started if self._observed_started is not None else state.tick)
        result.meta["process_task"] = deepcopy(self._audit)
        return result

    def confirm_camera(self, state: GameState) -> None:
        """Confirm actual execution at the decision tick, without a new decision.

        Only a trusted executor/observer calls this after applying the camera.
        A proposal by itself never starts a shot or fulfils a task.
        """
        if self._previous_tick != state.tick or self._round != state.round:
            raise ValueError("camera confirmation must match last decision tick and round")
        if not state.pov_is_live(state.current_pov):
            raise ValueError("camera confirmation requires a live stable player id")
        if any(event.tick > state.tick for event in state.recent_events):
            raise ValueError("future recent_events are not causal")
        # _observe sees a zero-length interval. It records the newly observed
        # camera and resets its start tick, but credits no proposed exposure.
        self._observe(state)
        self._hist.last_tick = state.tick
        self._previous_tick = state.tick

    def _observe(self, state: GameState) -> None:
        previous = self._previous_tick
        if previous is not None and state.tick > previous and self._observed:
            self._exposures.append((previous, state.tick, self._observed))
            if self._task and self._task.status in {"pending", "showing"} and self._observed == self._task.target:
                interval = max(0, min(state.tick, self._task.expires_tick) - max(previous, self._task.entered_tick))
                self._task.shown_ticks += interval
                self._task.status = "showing"
                if self._task.shown_ticks >= self.task_config.shown_goal_ticks:
                    self._close("fulfilled", min(state.tick, self._task.expires_tick))
        self._exposures = [row for row in self._exposures if row[1] > state.tick - self.task_config.context_window_ticks]
        if state.current_pov != self._observed or self._observed_started is None:
            self._observed = state.current_pov
            self._observed_started = state.tick
            self._hist.pov_started_tick = state.tick
            if state.current_pov:
                self._hist.last_switch_tick = state.tick
                self._hist.recent_povs.append((state.tick, state.current_pov))
                self._hist.recent_povs = self._hist.recent_povs[-8:]
            self._anchor = None
            self._progress_tick = state.tick
        if self._task and self._task.status in {"pending", "showing"}:
            if not all(state.pov_is_live(pid) for pid in self._task.participants):
                self._close("cancelled_actor_unavailable", state.tick)
            elif state.tick >= self._task.expires_tick:
                self._close("expired", state.tick)

    def _close(self, status: str, tick: int) -> None:
        assert self._task is not None
        self._task.status = status
        self._task.completed_tick = tick
        summary = asdict(self._task)
        self._closed.append(summary)
        self._closed = self._closed[-32:]
        self._audit["transitions"].append({"task_id": self._task.id, "status": status, "tick": tick})

    def _event_actor(self, state: GameState, event: EventRecord) -> Player | None:
        if event.player_id:
            actor = state.player_by_id(event.player_id)
            if actor:
                return actor
        for key in ("user_steamid", "user_name", "attacker_name"):
            value = event.extra.get(key)
            if value is None:
                continue
            matches = [p for p in state.players if str(value) in {p.id, p.steamid, p.name}]
            if len(matches) == 1:
                return matches[0]
        return None

    def _enemy_distance(self, state: GameState, actor: Player) -> float:
        return min((_distance(actor, other) for other in state.alive_players() if other.team != actor.team), default=float("inf"))

    def _unique(self, ranked: list[tuple[float, Player]]) -> Player | None:
        ranked.sort(key=lambda item: item[0])
        if not ranked:
            return None
        if len(ranked) > 1 and ranked[1][0] - ranked[0][0] <= self.task_config.ambiguity_distance:
            self._audit["derived_process"].append({"kind": "ambiguous_candidates", "status": "hypothesis", "candidate_ids": [p.id for _, p in ranked], "visibility": "unknown"})
            return None
        return ranked[0][1]

    def _request(self, state: GameState, kind: str, target: Player, participants: list[str], evidence: list[dict], ttl: int) -> None:
        if self._task and self._task.status in {"pending", "showing"}:
            return
        self._sequence += 1
        self._task = _Task(
            id=f"r{state.round}-task{self._sequence}", kind=kind, participants=participants,
            target=target.id, goal=f"show_actual_subject_for_{self.task_config.shown_goal_ticks}_ticks",
            entered_tick=state.tick, expires_tick=state.tick + ttl,
            evidence=deepcopy(evidence), max_support_tick=max(row["tick"] for row in evidence),
        )
        self._audit["transitions"].append({"task_id": self._task.id, "status": "pending", "tick": state.tick})

    def _recent(self, state: GameState) -> list[EventRecord]:
        return [event for event in state.recent_events if state.tick - self.task_config.signal_window_ticks <= event.tick <= state.tick]

    def _update_process(self, state: GameState) -> None:
        cfg = self.task_config
        current = state.player_by_id(state.current_pov or "")
        recent = self._recent(state)
        facts: list[dict] = []
        signals: list[tuple[EventRecord, Player]] = []
        for event in recent:
            actor = self._event_actor(state, event)
            if actor and event.type == "weapon_fire":
                signals.append((event, actor))
                facts.append({"type": "weapon_fire", "tick": event.tick, "actor": actor.id, "weapon": _weapon(event.extra.get("weapon"))})
        self._audit["observed_facts"] = facts
        # World facts are independent of which player the camera currently shows.
        # Holding utility only yields an observational hypothesis, not a task.
        for holder in state.alive_players():
            if _weapon(holder.weapon) != "flashbang":
                continue
            enemies = self._enemy_distance(state, holder)
            teammates = [(self._enemy_distance(state, p), p) for p in state.alive_players(holder.team) if p.id != holder.id and _gun(p) and _distance(holder, p) <= cfg.teammate_range and self._enemy_distance(state, p) < enemies and self._enemy_distance(state, p) <= cfg.enemy_range]
            beneficiary = self._unique(teammates)
            if beneficiary:
                self._audit["derived_process"].append({"kind": "potential_support_setup", "status": "hypothesis", "actor": holder.id, "potential_beneficiary": beneficiary.id, "tick": state.tick, "visibility": "unknown", "intent_confirmed": False})
        # New signals are consumed once. An inferred beneficiary is based on
        # geometry at T, never on a later assistedflash/death annotation.
        new_signals = []
        for event, actor in signals:
            key = (event.tick, event.type, actor.id, _weapon(event.extra.get("weapon")))
            if key not in self._seen_events:
                new_signals.append((event, actor))
                self._seen_events.add(key)
        for event, actor in new_signals:
            if _weapon(event.extra.get("weapon")) != "flashbang":
                continue
            if not actor.alive:
                continue
            beneficiary = self._unique([(self._enemy_distance(state, p), p) for p in state.alive_players(actor.team) if p.id != actor.id and _gun(p) and _distance(actor, p) <= cfg.teammate_range and self._enemy_distance(state, p) <= cfg.enemy_range])
            if beneficiary:
                evidence = [{"type": "observed_flash_throw", "tick": event.tick, "actor": actor.id}, {"type": "proximity_support_hypothesis", "tick": state.tick, "beneficiary": beneficiary.id, "visibility": "unknown", "intent_confirmed": False}]
                self._audit["derived_process"].append({"kind": "observed_support_handoff", "status": "hypothesis", "actor": actor.id, "potential_beneficiary": beneficiary.id, "tick": state.tick, "throw_tick": event.tick, "visibility": "unknown", "intent_confirmed": False, "request_blocked_by_pending_task": self._task.id if self._task and self._task.status in {"pending", "showing"} else None})
                self._request(state, "support_handoff", beneficiary, [actor.id, beneficiary.id], evidence, cfg.handoff_ttl_ticks)
        for event, actor in new_signals:
            if actor.team != "T" or not actor.alive or _weapon(event.extra.get("weapon")) not in _UTILITIES:
                continue
            defense = self._unique([(_distance(actor, p), p) for p in state.alive_players("CT") if _distance(actor, p) <= cfg.enemy_range])
            if not defense:
                continue
            shown = sum(max(0, end - max(start, state.tick - cfg.context_window_ticks)) for start, end, pid in self._exposures if pid == defense.id)
            if shown >= cfg.shown_goal_ticks:
                continue
            evidence = [{"type": "observed_T_utility", "tick": event.tick, "actor": actor.id}, {"type": "nearby_defense_context_missing", "tick": state.tick, "defender": defense.id, "shown_ticks_last_10s": shown, "visibility": "unknown", "intent_confirmed": False}]
            self._request(state, "defense_context", defense, [actor.id, defense.id], evidence, cfg.defense_ttl_ticks)
        if not current or not current.alive:
            return
        meaningful = [event.tick for event in recent if event.type in {"weapon_fire", "player_hurt"} and (self._event_actor(state, event) == current or any(str(event.extra.get(key)) in {current.id, current.name, current.steamid} for key in ("attacker_name", "user_name", "attacker_steamid")))]
        if self._anchor is None:
            self._anchor = (current.x, current.y, current.yaw)
            self._progress_tick = state.tick
        ax, ay, yaw = self._anchor
        turn = abs((current.yaw - yaw + 180) % 360 - 180)
        if hypot(current.x - ax, current.y - ay) >= 64 or turn >= 20:
            self._anchor = (current.x, current.y, current.yaw)
            self._progress_tick = state.tick
        if meaningful:
            self._progress_tick = max(self._progress_tick or 0, max(meaningful))
            self._anchor = (current.x, current.y, current.yaw)
        quiet = state.tick - (self._progress_tick if self._progress_tick is not None else state.tick)
        self._audit["derived_process"].append({"kind": "waiting_unknown", "status": "hypothesis", "actor": current.id, "no_observed_progress_ticks": quiet, "waiting_value": "unknown", "tick": state.tick})
        if quiet < cfg.wait_ticks:
            return
        actors = {p.id: p for _, p in signals if p.id != current.id and p.alive and self._enemy_distance(state, p) <= cfg.enemy_range}
        alternative = self._unique([(self._enemy_distance(state, p), p) for p in actors.values()])
        if alternative:
            evidence = [{"type": "waiting_progress_unknown", "tick": state.tick, "actor": current.id}, *[{"type": "competing_observed_signal", "tick": e.tick, "actor": p.id, "weapon": _weapon(e.extra.get("weapon"))} for e, p in signals if p.id == alternative.id]]
            self._request(state, "waiting_alternative", alternative, [alternative.id], evidence, cfg.defense_ttl_ticks)

    def _choose(self, state, generated):
        rule = super()._choose(state, generated)
        task = self._task
        if self.recipe != "tasks" or not task or task.status not in {"pending", "showing"}:
            return rule
        if rule.p0 or rule.unit in {"global_clutch", "defuse", "plant"} or not state.pov_is_live(state.current_pov):
            self._audit["deferred_reason"] = "protected_rule_or_camera_recovery"
            return rule
        self._audit["branch"] = "task"
        return _Choice(task.target, 0.8, ["PROCESS_TASK", task.kind.upper()], "process_task", False, False)

    def _apply_switch_guards(self, state, preferred, preferred_score, current_score, **kwargs):
        current = state.current_pov
        dwell = state.tick - (self._observed_started if self._observed_started is not None else state.tick)
        if current and state.pov_is_live(current) and state.pov_is_live(preferred) and preferred != current and dwell < self.task_config.hard_floor_ticks:
            self._audit["deferred_reason"] = "shared_hard_floor"
            self._audit["hard_floor_blocked_target"] = preferred
            return _Guard("KEEP", current, ["PROCESS_HARD_FLOOR"], [], [])
        return super()._apply_switch_guards(state, preferred, preferred_score, current_score, **kwargs)
