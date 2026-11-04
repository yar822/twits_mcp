"""Versioned complete-array envelope recovery; no model replay or label repair."""
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import argparse
import json
import shutil
import time

from llm_backend.execution import execute, ExecutionFailure
from llm_backend.adapters.zcode import ZCodeCLI
from llm_backend.files import save, now
from . import light_candidate_test as judge

PARENT=judge.ROOT
ROOT=PARENT.with_name(PARENT.name+'_envelope1')
files=judge.files

def array_envelope(text,expected_ids):
    def unique(pairs):
        out={}
        for k,v in pairs:
            if k in out:raise ValueError('Duplicate key')
            out[k]=v
        return out
    def bad_constant(value):raise ValueError('Nonfinite JSON')
    raw=json.loads(text,object_pairs_hook=unique,parse_constant=bad_constant)
    if not isinstance(raw,list):raise ValueError('Not an entire JSON array')
    ids=[r.get('source_id') if isinstance(r,dict) else None for r in raw]
    if any(type(i) is not int for i in ids) or len(ids)!=len(set(ids)) or set(ids)!=set(expected_ids):raise ValueError('Array must contain all and only exact supplied IDs once')
    return {'results':raw},{'kind':'complete_array_results_envelope','semantic_changes':False,
        'note':'Add only outer results wrapper;all source rows/keys/values unchanged.'}

def recover(record,folder,expected_ids):
    a=record['attempt'];metadata=folder/'attempt/response_metadata.json'
    if not(a.get('http_status')==200 and not a.get('timed_out') and metadata.exists() and files.load(metadata).get('stop_reason')=='end_turn'):
        raise ValueError('Not a completed successful stream')
    raw,proof=array_envelope((folder/'attempt/response_text.txt').read_text(encoding='utf8'),expected_ids)
    proof.update(original_result=str(folder/'result.json'),original_result_sha256=files.sha(folder/'result.json'),
        original_response_sha256=files.sha(folder/'attempt/response_text.txt'))
    return raw,proof

def validate_and_save(i,p,record,raw,recovery=None):
    payload=files.load(ROOT/'batches'/f'{i:04d}.json')
    sources=[{'source_id':f"marketfeed:{s['source_id']}",'text':s['text']} for s in payload['sources']]
    good,errors,extra=judge.partition(raw,sources,set(p['topic_names']))
    out=dict(batch=i,request_id=record['request_id'],available_at_utc=record['available_at_utc'],valid=good,errors=errors,extras=extra,envelope_recovery=recovery)
    save(ROOT/'validated'/f'{i:04d}.json',out)
    print(json.dumps({'batch':i,'valid':len(good),'pending':len(errors),'array_envelope_recovered':recovery is not None}),flush=True)
    return out

def prepare():
    p=judge.verified()
    if ROOT.exists():raise ValueError('Fresh versioned output required')
    records=[]
    for req in (PARENT/'execution/requests').glob('*/request.json'):
        result=req.with_name('result.json')
        if not result.exists():raise ValueError('Unknown delivery cannot be bypassed')
        record=files.load(result)
        if record['request']['provenance']['batch']!=0:raise ValueError('Expected only original seed')
        payload=files.load(PARENT/'batches/0000.json')
        raw,proof=recover(record,req.parent,[s['source_id'] for s in payload['sources']]);records.append((record,raw,proof))
    if len(records)!=1:raise ValueError('Expected one complete seed response')
    ROOT.mkdir()
    for n in p['frozen_files']:
        out=ROOT/n;out.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(PARENT/n,out)
    shutil.copyfile(PARENT/'protocol.json',ROOT/'protocol.json');shutil.copyfile(__file__,ROOT/'envelope_driver.py')
    plan=dict(version='light-seven-field-same600-envelope-v1',created_at_utc=now(),parent=str(PARENT),driver_sha256=files.sha(__file__),
        parent_summary_sha256=files.sha(PARENT/'summary.json'),parent_seed_validation_sha256=files.sha(PARENT/'validated/0000.json'),
        change='Accept a complete unambiguous JSON array containing all exact expected IDs once by adding results wrapper only. Preserve original response/result and validate identical seven-field semantics. No model resubmission.',
        new_requests=29,original_seed_requests=1,prompt_changed=False,labels_changed=False,field_contract_changed=False,
        parent_protocol_sha256=files.sha(PARENT/'protocol.json'))
    save(ROOT/'envelope_protocol.json',plan)
    for record,raw,proof in records:
        out=validate_and_save(0,p,record,raw,proof)
        if not out['valid']:raise ValueError('No valid seed after envelope recovery')

