#!/usr/bin/env python3
"""Separate typed-flash semantic correction; all old sources remain frozen."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import sys
from threading import RLock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
spec = importlib.util.spec_from_file_location('verified_handoff_support', ROOT / 'tools/visual-eval/run_delayed_process_probe.py')
process = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = process
spec.loader.exec_module(process)

from agentob.engines.delayed_verified_handoff import VerifiedFlashHandoffPlanner
from agentob.engines.lookahead_support_v2 import EventWindowSource

_ADAPTER_LOCK = RLock()


def run(base, out, *, render=True):
    base, out = Path(base).resolve(), Path(out).resolve()
    extra = [process.probe.runner.replay.fingerprint(p) for p in (
        Path(__file__), ROOT / 'src/agentob/engines/delayed_verified_handoff.py',
        ROOT / 'src/agentob/engines/lookahead_support_v2.py',
        ROOT / 'docs/research/verified-flash-handoff-prereg-v2.md')]
    with _ADAPTER_LOCK:
        old_planner = process.ProcessObjectivePlanner
        old_source = process.probe.runner.EventWindowSource
        try:
            process.ProcessObjectivePlanner = VerifiedFlashHandoffPlanner
            process.probe.runner.EventWindowSource = EventWindowSource
            receipt = process.run(base, out, 'handoff', render=False)
        finally:
            process.ProcessObjectivePlanner = old_planner
            process.probe.runner.EventWindowSource = old_source
    for fact in extra:
        process.probe.runner.renderer.check_source(fact)
    receipt['implementation'].extend(extra)
    receipt.update(kind='raw_verified_flash_handoff_v2',
        single_factor='Require explicit raw assistedflash true for extra handoff reward; original base rewards and all guards unchanged',
        event_projection_version='raw_assistedflash_v2', adapter_restored=True)
    study = json.loads((out / 'study.json').read_text())
    world = json.loads((out / 'study-world.json').read_text())
    study['meta']['review_version'] = 'verified-flash-handoff-v2'
    for h in (0, 5, 10, 30):
        key = f'h{h}'
        label = f'未来{h}秒 · 源事件确认闪助攻接棒（研究）'
        study['tracks'][key]['label'] = label
        study['results']['tracks'][key]['label'] = label
        rows = process.probe.runner.replay.read_jsonl(out / f'decisions_{key}.jsonl')
        for row in rows:
            audit = row['meta']['process_objective']
            for chain in audit['chains']:
                if chain['association'] != 'raw_verified_flash_assist_not_verified_intent':
                    raise ValueError('Unverified extra handoff chain')
                if chain['max_support_tick'] > row['meta']['lookahead']['authorized_cutoff_tick']:
                    raise ValueError('Out-of-window flash support')
    world['directorTracks'] = study['tracks']
    (out / 'study.json').write_text(json.dumps(study, ensure_ascii=False, separators=(',', ':')))
    (out / 'study-world.json').write_text(json.dumps(world, ensure_ascii=False, separators=(',', ':')))
    for fact in receipt['source_files'] + receipt['implementation']:
        process.probe.runner.renderer.check_source(fact)
    (out / 'probe-receipt.json').write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
    if render:
        process.probe.runner.renderer.build(out / 'study.json', out / 'study-world.json', out / 'review')
    print(json.dumps({'out': str(out), 'version': 'verified-flash-handoff-v2', 'metrics': receipt['metrics']}, ensure_ascii=False), flush=True)
    return receipt


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base', type=Path, required=True)
    parser.add_argument('--out', type=Path, required=True)
    parser.add_argument('--no-render', action='store_true')
    args = parser.parse_args()
    run(args.base, args.out, render=not args.no_render)
