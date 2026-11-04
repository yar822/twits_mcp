"""Finish only 220 never-submitted sources after the recorded provider500;no replay."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import json
import shutil
import time

from llm_backend.files import save, now
from llm_backend.rate_limit import api_key_rate_directory
from . import light_candidate_envelope as envelope

PARENT=envelope.ROOT
ORIGIN=envelope.PARENT
ROOT=PARENT.with_name(PARENT.name+'_after500_untouched1')
files=envelope.files
judge=envelope.judge

def check_no_shared_fatal():
    state=api_key_rate_directory('zcode_cli',(judge.PROJECT/'_secrets/zcode_api.txt').read_text(encoding='utf-8-sig').strip())/'state.json'
    if state.exists() and files.load(state).get('fatal'):raise ValueError('Existing shared fatal stop retained;no reset')

def prepare():
    judge.ROOT=PARENT;p=judge.verified();check_no_shared_fatal()
    if ROOT.exists():raise ValueError('Fresh continuation required')
    failed=[]
    for request in (PARENT/'execution/requests').glob('*/request.json'):
        result=request.with_name('result.json')
        if not result.exists():raise ValueError('Unknown delivery cannot be bypassed')
        r=files.load(result);a=r['attempt']
        if a.get('http_status')!=200:
            if a.get('http_status')!=500 or str(a.get('code'))!='1234':raise ValueError('Unexpected backend failure;stop')
            failed.append((r,result))
    if len(failed)!=1:raise ValueError('Expected exactly the diagnosed provider500')
    ROOT.mkdir()
    for n in p['frozen_files']:
        f=ROOT/n;f.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(PARENT/n,f)
    for name in ['protocol.json','envelope_protocol.json']:shutil.copyfile(PARENT/name,ROOT/name)
    inherited={}
    for f in (PARENT/'validated').glob('*.json'):
        out=ROOT/'validated'/f.name;out.parent.mkdir(exist_ok=True);shutil.copyfile(f,out);inherited[str(f)]=files.sha(f)
    for r,result in failed:
        i=r['request']['provenance']['batch'];payload=files.load(ROOT/'batches'/f'{i:04d}.json')
        if (ROOT/'validated'/f'{i:04d}.json').exists():raise ValueError('Failed batch already has outcome')
        save(ROOT/'validated'/f'{i:04d}.json',dict(batch=i,request_id=r['request_id'],available_at_utc=r['available_at_utc'],
            valid=[],errors={f"marketfeed:{s['source_id']}":'Provider HTTP500/code1234;response received;no replay' for s in payload['sources']},
            extras=[],backend_failure=True,original_result=str(result)))
    todo=[i for i in p['batches'] if not (ROOT/'validated'/f'{i:04d}.json').exists()]
    if len(todo)!=11:raise ValueError('Expected exactly220 never-submitted sources')
    shutil.copyfile(__file__,ROOT/'after500_driver.py')
    save(ROOT/'after500_protocol.json',dict(created_at_utc=now(),parent=str(PARENT),origin=str(ORIGIN),
        driver_sha256=files.sha(__file__),inherited_validated=inherited,parent_summary_sha256=files.sha(PARENT/'summary.json'),
        failed_request_sha256=files.sha(failed[0][1]),failed_batch=failed[0][0]['request']['provenance']['batch'],
        new_batches=todo,new_calls=11,new_sources=220,
        policy='Original user-authorized600 only. HTTP500 request remains pending,never replayed. Shared gate has no fatal;cooldown respected. No clearing any stop. Only unsubmitted sources;any new backend failure stops. Prompt/model/contract unchanged.',
        fallback=False,fatal_reset=False,failed_request_replayed=False))
    print(json.dumps({'prepared':True,'new_sources':220,'new_calls':11,'held_backend_pending':20}),flush=True)

def report(status='checkpoint',elapsed=None):
    envelope.ROOT=ROOT;judge.ROOT=ROOT;s=envelope.report(status,elapsed)
    rs=[files.load(f) for root in (ORIGIN,PARENT,ROOT) for f in (root/'execution/requests').glob('*/result.json')]
    s.update(requests=len(rs),connections=sum(r['attempt'].get('connection_attempts',0) for r in rs),
        cache_hits=sum(bool((r['attempt'].get('cache_metrics') or {}).get('cache_hit')) for r in rs),
        usage=[r['attempt'].get('cache_metrics') for r in rs],provider500_requests=sum(r['attempt'].get('http_status')==500 for r in rs),
        first_continuation_elapsed_seconds=files.load(PARENT/'summary.json')['continuation_elapsed_seconds'],
        after500_elapsed_seconds=elapsed,
        explanation='19 requests before stop,11 new wholly unsubmitted batches after cooldown. No failed request replay or shared fatal reset.')
    save(ROOT/'summary.json',s);return s

def run():
    check_no_shared_fatal();envelope.ROOT=ROOT;judge.ROOT=ROOT;p=judge.verified();plan=files.load(ROOT/'after500_protocol.json')
    if files.sha(__file__)!=plan['driver_sha256']:raise ValueError('Frozen continuation changed')
    for f,h in plan['inherited_validated'].items():
        if files.sha(f)!=h:raise ValueError('Original outcome changed')
    if (ROOT/'execution/requests').exists():raise ValueError('No automatic replay/resume')
    todo=plan['new_batches'][:];started=time.monotonic();status='running'
    save(ROOT/'job_state.json',dict(status=status,at_utc=now(),remaining_batches=len(todo)))
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            active={}
            while todo or active:
                while todo and len(active)<2:
                    i=todo.pop(0);active[pool.submit(envelope.one,i,p)]=i
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for f in done:active.pop(f);f.result()
                save(ROOT/'job_state.json',dict(status='running',at_utc=now(),remaining_batches=len(todo)+len(active)))
        status='completed_all600_with_explicit_pending'
    except BaseException as e:
        status='stopped_on_failure';save(ROOT/'failure.json',dict(at_utc=now(),error_type=type(e).__name__,message=str(e)[:200]));raise
    finally:
        s=report(status,time.monotonic()-started);save(ROOT/'job_state.json',{k:s[k] for k in ('status','at_utc','valid','validation_pending','not_completed')})

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','run','report']);args=p.parse_args()
    if args.mode=='prepare':prepare()
    elif args.mode=='run':run()
    else:report()
