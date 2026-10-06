#!/usr/bin/env python3
"""Fixed historical cohort for process probes; invalid third match stays null."""
from __future__ import annotations
import argparse
import importlib.util
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('process_cohort_support',ROOT/'tools/visual-eval/run_delayed_cohort_readability.py')
probe=importlib.util.module_from_spec(spec);sys.modules[spec.name]=probe;spec.loader.exec_module(probe)
from agentob.engines.delayed_process import ProcessObjectivePlanner


def run(ident,recipe,out):
    if ident not in probe.ELIGIBLE or recipe not in ('handoff','evidence_prior'):
        raise ValueError('Only preregistered eligible matches and process recipes')
    eligibility=json.loads(probe.ELIGIBILITY.read_text())
    if (eligibility['records'][ident]['unique_epoch_conflicts']
            or eligibility['records']['hltv106791']['status']!='excluded_invalid_liveness'):
        raise ValueError('Changed cohort eligibility')
    implementation=probe.cohort.implementation_facts()+[probe.study.replay.fingerprint(p)for p in (
        Path(__file__),ROOT/'tools/visual-eval/run_delayed_cohort_readability.py',
        ROOT/'src/agentob/engines/delayed_readability.py',ROOT/'src/agentob/engines/delayed_terminal_safe.py',
        ROOT/'src/agentob/engines/delayed_process.py',ROOT/'docs/research/delayed-process-prereg-v1.md',probe.ELIGIBILITY)]
    old=probe.KnownDeathDwellPlanner
    try:
        probe.KnownDeathDwellPlanner=lambda config:ProcessObjectivePlanner(config,recipe=recipe)
        receipt=probe.run_match(ident,Path(out),implementation)
    finally:
        probe.KnownDeathDwellPlanner=old
    receipt.update(kind='process_objective_historical_cohort',recipe=recipe,
                   single_factor='process reward or reference bias; known-death readability + terminal adapter inherited',
                   excluded={'hltv106791':{'status':'excluded_invalid_liveness','metrics':None}})
    control=probe.DEFAULT_OUT/ident
    control_receipt=json.loads((control/'probe-receipt.json').read_text())
    receipt['source_files_before'].append(probe.study.replay.fingerprint(control/'probe-receipt.json'))
    receipt['process_vs_readability_control_deltas']={key:probe.metric_delta(value,control_receipt['metrics'][key])
         for key,value in receipt['metrics'].items()if key not in {'baseline','dwell'}}
    for fact in implementation+receipt['source_files_before']:
        probe.cohort.source_check(fact)
    (Path(out)/'probe-receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    return receipt


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--id',choices=probe.ELIGIBLE,required=True)
    p.add_argument('--recipe',choices=('handoff','evidence_prior'),required=True)
    p.add_argument('--out',type=Path,required=True)
    a=p.parse_args();run(a.id,a.recipe,a.out)
