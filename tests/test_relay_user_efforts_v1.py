import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from llm_backend.efforts_v1 import CLAUDE_EFFORTS, CODEX_EFFORTS, validate
from llm_backend.execution_v6 import ExecutionConfig, build_body
from llm_backend.relay_backend_v8 import freeze, verify
from llm_backend.adapters.claude_relay_v2 import ClaudeCLI
from llm_backend.adapters.openrouter_relay_v5 import OpenRouter
from llm_backend.adapters.codex_relay_v2 import command
from tests.test_python_api_relay_v1 import Relay, Response, Connection

ROOT = Path(__file__).resolve().parents[1]
MESSAGES = [dict(role='system', content='Instructions'), dict(role='user', content='Evidence')]


@pytest.mark.parametrize('effort', ['low', 'medium', 'high', 'xhigh', 'max'])
def test_claude_effort_reaches_command_and_audit(tmp_path, effort):
    cli = tmp_path / 'claude.exe'
    cli.write_bytes(b'mock')
    account = tmp_path / 'account.json'
    account.write_text(json.dumps(dict(oauthAccount=dict(
        accountUuid='account', organizationUuid='org', hasExtraUsageEnabled=False))))
    config = dict(backend='claude_cli', model='claude-sonnet-5-5', reasoning=effort)
    binding = freeze(config, cli=cli, account_file=account)
    verify(binding, account_file=account)
    body = build_body(ExecutionConfig(backend='claude_cli', model=config['model'],
        provider_slug='claude-cli', provider_response_name='Claude', reasoning_effort=effort), MESSAGES)
    commands = []

    def native(argv, **kwargs):
        commands.append(argv)
        reply = dict(loggedIn=True, authMethod='claude.ai', apiProvider='firstParty', subscriptionType='pro')
        if argv[1:] != ['auth', 'status']:
            assert argv[argv.index('--effort') + 1] == effort
            reply = dict(result='{"ok":true}', stop_reason='end_turn', num_turns=1,
                         modelUsage={config['model']: {}}, usage={})
        return SimpleNamespace(returncode=0, stdout=json.dumps(reply))

    result = ClaudeCLI(binding, Relay(), 'lease', run_cli=native, account_file=account)(
        (body, SimpleNamespace(slug='claude-cli'), None, tmp_path / 'result.json', 30, 0, {}))
    assert result['completion_confirmed'] and result['raw'] == {'ok': True}
    audit = [json.loads(line) for line in (tmp_path / 'result/audit.jsonl').read_text().splitlines()]
    assert next(event['effort'] for event in audit if event['event'] == 'model_request') == effort
    assert len(commands) == 2


@pytest.mark.parametrize('effort', ['none', 'minimal', 'low', 'medium', 'high', 'xhigh', 'provider-custom'])
def test_openrouter_effort_reaches_wire_and_frozen_binding(tmp_path, effort):
    routes = json.loads((ROOT / 'config/openrouter_model_routes_v6.json').read_bytes())
    config = dict(backend='openrouter', model='z-ai/glm-5.3', reasoning=effort,
                  provider_slug='together', provider_response_name='Together', max_output_tokens=32768)
    binding = freeze(config, openrouter_policy=routes)
    verify(binding)
    execution = ExecutionConfig(backend=config['backend'], model=config['model'],
        provider_slug='together', provider_response_name='Together', reasoning_effort=effort)
    body = build_body(execution, MESSAGES)
    reply = dict(model=config['model'], provider='Together',
                 choices=[dict(finish_reason='stop', message=dict(content='{"ok":true}'))])
    connection = Connection(Response(text=json.dumps(reply)))
    key = tmp_path / 'key'
    key.write_text('fake-openrouter-key-123456789')
    result = OpenRouter(binding, Relay(), 'lease', connection_factory=lambda *a, **k: connection)(
        (body, SimpleNamespace(slug='together'), key, tmp_path / 'result.json', 30, 0, {}))
    assert result['completion_confirmed']
    wire = json.loads(connection.requests[0][1]['body'])
    assert wire['reasoning'] == {'effort': effort}
    assert wire['provider']['only'] == ['together', 'z-ai/fp8']
    wrong = copy.deepcopy(body)
    wrong['reasoning']['effort'] = 'high' if effort != 'high' else 'low'
    with pytest.raises(ValueError):
        OpenRouter(binding, Relay(), 'lease')(
            (wrong, SimpleNamespace(slug='together'), key, tmp_path / 'bad.json', 30, 0, {}))


@pytest.mark.parametrize('model,efforts', list(CODEX_EFFORTS.items()))
def test_codex_supported_efforts_reach_cli(model, efforts):
    for effort in efforts:
        argv = command('codex.exe', model, effort)
        assert f'model_reasoning_effort="{effort}"' in argv


@pytest.mark.parametrize('backend,model,effort', [
    ('claude_cli', 'claude-sonnet-4-6', 'max'),
    ('claude_cli', 'claude-sonnet-5-5', 'ultra'),
    ('codex_cli', 'gpt-6-luna', 'ultra'),
    ('zcode_cli', 'GLM-5.3', 'medium'),
])
def test_unsupported_efforts_fail_before_delivery(backend, model, effort):
    with pytest.raises(ValueError):
        validate(backend, model, effort)


def test_old_claude_contract_keeps_low_restriction():
    from llm_backend.execution_v4 import ExecutionConfig as Previous
    with pytest.raises(ValueError):
        Previous(backend='claude_cli', model='claude-sonnet-5-5',
                 provider_slug='claude-cli', provider_response_name='Claude', reasoning_effort='high')


def test_openrouter_custom_model_and_effort_are_preserved():
    routes = json.loads((ROOT / 'config/openrouter_model_routes_v6.json').read_bytes())
    model = 'vendor/user-selected-model'
    routes['models'][model] = copy.deepcopy(routes['models']['z-ai/glm-5.3'])
    routes['models'][model]['reasoning'] = 'user-selected-effort'
    config = dict(backend='openrouter', model=model, reasoning='user-selected-effort',
                  provider_slug='together', provider_response_name='Together', max_output_tokens=32768)
    binding = freeze(config, openrouter_policy=routes)
    verify(binding)
    assert binding['profile']['model'] == model
    assert binding['profile']['reasoning'] == 'user-selected-effort'
    assert routes['models'][model]['reasoning'] == 'user-selected-effort'
