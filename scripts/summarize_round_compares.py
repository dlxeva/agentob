#!/usr/bin/env python3
"""Summarize Rule vs Jev per-round compare dirs.

Clutch POV is scored only against independent global 1vX facts
(``StateBuilder`` alive counts, or an explicit clutch-facts JSON).
The most frequent post-plant POV is not a clutch. Reason codes are not a clutch.
Missing compare artifacts stay unknown; they are not zeros and not a live-compare success.

See ``docs/eval-metrics-v0.md``.
"""

from __future__ import annotations

from agentob.eval_metrics import main

if __name__ == "__main__":
    raise SystemExit(main())
