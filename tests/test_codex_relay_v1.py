import json
import subprocess

import pytest

from llm_backend.adapters import codex_relay_v1 as adapter


class Scheduler:
    def __init__(self):
        self.calls = []

    def call(self, operation, *args):
        self.calls.append((operation, args))
        if operation == 'admit':
            return {'status': 'admitted', 'lease': {'id': 'lease'}}
        if operation == 'begin':
            return {'status': 'started', 'relay': {'release': 'relay-1.6.0'}}
        return {}


@pytest.mark.parametrize('failure,kind,status', [
    (None, 'http_complete', 'completed'),
    ('unexpected status 401 Unauthorized', 'protected_stop', 'provider_rejected'),
    ("You've hit your usage limit", 'protected_stop', 'provider_rejected'),
    ('unexpected status 429 Too Many Requests', 'rate_limited', 'provider_rejected'),
    ('connection interrupted', 'uncertain_delivery', 'unknown'),
    ('timeout', 'uncertain_delivery', 'unknown'),
])
def test_codex_turn(tmp_path, monkeypatch, failure, kind, status):
    cli = tmp_path / 'codex.exe'
    cli.touch()
    profile = tmp_path / 'config.json'
    profile.write_text(json.dumps(dict(backend='codex_cli', cli_executable=str(cli),
                                       model='gpt-6-luna', reasoning='low')))
    monkeypatch.setattr(adapter, 'PROFILE', profile)
    monkeypatch.setenv('OPENAI_API_KEY', 'excluded')
    scheduler = Scheduler()

    def child(argv, **kwargs):
        assert 'OPENAI_API_KEY' not in kwargs['env']
        if argv[1:] == ['login', 'status']:
            return subprocess.CompletedProcess(argv, 0, 'Logged in using ChatGPT', '')
        assert argv[argv.index('--model') + 1] == 'gpt-6-luna'
        assert 'model_reasoning_effort="low"' in argv
        assert argv[-1] == '-' and kwargs['input'] == 'prompt'
        assert scheduler.calls[-1][0] == 'begin'
        if failure == 'timeout':
            raise subprocess.TimeoutExpired(argv, 1, output=b'partial log')
        if failure:
            events = [dict(type='turn.failed', error=dict(message=failure))]
        else:
            events = [dict(type='item.completed', item=dict(type='agent_message', text='OK')),
                      dict(type='turn.completed', usage=dict(input_tokens=5))]
        return subprocess.CompletedProcess(argv, int(bool(failure)),
                                           '\n'.join(map(json.dumps, events)), '')

    result = adapter.run('prompt', tmp_path / 'result.json', scheduler=scheduler, run_cli=child)
    assert result['delivery_status'] == status
    assert result['relay']['release'] == 'relay-1.6.0'
    assert scheduler.calls[-1][0] == 'release'
    assert scheduler.calls[-1][1][1]['kind'] == kind
    if not failure:
        assert result['response'] == 'OK'
        assert scheduler.calls[-2] == ('healthy', ('lease',))
    if failure == 'timeout':
        assert (tmp_path / 'result.json.audit/events.partial.jsonl').read_bytes() == b'partial log'


@pytest.mark.parametrize('model', ['gpt-6.1-terra', 'gpt-6.1-sol'])
def test_model_can_be_explicitly_selected(model):
    argv = adapter.command('codex.exe', model)
    assert argv[argv.index('--model') + 1] == model
    assert 'model_reasoning_effort="low"' in argv

