import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from llm_backend.adapters import codex_judge_relay_v1 as adapter
from llm_backend.execution_v5 import ExecutionConfig, ExecutionFailure, execute


class Scheduler:
    def __init__(self):
        self.calls = []

    def call(self, method, *args):
        self.calls.append((method, args))
        return {'status': 'started', 'relay': {'release': 'test-relay'}}


def config():
    return ExecutionConfig(backend='codex_cli', model='gpt-6.1-terra',
                           provider_slug='codex-cli', provider_response_name='OpenAI ChatGPT subscription')


@pytest.mark.parametrize('answer', ['{"results": []}', 'malformed final JSON'])
def test_completed_native_reply_and_saved_recovery(tmp_path, monkeypatch, answer):
    monkeypatch.setattr(adapter, 'verify', lambda binding: None)
    scheduler = Scheduler()
    invoked = []

    def run_cli(argv, **kwargs):
        invoked.append(argv)
        if argv[-2:] == ['login', 'status']:
            return SimpleNamespace(returncode=0, stdout='Logged in using ChatGPT', stderr='')
        assert 'gpt-6.1-terra' in argv and 'model_reasoning_effort="low"' in argv
        assert 'source_id' in kwargs['input']
        events = [{'type': 'item.completed', 'item': {'type': 'agent_message', 'text': answer}},
                  {'type': 'turn.completed', 'usage': {'input_tokens': 100, 'cached_input_tokens': 50, 'output_tokens': 10}}]
        return SimpleNamespace(returncode=0, stdout='\n'.join(map(json.dumps, events)), stderr='')

    transport = adapter.CodexJudge(dict(model='gpt-6.1-terra', cli_executable='codex.exe'), scheduler, 'lease', run_cli)
    args = dict(root=tmp_path, provenance={'source': 'offline'}, transport=transport,
                rate_controller_directory=tmp_path)
    messages = [{'role': 'system', 'content': 'Judge independently'},
                {'role': 'user', 'content': '{"sources":[{"source_id":1,"text":"source"}]}'}]
    if answer.startswith('{'):
        result = execute(config(), messages, **args)
        assert result.record['attempt']['relay']['release'] == 'test-relay'
        again = execute(config(), messages, **args)
        assert again.reused and len(invoked) == 2
    else:
        with pytest.raises(ExecutionFailure) as failure:
            execute(config(), messages, **args)
        assert failure.value.record['attempt']['http_status'] == 200
        assert failure.value.record['attempt']['completion_confirmed']
        assert not failure.value.record['attempt'].get('error')
    assert scheduler.calls[-1] == ('release', ('lease', {'kind': 'http_complete'}))
    attempt = next(Path(tmp_path).glob('requests/*/attempt'))
    assert json.loads((attempt / 'response_metadata.json').read_text())['stop_reason'] == 'end_turn'
    assert (attempt / 'response_text.txt').read_text() == answer


@pytest.mark.parametrize('error,code,fatal', [
    ('status code 429', '1302', False),
    ('usage limit reached', 'codex_quota', True),
    ('unrecognized failure', None, False),
])
def test_failed_turn_classification_preserves_delivery(tmp_path, monkeypatch, error, code, fatal):
    monkeypatch.setattr(adapter, 'verify', lambda binding: None)
    scheduler = Scheduler()

    def run_cli(argv, **kwargs):
        if argv[-2:] == ['login', 'status']:
            return SimpleNamespace(returncode=0, stdout='Logged in using ChatGPT', stderr='')
        return SimpleNamespace(returncode=1, stdout=json.dumps({'type': 'turn.failed', 'error': {'message': error}}), stderr='')

    transport = adapter.CodexJudge(dict(model='gpt-6.1-terra', cli_executable='codex.exe'), scheduler, 'lease', run_cli)
    with pytest.raises(ExecutionFailure) as failure:
        execute(config(), [{'role': 'system', 'content': 'Judge'}, {'role': 'user', 'content': 'Headline'}],
                root=tmp_path, provenance={}, transport=transport, rate_controller_directory=tmp_path)
    attempt = failure.value.record['attempt']
    assert attempt['code'] == code and attempt['fatal_backend'] == fatal
    assert attempt['inference_requests'] == 1
    if code is None:
        assert attempt['delivery_status'] == 'unknown'
        assert attempt['relay_outcome']['kind'] == 'uncertain_delivery'


def test_terra_contract_rejects_other_models():
    with pytest.raises(ValueError, match='Terra'):
        ExecutionConfig(backend='codex_cli', model='gpt-6.1-sol', provider_slug='codex-cli',
                        provider_response_name='OpenAI ChatGPT subscription')
