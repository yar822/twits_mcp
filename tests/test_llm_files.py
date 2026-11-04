import json
from pathlib import Path

import pytest

from llm_backend import files


def test_atomic_save_retries_denied_replace_without_losing_committed_data(tmp_path, monkeypatch):
    target = tmp_path / 'checkpoint.json'
    target.write_text('{"old": true}', encoding='utf8')
    original = Path.replace
    calls = []

    def replace(source, destination):
        calls.append(source)
        assert json.loads(target.read_text()) == {'old': True}
        if len(calls) < 3:
            raise PermissionError('sharing violation')
        return original(source, destination)

    monkeypatch.setattr(Path, 'replace', replace)
    monkeypatch.setattr(files.time, 'sleep', lambda delay: None)
    files.save(target, {'new': True})
    assert len(calls) == 3
    assert len(set(calls)) == 1
    assert json.loads(target.read_text()) == {'new': True}


def test_atomic_save_persistent_denial_is_bounded_and_preserves_both_files(tmp_path, monkeypatch):
    target = tmp_path / 'checkpoint.json'
    target.write_text('{"old": true}', encoding='utf8')
    calls = []

    def replace(source, destination):
        calls.append(source)
        raise PermissionError('persistent denial')

    monkeypatch.setattr(Path, 'replace', replace)
    monkeypatch.setattr(files.time, 'sleep', lambda delay: None)
    with pytest.raises(PermissionError):
        files.save(target, {'new': True})
    assert len(calls) == 9
    assert json.loads(target.read_text()) == {'old': True}
    assert json.loads(calls[-1].read_text()) == {'new': True}
