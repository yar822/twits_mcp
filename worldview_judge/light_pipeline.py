"""Finite source-only light-worldview experiment. No service or MCP publication."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timezone, timedelta
from pathlib import Path
import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import time

from llm_backend.execution import ExecutionConfig, execute, dependency_hashes
from llm_backend.adapters.zcode import ZCodeCLI
from llm_backend.files import save, now, digest
from twits_mcp.text_dedup import deduplicate_sources
from twits_mcp.oil_major_archive import coverage_gaps

PROJECT = Path(__file__).resolve().parents[1]
WORLD = PROJECT/'research/worldview_construction/gold/gold_light_worldview_20251020_max_v1'
ROOT = PROJECT/'worldview_judge/results/gold/gold_light_20251020_dec31_low_20261027_v1'
PROMPT = PROJECT/'config/worldview_judging/light_worldview_judge_v1.txt'
CONFIG = ExecutionConfig(backend='zcode_cli', model='GLM-5.3', provider_slug='zcode-cli',
    provider_response_name='Z.ai via ZCode CLI', reasoning_effort='low', timeout_seconds=1200)
START, END = '2025-10-20T00:00:00Z', '2026-01-01T00:00:00Z'
FIELDS = {'source_id','relevance','strength','direction','topics','role','claim_status',
          'increment','worldview_fit','scenario','evidence','reason','worldview_feedback'}
ENUMS = {
 'relevance': {'relevant','context','unrelated','uncertain'},
 'strength': {'high','medium','low','pending'},
 'direction': {'positive','negative','mixed','unclear'},
 'role': {'driver_change','transmission_observation','temporary_catalyst','context','uncertain'},
 'claim_status': {'confirmed','reported','unconfirmed','denied','unclear'},
 'increment': {'explicit_change','explicit_repeat','not_established'},
 'worldview_fit': {'covered','partial','new_driver','not_applicable','uncertain'},
 'scenario': {'positive_change','negative_change','both','business_as_usual','outside_cards','ambiguous'},
 'worldview_feedback': {'none','boundary_ambiguity','missing_driver','scenario_too_narrow',
                        'conflicting_channels','insufficient_source_context'},
}

def load(p):
    return json.loads(Path(p).read_text(encoding='utf8'))

def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def rows(p):
    return [json.loads(s) for s in Path(p).read_text(encoding='utf8').splitlines() if s]

def write_rows(p, values):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in values),encoding='utf8')

def instant(s):
    t=datetime.fromisoformat(s.replace('Z','+00:00'))
    if t.tzinfo is None: raise ValueError('Timezone required')
    return t.astimezone(timezone.utc)

def minimal(values):
    result=[{'source_id':int(r['source_id'].rsplit(':',1)[-1]),'text':r['text']} for r in values]
    if len({r['source_id'] for r in result})!=len(result): raise ValueError('ID collision')
    return {'sources':result}

def semantic_cards(world):
    names=('id','name','scope','mechanism','positive_change','negative_change','business_as_usual','ambiguity')
    return {'summary':world['result']['summary'],
            'topics':[{k:t[k] for k in names} for t in world['result']['topics']],
            'coverage_gaps':world['result']['coverage_gaps']}

def compile_rules(topics):
    cache={}
    def phrase(s):
        if s not in cache: cache[s]=re.compile(r'(?<!\w)'+re.escape(s)+r'(?!\w)',re.I)
        return cache[s]
    return [(t['id'],[[[phrase(s) for s in g] for g in rule] for rule in t['keyword_rules']]) for t in topics]

def matched(text, compiled):
    return [i for i,rules in compiled if any(all(any(p.search(text) for p in g) for g in rule) for rule in rules)]

def partition(raw, sources, topic_ids):
    """Validate independently; never fabricate or replay an invalid model result."""
    if not isinstance(raw,dict) or set(raw)!={'results'} or not isinstance(raw['results'],list):
        return [],{s['source_id']:'Invalid results wrapper' for s in sources},[]
    expected={int(s['source_id'].split(':')[-1]):s for s in sources}
    good=[];errors={};extras=[]
    for r in raw['results']:
        if not isinstance(r,dict) or type(r.get('source_id')) is not int or r['source_id'] not in expected:
            extras.append(r)
    for n,s in expected.items():
        try:
            found=[r for r in raw['results'] if isinstance(r,dict) and type(r.get('source_id')) is int and r['source_id']==n]
            if len(found)!=1: raise ValueError('Missing/duplicate source ID')
            r=found[0]
            if set(r)!=FIELDS: raise ValueError('Unexpected/missing fields')
            for k,allowed in ENUMS.items():
                if not isinstance(r[k],str) or r[k] not in allowed: raise ValueError('Invalid '+k)
            if not isinstance(r['topics'],list) or any(not isinstance(t,str) or t not in topic_ids for t in r['topics']) or len(set(r['topics']))!=len(r['topics']):
                raise ValueError('Invalid topics')
            if not isinstance(r['reason'],str) or not 1<=len(r['reason'])<=280: raise ValueError('Invalid reason')
            if r['evidence'] is not None and (not isinstance(r['evidence'],str) or not 1<=len(r['evidence'])<=400 or r['evidence'] not in s['text']):
                raise ValueError('Nonverbatim/invalid evidence')
            if r['relevance'] in ('context','unrelated') and r['strength']!='low': raise ValueError('Context/unrelated must be low')
            if r['relevance']=='uncertain' and r['strength']!='pending': raise ValueError('Uncertain relevance must be pending')
            if r['strength']=='high' and (not r['evidence'] or r['role']=='context' or r['increment']=='explicit_repeat'):
                raise ValueError('High evidence/role/increment conflict')
            good.append({**r,'source_id':s['source_id']})
        except (ValueError,TypeError,KeyError) as e:
            errors[s['source_id']]=str(e)
    return good,errors,extras

def prepare(root=ROOT):
    if root.exists(): raise ValueError('Use a fresh run; do not overwrite preparation')
    w=load(WORLD/'worldview.json'); rules=load(WORLD/'retrieval_rules.json')
    if instant(START)<instant(w['cutoff_exclusive_utc']): raise ValueError('Worldview after target start')
    if [(t['id'],t['keyword_rules']) for t in rules['topics']]!=[(t['id'],t['keyword_rules']) for t in w['result']['topics']]:
        raise ValueError('Retrieval rules differ from accepted worldview')
    db=PROJECT/'data/market_twits.sqlite3'
    with sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True) as c:
        c.execute('PRAGMA query_only=ON')
        ranges=[(instant(a),instant(b)) for a,b in c.execute('select covered_from,covered_to from sync_coverage_ranges where channel_id=?',(-1001263412188,))]
        if coverage_gaps(instant(START),instant(END)-timedelta(microseconds=1),ranges): raise ValueError('Archive coverage gap')
        raw=c.execute('select message_id,message_datetime,message from messages where channel_id=? and message_datetime>=? and message_datetime<? order by message_datetime,message_id',(-1001263412188,START.rstrip('Z'),END.rstrip('Z'))).fetchall()
    compiled=compile_rules(rules['topics']); audit=[]; candidates=[]
    for n,at,text in raw:
        if not instant(START)<=instant(at)<instant(END): raise ValueError('Date boundary mismatch')
        ts=matched(text,compiled)
        lane='worldview_rules' if ts else 'unmatched_gold' if re.search(r'\b(?:gold|bullion|XAUUSD|XAU)\b',text,re.I) else 'unmatched_audit' if int(hashlib.sha256(str(n).encode()).hexdigest(),16)%100==0 else 'not_selected'
        r=dict(source_id=f'marketfeed:{n}',publication_time=at,text=text,matched_topics=ts,lane=lane)
        audit.append(r)
        if lane!='not_selected': candidates.append(r)
    kept,dups=deduplicate_sources(candidates,48)
    root.mkdir(parents=True)
    for name in ('worldview.json','retrieval_rules.json'): shutil.copyfile(WORLD/name,root/name)
    shutil.copyfile(__file__,root/'frozen_pipeline.py')
    shutil.copyfile(PROMPT,root/'instructions.txt')
    reference=semantic_cards(w)
    system=PROMPT.read_text(encoding='utf8')+'\n\nFROZEN TOPIC CARDS:\n'+json.dumps(reference,ensure_ascii=False,separators=(',',':'))
    (root/'system_prompt.txt').write_text(system,encoding='utf8')
    write_rows(root/'retrieval_audit.jsonl',audit);write_rows(root/'candidates.jsonl',kept);write_rows(root/'duplicates.jsonl',dups)
    batches=[];current=[];size=0
    for r in kept:
        length=len(json.dumps(minimal([r]),ensure_ascii=False).encode('utf8'))
        if current and (len(current)>=20 or size+length>50000): batches.append(current);current=[];size=0
        current.append(r);size+=length
    if current:batches.append(current)
    for i,b in enumerate(batches): save(root/'batches'/f'{i:04d}.json',minimal(b))
    protocol=dict(version='light-worldview-filter-judge-v1',created_at_utc=now(),start_inclusive_utc=START,end_exclusive_utc=END,
        worldview_version=w['version'],worldview_sha256=sha(root/'worldview.json'),worldview_available_at_utc=w['available_at_utc'],
        worldview_cutoff_utc=w['cutoff_exclusive_utc'],backend='zcode_cli',model='GLM-5.3',reasoning_effort='low',
        judgment='One integrated source-only pass; relevance and importance separate. No semantic novelty validation or event packets.',
        baseline='No paired old-worldview run; topic-fit diagnostics cannot establish causal improvement.',
        envelope='numeric source_id and full original text only; timestamps/routing/provenance local',
        retrieval='Accepted literal AND/OR rules + unmatched Gold mentions + deterministic 1/100 unmatched control sample',
        dedup='First full-wording copy per channel/48h; no inherited labels for skipped copies',
        transport=dict(max_connect_attempts=6,max_transport_failures=12,normal_interval_ms=1000,fatal_reset=False,fallback=False),
        invalid_output='Preserve valid rows; stop on any validation failure; no automatic semantic/output retries',
        workers=2,batch_size_max=20,raw_count=len(raw),candidate_count=len(kept),skipped_copies=len(dups),batches=len(batches),
        lane_counts=dict(Counter(r['lane'] for r in audit)),published=False,historical_availability=False,
        driver_sha256=sha(__file__),backend_dependencies=dependency_hashes('zcode_cli'),
        frozen_files={str(p.relative_to(root)):sha(p) for p in root.rglob('*') if p.is_file()})
    save(root/'protocol.json',protocol)
    print(json.dumps({k:protocol[k] for k in ('raw_count','candidate_count','skipped_copies','batches','lane_counts')}),flush=True)
    return protocol

def verified(root):
    p=load(root/'protocol.json')
    if p['driver_sha256']!=sha(__file__) or p['backend_dependencies']!=dependency_hashes('zcode_cli'): raise ValueError('Frozen implementation changed')
    for n,h in p['frozen_files'].items():
        if sha(root/n)!=h: raise ValueError('Frozen file changed: '+n)
    if p['worldview_sha256']!=sha(WORLD/'worldview.json'): raise ValueError('Accepted worldview changed')
    return p

def one(root,i,protocol):
    payload=load(root/'batches'/f'{i:04d}.json')
    messages=[{'role':'system','content':(root/'system_prompt.txt').read_text(encoding='utf8')},
              {'role':'user','content':json.dumps(payload,ensure_ascii=False,separators=(',',':'))}]
    result=execute(CONFIG,messages,root=root/'execution',key_file=PROJECT/'_secrets/zcode_api.txt',
        provenance={'protocol_sha256':sha(root/'protocol.json'),'batch':i},
        transport=ZCodeCLI(normal_interval_ms=1000,max_connect_attempts=6,max_transport_failures=12,allow_json_commentary=True))
    local=[{'source_id':f"marketfeed:{s['source_id']}",'text':s['text']} for s in payload['sources']]
    ids={t['id'] for t in load(root/'worldview.json')['result']['topics']}
    good,errors,extras=partition(result.record['attempt']['raw'],local,ids)
    out=dict(batch=i,request_id=result.request_id,available_at_utc=result.record['available_at_utc'],valid=good,errors=errors,extras=extras)
    save(root/'validated'/f'{i:04d}.json',out)
    print(json.dumps({'batch':i,'valid':len(good),'errors':len(errors),'extras':len(extras)}),flush=True)
    if errors or extras: raise ValueError('Model output validation failure; no automatic retry')
    return out

def summarize(root,status,elapsed):
    p=load(root/'protocol.json');sources=rows(root/'candidates.jsonl');byid={s['source_id']:s for s in sources}
    outcomes=[load(f) for f in sorted((root/'validated').glob('*.json'))]; decisions=[]
    for o in outcomes:
        for r in o['valid']:
            decisions.append({**byid[r['source_id']],**r, 'classification_available_at_utc':o['available_at_utc'],
                'request_id':o['request_id'],'worldview_sha256':p['worldview_sha256'],
                'novelty_status':'not_semantically_validated','retrospective':True})
    decisions.sort(key=lambda r:(instant(r['publication_time']),int(r['source_id'].split(':')[-1])))
    have={r['source_id'] for r in decisions}; pending=[{**s,'processing_status':'pending'} for s in sources if s['source_id'] not in have]
    write_rows(root/'decisions.jsonl',decisions);write_rows(root/'processing_pending.jsonl',pending)
    write_rows(root/'high.jsonl',[r for r in decisions if r['strength']=='high'])
    write_rows(root/'worldview_feedback.jsonl',[r for r in decisions if r['worldview_feedback']!='none' or r['worldview_fit'] in ('partial','new_driver')])
    attempts=[load(f)['attempt'] for f in (root/'execution/requests').glob('*/result.json')]
    summary=dict(status=status,at_utc=now(),raw_count=p['raw_count'],candidate_count=len(sources),valid=len(decisions),processing_pending=len(pending),
        materiality=dict(Counter(r['strength'] for r in decisions)),relevance=dict(Counter(r['relevance'] for r in decisions)),
        feedback=dict(Counter(r['worldview_feedback'] for r in decisions)),worldview_fit=dict(Counter(r['worldview_fit'] for r in decisions)),
        topic_counts={t['id']:dict(Counter(r['strength'] for r in decisions if t['id'] in r['topics'])) for t in load(root/'worldview.json')['result']['topics']},
        lanes={lane:dict(Counter(r['relevance'] for r in decisions if r['lane']==lane)) for lane in ('worldview_rules','unmatched_gold','unmatched_audit')},
        requests=len(attempts),connection_attempts=sum(a.get('connection_attempts',0) for a in attempts),
        cache_hits=sum(bool((a.get('cache_metrics') or {}).get('cache_hit')) for a in attempts),
        cache_metrics=[a.get('cache_metrics') for a in attempts],elapsed_seconds=elapsed,cost_usd=None,published=False)
    save(root/'summary.json',summary)
    return summary

def run(root=ROOT):
    p=verified(root);started=time.monotonic();status='running'
    # Do not start a different batch while an earlier unresolved request exists.
    for req in (root/'execution/requests').glob('*/request.json'):
        result=req.with_name('result.json')
        if not result.exists() or load(result)['status']!='completed': raise ValueError('Unresolved/failed request; no replay or continuation')
    todo=[]
    for i in range(p['batches']):
        f=root/'validated'/f'{i:04d}.json'
        if f.exists():
            if load(f)['errors'] or load(f)['extras']: raise ValueError('Invalid saved model output; no retry')
        else:todo.append(i)
    save(root/'job_state.json',dict(status=status,started_at_utc=now(),remaining_batches=len(todo)))
    try:
        if todo: one(root,todo.pop(0),p)  # setup3: validated real seed before followers
        with ThreadPoolExecutor(max_workers=p['workers']) as pool:
            active={}
            while todo or active:
                while todo and len(active)<p['workers']:
                    i=todo.pop(0);active[pool.submit(one,root,i,p)]=i
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for future in done:
                    active.pop(future);future.result()
                save(root/'job_state.json',dict(status='running',at_utc=now(),remaining_batches=len(todo)+len(active)))
        status='completed'
    except Exception as e:
        status='stopped_on_failure'
        save(root/'failure.json',dict(at_utc=now(),error_type=type(e).__name__,message=str(e)[:200]))
        raise
    finally:
        s=summarize(root,status,time.monotonic()-started)
        save(root/'job_state.json',{k:s[k] for k in ('status','at_utc','valid','processing_pending')})
        print(json.dumps({k:s[k] for k in ('status','valid','processing_pending','materiality','requests')}),flush=True)

def main():
    a=argparse.ArgumentParser(description=__doc__);a.add_argument('mode',choices=['prepare','run','status']);args=a.parse_args()
    if args.mode=='prepare':prepare()
    elif args.mode=='run':run()
    else:print(json.dumps(load(ROOT/'job_state.json')))

if __name__=='__main__':main()