def test_pending_release_rebaselines_only_codex_gate(tmp_path):
    import hashlib
    import shutil
    import sqlite3
    from llm_backend.relay.startup_selection import apply_pending
    from llm_backend.relay.provider_policy import identity, resolve

    config = tmp_path / 'config'
    config.mkdir()
    (tmp_path / '_journal').mkdir()
    for name in ('relay.json', 'relay_policy.json', 'relay_provider_policies_v3.json',
                 'relay_provider_policies_v4.json'):
        shutil.copyfile(adapter.ROOT / 'config' / name, config / name)
    relative = 'llm_backend/relay/releases/relay-1.7.1'
    shutil.copytree(adapter.ROOT / relative, tmp_path / relative)
    profile = 'config/relay_provider_policies_v4.json'
    old_policy = dict(resolve(tmp_path, 'codex_cli', document=json.loads(
        (tmp_path / profile).read_bytes())), startConcurrency=1, maxConcurrency=1)
    gate = tmp_path / 'llm_backend/runtime/codex_cli/accounts' / ('a' * 64)
    gate.mkdir(parents=True)
    db_path = gate / 'task_scheduler.sqlite3'
    with sqlite3.connect(db_path) as db:
        db.execute('CREATE TABLE state(id INTEGER PRIMARY KEY, value TEXT)')
        db.execute('INSERT INTO state VALUES(1, ?)', (json.dumps(dict(
            blockedUntilMs=123, taskSchedulerV1=dict(policy=old_policy,
                policyId=identity(old_policy), current=1, events=[], leases={},
                tasks={'prior': {'status': 'finished'}}))),))
    (config / 'relay_pending_release.json').write_text(json.dumps(dict(
        schema='relay-pending-release-v2', release='relay-1.7.1', reason='test',
        provider_migrations=[dict(backend='codex_cli', profile_file=profile,
            expected_sha256=hashlib.sha256((tmp_path / profile).read_bytes()).hexdigest(),
            start_at_initial=True)],
        expected_selector_sha256=hashlib.sha256((config / 'relay.json').read_bytes()).hexdigest())))
    assert apply_pending(tmp_path)
    assert resolve(tmp_path, 'codex_cli')['startConcurrency'] == 8
    assert resolve(tmp_path, 'codex_cli')['maxConcurrency'] == 10
    for backend in ('claude_cli', 'openrouter', 'zcode_cli'):
        old = json.loads((config / 'relay_provider_policies_v3.json').read_bytes())
        assert resolve(tmp_path, backend) == resolve(tmp_path, backend, document=old)
    with sqlite3.connect(db_path) as db:
        state = json.loads(db.execute('SELECT value FROM state').fetchone()[0])
    assert state['blockedUntilMs'] == 123
    assert state['taskSchedulerV1']['tasks']['prior']['status'] == 'finished'
    assert state['taskSchedulerV1']['current'] == 8

@pytest.mark.parametrize('release,profile_name,cap', [('relay-1.9.0','relay_provider_policies_v5.json',20),
                                                       ('relay-1.9.1','relay_provider_policies_v6.json',15)])
def test_startup_migrates_both_cli_gates(tmp_path,release,profile_name,cap):
    import hashlib
    import shutil
    import sqlite3
    from llm_backend.relay.startup_selection import apply_pending
    from llm_backend.relay.provider_policy import identity, resolve

    config = tmp_path / 'config'
    config.mkdir()
    (tmp_path / '_journal').mkdir()
    for name in ('relay.json', 'relay_policy.json', 'relay_provider_policies_v4.json',
                 'relay_provider_policies_v5.json', 'relay_provider_policies_v6.json'):
        shutil.copyfile(adapter.ROOT / 'config' / name, config / name)
    relative = 'llm_backend/relay/releases/' + release
    shutil.copytree(adapter.ROOT / relative, tmp_path / relative)
    profile = 'config/' + profile_name
    old = json.loads((config / 'relay_provider_policies_v4.json').read_bytes())
    changes, gates = [], {}
    for backend in ('claude_cli', 'codex_cli'):
        policy = resolve(tmp_path, backend, document=old)
        directory = tmp_path / 'llm_backend/runtime' / backend / 'accounts' / ('a' * 64)
        directory.mkdir(parents=True)
        gates[backend] = directory / 'task_scheduler.sqlite3'
        with sqlite3.connect(gates[backend]) as db:
            db.execute('CREATE TABLE state(id INTEGER PRIMARY KEY, value TEXT)')
            db.execute('INSERT INTO state VALUES(1, ?)', (json.dumps(dict(
                blockedUntilMs=123, taskSchedulerV1=dict(policy=policy,
                    policyId=identity(policy), current=8, confirmed=10, events=[], leases={}))),))
        changes.append(dict(backend=backend, profile_file=profile, start_at_initial=True,
                            expected_sha256=hashlib.sha256((tmp_path / profile).read_bytes()).hexdigest()))
    (config / 'relay_pending_release.json').write_text(json.dumps(dict(
        schema='relay-pending-release-v2', release=release, reason='test',
        provider_migrations=changes,
        expected_selector_sha256=hashlib.sha256((config / 'relay.json').read_bytes()).hexdigest())))
    assert apply_pending(tmp_path)
    for backend, gate in gates.items():
        policy = resolve(tmp_path, backend)
        assert (policy['startConcurrency'], policy['maxConcurrency']) == (10, cap)
        with sqlite3.connect(gate) as db:
            state = json.loads(db.execute('SELECT value FROM state').fetchone()[0])
        assert state['blockedUntilMs'] == 123
        assert state['taskSchedulerV1']['current'] == 10
        assert state['taskSchedulerV1']['confirmed'] == 10
    for backend in ('openrouter', 'zcode_cli'):
        assert resolve(tmp_path, backend) == resolve(tmp_path, backend, document=old)
