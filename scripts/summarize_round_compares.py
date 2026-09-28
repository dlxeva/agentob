#!/usr/bin/env python3
"""Validate compare artifacts, then summarize Rule vs Jev.

The input audit rejects missing or stale artifacts, duplicate or mismatched
ticks, inconsistent final decisions and mismatched world fingerprints.
Clutch scoring remains in eval_metrics and uses independent match facts.
Neither input integrity nor Rule/Jev agreement is a quality score.

Use --audit-only to write an input receipt without calculating metrics.
See docs/compare-input-integrity.md and docs/eval-metrics-v0.md.
"""
from __future__ import annotations

from agentob.compare_integrity import main

if __name__ == "__main__":
    raise SystemExit(main())
