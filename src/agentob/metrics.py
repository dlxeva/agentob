"""Evaluation metric stubs — ping-pong rate, dwell distribution, etc."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from agentob.models import Decision


@dataclass
class PingPongResult:
    switches: int
    ping_pong_pairs: int
    rate: float


@dataclass
class DwellResult:
    mean_ticks: float
    median_ticks: float
    min_ticks: int
    max_ticks: int
    n_segments: int


def ping_pong_rate(
    decisions: list[Decision],
    *,
    window_ticks: int = 128,
) -> PingPongResult:
    """Count A→B→A style rapid POV oscillations within window_ticks."""
    switches = [d for d in decisions if d.action == "SWITCH"]
    ping = 0
    recent: list[tuple[int, str]] = []
    for d in switches:
        for t, pov in recent:
            if d.tick - t <= window_ticks and pov == d.target_player_id:
                # returned to a recently left POV
                ping += 1
                break
        if recent:
            recent.append((d.tick, d.target_player_id))
        else:
            recent.append((d.tick, d.target_player_id))
        recent = [(t, p) for t, p in recent if d.tick - t <= window_ticks]
    n = max(1, len(switches))
    return PingPongResult(switches=len(switches), ping_pong_pairs=ping, rate=ping / n)


def dwell_stats(decisions: list[Decision]) -> DwellResult:
    """Approximate dwell from consecutive KEEP/SWITCH segments."""
    if not decisions:
        return DwellResult(0.0, 0.0, 0, 0, 0)
    segments: list[int] = []
    seg_start = decisions[0].tick
    current = decisions[0].target_player_id
    for d in decisions[1:]:
        if d.action == "SWITCH" and d.target_player_id != current:
            segments.append(d.tick - seg_start)
            seg_start = d.tick
            current = d.target_player_id
    segments.append(decisions[-1].tick - seg_start + 1)
    segments = [s for s in segments if s > 0]
    if not segments:
        return DwellResult(0.0, 0.0, 0, 0, 0)
    ordered = sorted(segments)
    mid = len(ordered) // 2
    median = (
        ordered[mid]
        if len(ordered) % 2 == 1
        else (ordered[mid - 1] + ordered[mid]) / 2
    )
    return DwellResult(
        mean_ticks=sum(segments) / len(segments),
        median_ticks=float(median),
        min_ticks=min(segments),
        max_ticks=max(segments),
        n_segments=len(segments),
    )


def action_histogram(decisions: list[Decision]) -> dict[str, int]:
    return dict(Counter(d.action for d in decisions))
