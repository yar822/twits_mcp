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
from . import light_postprocess_v1 as postprocess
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
ROOT = PROJECT/'worldview_judge/results/gold/gold_light_judge28_world254reviewed_20251020_20260220_low_20261028_v1'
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
    if ROOT.exists():raise ValueError('Fresh immutable run required')
    for folder in (PREVIOUS,WORLD):
        for f,h in files.load(folder/'artifact_hashes.json').items():assert files.sha(folder/f)==h,f
    manifest=files.load(WORLD/'manifest.json')
    assert manifest['judge_version']=='light-worldview-judge-v2.8-draft'
    assert manifest['worldview_sha256']==files.sha(WORLD/'worldview.json')
    assert manifest['system_prompt_sha256']==files.sha(WORLD/'judge_system_prompt.txt')
    assert files.instant(START)>=files.instant(manifest['cutoff_exclusive_utc'])
    done={j['source_id']:j for j in files.rows(PREVIOUS/'judgments.jsonl')}
    assert len(done)==600 and files.load(PREVIOUS/'summary.json')['technical_pending']==0
    db=PROJECT/'data/market_twits.sqlite3'
    with sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True)as connection:
        connection.execute('PRAGMA query_only=ON')
        ranges=[(files.instant(a),files.instant(b))for a,b in connection.execute(
            'select covered_from,covered_to from sync_coverage_ranges where channel_id=?',(-1001263412188,))]
        assert not coverage_gaps(files.instant(START),files.instant(END)-timedelta(microseconds=1),ranges),'Archive gap'
        raw=connection.execute('select message_id,message_datetime,message from messages where channel_id=? and message_datetime>=? and message_datetime<? order by message_datetime,message_id',
                               (-1001263412188,START.rstrip('Z'),END.rstrip('Z'))).fetchall()
    assert set(done)<={n for n,_,_ in raw},'Previous sample must be inside archive window'
    rules=files.load(WORLD/'retrieval_rules.json')
    audit,kept,duplicates,new=select_sources(raw,matcher.compiled(rules['topics']),done)
    ROOT.mkdir(parents=True)
    for name in ['worldview.json','reference_payload.json','retrieval_rules.json','manifest.json']:
        shutil.copyfile(WORLD/name,ROOT/('bundle_manifest.json'if name=='manifest.json'else name))
    shutil.copyfile(WORLD/'judge_system_prompt.txt',ROOT/'system_prompt.txt')
    shutil.copyfile(__file__,ROOT/'frozen_runner.py')
    shutil.copyfile(matcher.__file__,ROOT/'frozen_matcher.py')
    shutil.copyfile(contract.__file__,ROOT/'frozen_contract.py')
    shutil.copyfile(PREVIOUS/'judgments.jsonl',ROOT/'reused_600_judgments.jsonl')
    shutil.copyfile(PREVIOUS/'sources.jsonl',ROOT/'reused_600_sources.jsonl')
    for name,values in [('retrieval_audit.jsonl',audit),('selected_sources.jsonl',kept),('duplicates.jsonl',duplicates),('sources.jsonl',new)]:
        files.write_rows(ROOT/name,values)
    batches=[];current=[];size=0
    for s in new:
        length=len(json.dumps({'source_id':int(s['source_id'].split(':')[-1]),'text':s['text']},ensure_ascii=False).encode())
        if current and(len(current)>=20 or size+length>50000):batches.append(current);current=[];size=0
        current.append(s);size+=length
    if current:batches.append(current)
    for i,batch in enumerate(batches):save(ROOT/'batches'/f'{i:04d}.json',files.minimal(batch))
    protected={str(f.relative_to(PROJECT)):files.sha(f)for folder in(PREVIOUS,WORLD)for f in folder.rglob('*')if f.is_file()}
    p=dict(version='light-gold-date-window-v1.0',created_at_utc=now(),judge_version=manifest['judge_version'],
           worldview_version=manifest['version'],worldview_cutoff=manifest['cutoff_exclusive_utc'],
           worldview_available_at_utc=manifest['available_at_utc'],worldview_sha256=manifest['worldview_sha256'],
           start_inclusive_utc=START,end_exclusive_utc=END,raw_count=len(raw),
           selected_after_dedup=len(kept),skipped_wording_copies=len(duplicates),
           reused_sources=len(done),reused_selected_sources=len(kept)-len(new),new_sources=len(new),
           combined_target_sources=len(new)+len(done),lane_counts=dict(Counter(s['lane']for s in audit)),
           matcher_version=matcher.VERSION,matcher_sha256=files.sha(matcher.__file__),
           retrieval='Reviewed v2.5.4 rules with configured common noun inflections + unmatched Gold mentions + deterministic1%unmatched control. Research opt-in;no active default change.',
           dedup='Per-channel full-wording48h copy suppression;no label inheritance for new skipped copies;all existing600 judgments retained separately even if not selected/dedup-kept.',
           backend='zcode_cli',model='GLM-5.3',reasoning_effort='low',workers=2,batch_max=20,
           batches=list(range(len(batches))),topic_names=[t['name']for t in files.load(ROOT/'reference_payload.json')['topics']],
           scheduling='Sequential untouched real seed batches until one fully validates,then2workers;normal1s shared starts,cooldowns/fatal retained.',
           post_plan='Finish all new planned batches;local recovery;up to3isolated-source corrective rounds. Accepted/semanticpending never retried.',
           input='Numeric source_id/full original text only;timestamps,routing,provenance local.',
           driver_sha256=files.sha(__file__),partition_sha256=files.sha(contract.__file__),
           dependencies=dependency_hashes('zcode_cli'),protected_files=protected,published=False,
           frozen_files={str(f.relative_to(ROOT)):files.sha(f)for f in ROOT.rglob('*')if f.is_file()})
    save(ROOT/'protocol.json',p)
    print(json.dumps({k:p[k]for k in['raw_count','selected_after_dedup','reused_sources','new_sources','combined_target_sources','batches']}),flush=True)


def verify():
    p = files.load(ROOT/'protocol.json')
    assert files.sha(__file__) == p['driver_sha256']
    assert files.sha(contract.__file__) == p['partition_sha256']
    assert dependency_hashes('zcode_cli') == p['dependencies']
    for f,h in p['frozen_files'].items(): assert files.sha(ROOT/f)==h,f
    assert files.sha(matcher.__file__)==p['matcher_sha256']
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
        metadata=folder/'attempt/response_metadata.json'
        completed=(a.get('http_status')==200 and not a.get('timed_out') and metadata.exists() and files.load(metadata).get('stop_reason')=='end_turn')
        if completed and a.get('error')=='Incomplete or invalid JSON output':
            return validate(i,p,record,None,error='Completed invalid JSON/container;post-plan local recovery')
        validate(i,p,record,None,error=f"Backend/transport failure HTTP{a.get('http_status')};no replay")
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
        logical_requests=len(records),connections=sum(r['attempt'].get('connection_attempts',0) for r in records),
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
    if (ROOT/'execution/requests').exists(): raise ValueError('No automatic replay/resume')
    state=api_key_rate_directory('zcode_cli',(PROJECT/'_secrets/zcode_api.txt').read_text(encoding='utf-8-sig').strip())/'state.json'
    if state.exists() and files.load(state).get('fatal'): raise ValueError('Shared fatal retained;no reset')
    started=time.monotonic();status='running'
    save(ROOT/'scheduling.json',{'policy':p['scheduling'],'seed_batch':p['batches'][0],'gate':'waiting_for_seed','at_utc':now()})
    try:
        todo=p['batches'][:];seed_attempts=[]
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
