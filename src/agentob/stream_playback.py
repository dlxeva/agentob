"""Player-side transport. Workers see only pipe packets at their own clock."""
import time

from agentob.window_stream import Relay, STEP, RATE


class Playback:
    def __init__(self, source, rule, plan, horizon, roster):
        self.source = iter(source)
        self.rule, self.plan = rule, plan
        self.relay = Relay(horizon)
        self.ids = {name: sid for sid, name in roster.items()}
        if len(self.ids) != len(roster):
            raise ValueError("duplicate names")
        self.delay = 30 if horizon else 0
        self.pending = self.actual = self.current_round = None
        self.grid = -STEP
        self.exhausted = False

    def pump(self, tick, observed=None):
        p = tick // STEP * STEP
        while self.grid < p:
            self.grid += STEP
            while self.relay.arrived < self.grid + self.delay * RATE and not self.exhausted:
                packet = next(self.source, None)
                if packet is None:
                    self.exhausted = True
                    break
                frame = self.rule(packet)
                self.relay.ingest(dict(frame, events=packet["events"]))
            if self.grid > self.relay.arrived:
                raise BufferError("playback past stream end")
            batch = self.relay.release(self.grid)
            if self.grid != p or observed is None:
                self.plan(dict(batch, skip=True))
            else:
                return self.plan(dict(batch, camera=[observed, self.entered]))
        return None

    def step(self, tick, sid, names, round_no, alive, now=None):
        now = time.monotonic() if now is None else now
        if names.get(sid) is None or self.ids.get(names[sid]) != sid:
            raise ValueError("unmatched observation")
        if self.actual != sid or self.current_round != round_no:
            self.entered = tick // STEP * STEP
        self.current_round, self.actual = round_no, sid
        # A pending request can still be confirmed by a late GSI packet
        # after the last parsed snapshot. Never read or plan past that snapshot.
        if self.pending and self.exhausted and tick // STEP * STEP > self.relay.arrived:
            row = None
        else:
            row = self.pump(tick, names[sid])
        audit = dict(tick=tick, clock_source="cs2_hud", horizon=self.relay.horizon,
                     publish=self.grid, arrived=self.relay.arrived, cutoff=self.relay.sent,
                     support=row["support"] if row else None)
        if self.pending:
            target, sent, prior = self.pending
            if now - sent > 2:
                raise RuntimeError("unconfirmed switch")
            if sid == target:
                status = "confirmed_at_clock_sample"
            elif target not in alive:
                status = "target_lost_reset"
            elif sid != prior:
                status = "manual_takeover_reset"
            else:
                return dict(audit, status="awaiting_confirmation")
            self.pending = None
            return dict(audit, status=status)
        name = row["target_player_id"] if row else None
        target = self.ids.get(name)
        if not target or target == sid or target not in alive:
            return dict(audit, status="keep_observed_camera", target_steamid=sid,
                        target_name=names[sid], held=name != names[sid])
        self.pending = (target, now, sid)
        return dict(audit, status="proposal_requires_manual_execution",
                    target_name=name, target_steamid=target)


class ServicePlayback(Playback):
    """Same observation and confirmation rules, decisions from a live_stream service.

    The service must run with --clock external. This side feeds frames only up to
    the playout tick plus the broadcast delay, as a delayed (or undelayed) feed would.
    """
    def __init__(self, source, sender, delay, horizon, roster):
        super().__init__(source, None, None, horizon, roster)
        if horizon > delay:
            raise ValueError("lookahead cannot exceed the broadcast delay")
        self.sender, self.delay = sender, delay

    def pump(self, tick, observed=None):
        p = tick // STEP * STEP
        row = None
        while self.grid < p:
            self.grid += STEP
            while self.relay.arrived < self.grid + self.delay * RATE and not self.exhausted:
                packet = next(self.source, None)
                if packet is None:
                    self.exhausted = True
                    break
                # Some demos lack the snapshot at a round boundary. Rule still rejects other gaps.
                self.sender.send(dict(packet, allow_empty_boundary=True))
                self.relay.arrived = packet["tick"]
            if self.grid > self.relay.arrived:
                raise BufferError("playback past stream end")
            seen = dict(camera=observed, since=self.entered) if self.grid == p and observed is not None else {}
            row = self.sender.playout(self.grid, **seen)
            self.relay.published, self.relay.sent = self.grid, row["cutoff"]
            if row["cutoff"] != min(self.relay.arrived, self.grid + self.relay.horizon * RATE):
                raise ValueError("service used a different lookahead window")
        return row if row and row["status"] == "decision" else None
