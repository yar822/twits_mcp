"""Credential identity, cross-run pacing and migration: entirely offline."""
from concurrent.futures import ProcessPoolExecutor
import copy
import json
import multiprocessing
from pathlib import Path
import urllib.error
import urllib.request

import pytest

from llm_backend import rate_limit as rate
from llm_backend.runtime_state import reconcile_states,reconcile_key
from llm_backend.adapters import openrouter


def acquire_from_run(args):
    runtime,key,run=args
    rate.RUNTIME_DIRECTORY=Path(runtime)
    directory=rate.api_key_rate_directory('zcode_cli',key)
    policy={**rate.RATE_POLICY,'normalMs':25,'slowMs':50,'maxWaitMs':5000}
    slot=rate.CLIRateController(str(directory),policy=policy).acquire()
    return run,str(directory),slot['startedMs']


def test_key_contents_not_run_filename_model_or_provider_determine_identity(tmp_path):
    key='synthetic-key-for-offline-tests'
    first=rate.api_key_rate_directory('zcode_cli',key)
    assert first==rate.api_key_rate_directory('zcode_cli',' '+key+'\n')
    assert first!=rate.api_key_rate_directory('zcode_cli',key+'other')
    assert first!=rate.api_key_rate_directory('openrouter',key)
    assert key not in str(first)
    assert not first.exists()


def test_zcode_different_key_files_and_directory_hints_cannot_split_gate(tmp_path,monkeypatch):
    from llm_backend.adapters import zcode
    from llm_backend.pool import ProviderRoute
    def no_launch(*a,**k):raise OSError('Offline stop after guard preparation')
    monkeypatch.setattr(zcode.subprocess,'run',no_launch)
    paths=[]
    for index,key in enumerate(('synthetic-shared-api-key','synthetic-shared-api-key','synthetic-other-api-key')):
        key_file=tmp_path/f'private-{index}';key_file.write_text(key)
        output=tmp_path/f'run-{index}'/'requests'/'request.json'
        body={'model':'GLM-5.3','messages':[{'role':'user','content':'Synthetic only'}]}
        result=zcode.ZCodeCLI()((body,ProviderRoute('zcode-cli','Z.ai',1),key_file,output,1,0,
                                {'rate_controller_directory':str(tmp_path/f'override-{index}')}))
        assert result['raw'] is None
        guard=json.loads((output.with_suffix('')/'guard.json').read_text())
        paths.append(guard['controller'])
    assert paths[0]==paths[1] and paths[0]!=paths[2]


def test_independent_processes_and_runs_share_spacing(tmp_path):
    args=[(str(tmp_path/'runtime'),'synthetic-shared-key',f'run-{i%2}') for i in range(8)]
    with ProcessPoolExecutor(max_workers=4,mp_context=multiprocessing.get_context('spawn')) as pool:
        results=list(pool.map(acquire_from_run,args))
    assert len({r[1] for r in results})==1 and len({r[0] for r in results})==2
    times=sorted(r[2] for r in results)
    assert all(b-a>=25 for a,b in zip(times,times[1:]))


def state(**kwargs):
    return dict(lastStartMs=10,blockedUntilMs=0,lastRateLimitMs=None,
                degraded=False,cleanSuccesses=0,fatal=None,transportFailures=0,**kwargs)


def test_shared_cooldown_and_fatal_cannot_be_cleared_by_other_run(tmp_path):
    directory=rate.api_key_rate_directory('zcode_cli','synthetic-shared-key')
    policy={**rate.RATE_POLICY,'normalMs':10,'slowMs':20,'firstPauseMs':20,'repeatedPauseMs':20,'maxWaitMs':3000}
    a=rate.CLIRateController(str(directory),policy=policy)
    b=rate.CLIRateController(str(directory),policy=policy)
    slot=a.acquire()
    a.limited(.06)
    b.success(slot) # An earlier successful request cannot erase a later cooldown.
    second=b.acquire()
    assert second['startedMs']-slot['startedMs']>=60
    a.fatal(401,'authentication')
    b.success(second)
    with pytest.raises(rate.ControllerError,match='backend stopped'):b.acquire()


