#!/usr/bin/env python3
"""Build a source-only portable probe kit; never include datasets or credentials."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile


def build(root, output):
    root, output = Path(root), Path(output)
    files = set((root / 'src/agentob').rglob('*.py'))
    files.update((root / 'tools/cs2').glob('*.py'))
    files.add(root / 'tools/cs2/start_probe.cmd')
    for name in ('pyproject.toml', 'docs/cs2-phase2-test-kit-v1.md', 'docs/cs2-integration-plan-v1.md',
                 'docs/cs2-phase2-handoff-v1.md', 'tests/test_cs2_realtime.py', 'tests/test_cs2_phase2_probe.py', 'tests/test_cs2_result_pack.py'):
        files.add(root / name)
    if (root / 'LICENSE').is_file():
        files.add(root / 'LICENSE')
    payloads = {str(path.relative_to(root)).replace('\\', '/'): path.read_bytes()
                for path in sorted(files) if '__pycache__' not in path.parts and path.is_file()}
    payloads['README.md'] = (root / 'docs/cs2-phase2-test-kit-v1.md').read_bytes()
    payloads['.gitignore'] = b'data/\n.venv/\n__pycache__/\n*.pyc\n*.cfg\n*.egg-info/\n'
    manifest = {name: hashlib.sha256(content).hexdigest() for name, content in payloads.items()}
    payloads['SOURCE_MANIFEST.json'] = json.dumps(manifest, indent=2).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in payloads.items():
            archive.writestr(name, content)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    print(build(Path(__file__).resolve().parents[2], args.out))
