#!/usr/bin/env python3
"""Reuse bounded frozen inputs for distinct, preregistered process objectives."""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('process_probe_support',ROOT/'tools/visual-eval/run_delayed_readability_probe.py')
probe=importlib.util.module_from_spec(spec)
sys.modules[spec.name]=probe
spec.loader.exec_module(probe)
from agentob.engines.delayed_process import ProcessObjectivePlanner


def run(base, out, recipe, *, render=True):
    base,out=Path(base).resolve(),Path(out).resolve()
    if recipe not in ProcessObjectivePlanner.RECIPES:
        raise ValueError('Unknown recipe')
    extra=tuple(probe.runner.replay.fingerprint(p) for p in (
        Path(__file__),ROOT/'src/agentob/engines/delayed_process.py',
        ROOT/'src/agentob/engines/delayed_terminal_safe.py',
        ROOT/'docs/research/delayed-process-prereg-v1.md'))
    before=probe.KnownDeathDwellPlanner
    try:
        probe.KnownDeathDwellPlanner=lambda config:ProcessObjectivePlanner(config,recipe=recipe)
        receipt=probe.run(base,out,render=False)
    finally:
        probe.KnownDeathDwellPlanner=before
    for fact in extra:
        probe.runner.renderer.check_source(fact)
    receipt.update(kind='process_objective_probe',recipe=recipe,
        single_factor={'control':'terminal safety only; real normal-grid choices equal old known-death control',
                      'handoff':'assist-linked flash helper preparation and executor expression reward',
                      'evidence_prior':'remove reference bias only in unsupported reference/positive competition frames'}[recipe],
        inherited_readability='known-death new-entry guard retained, all frozen Config weights unchanged')
    receipt['implementation'].extend(extra)
    label={'control':'终场安全控制','handoff':'投闪助攻过程候选','evidence_prior':'竞争事实参考偏好候选'}[recipe]
    study=json.loads((out/'study.json').read_text())
    world=json.loads((out/'study-world.json').read_text())
    study['meta']['review_version']='process-'+recipe+'-v1'
    for h in (0,5,10,30):
        key=f'h{h}';study['tracks'][key]['label']=f'未来{h}秒 · {label}'
        study['results']['tracks'][key]['label']=study['tracks'][key]['label']
        rows=probe.runner.replay.read_jsonl(out/f'decisions_{key}.jsonl')
        audits=[r['meta']['process_objective']for r in rows]
        receipt['execution_audits'][key]['process_chain_observations']=sum(len(a['chains'])for a in audits)
        receipt['execution_audits'][key]['reference_preference_removals']=sum(len(a['reference_preferences_removed'])for a in audits)
        for row in rows:
            audit=row['meta']['process_objective']
            assert audit['recipe']==recipe
            assert all(x['max_support_tick']<=row['meta']['lookahead']['authorized_cutoff_tick']
                       for x in audit['chains']+audit['reference_preferences_removed'])
        if recipe=='control':
            prior=base.parent/('safe-entry-'+base.name.removeprefix('verified-'))/f'decisions_{key}.jsonl'
            if not prior.is_file():
                raise ValueError('Missing old same-input readability control')
            fact=probe.runner.replay.fingerprint(prior)
            old=probe.runner.replay.read_jsonl(prior)
            choices=lambda rows:[(r['tick'],r['round'],r['action'],r['target_player_id'])for r in rows]
            if choices(old)!=choices(rows):
                raise ValueError('Terminal adapter changed normal real-data control')
            receipt['source_files'].append(fact)
            receipt['execution_audits'][key]['actual_choices_equal_old_readability']=True
    world['directorTracks']=study['tracks']
    (out/'study.json').write_text(json.dumps(study,ensure_ascii=False,separators=(',',':')))
    (out/'study-world.json').write_text(json.dumps(world,ensure_ascii=False,separators=(',',':')))
    for f in receipt['source_files']+receipt['implementation']:
        probe.runner.renderer.check_source(f)
    (out/'probe-receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n')
    if render:
        probe.runner.renderer.build(out/'study.json',out/'study-world.json',out/'review')
    print(json.dumps({'recipe':recipe,'out':str(out),'metrics':receipt['metrics']},ensure_ascii=False),flush=True)
    return receipt


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base',type=Path,required=True)
    parser.add_argument('--out',type=Path,required=True)
    parser.add_argument('--recipe',choices=sorted(ProcessObjectivePlanner.RECIPES),required=True)
    parser.add_argument('--no-render',action='store_true')
    args=parser.parse_args()
    run(args.base,args.out,args.recipe,render=not args.no_render)
