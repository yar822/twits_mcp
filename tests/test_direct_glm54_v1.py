import copy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from llm_backend.adapters.python_api_relay_v2 import PythonAPI, wire_body
from llm_backend.execution_v7 import ExecutionConfig, build_body
from llm_backend.relay_backend_v9 import freeze, verify
from llm_backend.relay_transport_v9 import make_executor
from tests.test_python_api_relay_v1 import Connection, Response, Relay, stream


@pytest.mark.parametrize('effort', ['low', 'high', 'max'])
def test_glm54_full_binding_and_wire(tmp_path, effort):
    config = ExecutionConfig(backend='zcode_cli', model='GLM-5.4', reasoning_effort=effort,
                             provider_slug='zcode-cli', provider_response_name='Z.ai via ZCode CLI')
    binding = freeze(dict(backend='zcode_cli', model=config.model, reasoning=effort))
    verify(binding)
    body = build_body(config, [dict(role='system', content='Instructions'),
                               dict(role='user', content='Evidence')])
    connection = Connection(Response(text=stream()))
    relay = Relay()
    key = tmp_path / 'key'
    key.write_text('fake-zai-credential-for-isolated-test')
    adapter = make_executor(binding=binding, scheduler=relay, transport='python_api',
        scheduler_lease='lease', scheduler_policy={'maxConnectionAttempts': 3},
        connection_factory=lambda *a, **k: connection)
    result = adapter((body, SimpleNamespace(slug='zcode-cli'), key, tmp_path / 'result.json', 30, 0, {}))
    assert result['http_status'] == 200 and result['raw'] == {'answer': 1}
    wire = json.loads(connection.requests[0][1]['body'])
    assert wire['model'] == 'GLM-5.4' and wire['output_config']['effort'] == effort
    assert relay.calls[0][0] == 'begin' and relay.calls[-1][0] == 'release'
    assert 'fake-zai-credential' not in (tmp_path / 'result.json').read_text()


def test_old_adapter_remains_frozen():
    from llm_backend.adapters.python_api_relay_v1 import wire_body as previous
    body = dict(model='GLM-5.4', reasoning_effort='low', thinking=dict(type='enabled'),
                messages=[dict(role='system', content='Instructions'), dict(role='user', content='Evidence')],
                max_tokens=32768)
    with pytest.raises(ValueError):
        previous(body)
    assert wire_body(body)['model'] == 'GLM-5.4'


def test_native_cli_selects_the_new_version():
    binding = freeze(dict(backend='zcode_cli', model='GLM-5.4', reasoning='low'))
    executor = make_executor(binding=binding, transport='zcode_node',
        scheduler_lease='lease', scheduler_policy={'maxConnectionAttempts': 3})
    assert executor.__class__.__module__ == 'llm_backend.adapters.zcode_relay_v2'
