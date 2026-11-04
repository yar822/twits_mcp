from pathlib import Path

import pytest

from twits_mcp import worldview_harness as h
from twits_mcp.claude_connection_recovery import recover
from llm_backend import rate_limit


@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path,monkeypatch):
    monkeypatch.setattr(rate_limit,'RUNTIME_DIRECTORY',tmp_path/'runtime')


def stopped(root,diagnostic='API Error: Connection dropped (ECONNRESET)'):
    state=rate_limit.scoped_rate_directory('claude_cli',root/'run')/'state.json'
    h.save(state,dict(fatal=dict(status=None,code='cli_failure'),blockedUntilMs=0,lastStartMs=1))
    h.save(root/'execution.json',dict(status='stopped_on_failure'))
    h.save(root/'run/batches/success/main.json',dict(valid={'0':'Preserved result'}))
    for ident,attempts,error in [('reset',1,'Claude backend_failure; no inline retry or fallback'),
                                  ('blocked',None,'Selected backend stopped; no further request sent')]:
        h.save(root/f'run/requests/{ident}/1.json',dict(backend='claude_cli',fatal_backend=True,
            http_status=None,raw=None,inference_attempts=attempts,error=error))
        h.save(root/f'run/requests/{ident}/1.journal.json',{})
    h.save(root/'run/requests/reset/1/cli_result.json',dict(is_error=True,result=diagnostic))
    return state


def test_recovery_archives_and_preserves_success_without_replay(tmp_path):
    state=stopped(tmp_path);before=(tmp_path/'run/batches/success/main.json').read_bytes()
    result=recover(tmp_path)
    assert result['new_inference_calls']==0 and result['preserved_checkpoints']==1
    assert result['migrated_failed_records']==2
    assert (tmp_path/'run/batches/success/main.json').read_bytes()==before
    assert h.load(Path(result['archive'])/'reset.json')['fatal_backend']
    assert not h.load(tmp_path/'run/requests/reset/1.json')['fatal_backend']
    assert h.load(state)['fatal'] is None and h.load(state)['degraded']
    assert recover(tmp_path) is None


@pytest.mark.parametrize('failure',['quota','auth','unknown','running','inflight'])
def test_recovery_never_clears_unverified_stops(tmp_path,failure):
    diagnostic={'quota':'API Error: weekly usage limit (ECONNRESET)',
                'auth':'API Error: Unauthorized','unknown':'unexplained crash'}.get(failure)
    state=stopped(tmp_path,diagnostic or 'API Error: Connection dropped (ECONNRESET)')
    if failure=='running':h.save(tmp_path/'execution.json',dict(status='running'))
    if failure=='inflight':h.save(tmp_path/'run/requests/unresolved/1.journal.json',{})
    before=state.read_bytes()
    with pytest.raises(ValueError):recover(tmp_path)
    assert state.read_bytes()==before and not (tmp_path/'connection_recovery').exists()
