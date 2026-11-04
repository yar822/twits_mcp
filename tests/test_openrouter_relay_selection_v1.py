import hashlib
import json
import shutil
from pathlib import Path
import pytest
from tests.test_relay_release_selection_v1 import installation
from llm_backend.relay.select_release import select
from llm_backend.relay.provider_policy import resolve
ROOT=Path(__file__).resolve().parents[1]

def test_select_three_provider_release_without_changing_old_profiles(installation):
    root,selector,expected=installation
    for name in ('relay_policy.json','relay_provider_policies.json','relay_provider_policies_v2.json'):
        shutil.copyfile(ROOT/'config'/name,root/'config'/name)
    shutil.copytree(ROOT/'llm_backend/relay/releases/relay-1.4.0',root/'llm_backend/relay/releases/relay-1.4.0')
    before=(root/'config/relay_provider_policies.json').read_bytes()
    selected=select('relay-1.4.0',expected,root=root)
    assert selected['provider_policies']=='config/relay_provider_policies_v2.json'
    assert resolve(root,'openrouter')['maxConcurrency']==10
    assert resolve(root,'openrouter')==resolve(root,'zcode_cli')==resolve(root,'claude_cli')
    assert (root/'config/relay_provider_policies.json').read_bytes()==before

def test_key_gate_matches_existing_openrouter_credential_scope(tmp_path):
    from llm_backend.relay_backend_v2 import scheduler
    from llm_backend import rate_limit
    key=tmp_path/'key';key.write_text('fake-openrouter-offline-credential-1234567890')
    client=scheduler({'backend':'openrouter'},tmp_path/'runtime',key_file=key)
    assert Path(client.directory)==rate_limit.api_key_rate_directory('openrouter',key.read_text())
    assert Path(client.directory).parent==tmp_path/'runtime/openrouter/credentials'
