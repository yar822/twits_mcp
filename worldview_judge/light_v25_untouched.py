"""Continue only unsubmitted same600 batches; preserve partial-seed checkpoint."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import argparse
import json
import shutil
import time
from llm_backend.files import save, now
from . import light_v25_same600 as base

PARENT=base.ROOT
ROOT=PARENT.with_name(PARENT.name+'_untouched1')
files=base.files


def prepare():
    p=base.verify()
    assert not ROOT.exists()
    v=files.load(PARENT/'validated/0000.json')
    assert len(v['valid'])==18 and len(v['errors'])==2 and not v['extras']
    requests=list((PARENT/'execution/requests').glob('*/result.json'))
    assert len(requests)==1 and files.load(requests[0])['attempt']['http_status']==200
    ROOT.mkdir()
    for n in p['frozen_files']:
        dst=ROOT/n;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(PARENT/n,dst)
    shutil.copyfile(PARENT/'protocol.json',ROOT/'protocol.json')
    shutil.copytree(PARENT/'validated',ROOT/'validated')
    shutil.copyfile(__file__,ROOT/'continuation_driver.py')
    save(ROOT/'continuation.json',dict(created_at_utc=now(),parent=str(PARENT),driver_sha256=files.sha(__file__),
        parent_summary_sha256=files.sha(PARENT/'summary.json'),parent_seed_sha256=files.sha(PARENT/'validated/0000.json'),
        parent_request_sha256=files.sha(requests[0]),new_calls=29,new_sources=580,
        policy='First completed seed has18 valid,2 punctuation/text failures; preserve without replay. Subsequent untouched real batches sequential until fully validated seed,then2workers. Same prefix/model/schema/validator and shared pacing. Backend errors stop.',
        failed_source_replayed=False,semantic_repair=False,fatal_reset=False))


def report(status='checkpoint',elapsed=None):
    base.ROOT=ROOT;s=base.report(status,elapsed)
    rs=[files.load(f)for root in(PARENT,ROOT)for f in(root/'execution/requests').glob('*/result.json')]
    ms=[r['attempt'].get('cache_metrics')or{}for r in rs]
    from collections import Counter
    s.update(logical_requests=len(rs),connections=sum(r['attempt'].get('connection_attempts',0)for r in rs),
        http_statuses=dict(Counter(str(r['attempt'].get('http_status'))for r in rs)),
        successful_responses=sum(r['attempt'].get('http_status')==200 for r in rs),
        cache_hits=sum(x.get('cache_hit')is True for x in ms),cache_read_tokens=sum(x.get('cache_read_tokens')or 0 for x in ms),
        raw_usage=[x.get('raw_usage')for x in ms],
        original_seed_elapsed_seconds=files.load(PARENT/'summary.json')['elapsed_seconds'],continuation_elapsed_seconds=elapsed)
    save(ROOT/'summary.json',s);return s


def run():
    base.ROOT=ROOT;p=base.verify();plan=files.load(ROOT/'continuation.json')
    assert files.sha(__file__)==plan['driver_sha256']
    assert files.sha(PARENT/'validated/0000.json')==plan['parent_seed_sha256']
    assert files.sha(PARENT/'summary.json')==plan['parent_summary_sha256']
    if(ROOT/'execution/requests').exists():raise ValueError('No automatic replay')
    started=time.monotonic();status='running';todo=p['batches'][1:];seeds=[]
    try:
        while todo:
            i=todo.pop(0);v=base.one(i,p);seeds.append({'batch':i,'request_id':v['request_id'],'valid':len(v['valid']),'pending':len(v['errors'])})
            if not v['errors'] and not v['extras'] and len(v['valid'])==20:
                save(ROOT/'scheduling.json',dict(policy=p['scheduling'],seed_attempts=seeds,gate='validated_seed_completed',
                    seed_completed_at_utc=v['available_at_utc'],followers_released_at_utc=now()))
                break
            if not v['valid']:raise ValueError('No validated seed sources;stop')
        with ThreadPoolExecutor(max_workers=2)as pool:
            active={}
            while todo or active:
                while todo and len(active)<2:
                    i=todo.pop(0);active[pool.submit(base.one,i,p)]=i
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for f in done:active.pop(f);f.result()
                save(ROOT/'job_state.json',dict(status='running',at_utc=now(),remaining_batches=len(todo)+len(active)))
        status='completed_all600_with_explicit_pending'
    except BaseException as e:
        status='stopped_on_failure';save(ROOT/'failure.json',dict(at_utc=now(),error_type=type(e).__name__,message=str(e)[:300]));raise
    finally:
        s=report(status,time.monotonic()-started);save(ROOT/'job_state.json',{k:s[k]for k in['status','at_utc','valid','technical_pending','not_attempted']})


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('mode',choices=['prepare','run','report']);a=p.parse_args()
    if a.mode=='prepare':prepare()
    elif a.mode=='run':run()
    else:print(json.dumps(report(),indent=2))