def one(i,p):
    payload=files.load(ROOT/'batches'/f'{i:04d}.json')
    try:
        result=execute(judge.CONFIG,[{'role':'system','content':(ROOT/'system_prompt.txt').read_text(encoding='utf8')},
            {'role':'user','content':json.dumps(payload,ensure_ascii=False,separators=(',',':'))}],
            root=ROOT/'execution',key_file=judge.PROJECT/'_secrets/zcode_api.txt',
            provenance={'protocol_sha256':files.sha(ROOT/'protocol.json'),'envelope_protocol_sha256':files.sha(ROOT/'envelope_protocol.json'),'batch':i},
            transport=ZCodeCLI(normal_interval_ms=1000,max_connect_attempts=6,max_transport_failures=12,allow_json_commentary=True))
        return validate_and_save(i,p,result.record,result.record['attempt']['raw'])
    except ExecutionFailure as e:
        record=e.record;a=record['attempt'];folder=ROOT/'execution/requests'/e.request_id
        meta=folder/'attempt/response_metadata.json'
        if not(a.get('http_status')==200 and a.get('error')=='Incomplete or invalid JSON output' and not a.get('timed_out') and meta.exists() and files.load(meta).get('stop_reason')=='end_turn'):raise
        try:
            raw,proof=recover(record,folder,[s['source_id'] for s in payload['sources']])
            return validate_and_save(i,p,record,raw,proof)
        except (ValueError,TypeError,KeyError):
            out=dict(batch=i,request_id=e.request_id,available_at_utc=record['available_at_utc'],valid=[],
                errors={f"marketfeed:{s['source_id']}":'Completed invalid JSON/container;no replay' for s in payload['sources']},extras=[],container_failure=True)
            save(ROOT/'validated'/f'{i:04d}.json',out);print(json.dumps({'batch':i,'valid':0,'pending':len(payload['sources'])}),flush=True);return out

def report(status='checkpoint',elapsed=None):
    judge.ROOT=ROOT;s=judge.report(status,elapsed)
    records=[files.load(f) for base in (PARENT,ROOT) for f in (base/'execution/requests').glob('*/result.json')]
    s.update(requests=len(records),connections=sum(r['attempt'].get('connection_attempts',0) for r in records),
        cache_hits=sum(bool((r['attempt'].get('cache_metrics') or {}).get('cache_hit')) for r in records),
        usage=[r['attempt'].get('cache_metrics') for r in records],original_seed_elapsed_seconds=files.load(PARENT/'summary.json')['elapsed_seconds'],
        continuation_elapsed_seconds=elapsed,array_envelopes_recovered=sum(bool(files.load(f).get('envelope_recovery')) for f in (ROOT/'validated').glob('*.json')))
    save(ROOT/'summary.json',s);return s

def run():
    judge.ROOT=ROOT;p=judge.verified();plan=files.load(ROOT/'envelope_protocol.json')
    if files.sha(__file__)!=plan['driver_sha256'] or files.sha(PARENT/'protocol.json')!=plan['parent_protocol_sha256']:raise ValueError('Envelope implementation/provenance changed')
    if (ROOT/'execution/requests').exists():raise ValueError('No automatic replay/resume')
    todo=[i for i in p['batches'] if i!=0]
    started=time.monotonic();status='running';save(ROOT/'job_state.json',dict(status=status,at_utc=now(),remaining_batches=29))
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
        status='stopped_on_failure';save(ROOT/'failure.json',dict(at_utc=now(),error_type=type(e).__name__,message=str(e)[:200]));raise
    finally:
        s=report(status,time.monotonic()-started);save(ROOT/'job_state.json',{k:s[k] for k in ('status','at_utc','valid','validation_pending','not_completed')})

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['prepare','run','report']);args=parser.parse_args()
    if args.mode=='prepare':prepare()
    elif args.mode=='run':run()
    else:report()
