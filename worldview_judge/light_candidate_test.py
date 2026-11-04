"""Frozen seven-field judge/v2.4.1-worldview test on the original 600 sources."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import argparse
import json
import re
import shutil
import time

from llm_backend.execution import ExecutionConfig, execute, ExecutionFailure, dependency_hashes
from llm_backend.adapters.zcode import ZCodeCLI
from llm_backend.files import save, now
from . import light_pipeline as files

PROJECT=Path(__file__).resolve().parents[1]
BASELINE=PROJECT/'worldview_judge/results/gold/gold_light_v23_same600_low_20261027_v1_untouched1'
WORLD=PROJECT/'research/worldview_construction/gold/gold_light_worldview_v2_4_1_20251020_max_v1'
PROMPT=PROJECT/'config/worldview_judging/light_worldview_judge_v2_3_draft.txt'
ROOT=PROJECT/'worldview_judge/results/gold/gold_light_wv241_judge23_same600_low_20261027_v1'
FIELDS=['source_id','text','topics','reason','direction','kind','strength']
KINDS={'driver_information','price_only','other','uncertain'}
DIRECTIONS={'positive','negative','mixed','unclear'}
STRENGTHS={'high','medium','low','pending'}
CONFIG=ExecutionConfig(backend='zcode_cli',model='GLM-5.3',provider_slug='zcode-cli',
    provider_response_name='Z.ai via ZCode CLI',reasoning_effort='low',timeout_seconds=1200)

def reference(world):
    allowed=('id','name','scope','subtopics','mechanism','positive_change','negative_change',
        'business_as_usual','ambiguity','high_importance_when','medium_importance_when','low_importance_when')
    topics=[{**{k:t[k] for k in allowed},'importance_evidence':{'summary':t['importance_evidence']['summary']}} for t in world['result']['topics']]
    return {'summary':world['result']['summary'],'topics':topics,'coverage_gaps':world['result']['coverage_gaps']}

def partition(raw,sources,names):
    """Separate source/schema failures from accepted labels; never guess IDs/topics."""
    expected={int(s['source_id'].split(':')[-1]):s for s in sources}
    if not isinstance(raw,dict) or set(raw)!={'results'} or not isinstance(raw['results'],list):
        return [],{s['source_id']:'Invalid results wrapper' for s in sources},[]
    out=raw['results'];good=[];errors={}
    extra=[r for r in out if not isinstance(r,dict) or type(r.get('source_id')) is not int or r['source_id'] not in expected]
    for n,s in expected.items():
        try:
            matches=[r for r in out if isinstance(r,dict) and type(r.get('source_id')) is int and r['source_id']==n]
            if len(matches)!=1:raise ValueError('Missing/duplicate source ID')
            r=matches[0]
            if set(r)!=set(FIELDS):raise ValueError('Missing/extra output fields')
            if not isinstance(r['text'],str):raise ValueError('Invalid text type')
            recovery=None
            if r['text']!=s['text']:
                norm=lambda x:re.sub(r'\s+',' ',x).strip()
                if norm(r['text'])!=norm(s['text']):raise ValueError('Source text changed beyond whitespace')
                recovery={'kind':'full_text_whitespace_only','model_text':r['text'],
                    'note':'All non-whitespace characters unchanged;canonical text restored from this exact numeric source ID.'}
            ts=r['topics']
            if not isinstance(ts,list) or any(not isinstance(t,str) or t not in names for t in ts) or len(ts)!=len(set(ts)):
                raise ValueError('Invalid topic names')
            if not isinstance(r['reason'],str) or not r['reason'].strip():raise ValueError('Missing reason')
            if not isinstance(r['direction'],str) or r['direction'] not in DIRECTIONS:raise ValueError('Invalid direction')
            if not isinstance(r['kind'],str) or r['kind'] not in KINDS:raise ValueError('Invalid kind')
            if r['strength'] is not None and (not isinstance(r['strength'],str) or r['strength'] not in STRENGTHS):raise ValueError('Invalid strength')
            if r['kind'] in {'price_only','other'}:
                if r['strength'] is not None or r['direction']!='unclear':raise ValueError('Non-driver requires null strength and unclear direction')
            elif r['kind']=='uncertain':
                if r['strength']!='pending':raise ValueError('Uncertain kind requires pending strength')
            elif r['strength'] is None:raise ValueError('Driver information needs a grade')
            canonical={k:r[k] for k in FIELDS};canonical['text']=s['text']
            good.append({'judgment':canonical,'text_echo_recovery':recovery,
                         'field_order_warning':list(r)!=FIELDS,'original_field_order':list(r)})
        except (ValueError,TypeError,KeyError) as e:errors[s['source_id']]=str(e)
    return good,errors,extra

def prepare():
    if ROOT.exists():raise ValueError('Use a new immutable run name')
    world=files.load(WORLD/'worldview.json');prompt_manifest=files.load(PROMPT.with_suffix('.json'))
    if world['version']!='light-worldview-v2.4.1' or prompt_manifest['version']!='light-worldview-judge-v2.3-draft':raise ValueError('Wrong version')
    if files.sha(PROMPT)!=prompt_manifest['prompt']['sha256']:raise ValueError('Judge prompt hash mismatch')
    baseline=files.rows(BASELINE/'comparison.jsonl');sources=files.rows(BASELINE/'sources.jsonl')
    if len(sources)!=600 or len({s['source_id'] for s in sources})!=600:raise ValueError('Need exact600 unique sources')
    old=files.load(BASELINE/'protocol.json');batches=old['batches']
    flattened=[s for i in batches for s in files.load(BASELINE/'batches'/f'{i:04d}.json')['sources']]
    if flattened!=files.minimal(sources)['sources']:raise ValueError('Source/batch identity changed')
    if min(files.instant(s['publication_time']) for s in sources)<files.instant(world['cutoff_exclusive_utc']):raise ValueError('Worldview after target')
    names=[t['name'] for t in world['result']['topics']]
    if len(names)!=len(set(names)):raise ValueError('Ambiguous topic names')
    ROOT.mkdir(parents=True)
    for source,name in [(WORLD/'worldview.json','worldview.json'),(PROMPT,'judge_prompt.txt'),(PROMPT.with_suffix('.json'),'judge_manifest.json'),(Path(__file__),'frozen_runner.py')]:shutil.copyfile(source,ROOT/name)
    files.write_rows(ROOT/'sources.jsonl',sources);files.write_rows(ROOT/'baselines.jsonl',baseline)
    ref=reference(world);save(ROOT/'reference_payload.json',ref)
    (ROOT/'system_prompt.txt').write_text(PROMPT.read_text(encoding='utf8')+'\n\nFROZEN WORLDVIEW:\n'+json.dumps(ref,ensure_ascii=False,separators=(',',':')),encoding='utf8')
    for i in batches:save(ROOT/'batches'/f'{i:04d}.json',files.load(BASELINE/'batches'/f'{i:04d}.json'))
    protected={str(p):files.sha(p) for d in (BASELINE,WORLD) for p in d.rglob('*') if p.is_file()}
    for p in PROMPT.parent.glob('light_worldview_judge*'):
        if p.is_file():protected[str(p)]=files.sha(p)
    save(ROOT/'protected_inputs.json',protected)
    p=dict(version='light-seven-field-same600-v1',created_at_utc=now(),
        judge_version=prompt_manifest['version'],judge_prompt_sha256=files.sha(PROMPT),
        worldview_version=world['version'],worldview_sha256=files.sha(WORLD/'worldview.json'),
        worldview_cutoff=world['cutoff_exclusive_utc'],worldview_available_at_utc=world['available_at_utc'],
        backend='zcode_cli',model='GLM-5.3',reasoning_effort='low',workers=2,batch_max=20,batches=batches,sources=600,
        output_fields=FIELDS,topic_names=names,input_layout='numeric source_id and full original text only',
        reference_allowlist='All semantic v2.4.1 fields and importance_evidence.summary;no keyword/evidence-ID arrays or audit metadata.',
        scope_publication_min=min(s['publication_time'] for s in sources),scope_publication_max=max(s['publication_time'] for s in sources),
        no_new_filtering_dedup_or_story_reconstruction=True,
        validation='Exact numeric identity,seven-field schema,exact topic names,enums,kind/grade constraints. Full text exact or whitespace-only restoration;no punctuation/word/topic/label repair. Original echo and field order retained in audit;canonical field order is requested order.',
        continuation='One judgment per source. Complete HTTP200/end_turn malformed JSON becomes batch-pending;continue untouched work. Other execution failures stop. No semantic/output replay.',
        transport={'max_connect_attempts':6,'max_transport_failures':12,'normal_interval_ms':1000,'fatal_reset':False,'fallback':False},
        comparison='Both worldview and judge/contract change. Combined-system comparison,not isolated worldview accuracy. Null non-driver grade differs from oldLow and is not ranked as a severity downgrade.',
        limitations=['Convenience sample,not full Oct–Dec coverage.','Worldview evidence-note mismatches retained,not silently fixed.','No prior baseline or validated novelty;batch peers visible but use forbidden.','Retrospective2026 artifact availability,not historical2025 deployment.'],
        driver_sha256=files.sha(__file__),helper_sha256=files.sha(files.__file__),dependencies=dependency_hashes('zcode_cli'),published=False,
        frozen_files={str(p.relative_to(ROOT)):files.sha(p) for p in ROOT.rglob('*') if p.is_file()})
    save(ROOT/'protocol.json',p)
    print(json.dumps({'prepared':True,'sources':600,'batches':len(batches),'judge':p['judge_version'],'worldview':p['worldview_version'],'system_utf8_bytes':(ROOT/'system_prompt.txt').stat().st_size}),flush=True)

def verified():
    p=files.load(ROOT/'protocol.json')
    if p['driver_sha256']!=files.sha(__file__) or p['helper_sha256']!=files.sha(files.__file__) or p['dependencies']!=dependency_hashes('zcode_cli'):raise ValueError('Frozen implementation changed')
    for f,h in p['frozen_files'].items():
        if files.sha(ROOT/f)!=h:raise ValueError('Frozen input changed:'+f)
    return p

def one(i,p):
    payload=files.load(ROOT/'batches'/f'{i:04d}.json')
    try:
        result=execute(CONFIG,[{'role':'system','content':(ROOT/'system_prompt.txt').read_text(encoding='utf8')},{'role':'user','content':json.dumps(payload,ensure_ascii=False,separators=(',',':'))}],
            root=ROOT/'execution',key_file=PROJECT/'_secrets/zcode_api.txt',provenance={'protocol_sha256':files.sha(ROOT/'protocol.json'),'batch':i},
            transport=ZCodeCLI(normal_interval_ms=1000,max_connect_attempts=6,max_transport_failures=12,allow_json_commentary=True))
        record=result.record
    except ExecutionFailure as e:
        record=e.record;a=record['attempt'];meta=ROOT/'execution/requests'/e.request_id/'attempt/response_metadata.json'
        if not(a.get('http_status')==200 and a.get('error')=='Incomplete or invalid JSON output' and not a.get('timed_out') and meta.exists() and files.load(meta).get('stop_reason')=='end_turn'):raise
        errors={f"marketfeed:{s['source_id']}":'Completed invalid JSON; no replay' for s in payload['sources']}
        out=dict(batch=i,request_id=e.request_id,available_at_utc=record['available_at_utc'],valid=[],errors=errors,extras=[],container_failure=True)
        save(ROOT/'validated'/f'{i:04d}.json',out);print(json.dumps({'batch':i,'valid':0,'pending':len(errors)}),flush=True);return out
    sources=[{'source_id':f"marketfeed:{s['source_id']}",'text':s['text']} for s in payload['sources']]
    good,errors,extra=partition(record['attempt']['raw'],sources,set(p['topic_names']))
    out=dict(batch=i,request_id=record['request_id'],available_at_utc=record['available_at_utc'],valid=good,errors=errors,extras=extra)
    save(ROOT/'validated'/f'{i:04d}.json',out);print(json.dumps({'batch':i,'valid':len(good),'pending':len(errors),'extras':len(extra)}),flush=True);return out

def report(status='checkpoint',elapsed=None):
    p=verified();sources=files.rows(ROOT/'sources.jsonl');byid={r['source_id']:r for r in sources};new={};errors={};metadata={}
    for f in sorted((ROOT/'validated').glob('*.json')):
        v=files.load(f);errors.update(v['errors'])
        for item in v['valid']:
            r=item['judgment'];sid=f"marketfeed:{r['source_id']}";new[sid]=r
            metadata[sid]={'classification_available_at_utc':v['available_at_utc'],'request_id':v['request_id'],**{k:item[k] for k in ('text_echo_recovery','field_order_warning','original_field_order')}}
    comparisons=[];paired={};transitions={};direction_changes={}
    def label(r):return r['strength'] if r['strength'] is not None else 'not_applicable:'+r['kind']
    for version in ['v1_world_v1','v1_world_v23']:paired[version]=0;transitions[version]=Counter();direction_changes[version]=0
    for old in files.rows(ROOT/'baselines.jsonl'):
        sid=old['source_id'];after=new.get(sid);before1=old['before'] if old['before']['baseline_status']=='valid' else None;before23=old['after']
        row={**byid[sid],'v1_world_v1':before1,'v1_world_v23':before23,'new':after,'new_error':errors.get(sid),'new_metadata':metadata.get(sid)}
        comparisons.append(row)
        if after:
            for version,before in [('v1_world_v1',before1),('v1_world_v23',before23)]:
                if before:
                    paired[version]+=1;transitions[version][(before['strength'],label(after))]+=1
                    direction_changes[version]+=before['direction']!=after['direction']
    outcomes=[files.load(f) for f in (ROOT/'execution/requests').glob('*/result.json')]
    summary=dict(status=status,at_utc=now(),total_sources=600,outcome_batches=len(list((ROOT/'validated').glob('*.json'))),
        valid=len(new),validation_pending=len(errors),not_completed=600-len(new)-len(errors),
        kind_counts=dict(Counter(r['kind'] for r in new.values())),driver_grades=dict(Counter(r['strength'] for r in new.values() if r['kind']=='driver_information')),
        strength_counts=dict(Counter(str(r['strength']) for r in new.values())),direction_counts=dict(Counter(r['direction'] for r in new.values())),
        validation_errors=dict(Counter(errors.values())),text_whitespace_restorations=sum(m['text_echo_recovery'] is not None for m in metadata.values()),
        output_order_warnings=sum(m['field_order_warning'] for m in metadata.values()),
        paired_valid=paired,strength_or_eligibility_transitions={v:[{'before':a,'after':b,'count':n} for (a,b),n in sorted(t.items())] for v,t in transitions.items()},
        direction_changes=direction_changes,requests=len(outcomes),connections=sum(o['attempt'].get('connection_attempts',0) for o in outcomes),
        cache_hits=sum(bool((o['attempt'].get('cache_metrics') or {}).get('cache_hit')) for o in outcomes),
        usage=[o['attempt'].get('cache_metrics') for o in outcomes],elapsed_seconds=elapsed,cost_usd=None,published=False,
        interpretation=p['comparison'])
    save(ROOT/'summary.json',summary)
    files.write_rows(ROOT/'judgments.jsonl',new.values());files.write_rows(ROOT/'judgment_provenance.jsonl',[{'source_id':sid,**m} for sid,m in metadata.items()])
    files.write_rows(ROOT/'pending.jsonl',[{**byid[sid],'error':e} for sid,e in errors.items()]);files.write_rows(ROOT/'comparison.jsonl',comparisons)
    lines=['New judge v2.3 + Gold worldview v2.4.1: exact600 combined-system test',f'Generated {now()}',
        f"Status {status};{summary['outcome_batches']}/30 outcome batches;{len(new)} valid,{len(errors)} validation pending,{summary['not_completed']} not completed.",
        'Kind counts: '+json.dumps(summary['kind_counts']),'Driver-information grades: '+json.dumps(summary['driver_grades']),
        'Failures: '+json.dumps(summary['validation_errors']),p['comparison'],
        'Model input: exact old600 IDs/fulltexts and same peer batches;no new filtering,dedup or story reconstruction.',
        'Seven-field output includes full text and exact topic names;strict local validation. Whitespace-only text restoration is audited;no punctuation,topic or label repair.',
        'No semantic rejudgments,backend fallback,fatal reset or MCP publication. Model-proposed labels are not correctness ground truth.']
    (ROOT/'REPORT.txt').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps({k:summary[k] for k in ('status','outcome_batches','valid','validation_pending','not_completed','kind_counts','driver_grades')}),flush=True)
    return summary

def run():
    p=verified()
    for f in (ROOT/'execution/requests').glob('*/request.json'):
        result=f.with_name('result.json')
        if not result.exists() or files.load(result)['status']!='completed':raise ValueError('Unresolved/failed checkpoint;no replay')
    todo=[i for i in p['batches'] if not (ROOT/'validated'/f'{i:04d}.json').exists()]
    started=time.monotonic();status='running';save(ROOT/'job_state.json',dict(status=status,at_utc=now(),remaining_batches=len(todo)))
    try:
        if todo and not list((ROOT/'validated').glob('*.json')):
            seed=one(todo.pop(0),p)
            if not seed['valid']:raise ValueError('No validated seed sources;followers not started')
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
