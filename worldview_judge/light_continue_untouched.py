"""Continue only previously unsubmitted light-judge batches; never replay bad output."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import argparse
import json
import shutil
import time

from llm_backend.files import save, now
from . import light_pipeline as base

ROOT=base.ROOT.with_name(base.ROOT.name+'_untouched1')

def prepare():
    base.verified(base.ROOT)
    if ROOT.exists(): raise ValueError('Continuation already prepared')
    if base.load(base.ROOT/'job_state.json')['status']!='stopped_on_failure': raise ValueError('Expected stopped checkpoint')
    for f in (base.ROOT/'execution/requests').glob('*/request.json'):
        r=f.with_name('result.json')
        if not r.exists() or base.load(r)['status']!='completed': raise ValueError('Unknown/backend failure cannot be bypassed')
    p=base.load(base.ROOT/'protocol.json')
    ROOT.mkdir()
    for name in p['frozen_files']:
        f=base.ROOT/name;out=ROOT/name;out.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(f,out)
    shutil.copyfile(base.ROOT/'protocol.json',ROOT/'protocol.json')
    prior={}
    for f in (base.ROOT/'validated').glob('*.json'):
        out=ROOT/'validated'/f.name;out.parent.mkdir(exist_ok=True);shutil.copyfile(f,out)
        prior[str(f.resolve())]=base.sha(f)
    shutil.copyfile(__file__,ROOT/'continuation_driver.py')
    save(ROOT/'continuation.json',dict(created_at_utc=now(),parent=str(base.ROOT),
        parent_protocol_sha256=base.sha(base.ROOT/'protocol.json'),parent_validated=prior,
        driver_sha256=base.sha(__file__),
        policy='Inherited output-failed sources stay pending without replay. Process only never-submitted batches; new source validation failures remain pending while untouched work continues. Stop on any execution/backend failure. No fatal reset/fallback.',
        prompt_changed=False,model_changed=False,prior_requests=3,prior_valid_sources=56,prior_invalid_sources=4))
    return base.verified(ROOT)

def work(i,p):
    try:return base.one(ROOT,i,p)
    except ValueError:
        f=ROOT/'validated'/f'{i:04d}.json'
        # one() saves this only after a completed execution and source validation.
        if not f.exists():raise
        r=base.load(f)
        if not r['errors'] and not r['extras']:raise
        return r

def run():
    p=base.verified(ROOT);plan=base.load(ROOT/'continuation.json')
    if plan['driver_sha256']!=base.sha(__file__):raise ValueError('Continuation changed')
    for f,h in plan['parent_validated'].items():
        if base.sha(f)!=h:raise ValueError('Parent evidence changed')
    for f in (ROOT/'execution/requests').glob('*/request.json'):
        r=f.with_name('result.json')
        if not r.exists() or base.load(r)['status']!='completed':raise ValueError('No replay of unresolved/backend failure')
    todo=[i for i in range(p['batches']) if not (ROOT/'validated'/f'{i:04d}.json').exists()]
    started=time.monotonic();status='running'
    save(ROOT/'job_state.json',dict(status=status,at_utc=now(),remaining_batches=len(todo)))
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            active={}
            while todo or active:
                while todo and len(active)<2:
                    i=todo.pop(0);active[pool.submit(work,i,p)]=i
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for f in done:active.pop(f);f.result()
                save(ROOT/'job_state.json',dict(status='running',at_utc=now(),remaining_batches=len(todo)+len(active)))
        status='completed_with_explicit_validation_pending'
    except Exception as e:
        status='stopped_on_backend_failure'
        save(ROOT/'failure.json',dict(at_utc=now(),error_type=type(e).__name__,message=str(e)[:200]))
        raise
    finally:
        s=base.summarize(ROOT,status,time.monotonic()-started)
        s['inherited_execution_summary']=base.load(base.ROOT/'summary.json')
        s['requests_including_parent']=s['requests']+plan['prior_requests']
        save(ROOT/'summary.json',s)
        save(ROOT/'job_state.json',{k:s[k] for k in ('status','at_utc','valid','processing_pending')})
        print(json.dumps({k:s[k] for k in ('status','valid','processing_pending','materiality','requests_including_parent')}),flush=True)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','run']);a=p.parse_args()
    if a.mode=='prepare':prepare()
    else:run()
