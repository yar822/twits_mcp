"""Finite v2.5/restored-mechanism same600 experiment. No automatic replay."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from collections import Counter
import argparse
import json
import shutil
import time

from llm_backend.execution import execute, ExecutionFailure, dependency_hashes
from llm_backend.adapters.zcode import ZCodeCLI
from llm_backend.files import save, now
from llm_backend.rate_limit import api_key_rate_directory
from . import light_candidate_test as contract
from .light_candidate_envelope import recover

PROJECT = Path(__file__).resolve().parents[1]
PREVIOUS = PROJECT/'worldview_judge/results/gold/gold_light_wv241_judge23_same600_low_20261027_v1_envelope1_after500_untouched1'
WORLD = PROJECT/'research/worldview_construction/gold/gold_light_worldview_v2_4_1_mechanisms_v2_20251020'
ROOT = PROJECT/'worldview_judge/results/gold/gold_light_judge25_mechanisms2_same600_low_20261027_v1'
files = contract.files
CONFIG = contract.CONFIG


def prepare():
    if ROOT.exists():
        raise ValueError('Fresh immutable experiment required')
    manifest = files.load(WORLD/'manifest.json')
    assert manifest['judge_version'] == 'light-worldview-judge-v2.5-draft'
    for name, key in [('system_prompt.txt','system_prompt_sha256'), ('judge_prompt.txt','judge_prompt_sha256'), ('reference_payload.json','reference_payload_sha256')]:
        assert files.sha(WORLD/name) == manifest[key]
    prior_dirs = [PREVIOUS, WORLD, PROJECT/'config/worldview_judging', PROJECT/'config/worldview_construction']
    protected = {str(p.relative_to(PROJECT)):files.sha(p) for d in prior_dirs for p in d.rglob('*') if p.is_file()}
    ROOT.mkdir()
    for name in ['sources.jsonl','batches']:
        if (PREVIOUS/name).is_dir(): shutil.copytree(PREVIOUS/name, ROOT/name)
        else: shutil.copyfile(PREVIOUS/name, ROOT/name)
    for name in ['system_prompt.txt','judge_prompt.txt','reference_payload.json','worldview.json','manifest.json']:
        shutil.copyfile(WORLD/name, ROOT/('worldview_manifest.json' if name == 'manifest.json' else name))
    shutil.copyfile(PREVIOUS/'comparison.jsonl', ROOT/'previous_comparison.jsonl')
    shutil.copyfile(__file__, ROOT/'frozen_runner.py')
    sources = files.rows(ROOT/'sources.jsonl')
    batches = sorted((ROOT/'batches').glob('*.json'))
    flat = [s for p in batches for s in files.load(p)['sources']]
    assert len(sources) == len(flat) == 600 and len(batches) == 30
    assert len({s['source_id'] for s in flat}) == 600
    assert all(set(s)=={'source_id','text'} and type(s['source_id']) is int for s in flat)
    assert {int(s['source_id'].split(':')[-1]):s['text'] for s in sources} == {s['source_id']:s['text'] for s in flat}
    p = dict(version='light-seven-field-same600-v25-envelope-v1', created_at_utc=now(),
             judge_version=manifest['judge_version'], worldview_version=manifest['version'],
             worldview_cutoff=manifest['cutoff_exclusive_utc'], worldview_available_at_utc=manifest['projection_available_at_utc'],
             backend='zcode_cli', model='GLM-5.3', reasoning_effort='low',
             workers=2, batch_max=20, batches=[int(f.stem) for f in batches],
             topic_names=[t['name'] for t in files.load(ROOT/'reference_payload.json')['topics']],
             scheduling='One fully validated real seed completes before followers; two workers; normal1000ms shared starts, degraded pacing/cooldowns/fatal retained.',
             wire_input='sources:[{source_id:numeric,text:full original}]; audit metadata stays local',
             system_prompt_sha256=files.sha(ROOT/'system_prompt.txt'),
             output_fields=contract.FIELDS, no_new_filtering_dedup_or_story_reconstruction=True,
             comparison='Previous v2.3 judge + v2.4.1 worldview vs v2.5 judge + restored editorial mechanisms-v2. Combined-system known-case regression, not isolated or held-out accuracy.',
             validation='Same seven-field partition and whitespace-only restoration as baseline; completed full arrays may receive results envelope only. No semantic/text/label repair or delivered-request replay.',
             transport={'normal_interval_ms':1000,'max_connect_attempts':6,'max_transport_failures':12,'fallback':False,'fatal_reset':False},
             driver_sha256=files.sha(__file__), partition_sha256=files.sha(contract.__file__),
             envelope_sha256=files.sha(PROJECT/'worldview_judge/light_candidate_envelope.py'), dependencies=dependency_hashes('zcode_cli'),
             protected_files=protected, frozen_files={str(f.relative_to(ROOT)):files.sha(f) for f in ROOT.rglob('*') if f.is_file()},
             published=False)
    save(ROOT/'protocol.json',p)
    print(json.dumps({'prepared':True,'sources':600,'batches':30,'protected_files':len(protected),'system_prompt_sha256':p['system_prompt_sha256']}),flush=True)


def verify():
    p = files.load(ROOT/'protocol.json')
    assert files.sha(__file__) == p['driver_sha256']
    assert files.sha(contract.__file__) == p['partition_sha256']
    assert dependency_hashes('zcode_cli') == p['dependencies']
    for f,h in p['frozen_files'].items(): assert files.sha(ROOT/f)==h,f
    return p


def validate(i,p,record,raw,proof=None,error=None):
    payload=files.load(ROOT/'batches'/f'{i:04d}.json')
    sources=[{'source_id':f"marketfeed:{s['source_id']}",'text':s['text']} for s in payload['sources']]
    if error:
        good,errors,extras=[],{s['source_id']:error for s in sources},[]
    else:
        good,errors,extras=contract.partition(raw,sources,set(p['topic_names']))
    out=dict(batch=i,request_id=record['request_id'],available_at_utc=record['available_at_utc'],valid=good,errors=errors,extras=extras,envelope_recovery=proof)
    save(ROOT/'validated'/f'{i:04d}.json',out)
    print(json.dumps({'batch':i,'valid':len(good),'pending':len(errors),'envelope':bool(proof)}),flush=True)
    return out


def one(i,p):
    payload=files.load(ROOT/'batches'/f'{i:04d}.json')
    try:
        result=execute(CONFIG,[{'role':'system','content':(ROOT/'system_prompt.txt').read_text(encoding='utf8')},
            {'role':'user','content':json.dumps(payload,ensure_ascii=False,separators=(',',':'))}],
            root=ROOT/'execution',key_file=PROJECT/'_secrets/zcode_api.txt',
            provenance={'protocol_sha256':files.sha(ROOT/'protocol.json'),'batch':i},
            transport=ZCodeCLI(normal_interval_ms=1000,max_connect_attempts=6,max_transport_failures=12,allow_json_commentary=True))
        return validate(i,p,result.record,result.record['attempt']['raw'])
    except ExecutionFailure as e:
        record=e.record;a=record['attempt'];folder=ROOT/'execution/requests'/e.request_id
        metadata=folder/'attempt/response_metadata.json'
        completed=(a.get('http_status')==200 and not a.get('timed_out') and metadata.exists() and files.load(metadata).get('stop_reason')=='end_turn')
        if completed and a.get('error')=='Incomplete or invalid JSON output':
            try:
                raw,proof=recover(record,folder,[s['source_id'] for s in payload['sources']])
            except (ValueError,TypeError,KeyError):
                return validate(i,p,record,None,error='Completed invalid JSON/container;no replay')
            return validate(i,p,record,raw,proof)
        validate(i,p,record,None,error=f"Backend/transport failure HTTP{a.get('http_status')};no replay")
        raise


def report(status='checkpoint',elapsed=None):
    p=verify();good={};errors={};provenance={};outcomes=[]
    for f in sorted((ROOT/'validated').glob('*.json')):
        v=files.load(f);outcomes.append(v);errors.update(v['errors'])
        for item in v['valid']:
            j=item['judgment'];sid=f"marketfeed:{j['source_id']}";good[sid]=j
            provenance[sid]={'source_id':j['source_id'],'request_id':v['request_id'],'available_at_utc':v['available_at_utc'],**{k:item[k] for k in ['text_echo_recovery','field_order_warning','original_field_order']}}
    previous=files.rows(ROOT/'previous_comparison.jsonl');sources=files.rows(ROOT/'sources.jsonl');comparison=[]
    for old in previous:
        sid=old['source_id'];comparison.append({'source_id':sid,'text':old['text'],'publication_time':old['publication_time'],
            'previous':old['new'],'previous_error':old['new_error'],'old_v23':old['v1_world_v23'],
            'candidate':good.get(sid),'candidate_error':errors.get(sid),'candidate_metadata':provenance.get(sid)})
    for name,rows in [('judgments.jsonl',list(good.values())),('judgment_provenance.jsonl',list(provenance.values())),
                      ('pending.jsonl',[{'source_id':s['source_id'],'text':s['text'],'error':errors[s['source_id']]} for s in sources if s['source_id'] in errors]),('comparison.jsonl',comparison)]:
        (ROOT/name).write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf8')
    records=[files.load(f) for f in (ROOT/'execution/requests').glob('*/result.json')]
    successful=[r for r in records if r['attempt'].get('http_status')==200]
    joint=[r for r in comparison if r['previous'] and r['candidate']]
    metrics=[r['attempt'].get('cache_metrics') or {} for r in records]
    summary=dict(status=status,at_utc=now(),total=600,valid=len(good),technical_pending=len(errors),not_attempted=600-len(good)-len(errors),
        kinds=dict(Counter(j['kind'] for j in good.values())),strengths=dict(Counter(str(j['strength']) for j in good.values())),
        failure_reasons=dict(Counter(errors.values())),joint_valid=len(joint),
        joint_transitions=dict(Counter(str((r['previous']['strength'],r['candidate']['kind'],r['candidate']['strength'])) for r in joint)),
        logical_requests=len(records),connections=sum(r['attempt'].get('connection_attempts',0) for r in records),
        http_statuses=dict(Counter(str(r['attempt'].get('http_status')) for r in records)),
        cache_hits=sum(x.get('cache_hit') is True for x in metrics),successful_responses=len(successful),
        cache_read_tokens=sum(x.get('cache_read_tokens') or 0 for x in metrics),
        total_reported_input_tokens=sum(x.get('total_input_tokens') or 0 for x in metrics),
        usage=[r['attempt'].get('usage') for r in records],elapsed_seconds=elapsed,cost_usd=None,
        whitespace_restorations=sum(bool(x.get('text_echo_recovery')) for x in provenance.values()),
        array_envelopes=sum(bool(v['envelope_recovery']) for v in outcomes),published=False)
    save(ROOT/'summary.json',summary)
    return summary


def run():
    p=verify()
    if (ROOT/'execution/requests').exists(): raise ValueError('No automatic replay/resume')
    state=api_key_rate_directory('zcode_cli',(PROJECT/'_secrets/zcode_api.txt').read_text(encoding='utf-8-sig').strip())/'state.json'
    if state.exists() and files.load(state).get('fatal'): raise ValueError('Shared fatal retained;no reset')
    started=time.monotonic();status='running'
    save(ROOT/'scheduling.json',{'policy':p['scheduling'],'seed_batch':p['batches'][0],'gate':'waiting_for_seed','at_utc':now()})
    try:
        seed=one(p['batches'][0],p)
        if seed['errors'] or seed['extras'] or len(seed['valid'])!=20: raise ValueError('Seed not fully validated;followers held')
        save(ROOT/'scheduling.json',{'policy':p['scheduling'],'seed_batch':p['batches'][0],'seed_request_id':seed['request_id'],
            'seed_completed_at_utc':seed['available_at_utc'],'followers_released_at_utc':now(),'gate':'validated_seed_completed'})
        todo=p['batches'][1:];active={}
        with ThreadPoolExecutor(max_workers=2) as pool:
            while todo or active:
                while todo and len(active)<2:
                    i=todo.pop(0);active[pool.submit(one,i,p)]=i
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for f in done:active.pop(f);f.result()
                save(ROOT/'job_state.json',{'status':'running','at_utc':now(),'remaining_batches':len(todo)+len(active)})
        status='completed_all600_with_explicit_pending'
    except BaseException as e:
        status='stopped_on_failure';save(ROOT/'failure.json',{'at_utc':now(),'error_type':type(e).__name__,'message':str(e)[:300]});raise
    finally:
        s=report(status,time.monotonic()-started)
        save(ROOT/'job_state.json',{k:s[k] for k in ['status','at_utc','valid','technical_pending','not_attempted']})


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['prepare','run','report']);args=parser.parse_args()
    if args.mode=='prepare': prepare()
    elif args.mode=='run': run()
    else: print(json.dumps(report(),indent=2))
