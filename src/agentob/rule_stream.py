"""Causal Rule worker. One self-contained player snapshot plus event deltas per step."""
from agentob.engines.rule_baseline import RuleBaselineEngine
from agentob.state_builder import StateBuilder
from agentob.stream_maps import DEFAULT_MAP, check_map


class RuleStream:
    def __init__(self, map_name=None):
        self.map_name = check_map(map_name) if map_name is not None else None
        self.last = -1
        self.events = []
        self.current = None
        self.round = None

    def accept(self, packet):
        t = packet["tick"]
        if type(t) is not int or t != self.last + 32 and not (self.last == -1 and t == 0):
            raise ValueError("missing, duplicate or unordered snapshot")
        world = check_map(packet.get("map_name", self.map_name or DEFAULT_MAP))
        if self.map_name is not None and world != self.map_name:
            raise ValueError("map changed within a match")
        rows = packet["players"]
        events = packet["events"]
        if any(r["tick"] not in (t, t-8) or r["tick"] < 0 for r in rows):
            raise ValueError("unexpected player sample")
        missing = not any(r["tick"] == t for r in rows)
        boundary = t == 0 or any(e["event_name"] == "round_start" for e in events)
        if missing and not (packet.get("allow_empty_boundary") is True and boundary):
            raise ValueError("missing current player frame")
        if any(not self.last < r["tick"] <= t for r in events):
            raise ValueError("event outside causal delta")
        self.map_name = world
        self.events.extend(events)
        # Score history plus current-round bomb history and recent event context.
        if any(e["event_name"] == "round_start" for e in events):
            self.events = [e for e in self.events if e["tick"] >= t-320 or e["event_name"] == "round_end"]
        if missing:
            # No player evidence. Isolate the gap from both rounds.
            self.last, self.round, self.current = t, None, None
            return dict(tick=t, round=0, live=[], target_player_id=None, empty_boundary=True)
        state = StateBuilder.from_frames(rows, self.events, map_name=world).at(t)
        if state.round != self.round:
            self.round = state.round
            self.engine = RuleBaselineEngine()
            self.current = None
        live = sorted(p.id for p in state.players if p.alive)
        state.current_pov = self.current
        decision = self.engine.decide(state) if live else None
        self.current = decision.target_player_id if decision else None
        if live and self.current not in live:
            raise ValueError(f"invalid Rule target at {t}")
        self.last = t
        return dict(tick=t, round=state.round, live=live, target_player_id=self.current)
