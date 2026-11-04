import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest
from llm_backend import python_runtime as runtime


def test_dispatch_uses_dedicated_executable_not_path(tmp_path, monkeypatch):
    target = tmp_path / 'python.exe'
    target.write_bytes(b'offline executable fixture')
    calls = []
    monkeypatch.setattr(subprocess, 'run', lambda command, **kw:
        calls.append((command, kw)) or SimpleNamespace(returncode=7))
    binding = dict(schema=runtime.SCHEMA, executable=str(target))
    assert runtime.dispatch(binding, 'worldview_judge.job', ['prepare', '--run', 'some run']) == 7
    assert calls == [([str(target), '-m', 'worldview_judge.job', 'prepare', '--run', 'some run'], {'check': False})]


def test_receipt_preserves_runtime_after_default_changes(tmp_path):
    config = tmp_path / 'config'
    config.mkdir()
    run = tmp_path / 'run'
    run.mkdir()
    actual = str(Path(sys._base_executable).resolve())
    profile = config / 'llm_runtime.json'
    profile.write_text(json.dumps(dict(schema=runtime.SCHEMA, executable=actual)))
    binding = runtime.select(tmp_path, run, new=True)
    assert runtime.dispatch(binding, 'unused', []) is None
    runtime.record(run, binding)
    profile.write_text(json.dumps(dict(schema=runtime.SCHEMA, executable='missing-python.exe')))
    assert runtime.executable_for_run(run) == actual
    with pytest.raises(ValueError, match='missing'):
        runtime.select(tmp_path, tmp_path / 'next', new=True)


def test_legacy_run_is_not_rebased(tmp_path):
    assert runtime.select(tmp_path, tmp_path) is None
    assert runtime.executable_for_run(tmp_path) == sys.executable


def test_corrupt_receipt_or_changed_binary_fails_closed(tmp_path):
    actual = str(Path(sys._base_executable).resolve())
    runtime.record(tmp_path, dict(schema=runtime.SCHEMA, executable=actual))
    path = tmp_path / runtime.RECEIPT
    receipt = json.loads(path.read_text())
    receipt['executable_sha256'] = '0' * 64
    path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match='receipt changed'):
        runtime.executable_for_run(tmp_path)
    path.with_suffix('.sha256').write_text(runtime.digest(path))
    with pytest.raises(ValueError, match='executable changed'):
        runtime.executable_for_run(tmp_path)


def test_dedicated_binding_cannot_be_recorded_from_other_interpreter(tmp_path):
    other = tmp_path / 'python.exe'
    other.write_bytes(b'fixture')
    with pytest.raises(ValueError, match='did not use'):
        runtime.record(tmp_path, dict(schema=runtime.SCHEMA, executable=str(other)))


def test_construction_saved_action_selects_receipt_runtime(tmp_path, monkeypatch):
    from worldview_create import job
    run = tmp_path / 'run'
    (run / 'runtime').mkdir(parents=True)
    bootstrap = run / 'runtime/bootstrap.py'
    bootstrap.write_text('offline fixture')
    manifest = run / 'preparation_manifest.json'
    manifest.write_text(json.dumps({'files': {'runtime/bootstrap.py': job.sha(bootstrap)}}))
    (run / 'preparation_manifest.sha256').write_text(job.sha(manifest))
    actual = str(Path(sys._base_executable).resolve())
    runtime.record(run, dict(schema=runtime.SCHEMA, executable=actual))
    calls = []
    monkeypatch.setattr(subprocess, 'run', lambda command, **kw:
        calls.append(command) or SimpleNamespace(returncode=0))
    assert job.frozen_action(run, 'construct', key_file=tmp_path / 'key') == 0
    assert calls[0][0] == actual
    assert calls[0][1:3] == ['-I', str(bootstrap)]
