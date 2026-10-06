#!/usr/bin/env python3
"""Collect explicit probe output names only; generated token cfg never included."""
import argparse
import json
from pathlib import Path
import zipfile


def collect(directory, output):
    directory, output = Path(directory), Path(output)
    names = ('gsi.jsonl', 'decisions.jsonl', 'console-clock.txt', 'notes.txt')
    files = [directory / name for name in names if (directory / name).is_file()]
    if not files:
        raise ValueError('No probe results found')
    # A caller may supply raw GSI instead of our sanitized output. Strip auth
    # again at this boundary and reject malformed JSONL before writing a zip.
    def clean(value):
        if isinstance(value, dict):
            return {key: clean(item) for key, item in value.items() if key != 'auth'}
        if isinstance(value, list):
            return [clean(item) for item in value]
        return value
    payloads = {}
    for path in files:
        content = path.read_text(encoding='utf-8')
        if path.suffix == '.jsonl':
            content = ''.join(json.dumps(clean(json.loads(line)), ensure_ascii=False, allow_nan=False) + '\n'
                              for line in content.splitlines() if line.strip())
        payloads[path.name] = content
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in payloads.items():
            archive.writestr(name, content)
        archive.writestr('scope.json', json.dumps({'kind': 'phase2-probe-results',
                        'native_clock_verified': False, 'automatic_takeover_verified': False}))
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('run_directory', type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    print(collect(args.run_directory, args.out))


if __name__ == '__main__':
    main()
