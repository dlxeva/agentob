#!/usr/bin/env python3
"""Keep the fixed eligible cohort for a separate raw-flash semantic repair."""
from __future__ import annotations
import argparse
import importlib.util
import json
from pathlib import Path
import sys
from threading import RLock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
spec = importlib.util.spec_from_file_location('verified_flash_cohort_support', ROOT / 'tools/visual-eval/run_delayed_process_cohort.py')
process = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = process
spec.loader.exec_module(process)
from agentob.engines.delayed_verified_handoff import VerifiedFlashHandoffPlanner
from agentob.engines.lookahead_support_v2 import EventWindowSource
_LOCK = RLock()


def run(ident, out):
    out = Path(out).resolve()
    extra = [process.probe.study.replay.fingerprint(p) for p in (
        Path(__file__), ROOT / 'src/agentob/engines/delayed_verified_handoff.py',
        ROOT / 'src/agentob/engines/lookahead_support_v2.py',
        ROOT / 'docs/research/verified-flash-handoff-prereg-v2.md')]
    with _LOCK:
        old_planner = process.ProcessObjectivePlanner
        old_source = process.probe.study.EventWindowSource
        try:
            process.ProcessObjectivePlanner = VerifiedFlashHandoffPlanner
            process.probe.study.EventWindowSource = EventWindowSource
            receipt = process.run(ident, 'handoff', out)
        finally:
            process.ProcessObjectivePlanner = old_planner
            process.probe.study.EventWindowSource = old_source
    for fact in extra:
        process.probe.cohort.source_check(fact)
    receipt['implementation'].extend(extra)
    receipt.update(kind='raw_verified_flash_handoff_historical_v2',
        single_factor='raw assistedflash true required only for extra process reward; base weights and guards frozen',
        event_projection_version='raw_assistedflash_v2', adapter_restored=True)
    (out / 'probe-receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--id', choices=process.probe.ELIGIBLE, required=True)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    run(args.id, args.out)