def test_reconcile_keeps_maxima_and_all_input_history():
    older=state();older.update(blockedUntilMs=1000,lastRateLimitMs=100,degraded=True,transportFailures=2)
    newer=state();newer.update(lastStartMs=400,cleanSuccesses=20,fatal={'atMs':500,'status':401,'code':'auth'})
    snapshots=copy.deepcopy([older,newer])
    merged=reconcile_states(snapshots)
    assert merged['lastStartMs']==400 and merged['blockedUntilMs']==1000
    assert merged['lastRateLimitMs']==100 and merged['degraded']
    assert merged['transportFailures']==2 and merged['cleanSuccesses']==0
    assert merged['fatal']==newer['fatal'] and snapshots==[older,newer]


def test_migration_preserves_sources_and_newer_target_and_is_idempotent(tmp_path):
    key=tmp_path/'private';key.write_text('synthetic-migration-key')
    old=tmp_path/'old'/'state.json';old.parent.mkdir();old.write_text(json.dumps(state()))
    original=old.read_bytes()
    target=rate.api_key_rate_directory('zcode_cli',key.read_text())/'state.json'
    target.parent.mkdir(parents=True)
    current=state();current.update(blockedUntilMs=1000,fatal={'atMs':100,'status':403,'code':'auth'})
    target.write_text(json.dumps(current))
    result=reconcile_key('zcode_cli',key,[old])
    assert old.read_bytes()==original
    assert result['merged_state']['fatal']==current['fatal']
    assert json.loads(target.read_text())['blockedUntilMs']==1000
    newer=json.loads(target.read_text());newer['lastStartMs']=3000;target.write_text(json.dumps(newer))
    assert reconcile_key('zcode_cli',key,[old])==result
    assert json.loads(target.read_text())['lastStartMs']==3000
    assert 'synthetic-migration-key' not in json.dumps(result)
    old.write_text(json.dumps(current))
    with pytest.raises(ValueError,match='Legacy state changed'):
        reconcile_key('zcode_cli',key,[old])
    assert json.loads(target.read_text())['lastStartMs']==3000


def test_migration_refuses_active_lock_without_altering_state(tmp_path):
    key=tmp_path/'private';key.write_text('synthetic-migration-key')
    source=tmp_path/'old'/'state.json';source.parent.mkdir();source.write_text(json.dumps(state()))
    (source.parent/'state.lock').mkdir()
    with pytest.raises(FileExistsError):reconcile_key('zcode_cli',key,[source])
    assert not (rate.api_key_rate_directory('zcode_cli',key.read_text())/'state.json').exists()


@pytest.mark.parametrize('status',[429,401])
def test_openrouter_direct_clients_share_key_gate_and_fail_closed(tmp_path,monkeypatch,status):
    secret='synthetic-openrouter-key'
    request=urllib.request.Request('https://openrouter.ai/api/v1/chat/completions',
        data=b'{}',headers={'Authorization':'Bearer '+secret})
    calls=[]
    def fail(*a,**k):
        calls.append(True)
        raise urllib.error.HTTPError(request.full_url,status,'synthetic',{'Retry-After':'2'},None)
    monkeypatch.setattr(openrouter.urllib.request,'urlopen',fail)
    with pytest.raises(urllib.error.HTTPError):openrouter.gated_urlopen(request,timeout=1)
    directory=rate.api_key_rate_directory('openrouter',secret)
    saved=json.loads((directory/'state.json').read_text())
    if status==429:assert saved['blockedUntilMs']-saved['lastRateLimitMs']>=2000
    else:
        with pytest.raises(rate.ControllerError):openrouter.gated_urlopen(request,timeout=1)
        assert len(calls)==1
    assert secret not in (directory/'state.json').read_text()
