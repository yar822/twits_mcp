"""Finite Gold archive continuation through 2026-02-20; post-plan recovery/corrections."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from collections import Counter
import argparse
import json
import shutil
import time

from llm_backend.execution import execute, ExecutionFailure, dependency_hashes, ExecutionConfig
from llm_backend.adapters.zcode import ZCodeCLI
from llm_backend.files import save, now
from llm_backend.rate_limit import api_key_rate_directory
from . import light_output_recovery_v1 as contract
from . import light_postprocess_v2 as postprocess
from .light_failure_scope_v1 import classify
from . import light_failure_scope_v1 as scopes
from research.llm_benchmarks import worldview_inflections_v1 as matcher
from twits_mcp.text_dedup import deduplicate_sources
from twits_mcp.oil_major_archive import coverage_gaps
from datetime import timedelta
import hashlib
import re
import sqlite3
from . import light_pipeline as files
from .light_candidate_envelope import recover

PROJECT = Path(__file__).resolve().parents[1]
PREVIOUS = PROJECT/'worldview_judge/results/gold/gold_light_judge28_world254reviewed_same600_low_20261028_recovery_v1'
BUNDLE = PROJECT/'research/worldview_construction/gold/gold_light_worldview_v2_5_4_reviewed_20251020_v1'
WORLD = PROJECT/'research/worldview_construction/gold/gold_light_worldview_v2_5_4_reviewed_20251020_v1'
ROOT = PROJECT/'worldview_judge/results/gold/gold_light_judge28_world254reviewed_20251020_20260220_low_20261028_v3'
CONTINUE_FROM=ROOT.with_name(ROOT.name.replace('_v3','_v2'))
START='2025-10-20T00:00:00Z'
END='2026-02-21T00:00:00Z'
FINAL=ROOT.with_name(ROOT.name+'_recovery_v1')
CONFIG = ExecutionConfig(backend='zcode_cli',model='GLM-5.3',provider_slug='zcode-cli',provider_response_name='Z.ai via ZCode CLI',reasoning_effort='low',timeout_seconds=1200)


def select_sources(raw, rules, done):
    """Current retrieval lanes,48h full-wording dedup,then exact accepted-ID reuse."""
    audit=[];candidates=[]
    for numeric,at,text in raw:
        if not files.instant(START)<=files.instant(at)<files.instant(END):
            raise ValueError('Publication outside requested UTC window')
        sid=f'marketfeed:{numeric}'
        if numeric in done and done[numeric]['text']!=text:
            raise ValueError('Previously judged source text differs from archive')
        topics=matcher.hits(text,rules)
        lane=('worldview_rules' if topics else 'unmatched_gold' if re.search(r'\b(?:gold|bullion|XAUUSD|XAU)\b',text,re.I)
              else 'unmatched_audit' if int(hashlib.sha256(str(numeric).encode()).hexdigest(),16)%100==0 else 'not_selected')
        row=dict(source_id=sid,publication_time=at,text=text,matched_topics=topics,lane=lane)
        audit.append(row)
        if lane!='not_selected':candidates.append(row)
    kept,duplicates=deduplicate_sources(candidates,48)
    new=[s for s in kept if int(s['source_id'].split(':')[-1])not in done]
    return audit,kept,duplicates,new


def prepare():
    if ROOT.exists():raise ValueError('Fresh continuation output required')
    parent=files.load(CONTINUE_FROM/'protocol.json')
    for f,h in files.load(CONTINUE_FROM/'artifact_hashes.json').items():assert files.sha(CONTINUE_FROM/f)==h,f
    requests=list((CONTINUE_FROM/'execution/requests').glob('*/request.json'))
    attempted=set()
    for req in requests:
        if not req.with_name('result.json').exists():raise ValueError('Unreconciled request;no blind replay')
        record=files.load(req.with_name('result.json'));batch=record['request']['provenance']['batch']
        if batch in attempted:raise ValueError('Multiple original attempts for batch')
        attempted.add(batch)
        assert (CONTINUE_FROM/'validated'/f'{batch:04d}.json').exists()
    shutil.copytree(CONTINUE_FROM,ROOT)
    for name in ['protocol.json','artifact_hashes.json','REPORT.md','summary.json','failure.json','job_state.json','checkpoint.json','checkpoint_combined_judgments.jsonl','scheduling.json']:
        source=ROOT/name
        if source.exists():
            target=ROOT/'inherited_checkpoint'/name;target.parent.mkdir(exist_ok=True);shutil.move(str(source),str(target))
    shutil.copyfile(__file__,ROOT/'frozen_runner.py')
    shutil.copyfile(scopes.__file__,ROOT/'frozen_failure_scope.py')
    shutil.copyfile(postprocess.__file__,ROOT/'frozen_postprocessor.py')
    for vfile in(ROOT/'validated').glob('*.json'):
        value=files.load(vfile);record=files.load(ROOT/'execution/requests'/value['request_id']/'result.json')
        meta=ROOT/'execution/requests'/value['request_id']/'attempt/response_metadata.json'
        scope=classify(record['attempt'],files.load(meta)if meta.exists()else{})
        if scope=='backend_stop':raise ValueError('Original backend-wide failure needs resolution')
        value.update(inherited=True,pending_scope=scope,origin_root=str(CONTINUE_FROM));save(vfile,value)
    parent.update(version='light-gold-date-window-v1.2',created_at_utc=now(),
                  driver_sha256=files.sha(__file__),scope_sha256=files.sha(scopes.__file__),postprocess_sha256=files.sha(postprocess.__file__),
                  continuation_parent=str(CONTINUE_FROM),inherited_batches=sorted(attempted),
                  inherited_requests=len(requests),untouched_batches=[i for i in parent['batches']if i not in attempted],
                  post_plan='Complete initial pass including held rejections;local recovery;up to3isolated corrections for eligible technical failures only. Rejected/uncertain deliveries excluded.',
                  failure_policy='Request-scoped1301 and uncertain delivery held without replay;continue untouched work. Genuine account/auth/quota failures stop backend. No reset or fallback.')
    parent['protected_files'].update({str(f.relative_to(PROJECT)):files.sha(f)for f in CONTINUE_FROM.rglob('*')if f.is_file()})
    # Output/checkpoint files are mutable; actual inputs and inherited raw evidence are frozen.
    names=list(parent['frozen_files'])+['frozen_failure_scope.py','frozen_postprocessor.py']
    parent['frozen_files']={name:files.sha(ROOT/name)for name in names}
    parent['frozen_files'].update({str(f.relative_to(ROOT)):files.sha(f)for f in(ROOT/'execution').rglob('*')if f.is_file()})
    save(ROOT/'protocol.json',parent)
    report('prepared_continuation')
    print(json.dumps({'inherited_batches':len(attempted),'untouched_batches':len(parent['untouched_batches']),'untouched_sources':9143,'reused_previous_sample':600}),flush=True)


def verify():
    p = files.load(ROOT/'protocol.json')
    assert files.sha(__file__) == p['driver_sha256']
    assert files.sha(contract.__file__) == p['partition_sha256']
    assert dependency_hashes('zcode_cli') == p['dependencies']
    for f,h in p['frozen_files'].items(): assert files.sha(ROOT/f)==h,f
    assert files.sha(matcher.__file__)==p['matcher_sha256']
    assert files.sha(scopes.__file__)==p['scope_sha256']
    assert files.sha(postprocess.__file__)==p['postprocess_sha256']
    for f,h in p['protected_files'].items(): assert files.sha(PROJECT/f)==h,f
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
    if dependency_hashes('zcode_cli')!=p['dependencies'] or files.sha(__file__)!=p['driver_sha256']:
        raise ValueError('Frozen implementation changed;no further requests')
    payload=files.load(ROOT/'batches'/f'{i:04d}.json')
    try:
        result=execute(CONFIG,[{'role':'system','content':(ROOT/'system_prompt.txt').read_text(encoding='utf8')},
            {'role':'user','content':json.dumps(payload,ensure_ascii=False,separators=(',',':'))}],
            root=ROOT/'execution',key_file=PROJECT/'_secrets/zcode_api.txt',
            provenance={'protocol_sha256':files.sha(ROOT/'protocol.json'),'batch':i},
            transport=ZCodeCLI(normal_interval_ms=1000,max_connect_attempts=6,max_transport_failures=12,allow_json_commentary=True))
        # Do not accept duplicate keys hidden by the transport's ordinary parser.
        text=(ROOT/'execution/requests'/result.request_id/'attempt/response_text.txt').read_text(encoding='utf8').strip()
        if text.startswith('```')and text.endswith('```'):text='\n'.join(text.splitlines()[1:-1])
        try:raw=contract.strict_json(text)
        except ValueError:
            return validate(i,p,result.record,None,error='Completed invalid JSON/container;post-plan local recovery')
        return validate(i,p,result.record,raw)
    except ExecutionFailure as e:
        record=e.record;a=record['attempt'];folder=ROOT/'execution/requests'/e.request_id
        meta=folder/'attempt/response_metadata.json'
        scope=classify(a,files.load(meta)if meta.exists()else{})
        if scope=='completed_output':
            return validate(i,p,record,None,error='Completed invalid JSON/container;post-plan local recovery')
        if scope in ('request_rejected','uncertain_delivery'):
            reason='Provider request rejected HTTP400/code1301;held without replay'if scope=='request_rejected'else'Uncertain/partial delivery;held without replay'
            outcome=validate(i,p,record,None,error=reason);outcome['pending_scope']=scope;save(ROOT/'validated'/f'{i:04d}.json',outcome)
            return outcome
        validate(i,p,record,None,error=f"Backend-wide failure HTTP{a.get('http_status')};no replay")
        raise


def report(status='checkpoint',elapsed=None):
    p=verify();good={};errors={};provenance={};outcomes=[]
    for f in sorted((ROOT/'validated').glob('*.json')):
        v=files.load(f);outcomes.append(v);errors.update(v['errors'])
        for item in v['valid']:
            j=item['judgment'];sid=f"marketfeed:{j['source_id']}";good[sid]=j
            provenance[sid]={'source_id':j['source_id'],'request_id':v['request_id'],'available_at_utc':v['available_at_utc'],**{k:item[k] for k in ['text_echo_recovery','field_order_warning','original_field_order']}}
    sources=files.rows(ROOT/'sources.jsonl');comparison=[]
    previous=[{'source_id':s['source_id'],'text':s['text'],'publication_time':s['publication_time'],'candidate':None,'candidate_error':None,'previous':None} for s in sources]
    for old in previous:
        sid=old['source_id'];comparison.append({'source_id':sid,'text':old['text'],'publication_time':old['publication_time'],
            'previous':old['candidate'],'previous_error':old['candidate_error'],'older_v25':old['previous'],
            'candidate':good.get(sid),'candidate_error':errors.get(sid),'candidate_metadata':provenance.get(sid)})
    for name,rows in [('judgments.jsonl',list(good.values())),('judgment_provenance.jsonl',list(provenance.values())),
                      ('pending.jsonl',[{'source_id':s['source_id'],'text':s['text'],'error':errors[s['source_id']]} for s in sources if s['source_id'] in errors]),('comparison.jsonl',comparison)]:
        (ROOT/name).write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf8')
    records=[files.load(f) for f in (ROOT/'execution/requests').glob('*/result.json')]
    successful=[r for r in records if r['attempt'].get('http_status')==200]
    joint=[r for r in comparison if r['previous'] and r['candidate']]
    metrics=[r['attempt'].get('cache_metrics') or {} for r in records]
    summary=dict(status=status,at_utc=now(),total=p['new_sources'],valid=len(good),technical_pending=len(errors),not_attempted=p['new_sources']-len(good)-len(errors),
        kinds=dict(Counter(j['kind'] for j in good.values())),strengths=dict(Counter(str(j['strength']) for j in good.values())),
        failure_reasons=dict(Counter(errors.values())),joint_valid=len(joint),
        joint_transitions=dict(Counter(str((r['previous']['strength'],r['candidate']['kind'],r['candidate']['strength'])) for r in joint)),
        logical_requests=len(records),inherited_requests=p['inherited_requests'],new_requests=len(records)-p['inherited_requests'],connections=sum(r['attempt'].get('connection_attempts',0) for r in records),
        http_statuses=dict(Counter(str(r['attempt'].get('http_status')) for r in records)),
        cache_hits=sum(x.get('cache_hit') is True for x in metrics),successful_responses=len(successful),
        cache_read_tokens=sum(x.get('cache_read_tokens') or 0 for x in metrics),
        reported_known_input_tokens=sum(sum((x.get('raw_usage')or{}).get(k)or 0 for k in ['input_tokens','cache_read_input_tokens','cache_creation_input_tokens'])for x in metrics),
        reported_output_tokens=sum((x.get('raw_usage')or{}).get('output_tokens')or 0 for x in metrics),
        cache_write_counter_missing=sum('cache_creation_input_tokens'not in(x.get('raw_usage')or{})for x in metrics),
        usage=[r['attempt'].get('usage') for r in records],elapsed_seconds=elapsed,cost_usd=None,
        whitespace_restorations=sum(bool(x.get('text_echo_recovery')) for x in provenance.values()),
        array_envelopes=sum(bool(v['envelope_recovery']) for v in outcomes),published=False)
    save(ROOT/'summary.json',summary)
    return summary


def run():
    p=verify()
    if (ROOT/'started_continuation.json').exists():raise ValueError('Already started;create audited continuation rather than blindly resuming')
    save(ROOT/'started_continuation.json',{'at_utc':now(),'inherited_batches':p['inherited_batches']})
    state=api_key_rate_directory('zcode_cli',(PROJECT/'_secrets/zcode_api.txt').read_text(encoding='utf-8-sig').strip())/'state.json'
    if state.exists() and files.load(state).get('fatal'): raise ValueError('Shared fatal retained;no reset')
    started=time.monotonic();status='running'
    save(ROOT/'scheduling.json',{'policy':p['scheduling'],'seed_batch':p['batches'][0],'gate':'waiting_for_seed','at_utc':now()})
    try:
        todo=p['untouched_batches'][:];seed_attempts=[]
        while todo:
            i=todo.pop(0);seed=one(i,p)
            seed_attempts.append({'batch':i,'request_id':seed['request_id'],'valid':len(seed['valid']),'pending':len(seed['errors'])})
            if not seed['errors'] and not seed['extras'] and len(seed['valid'])==len(files.load(ROOT/'batches'/f'{i:04d}.json')['sources']):
                save(ROOT/'scheduling.json',{'policy':p['scheduling'],'seed_attempts':seed_attempts,
                    'seed_request_id':seed['request_id'],'seed_completed_at_utc':seed['available_at_utc'],
                    'followers_released_at_utc':now(),'gate':'validated_seed_completed'})
                break
            save(ROOT/'scheduling.json',{'policy':p['scheduling'],'seed_attempts':seed_attempts,'gate':'partial_seed_preserved_followers_held','at_utc':now()})
            # Continue other untouched planned seeds sequentially; never replay this one.
        active={}
        with ThreadPoolExecutor(max_workers=2) as pool:
            while todo or active:
                while todo and len(active)<2:
                    i=todo.pop(0);active[pool.submit(one,i,p)]=i
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for f in done:active.pop(f);f.result()
                save(ROOT/'job_state.json',{'status':'running','at_utc':now(),'remaining_batches':len(todo)+len(active)})
        status='completed_all_new_sources_with_explicit_pending'
    except BaseException as e:
        status='stopped_on_failure';save(ROOT/'failure.json',{'at_utc':now(),'error_type':type(e).__name__,'message':str(e)[:300]});raise
    finally:
        s=report(status,time.monotonic()-started)
        save(ROOT/'job_state.json',{k:s[k] for k in ['status','at_utc','valid','technical_pending','not_attempted']})


def finish():
    p=verify();summary=files.load(ROOT/'summary.json')
    assert summary['not_attempted']==0 and summary['status'].startswith('completed_all')
    if not(ROOT/'artifact_hashes.json').exists():
        save(ROOT/'artifact_hashes.json',{str(f.relative_to(ROOT)):files.sha(f)for f in ROOT.rglob('*')if f.is_file()and f.name!='artifact_hashes.json'})
    if not FINAL.exists():postprocess.prepare(ROOT,FINAL,3)
    postprocess.run(FINAL)
    reused=files.rows(ROOT/'reused_600_judgments.jsonl');new=files.rows(FINAL/'judgments.jsonl')
    all_rows=reused+new;assert len({j['source_id']for j in all_rows})==len(all_rows)
    files.write_rows(FINAL/'combined_judgments.jsonl',sorted(all_rows,key=lambda j:j['source_id']))
    files.write_rows(FINAL/'combined_sources.jsonl',files.rows(ROOT/'reused_600_sources.jsonl')+files.rows(ROOT/'sources.jsonl'))
    correction=files.load(FINAL/'summary.json')
    combined=dict(at_utc=now(),start_inclusive_utc=START,end_exclusive_utc=END,reused=len(reused),
                  newly_valid=len(new),valid=len(all_rows),technical_pending=correction['technical_pending'],
                  combined_target_sources=p['combined_target_sources'],
                  kinds=dict(Counter(j['kind']for j in all_rows)),strengths=dict(Counter(str(j['strength'])for j in all_rows)),
                  initial=summary,postprocess=correction,published=False)
    save(FINAL/'combined_summary.json',combined)
    print(json.dumps({k:combined[k]for k in['reused','newly_valid','valid','technical_pending']}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('mode',choices=['prepare','run','report','finish']);args=parser.parse_args()
    if args.mode=='prepare': prepare()
    elif args.mode=='run':
        run()
        finish()
    elif args.mode=='finish': finish()
    else: print(json.dumps(report(),indent=2))
