import hashlib
import json
from pathlib import Path
import shutil
import pytest
from llm_backend.relay.select_release import select

ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def installation(tmp_path):
    (tmp_path/'config').mkdir()
    (tmp_path/'_journal').mkdir()
    config=json.loads((ROOT/'config/relay.json').read_bytes())
    # Freeze the original selector explicitly, independent of a later live cutover.
    original=ROOT/'llm_backend/relay/releases/relay-1.0.0/manifest.json'
    config.update(active_release='relay-1.0.0',release_manifest='llm_backend/relay/releases/relay-1.0.0/manifest.json',manifest_sha256=hashlib.sha256(original.read_bytes()).hexdigest())
    config.pop('provider_policies',None)
    path=tmp_path/'config/relay.json';path.write_text(json.dumps(config))
    for release in ('relay-1.0.0','relay-1.1.0'):
        shutil.copytree(ROOT/'llm_backend/relay/releases'/release,tmp_path/'llm_backend/relay/releases'/release)
    return tmp_path,path,hashlib.sha256(path.read_bytes()).hexdigest()

def test_select_and_rollback_only_after_stop(installation):
    root,path,expected=installation
    selected=select('relay-1.1.0',expected,root=root)
    assert selected['active_release']=='relay-1.1.0'
    select('relay-1.0.0',hashlib.sha256(path.read_bytes()).hexdigest(),root=root)
    assert json.loads(path.read_bytes())['active_release']=='relay-1.0.0'
    assert len((root/'_journal/RELAY_RELEASE_CHANGELOG.jsonl').read_text().splitlines())==4

def test_existing_endpoint_blocks_selection_without_touching_service(installation):
    root,path,expected=installation
    endpoint=root/'llm_backend/runtime/relay/endpoint.json';endpoint.parent.mkdir(parents=True)
    endpoint.write_text('endpoint exists, do not parse secrets')
    with pytest.raises(ValueError,match='manually drain/stop'):select('relay-1.1.0',expected,root=root)
    assert hashlib.sha256(path.read_bytes()).hexdigest()==expected

def test_cas_and_manifest_corruption_fail_closed(installation):
    root,path,expected=installation
    with pytest.raises(ValueError,match='selector changed'):select('relay-1.1.0','0'*64,root=root)
    (root/'llm_backend/relay/releases/relay-1.1.0/server.cjs').write_text('corrupt')
    with pytest.raises(ValueError,match='release file mismatch'):select('relay-1.1.0',expected,root=root)
    assert hashlib.sha256(path.read_bytes()).hexdigest()==expected
