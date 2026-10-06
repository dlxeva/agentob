"""Opt-in terminal adapter for the frozen known-death readability candidate.

A future empty roster is a supported end of this planning continuation. It
must not become an impossible camera state whose -inf value erases all valid
current choices. This adapter ends the finite continuation there, preserving
current liveness, permissions, dwell and inherited reward definitions.
"""

from __future__ import annotations

from collections.abc import Sequence

from agentob.engines.delayed_director import PlanningFrame
from agentob.engines.delayed_readability import KnownDeathDwellPlanner
from agentob.engines.lookahead_input import EventObservation, FutureWindow


TERMINAL_SAFE_VERSION = "terminal_safe_known_death_v1"
BASE_READABILITY_SOURCE_SHA256 = "90690a6cd50bee06bf96c7686e80a272f083e07174299546cb342722e72c9786"


class TerminalSafeKnownDeathPlanner(KnownDeathDwellPlanner):
    """Clip only empty future continuation; preserve all present guard inputs.

    The superclass still commits the single actual current choice. Subclasses
    may override _rewards normally; no source rewriting or monkeypatching is
    used. Empty current frames retain the parent's no-live-player behavior.
    """

    def decide(self, frame: PlanningFrame, future_frames: Sequence[PlanningFrame],
               window: FutureWindow, observed_events: Sequence[EventObservation] = ()) -> dict:
        c = self.config
        if window.publish_tick != frame.tick or window.requested_horizon_ticks != c.horizon_seconds*c.tick_rate:
            raise ValueError("window does not match this planner's publish clock and horizon")
        # Validate the entire input before clipping, including a tail that will
        # not affect the finite continuation. Cropping never hides bad inputs.
        supplied_frames = tuple(future_frames)
        previous_tick = frame.tick
        for future in supplied_frames:
            if future.tick == frame.tick:
                if future != frame:
                    raise ValueError("conflicting current planning frame")
                continue
            if (future.tick <= previous_tick or future.tick > window.cutoff_tick
                    or future.round_id != frame.round_id):
                raise ValueError("future frame is unordered, outside the window, or crosses rounds")
            previous_tick = future.tick
        boundary = next((event.tick + (1 if event.kind == "round_end" else 0)
                         for event in window.events if event.kind in {"round_end", "round_start"}),
                        window.cutoff_tick + 1)
        terminal_tick = next((future.tick for future in supplied_frames
                              if frame.tick < future.tick < boundary and not future.live_players), None)
        bounded_frames = supplied_frames
        bounded_window = window
        if terminal_tick is not None:
            bounded_frames = tuple(future for future in supplied_frames if future.tick < terminal_tick)
            events = tuple(event for event in window.events if event.tick <= terminal_tick)
            bounded_window = FutureWindow(window.publish_tick, window.requested_horizon_ticks,
                                          terminal_tick, events, events[-1].tick if events else None)
        result = super().decide(frame, bounded_frames, bounded_window, observed_events)
        result["meta"]["terminal_safety"] = {
            "version": TERMINAL_SAFE_VERSION,
            "base_readability_source_sha256": BASE_READABILITY_SOURCE_SHA256,
            "applied": terminal_tick is not None,
            "terminal_frame_tick": terminal_tick,
            "original_authorized_cutoff_tick": window.cutoff_tick,
            "continuation_cutoff_tick": bounded_window.cutoff_tick,
            "discarded_future_frame_count": len(supplied_frames)-len(bounded_frames),
            "terminal_support_tick": terminal_tick,
            "current_roster_preserved": True,
        }
        result["engine"] = TERMINAL_SAFE_VERSION
        if terminal_tick is not None:
            # The empty future frame is genuine support for the chosen finite
            # continuation, even though it is excluded from the DP target grid.
            result["meta"]["lookahead"]["max_support_tick"] = max(
                result["meta"]["lookahead"]["max_support_tick"], terminal_tick)
            result["reason_codes"] = [*result["reason_codes"], "future_empty_roster_terminal"]
        return result
