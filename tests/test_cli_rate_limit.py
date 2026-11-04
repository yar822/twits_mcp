from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path

import pytest

from twits_mcp.cli_rate_limit import CLIRateController, ControllerError, RATE_POLICY, NODE, claude_failure
from llm_backend import rate_limit


def test_scoped_runtime_path_is_stable_isolated_and_has_no_side_effects(tmp_path,monkeypatch):
    runtime=tmp_path/'runtime'
    monkeypatch.setattr(rate_limit,'RUNTIME_DIRECTORY',runtime)
    scope=tmp_path/'experiment'/'run'
    path=rate_limit.scoped_rate_directory('claude_cli',scope)
    assert path==rate_limit.scoped_rate_directory('claude_cli',scope/'.')
    assert path.is_relative_to(runtime/'claude_cli/runs')
    assert path!=rate_limit.scoped_rate_directory('zcode_cli',scope)
    assert path!=rate_limit.scoped_rate_directory('claude_cli',tmp_path/'other')
    assert not runtime.exists()
    with pytest.raises(ValueError):rate_limit.scoped_rate_directory('unknown',scope)


@pytest.mark.parametrize('reply,code,retry',[
    ({'api_error_status':429,'result':'Temporary rate limit'},'rate_limit',True),
    ({'api_error_status':429,'result':"You've hit your limit"},'quota',False),
    ({'api_error_status':429,'result':'Weekly usage limit reached'},'quota',False),
    ({'api_error_status':429,'rate_limit_info':{'rate_limit_type':'five_hour'}},'quota',False),
    ({'api_error_status':401,'result':'Unauthorized'},'backend_failure',False),
    ({'is_error':True,'result':'unknown'},'backend_failure',False),
    ({'is_error':True,'result':'API Error: Connection dropped (ECONNRESET)'},'connection',True),
    ({'api_error_status':401,'result':'API Error: ECONNRESET'},'backend_failure',False),
    ({'api_error_status':429,'result':'API Error: quota exceeded (ECONNRESET)'},'quota',False),
    ({'result':'API Error: unexplained disconnect'},'backend_failure',False),
])
def test_failure_classification(reply,code,retry):
    assert claude_failure(reply)[:2]==(code,retry)


@pytest.mark.skipif(not Path(NODE).is_file(),reason='Local bundled Node unavailable')
def test_bridge_shares_state_and_stops_without_network(tmp_path):
    policy={**RATE_POLICY,'normalMs':20,'slowMs':50,'firstPauseMs':20,
            'repeatedPauseMs':50,'recoveryMs':1000,'maxWaitMs':1000}
    gate=CLIRateController(str(tmp_path/'claude'),policy=policy)
    other=CLIRateController(str(tmp_path/'zcode'),policy=policy)
    first=gate.acquire()
    gate.limited(.06)
    second=gate.acquire()
    assert second['startedMs']-first['startedMs']>=50
    state=json.loads((tmp_path/'claude/state.json').read_text())
    assert state['degraded']
    assert not (tmp_path/'zcode/state.json').exists()
    gate.fatal(429,'quota')
    with pytest.raises(ControllerError,match='backend stopped'):
        gate.acquire()
    assert other.acquire()['startedMs']>0


@pytest.mark.skipif(not Path(NODE).is_file(),reason='Local bundled Node unavailable')
def test_eight_bridge_processes_observe_shared_spacing(tmp_path):
    policy={**RATE_POLICY,'normalMs':20,'maxWaitMs':3000}
    def acquire(_):return CLIRateController(str(tmp_path/'shared'),policy=policy).acquire()
    with ThreadPoolExecutor(max_workers=8) as pool:
        starts=sorted(s['startedMs'] for s in pool.map(acquire,range(8)))
    assert all(b-a>=20 for a,b in zip(starts,starts[1:]))


@pytest.mark.skipif(not Path(NODE).is_file(),reason='Local bundled Node unavailable')
def test_transport_bridge_backoff_recovery_and_exhaustion(tmp_path):
    policy={**RATE_POLICY,'normalMs':10,'slowMs':20,'transportPauseMs':30,'firstPauseMs':10,
            'repeatedPauseMs':20,'maxWaitMs':1000}
    gate=CLIRateController(str(tmp_path/'transport'),policy=policy)
    before=gate.acquire()
    assert gate.transport('ECONNRESET') is False
    after=gate.acquire()
    assert after['startedMs']-before['startedMs']>=30
    gate.success(after)
    state=json.loads((tmp_path/'transport/state.json').read_text())
    assert state['transportFailures']==0
    assert gate.transport('ECONNRESET') is False
    assert gate.transport('ECONNRESET') is False
    assert gate.transport('ECONNRESET') is True
    with pytest.raises(ControllerError,match='backend stopped'):gate.acquire()
