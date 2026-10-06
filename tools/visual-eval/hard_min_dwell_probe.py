"""Single-process, opt-in camera readability floor; production is unchanged.

The floor measures actual camera tenure, independent of editorial story age.
It precedes P0/contact bypasses, but preserves dead/invalid POV recovery and
time-travel guards. Do not run while another thread is using Rule engines.
"""
from contextlib import contextmanager

from agentob.engines.rule_baseline import RuleBaselineEngine, _Guard


@contextmanager
def enabled(min_ticks=128):
    """Apply a 2s floor at 64 tick/s, restoring the method even on failure."""
    if type(min_ticks) is not int or min_ticks <= 0:
        raise ValueError("min_ticks must be a positive integer")
    original = RuleBaselineEngine._apply_switch_guards
    token = object()

    def guarded(engine, state, preferred, preferred_score, current_score, **kwargs):
        current = state.current_pov
        old = getattr(engine, "_hard_min_dwell_probe_camera", None)
        fresh_round = old is None or old[0] is not token or old[1] != state.round
        changed = fresh_round or old[2] != current
        if changed:
            start = state.tick
            history = engine._hist
            # Only actual switches of this engine supply a camera start time.
            # An editorial story or an input meta override cannot age the shot.
            if (not fresh_round and history.recent_povs
                    and history.recent_povs[-1][1] == current
                    and history.last_switch_tick is not None):
                start = history.last_switch_tick
            elif (fresh_round and old is None and history.recent_povs
                  and history.recent_povs[-1] == (history.last_switch_tick, current)):
                start = history.last_switch_tick
            engine._hard_min_dwell_probe_camera = (token, state.round, current, start)
        else:
            start = old[3]
        time_travel = engine._hist.last_tick is not None and state.tick < engine._hist.last_tick
        if (current is not None and current != preferred
                and state.pov_is_live(current) and state.pov_is_live(preferred)
                and not time_travel and 0 <= state.tick - start < min_ticks):
            return _Guard("KEEP", current, ["HARD_MIN_DWELL"], [], [])
        return original(engine, state, preferred, preferred_score, current_score, **kwargs)

    try:
        RuleBaselineEngine._apply_switch_guards = guarded
        yield
    finally:
        RuleBaselineEngine._apply_switch_guards = original
