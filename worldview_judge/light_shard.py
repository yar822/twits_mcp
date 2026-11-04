"""Finite later-batch shard with identical execution identity, not a new judgment pass."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import json
import shutil

from llm_backend.files import save, now
from . import light_pipeline as base
from . import light_continue_untouched as continuation

ROOT=continuation.ROOT

def run():
    p=base.verified(ROOT)
    if (ROOT/'later_shard_plan.json').exists():raise ValueError('Do not launch this shard twice')
    indexes=list(range(100,p['batches']))
    if any((ROOT/'validated'/f'{i:04d}.json').exists() for i in indexes):raise ValueError('Later shard must be unsubmitted')
    # Source request identity/config/messages/provenance are EXACTLY the parent's.
    # execute() rejects an in-flight collision or reuses a completed result;
    # it cannot issue a second inference for the same request directory.
    shutil.copyfile(__file__,ROOT/'later_shard_driver.py')
    save(ROOT/'later_shard_plan.json',dict(at_utc=now(),first_batch=100,end_exclusive=p['batches'],
        extra_workers=6,max_total_workers=8,driver_sha256=base.sha(__file__),
        rationale='Accelerate a disjoint later block while initial worker pair processes earlier sources. No prompt,semantic attempt,backend or retry policy change.',
        collision_policy='Same execute identity: cached outcome reused, in-flight/failed outcome stops; never duplicate delivery'))
    todo=indexes[:];status='running'
    try:
        with ThreadPoolExecutor(max_workers=6) as pool:
            active={}
            while todo or active:
                while todo and len(active)<6:
                    i=todo.pop(0);active[pool.submit(continuation.work,i,p)]=i
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for f in done:active.pop(f);f.result()
                save(ROOT/'later_shard_state.json',dict(at_utc=now(),status=status,remaining_batches=len(todo)+len(active)))
        status='completed'
    except Exception as e:
        status='stopped_on_backend_failure'
        save(ROOT/'later_shard_failure.json',dict(at_utc=now(),error_type=type(e).__name__,message=str(e)[:200]))
        raise
    finally:
        save(ROOT/'later_shard_state.json',dict(at_utc=now(),status=status,remaining_batches=len(todo)))
        print(json.dumps(dict(shard_status=status,at_utc=now())),flush=True)

if __name__=='__main__':run()
