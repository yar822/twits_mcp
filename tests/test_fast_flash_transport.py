import importlib.util
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import time
import pytest
from llm_backend.files import save,now
from llm_backend import rate_limit
from worldview_judge import unattended_flash_fast_v1 as job
from worldview_judge.transport_fast_supervisor_v1 import supervise

ROOT=Path(__file__).resolve().parents[1]
PREPARED=ROOT/'worldview_judge/results/gold/gold_judge28_world254_flash_low_same600_20261101_v3_fast/main'

@pytest.fixture
def local_run(tmp_path,monkeypatch):
    run=tmp_path/'run';shutil.copytree(PREPARED,run)
    # Reconstruct the sealed preparation state; the real parent has since run.
    from worldview_judge.unattended_state_v2 import State
    migration=json.loads((run/'inputs/continuation_migration.json').read_bytes())
    with sqlite3.connect((PREPARED/'checkpoint.sqlite3').as_uri()+'?mode=ro',uri=True)as db:
        accepted={sid:raw for sid,raw in db.execute("select id,judgment from sources where status='accepted'")}
    for name in ['checkpoint.sqlite3','checkpoint.sqlite3-wal','checkpoint.sqlite3-shm','stop_after_active.json']:
        (run/name).unlink(missing_ok=True)
    state=State(run)
    state.initialize([json.loads(l)for l in(run/'inputs/sources.jsonl').read_text(encoding='utf8').splitlines()if l.strip()])
    with state.db:
        for t in migration['transitions']:
            sid=t['source_id'];status=t['target']
            state.db.execute('UPDATE sources SET status=?,initial_done=?,corrections=?,judgment=?,provenance=?WHERE id=?',
                (status,int(status!='untouched'),t['actual_consumed_corrections'],accepted.get(sid)if status=='accepted'else None,
                 json.dumps(dict(phase='imported_accepted'))if status=='accepted'else None,sid))
        state.set('imported_accepted',migration['counts']['accepted'])
        state.set('imported_correction_attempts',{str(t['source_id']):t['actual_consumed_corrections']for t in migration['transitions']if t['actual_consumed_corrections']})
    state.close()
    # Keep a private controller directory; these tests never touch live key state.
    monkeypatch.setattr(rate_limit,'api_key_rate_directory',lambda *a:tmp_path/'gate')
    helper=Path(__file__).with_name('test_unattended_judge_v3.py')
    spec=importlib.util.spec_from_file_location('fast_fake_helpers',helper);h=importlib.util.module_from_spec(spec);spec.loader.exec_module(h)
    return run,h

def install(monkeypatch,run,helpers,failures=1,unknown=False,auth=False):
    normal=helpers.FakeTransport(lambda *a:{})
    calls=[]
    def transport(args):
        calls.append(1)
        if auth:return helpers.FakeTransport(lambda *a:dict(http_status=401))(args)
        if len(calls)>failures:return normal(args)
        body,provider,key,output,timeout,reserve,context=args
        f=Path(output).with_suffix('');f.mkdir(parents=True)
        (f/'response_text.txt').write_text('');save(f/'response_metadata.json',dict(stop_reason=None))
        (f/'audit.jsonl').write_text('\n'.join(json.dumps(x)for x in [dict(event='guard_installed'),dict(event='model_request'),dict(event='transport_error',safePreSend=not unknown)])+'\n')
        return dict(raw=None,http_status=None,timed_out=False,delivery_status='unknown'if unknown else'not_sent',
                    transport_error_code='ECONNRESET',connection_attempts=1,inference_requests=1,fatal_backend=True,available_at_utc=now())
    import llm_backend.adapters.zcode_fast_v1 as adapter
    monkeypatch.setattr(adapter,'ZCodeCLI',lambda **kw:transport)
    key=run.parent/'dummy.txt';key.write_text('offline_dummy_key_0123456789')
    return calls,key

@pytest.mark.parametrize('unknown,auth',[(False,False),(True,False),(False,True)])
def test_real_engine_safe_recovery_unknown_hold_and_auth_stop(local_run,monkeypatch,unknown,auth):
    run,h=local_run;calls,key=install(monkeypatch,run,h,unknown=unknown,auth=auth)
    clock=[time.time()];waits=[]
    def sleep(seconds):waits.append(seconds);clock[0]+=seconds
    result=supervise(run,key,job.run_engine,job.verify,clock=lambda:clock[0],sleep=sleep)
    assert all(result['audit'].values())
    if auth:
        assert result['status']=='blocked_backend'and len(calls)==1
    elif unknown:
        assert result['accepted']==517 and result['held']==20 and not waits
    else:
        assert result['accepted']==537 and result['pending']==0
        assert sum(waits)>=599 # failed-cycle delay remains enforced
    with sqlite3.connect(run/'checkpoint.sqlite3')as db:
        assert db.execute("select count(*)from sources where status='accepted'").fetchone()[0]==result['accepted']

def test_fast_adapter_timeout_and_backoff_validation():
    from llm_backend.adapters.zcode_fast_v1 import ZCodeCLI
    a=ZCodeCLI();assert a.connect_timeout_ms==30000 and a.retry_delays_ms==(5000,15000)
    with pytest.raises(ValueError):ZCodeCLI(connect_timeout_ms=0)
    with pytest.raises(ValueError):ZCodeCLI(retry_delays_ms=(1,))

def test_fast_controller_local_errors_preserve_global_stops_and_short_backoff(tmp_path):
    script=r"""
const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {createController}=require(process.argv[1]);
const dir=process.argv[2];fs.mkdirSync(dir,{recursive:true});
const file=path.join(dir,'state.json');
const initial={lastStartMs:null,blockedUntilMs:0,lastRateLimitMs:null,degraded:false,cleanSuccesses:0,fatal:{code:'transport_exhausted',status:null,atMs:1}};
fs.writeFileSync(file,JSON.stringify(initial));const events=[];
(async()=>{
 const c=createController(dir,{},e=>events.push(e),{transportFailuresLocal:true,retryDelaysMs:[5000,15000]});
 await c.acquire();assert.equal(await c.transport('ECONNRESET'),false);assert.equal(await c.transport('ECONNRESET'),false);assert.equal(await c.transport('ECONNRESET'),true);
 const after=JSON.parse(fs.readFileSync(file));assert.deepEqual(after.fatal,initial.fatal);assert.equal(after.degraded,false);assert.equal(after.transportFailures,undefined);
 assert.deepEqual(events.filter(e=>e.event==='request_transport_failure').slice(0,2).map(e=>e.pauseMs),[5000,15000]);
 after.fatal={status:401,code:'auth',atMs:2};fs.writeFileSync(file,JSON.stringify(after));
 await assert.rejects(c.acquire(),/stopped/);console.log('local backoff, legacy transport stop and auth protection passed');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    p=subprocess.run([rate_limit.NODE,'-e',script,str(ROOT/'llm_backend/adapters/cli_rate_limit_fast_v1.cjs'),str(tmp_path/'gate')],capture_output=True,text=True)
    assert p.returncode==0,p.stderr
