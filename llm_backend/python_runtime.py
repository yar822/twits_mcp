"""Interpreter routing at the stable launcher boundary; never edits frozen jobs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

SCHEMA = 'llm-python-runtime-v1'
RECEIPT = 'launcher_python_runtime.json'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def validate(binding):
    if binding.get('schema') != SCHEMA:
        raise ValueError('Unknown LLM Python runtime schema')
    executable = Path(binding['executable'])
    if not executable.is_absolute() or not executable.is_file():
        raise ValueError('Dedicated LLM Python executable is missing')
    if 'executable_sha256' in binding and digest(executable) != binding['executable_sha256']:
        raise ValueError('Frozen LLM Python executable changed; audited continuation required')
    return executable


def select(project, run, *, new=False):
    """Only new preparations follow configuration. Old runs have no new default."""
    if new:
        path = Path(project) / 'config/llm_runtime.json'
    else:
        path = Path(run) / RECEIPT
        if path.exists():
            if digest(path) != path.with_suffix('.sha256').read_text().strip():
                raise ValueError('LLM Python runtime receipt changed')
    if not path.exists():
        return None
    binding = json.loads(path.read_bytes())
    validate(binding)
    return binding


def dispatch(binding, module, arguments):
    """Return None in the selected interpreter, otherwise a finite child exit code."""
    if binding is None:
        return None
    executable = validate(binding)
    # Compare the real interpreter, not a venv redirector with a shared base.
    actual = Path(getattr(sys, '_base_executable', sys.executable)).resolve()
    if actual == executable.resolve():
        return None
    return subprocess.run([str(executable), '-m', module, *arguments], check=False).returncode


def record(run, binding):
    if binding is None:
        return
    executable = validate(binding)
    actual = Path(getattr(sys, '_base_executable', sys.executable)).resolve()
    if actual != executable.resolve():
        raise ValueError('Preparation did not use the selected LLM interpreter')
    receipt = dict(schema=SCHEMA, executable=str(executable.resolve()),
                   executable_sha256=digest(executable), python_version=sys.version,
                   prefix=sys.prefix, recorded_at_utc=datetime.now(timezone.utc).isoformat())
    path = Path(run) / RECEIPT
    with path.open('x', encoding='utf8') as stream:
        stream.write(json.dumps(receipt, indent=2) + '\n')
    with path.with_suffix('.sha256').open('x', encoding='ascii') as stream:
        stream.write(digest(path) + '\n')


def executable_for_run(run):
    binding = select(None, run)
    return str(validate(binding)) if binding else sys.executable
