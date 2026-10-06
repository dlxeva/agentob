#!/usr/bin/env python3
"""Manual clock/GSI single-step integration; no native control or future plan."""
import argparse
import json
from pathlib import Path
import time
from urllib.request import urlopen
from urllib.parse import urlparse

from agentob.cs2_realtime import CausalDemoFeed, ProbeClock, RealtimeDirector


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--derived', type=Path, required=True)
    parser.add_argument('--probe-url', default='http://127.0.0.1:8799')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    if urlparse(args.probe_url).hostname != '127.0.0.1' or urlparse(args.probe_url).scheme != 'http':
        parser.error('Only the local GSI probe is supported')
    args.out.parent.mkdir(parents=True, exist_ok=True)
    runtime = RealtimeDirector(CausalDemoFeed.from_parquet(args.derived))
    print('单步联调，尚非自动接手。输入实际demo tick；暂停输入pause；跳转输入jump T；结束输入quit。')
    session = 'manual-1'
    while True:
        try:
            line = input('实际tick> ').strip()
            if line == 'quit':
                break
            with urlopen(args.probe_url + '/api/status', timeout=2) as response:
                observed = json.load(response)
            if observed.get('map', {}).get('name') != 'de_mirage':
                raise ValueError('请在CS2中播放同一份Mirage demo并等待GSI更新')
            last = observed.get('last_received_monotonic')
            age = time.monotonic() - last if last is not None else float('inf')
            paused = line == 'pause'
            jump = line.startswith('jump ')
            tick = (runtime.last_tick or 0) if paused else int(line.split()[-1])
            result = runtime.step(ProbeClock(tick, session, paused=paused, jump=jump),
                                  observed.get('observed', {}).get('steamid'), observation_age=age)
            with args.out.open('a', encoding='utf-8') as stream:
                stream.write(json.dumps(result, ensure_ascii=False, allow_nan=False) + '\n')
            print(json.dumps(result, ensure_ascii=False, indent=2))
        except (ValueError, OSError, EOFError, KeyboardInterrupt) as exc:
            print(f'未推进决策：{exc}')
            if isinstance(exc, (EOFError, KeyboardInterrupt)):
                break


if __name__ == '__main__':
    main()
