"""Isolate completed invalid-JSON batch; finish only never-submitted same600 inputs."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import json
import shutil
import time

from llm_backend.execution import execute, ExecutionFailure
from llm_backend.adapters.zcode import ZCodeCLI
from llm_backend.files import save, now
from . import light_v23_same600 as candidate

PARENT=candidate.ROOT
ROOT=PARENT.with_name(PARENT.name+'_untouched1')
base=candidate.base

def complete_invalid_json(record,folder):
    a=record['attempt'];metadata=folder/'attempt/response_metadata.json'
    return (record['status']=='failed' and a.get('http_status')==200
        and a.get('error')=='Incomplete or invalid JSON output' and not a.get('timed_out')
        and metadata.exists() and base.load(metadata).get('stop_reason')=='end_turn')

def prepare():
    if ROOT.exists():raise ValueError('Fresh continuation required')
    p=candidate.verified();failed=[]
    for req in (PARENT/'execution/requests').glob('*/request.json'):
        result=req.with_name('result.json')
        if not result.exists():raise ValueError('Unknown delivery cannot be bypassed')
        r=base.load(result)
        if r['status']!='completed':
            if not complete_invalid_json(r,req.parent):raise ValueError('Transport/backend failure cannot be bypassed')
            failed.append((r,req.parent))
    if len(failed)!=1:raise ValueError('Expected exactly the inspected single invalid-JSON batch')
    ROOT.mkdir()
    for n in p['frozen_files']:
        out=ROOT/n;out.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(PARENT/n,out)
    shutil.copyfile(PARENT/'protocol.json',ROOT/'protocol.json')
    inherited={}
    for f in (PARENT/'validated').glob('*.json'):
        out=ROOT/'validated'/f.name;out.parent.mkdir(exist_ok=True);shutil.copyfile(f,out)
        inherited[str(f)]=base.sha(f)
    for r,folder in failed:
        i=r['request']['provenance']['batch'];payload=base.load(ROOT/'batches'/f'{i:04d}.json')
        save(ROOT/'validated'/f'{i:04d}.json',dict(batch=i,request_id=r['request_id'],available_at_utc=r['available_at_utc'],valid=[],
            errors={f"marketfeed:{s['source_id']}":'Completed invalid JSON; source result unavailable; no rejudgment' for s in payload['sources']},
            extras=[],container_failure=True,original_result=str(folder/'result.json')))
    shutil.copyfile(__file__,ROOT/'continuation_driver.py')
    save(ROOT/'continuation.json',dict(at_utc=now(),parent=str(PARENT),driver_sha256=base.sha(__file__),
        inherited_validated=inherited,parent_summary_sha256=base.sha(PARENT/'summary.json'),
        policy='Same600 authorization. Completed malformed JSON is isolated as20pending without repair/replay;continue400 never-submitted inputs only. Same prompt/model/validator/batching. Backend/transport failures still stop. No fallback/fatal reset.',
        inherited_outcome_count=10,expected_new_calls=20,failed_batch=7,
        fallback=False,fatal_reset=False,semantic_attempts_per_source_new_worldview=1))
    print(json.dumps({'inherited_sources':200,'never_submitted_sources':400,'new_calls':20}),flush=True)

def one(i,p):
    try:return candidate.one(i,p)
    except ExecutionFailure as e:
        folder=ROOT/'execution/requests'/e.request_id
        if not complete_invalid_json(e.record,folder):raise
        payload=base.load(ROOT/'batches'/f'{i:04d}.json')
        out=dict(batch=i,request_id=e.request_id,available_at_utc=e.record['available_at_utc'],valid=[],
            errors={f"marketfeed:{s['source_id']}":'Completed invalid JSON; no replay' for s in payload['sources']},extras=[],container_failure=True)
        save(ROOT/'validated'/f'{i:04d}.json',out)
        print(json.dumps({'batch':i,'valid':0,'container_pending':20}),flush=True)
        return out

def finish_report(status,elapsed):
    s=candidate.report(status,elapsed)
    plan=base.load(ROOT/'continuation.json')
    attempts=[]
    for root in (PARENT,ROOT):
        attempts.extend(base.load(f) for f in (root/'execution/requests').glob('*/result.json'))
    s.update(request_count=len(attempts),connection_attempts=sum(o['attempt'].get('connection_attempts',0) for o in attempts),
        cache_hits=sum(bool((o['attempt'].get('cache_metrics') or {}).get('cache_hit')) for o in attempts),
        usage=[o['attempt'].get('cache_metrics') for o in attempts],
        invalid_json_batches=sum(bool(base.load(f).get('container_failure')) for f in (ROOT/'validated').glob('*.json')),
        original_phase_elapsed_seconds=base.load(PARENT/'summary.json')['elapsed_seconds'],
        continuation_elapsed_seconds=elapsed,parent=str(PARENT))
    save(ROOT/'summary.json',s)
    return s

def run():
    candidate.ROOT=ROOT
    p=candidate.verified();plan=base.load(ROOT/'continuation.json')
    if plan['driver_sha256']!=base.sha(__file__):raise ValueError('Continuation changed')
    for f,h in plan['inherited_validated'].items():
        if base.sha(f)!=h:raise ValueError('Original result changed')
    if (ROOT/'execution/requests').exists():raise ValueError('No automatic continuation replay')
    todo=[i for i in p['batches'] if not (ROOT/'validated'/f'{i:04d}.json').exists()]
    if len(todo)!=20:raise ValueError('Expected20 wholly unsubmitted batches')
    started=time.monotonic();status='running'
    save(ROOT/'job_state.json',dict(status=status,at_utc=now(),remaining_batches=len(todo)))
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            active={}
            while todo or active:
                while todo and len(active)<2:
                    i=todo.pop(0);active[pool.submit(one,i,p)]=i
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for f in done:active.pop(f);f.result()
                save(ROOT/'job_state.json',dict(status='running',at_utc=now(),remaining_batches=len(todo)+len(active)))
        status='completed_all600_with_explicit_pending'
    except BaseException as e:
        status='stopped_on_failure'
        save(ROOT/'failure.json',dict(at_utc=now(),error_type=type(e).__name__,message=str(e)[:200]))
        raise
    finally:
        s=finish_report(status,time.monotonic()-started)
        save(ROOT/'job_state.json',{k:s[k] for k in ('status','at_utc','valid','validation_pending','not_completed')})

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','run']);a=p.parse_args()
    if a.mode=='prepare':prepare()
    else:run()
