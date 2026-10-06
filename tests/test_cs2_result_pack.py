import importlib.util
import json
from pathlib import Path
import zipfile

import pytest

spec = importlib.util.spec_from_file_location('result_pack', Path(__file__).parents[1] / 'tools/cs2/collect_result.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def test_explicit_files_only_and_auth_removed(tmp_path):
    (tmp_path / 'gsi.jsonl').write_text(json.dumps({'auth': {'token': 'SECRET'}, 'payload': {'auth': {'token': 'NESTED'}, 'player': 'A'}}) + '\n')
    (tmp_path / 'gamestate_integration_agentob.cfg').write_text('SECRET')
    (tmp_path / 'other.private').write_text('SECRET')
    out = module.collect(tmp_path, tmp_path / 'results.zip')
    with zipfile.ZipFile(out) as archive:
        assert set(archive.namelist()) == {'gsi.jsonl', 'scope.json'}
        assert 'SECRET' not in archive.read('gsi.jsonl').decode()
        assert 'NESTED' not in archive.read('gsi.jsonl').decode()
    with pytest.raises(FileExistsError):
        module.collect(tmp_path, out)
