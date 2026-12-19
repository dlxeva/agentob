"""VOD ↔ demo time calibration from the on-screen round timer.

Model: vod_seconds = tick / tickrate + A_r, one offset A_r per round (absorbs
stream drift, cuts and pauses between rounds).

Each timer read (vod time v, displayed remaining d) taken during round r with
freeze_end tick F_r gives x = v - (round_time - d) - F_r / tickrate. With a
``ceil`` display, the true remaining time lies in (d-1, d], so A_r ∈ (x-1, x];
reads across a round intersect to a sub-second interval.

No round-number OCR is needed: every read is tried against every round, the
true offset forms the dominant cluster (vote), and each read is assigned to the
round that lands on it. Bomb-countdown and freeze-time reads fall outside the
cluster and are discarded.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from agentob.pro_ob.demo_side import RoundWindow


@dataclass
class Calibration:
    mode: str
    tickrate: int
    global_offset_s: float
    per_round: dict[int, float] = field(default_factory=dict)
    per_round_n: dict[int, int] = field(default_factory=dict)
    per_round_width_s: dict[int, float] = field(default_factory=dict)
    n_reads: int = 0
    n_used: int = 0
    notes: list[str] = field(default_factory=list)

    def offset(self, rnd: int | None) -> float:
        if rnd is not None and rnd in self.per_round:
            return self.per_round[rnd]
        return self.global_offset_s

    def to_dict(self) -> dict:
        return {
            "mode": self.mode, "tickrate": self.tickrate,
            "global_offset_s": round(self.global_offset_s, 3),
            "per_round_offset_s": {str(k): round(v, 3) for k, v in sorted(self.per_round.items())},
            "per_round_reads": {str(k): v for k, v in sorted(self.per_round_n.items())},
            "per_round_interval_width_s": {str(k): round(v, 3) for k, v in sorted(self.per_round_width_s.items())},
            "n_timer_reads": self.n_reads, "n_reads_used": self.n_used, "notes": self.notes,
        }


def _mode(xs: np.ndarray, bin_s: float = 0.5) -> float:
    lo, hi = xs.min(), xs.max()
    edges = np.arange(lo - bin_s, hi + 2 * bin_s, bin_s)
    h, e = np.histogram(xs, bins=edges)
    k = np.convolve(h, [1, 2, 1], mode="same")  # 1.5 s window: one ceil-quantisation step
    i = int(np.argmax(k))
    c = (e[i] + e[i + 1]) / 2
    near = xs[np.abs(xs - c) <= 1.5]
    return float(np.median(near)) if near.size else float(c)


def fit_from_timer(reads: list[tuple[float, float]], rounds: list[RoundWindow], tickrate: int = 64,
                   round_time_s: float = 115.0, convention: str = "ceil", tolerance_s: float = 3.0,
                   min_reads: int = 3) -> Calibration:
    """reads: (vod_seconds, displayed_remaining_seconds)."""
    shift = 0.0 if convention == "ceil" else 1.0
    cal = Calibration("auto", tickrate, float("nan"), n_reads=len(reads))
    by_round = {r.round: r for r in rounds}
    open_reads = set(range(len(reads)))
    used = 0
    first_mode = None
    # Iterate: the densest offset cluster first (normally the whole match), then
    # what is left (rounds after a stream cut / pause). Removing calibrated rounds
    # and requiring round order keeps wrong read↔round pairings from winning later.
    for _ in range(len(rounds)):
        def window_ok(v: float, rr: int) -> bool:
            prev = [k for k in cal.per_round if k < rr]
            nxt = [k for k in cal.per_round if k > rr]
            if prev:
                p = max(prev)
                if v < by_round[p].end_tick / tickrate + cal.per_round[p] - 1.0:
                    return False
            if nxt:
                q = min(nxt)
                if v > by_round[q].freeze_end_tick / tickrate + cal.per_round[q] + 1.0:
                    return False
            return True

        cands = []  # (x, read_idx, round)
        for i in open_reads:
            v, d = reads[i]
            elapsed = round_time_s - d
            if elapsed < -0.5:
                continue
            for r in rounds:
                if r.round in cal.per_round:
                    continue
                live = (r.end_tick - r.freeze_end_tick) / tickrate
                if elapsed > live + 1.5:
                    continue  # round was already over by then
                if not window_ok(v, r.round):
                    continue
                cands.append((v - elapsed - r.freeze_end_tick / tickrate, i, r.round))
        if not cands:
            break
        xs = np.array([c[0] for c in cands])
        g = _mode(xs)
        if first_mode is None:
            first_mode = g
        best: dict[int, tuple[float, int]] = {}
        for x, i, r in cands:
            if abs(x - g) <= tolerance_s and (i not in best or abs(x - g) < abs(best[i][0] - g)):
                best[i] = (x, r)
        per: dict[int, list[tuple[float, int]]] = {}
        for i, (x, r) in best.items():
            per.setdefault(r, []).append((x, i))
        accepted = 0
        for r, lst in sorted(per.items()):
            a = np.array([x for x, _ in lst])
            keep = np.abs(a - np.median(a)) <= 1.5  # local re-centre (per-round drift)
            a = a[keep]
            if a.size < max(min_reads, 8):
                continue
            lo = np.quantile(a, 0.9) - 1.0 + shift
            hi = np.quantile(a, 0.1) + shift
            if lo <= hi:
                cal.per_round[r] = float((lo + hi) / 2)
                cal.per_round_width_s[r] = float(hi - lo)
            else:
                cal.per_round[r] = float(np.median(a) - 0.5 + shift)
                cal.per_round_width_s[r] = float("nan")
                cal.notes.append(f"round {r}: inconsistent reads, used median")
            cal.per_round_n[r] = int(a.size)
            used += int(a.size)
            accepted += 1
            open_reads -= {i for _, i in lst}
        if not accepted:
            break
    if first_mode is None:
        cal.notes.append("no usable timer reads")
        return cal
    g = first_mode
    cal.n_used = used
    cal.global_offset_s = float(np.median(list(cal.per_round.values()))) if cal.per_round else g - 0.5 + shift
    missing = [r.round for r in rounds if r.round not in cal.per_round]
    if missing:
        cal.notes.append(f"rounds without own offset (use global): {missing}")
    vals = np.array(list(cal.per_round.values()))
    if vals.size >= 2 and vals.max() - vals.min() > 2.0:
        cal.notes.append(f"per-round offsets span {vals.max() - vals.min():.2f}s (stream cut / pause?)")
    return cal


def fixed(offset_s: float, tickrate: int, per_round: dict[int, float] | None = None) -> Calibration:
    return Calibration("fixed", tickrate, float(offset_s), per_round=dict(per_round or {}))
