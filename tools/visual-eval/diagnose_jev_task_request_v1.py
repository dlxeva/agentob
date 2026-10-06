#!/usr/bin/env python3
"""One identical refused-request diagnostic; never resumes an effect trial."""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
spec=importlib.util.spec_from_file_location('jev_error_diagnostic_support',ROOT/'tools/visual-eval/run_jev_camera_task_probe_v1.py')
probe=importlib.util.module_from_spec(spec);sys.modules[spec.name]=probe;spec.loader.exec_module(probe)


def diagnose(out):
    dest=out/'request-74-diagnostic.json'
    if dest.exists():
        raise ValueError('Only one diagnostic attempt is allowed')
    requests=probe.read_lines(out/'requests.jsonl');responses=probe.read_lines(out/'responses.jsonl')
    record=requests[-1]
    if record['request_id']!=74 or responses[-1]['error_class']!='TypeSafeBadRequestError':
        raise ValueError('Only the recorded, refused request is allowed')
    if record['input_sha256']!=probe.digest([record['state'],record['questions']]):
        raise ValueError('Refused request changed')
    key=probe.read_local_key('/Users/hu/.hermes/.env')
    from typesafe_sdk import TypeSafeClient,RetryPolicy
    from typesafe_sdk._core.errors import extract_message
    result={'purpose':'engineering_error_diagnostic_not_effect_evaluation','replayed_request_id':74,
            'input_sha256':record['input_sha256'],'same_request_body':True,'sdk_retry_max':0,
            'implementation':probe.file_fact(Path(__file__))}
    # Record attempt before transport: do not silently repeat if interrupted.
    probe.dump(dest,{**result,'status':'started'})
    with TypeSafeClient(api_key=key,base_url='https://api.typesafe.ai',retry=RetryPolicy(max_retries=0),timeout=25) as client:
        try:
            response=client.system_one(record['state'],record['questions'],model=record['requested_model'])
            result.update(status='unexpected_success_not_used_in_effect_result',response=response.model_dump(mode='json'))
        except Exception as e:
            message=extract_message(getattr(e,'body',None))
            if message:
                message=message.replace(key,'[redacted]')[:1500]
            result.update(status='diagnosed_failure',error_class=type(e).__name__,http_status=getattr(e,'status',None),
                          server_message=message,cause_class=type(e.__cause__).__name__ if e.__cause__ else None)
    probe.dump(dest,result)
    print(probe.canonical({k:v for k,v in result.items() if k not in ('response','implementation')}))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--out',type=Path,required=True);args=p.parse_args();diagnose(args.out)
