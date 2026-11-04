"""Finite Qwen -> cached/current DeepSeek worldview replay, never a service."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sqlite3

from . import topic_router_benchmark as router
from . import nq_worldview_pilot as judge

QWEN='qwen/qwen3.7-flash'
BASE=Path('research/headline_judging/nq/nq_worldview_oct12_18_v2')
BENCH=Path('research/headline_judging/nq/nq_topic_router_gemma12_qwen37_600')


def readrows(path):return [json.loads(x) for x in path.read_text(encoding='utf8').splitlines()]


def write_rows(path,rows):
    temp=path.with_suffix('.tmp');temp.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf8');temp.replace(path)


def tape_only(text):
    lines=[s.strip() for s in text.splitlines() if s.strip()]
    if len(lines)!=1:return False
    line=re.sub(r'^[*\s]+|[.\s]+$','',lines[0])
    return bool(re.fullmatch(r'NASDAQ(?:[ -]100| COMPOSITE)?(?: INDEX| FUTURES)? (?:FALLS|RISES|DROPS|GAINS|EXTENDS (?:DECLINE|DROP|GAIN|GAINS|LOSSES)(?: TO)?) \d+(?:\.\d+)?\s*%(?: TO (?:A )?SESSION (?:LOW|HIGH)|,? (?:A )?SESSION (?:LOW|HIGH))?',line,re.I))


def compatible(row,opening_matches=True):
    return (opening_matches and row.get('prompt_version') in ('nq-worldview-pilot-v2','nq-worldview-pilot-v2.1')
        and row.get('model')==judge.MODEL and row.get('strength')!='pending')


def freeze(root):
    if (root/'inputs.json').exists():return json.loads((root/'inputs.json').read_text(encoding='utf8'))
    source=readrows(BASE/'combined/decisions.jsonl')
    oldinput=json.loads((BASE/'inputs.json').read_text(encoding='utf8'))
    opening=json.loads(Path('research/worldview_construction/nq/nq_worldview_opening_20261012/judge_context.json').read_text(encoding='utf8'))
    benchrecipe=json.loads((BENCH/'recipe.json').read_text(encoding='utf8'))
    bench={r['id']:r for r in readrows(BENCH/'qwen37flash.jsonl')} if benchrecipe['prompt']==router.PROMPT else {}
    initial=[];todo=[]
    for r in source:
        if tape_only(r['text']):
            initial.append({'id':r['id'],'topics':'G','route':'D','validation_pending':False,'route_source':'local_price_tape_rule'})
        elif r['id'] in bench and bench[r['id']]['text']==r['text'] and not bench[r['id']]['validation_pending']:
            b=bench[r['id']];initial.append({k:b[k] for k in ('id','topics','route','validation_pending')}|{'route_source':'qwen_benchmark_cache'})
        else:todo.append(r)
    value={'start_utc':judge.START,'end_exclusive_utc':judge.END,'opening':opening,'opening_matches_reference':opening==oldinput['opening'],
        'source_rows':source,'initial_routes':initial,'routing_targets':todo,'raw_messages':oldinput['raw_period_count'],
        'exact_repeats':oldinput['exact_repeats'],'previous_high_groups':json.loads((BASE/'combined/high_event_groups.json').read_text(encoding='utf8')),
        'cache_policy':'Reuse identical-text Qwen routes with identical router prompt. Reuse validated v2/v2.1 DeepSeek assessments with their ORIGINAL evidence context/provenance when opening state matches; refresh all v1 and pending entries. This is a routed replay, not an independent historical rejudgment.',
        'judge_compatibility_note':'v2.1 changes reference validation instructions; economic impact rubric matches v2. No v1 judgments assumed compatible.'}
    judge.save(root/'inputs.json',value);return value


def route(root,key,inputs):
    folder=root/'router';folder.mkdir(exist_ok=True);(folder/'requests').mkdir(exist_ok=True)
    if (folder/'routes.jsonl').exists():return readrows(folder/'routes.jsonl')
    client=router.Client(folder,key,max_calls=100,max_cost=.50)
    jobs=[inputs['routing_targets'][i:i+50] for i in range(0,len(inputs['routing_targets']),50)]
    def run_batch(original):
        payload={'messages':[{'id':i,'text':r['text']} for i,r in enumerate(original)]}
        response=client.call(QWEN,payload);valid,errors=router.validate(response['raw'],payload['messages'])
        if errors:
            repair=client.call(QWEN,{**payload,'validation_feedback':errors},'repair')
            fixed,_=router.validate(repair['raw'],payload['messages'])
            for i in errors:
                if i in fixed:valid[i]=fixed[i]
        return [{'id':r['id'],**valid.get(i,{'topics':'G','route':'U'}),'validation_pending':i not in valid,'route_source':'qwen_new'} for i,r in enumerate(original)]
    rows=list(inputs['initial_routes'])
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i,out in enumerate(pool.map(run_batch,jobs)):
            rows.extend(out)
            print(f'Qwen router {i+1}/{len(jobs)}: covered {len(rows)}/{len(inputs["source_rows"])}',flush=True)
    rows.sort(key=lambda r:r['id']);write_rows(folder/'routes.jsonl',rows);return rows


def earlier_for(targets):
    db=sqlite3.connect('file:data/market_twits.sqlite3?mode=ro',uri=True)
    history=[{'id':f'-1001263412188:{i}','publication_time':dt,'text':txt} for i,dt,txt in db.execute(
        "SELECT message_id,message_datetime,message FROM messages WHERE channel_id=-1001263412188 AND message_datetime >= '2026-10-05T00:00:00Z' AND message_datetime < ? ORDER BY message_datetime,message_id",(judge.END,))]
    db.close();tokens={r['id']:judge.words(r['text']) for r in history}
    frequencies=Counter(w for ws in tokens.values() for w in ws)
    for target in targets:
        words=tokens[target['id']];ranked=[]
        for prior in history:
            if (prior['publication_time'],int(prior['id'].split(':')[-1])) >= (target['publication_time'],int(target['id'].split(':')[-1])):break
            if 'market news digest' in prior['text'].lower():continue
            common=words&tokens[prior['id']]
            if len(common)<3:continue
            score=sum(math.log1p(len(history)/frequencies[w]) for w in common)/math.sqrt(max(1,len(tokens[prior['id']])))
            ranked.append((score,prior['publication_time'],prior))
        target['earlier']=[{k:(p[k][:1800] if k=='text' else p[k]) for k in ('id','publication_time','text')}
            for _,_,p in sorted(ranked,key=lambda x:(x[0],x[1]),reverse=True)[:3]]
    return targets


def assess(root,key,inputs,routes):
    folder=root/'judge';folder.mkdir(exist_ok=True);(folder/'requests').mkdir(exist_ok=True)
    if (folder/'decisions.jsonl').exists():return readrows(folder/'decisions.jsonl')
    routing={r['id']:r for r in routes};selected=[r for r in inputs['source_rows'] if routing[r['id']]['route'] in ('J','U')]
    reused=[{**r,'assessment_source':'compatible_deepseek_cache','router_topics':routing[r['id']]['topics']} for r in selected if compatible(r,inputs['opening_matches_reference'])]
    path=folder/'fresh_targets.json'
    if path.exists():fresh=json.loads(path.read_text(encoding='utf8'))
    else:
        fresh=earlier_for([{'id':r['id'],'publication_time':r['publication_time'],'text':r['text'],'permalink':r['permalink']} for r in selected if not compatible(r,inputs['opening_matches_reference'])])
        judge.save(path,fresh)
    judge.save(folder/'recipe.json',{'model':judge.MODEL,'version':judge.VERSION,'prompt':judge.PROMPT,'schema':judge.schema(),'batch_size':20,
        'selected_count':len(selected),'compatible_cached':len(reused),'fresh_targets':len(fresh),'fresh_target_hash':judge.sha(fresh)})
    print(f'DeepSeek selected={len(selected)} compatible_cache={len(reused)} refresh={len(fresh)}',flush=True)
    client=judge.Client(folder,key);rows=list(reused)
    def run_batch(ts):
        # Reuse only earlier retained high evidence. No closing state or future facts enter the input.
        earlier=sorted([r for r in reused if r['strength']=='high' and r['publication_time']<ts[0]['publication_time']],key=lambda r:r['publication_time'])[-10:]
        state=[{k:r[k] for k in ('id','publication_time','topic','direction','relation','reason','claim_status')} for r in earlier]
        payload={'worldview':inputs['opening'],'earlier_evidence_updates':state,'targets':ts}
        response=client.call(payload);valid,errors=judge.validate(response['raw'],ts,state)
        times={i:response['usage'].get('available_at') for i in valid}
        if errors:
            repair=client.call({**payload,'validation_feedback':errors,'repair_instruction':'Fix validation failures. Preserve unknown novelty where comparison is unavailable; never force high.'})
            fixed,_=judge.validate(repair['raw'],ts,state)
            for i in errors:
                if i in fixed:valid[i]=fixed[i];times[i]=repair['usage'].get('available_at')
        return [{**t,**valid.get(t['id'],{'strength':'pending','direction':'unclear','topic':'none','relation':'uncertain','role':'unclear','novelty':'unknown','claim_status':'unclear','reason':errors.get(t['id'],'Validation unresolved'),'evidence':'','prior_ids':[]}),
            'model':judge.MODEL,'prompt_version':judge.VERSION,'classification_available_at':times.get(t['id']),
            'classification_context_cutoff':ts[-1]['publication_time'],'strict_historical_isolation':False,
            'assessment_source':'deepseek_refresh','router_topics':routing[t['id']]['topics']} for t in ts]
    jobs=[fresh[i:i+20] for i in range(0,len(fresh),20)]
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i,out in enumerate(pool.map(run_batch,jobs)):
            rows.extend(out);print(f'DeepSeek refresh {i+1}/{len(jobs)} complete',flush=True)
    rows.sort(key=lambda r:(r['publication_time'],int(r['id'].split(':')[-1])));write_rows(folder/'decisions.jsonl',rows);return rows


def cost(folder):
    ledger=[json.loads(p.read_text(encoding='utf8')) for p in (folder/'requests').glob('*.json')]
    return {'calls':len(ledger),'reported_usd':sum(x['usage']['cost'] for x in ledger if x['usage'].get('cost_basis') not in ('unknown_charge_reserve','reserved_upper_bound','upper_reserve')),
        'unknown_charge_reserve_usd':sum(x['usage']['cost'] for x in ledger if x['usage'].get('cost_basis') in ('unknown_charge_reserve','reserved_upper_bound','upper_reserve'))}


def export(root,inputs,routes,rows):
    routing={r['id']:r for r in routes};source={r['id']:r for r in inputs['source_rows']}
    context=[{**{k:source[r['id']][k] for k in ('id','publication_time','text','permalink')},
        'router_topics':r['topics'],'assessment_source':'qwen_context_only','status':'context_only'} for r in routes if r['route']=='C']
    write_rows(root/'context.jsonl',context);write_rows(root/'routed_decisions.jsonl',rows)
    high=[r for r in rows if r['strength']=='high'];highids={r['id'] for r in high}
    oldhigh={r['id'] for r in inputs['source_rows'] if r['strength']=='high'}
    retained_groups=[];missed=[]
    for group in inputs['previous_high_groups']:
        matches=[u for u in group['updates'] if u['id'] in highids]
        if matches:retained_groups.append({**group,'updates':matches})
        else:missed.append(group['event_id'])
    known={u['id'] for g in retained_groups for u in g['updates']}
    for r in high:
        if r['id'] in known:continue
        family=None
        if r['publication_time'].startswith('2026-10-14T12:') and re.search(r'\b(CPI|consumer prices?)\b',r['text'],re.I):family='us_cpi_september_2026'
        if r['publication_time'].startswith('2026-10-15T12:') and re.search(r'\b(PPI|producer prices?)\b',r['text'],re.I):family='us_ppi_september_2026'
        group=next((g for g in retained_groups if family and g['event_id'].endswith(family)),None)
        if group:group['updates'].append(r)
        else:retained_groups.append({'event_id':'nq-routed:'+r['id'],'provisional':True,'updates':[r]})
    judge.save(root/'high_event_groups.json',retained_groups)
    hours=judge.hourly(rows,{'exact_repeats':inputs['exact_repeats'],'filtered_out':[]})
    for h in hours:
        prefix=h['hour_start_utc'][:13];h['context_count']=sum(r['publication_time'].startswith(prefix) for r in context)
        h['routing_pending_count']=sum(r['validation_pending'] and source[r['id']]['publication_time'].startswith(prefix) for r in routes)
        h['router_discard_count']=sum(r['route']=='D' and source[r['id']]['publication_time'].startswith(prefix) for r in routes)
        if h['status']=='no_high_impact_detected' and h['routing_pending_count']:h['status']='pending_review'
    judge.save(root/'hours.json',hours)
    closing={'state_as_of_utc':judge.END,'opening':inputs['opening'],
        'economic_evidence':[{k:r[k] for k in ('id','publication_time','permalink','topic','strength','direction','relation','reason','claim_status','assessment_source')} for r in rows if r['strength'] in ('high','medium') and r['topic']!='none' and r['novelty']!='repeat'],
        'context_ids':[r['id'] for r in context],
        'policy':'Context-only Qwen routes are retained for narrative attention, never promoted to high or direction using prior full-flow labels. Compatible judgments retain original context and availability. Evidence is reconstructed, not a net market forecast.'}
    judge.save(root/'closing_state.json',closing)
    rc=cost(root/'router');jc=cost(root/'judge')
    summary={'raw_messages':inputs['raw_messages'],'unique_messages':len(routes),'duplicates_or_format_variants':len(inputs['exact_repeats']),
        'routing_counts':dict(Counter(r['route'] for r in routes)),'routing_sources':dict(Counter(r['route_source'] for r in routes)),
        'to_worldview_judge':len(rows),'judge_reduction_vs_full_flow':1-len(rows)/len(routes),
        'assessment_sources':dict(Counter(r['assessment_source'] for r in rows)),'strength_counts':dict(Counter(r['strength'] for r in rows)),
        'high_direction_counts':dict(Counter(r['direction'] for r in high)),'high_event_groups':len(retained_groups),
        'previous_high_headlines_retained':len(oldhigh&highids),'previous_high_headlines_total':len(oldhigh),
        'previous_high_groups_missed':missed,'new_high_ids':sorted(highids-oldhigh),'hours':dict(Counter(h['status'] for h in hours)),
        'routing_validation_pending':sum(r['validation_pending'] for r in routes),'incremental_router_cost':rc,'incremental_judge_cost':jc,
        'incremental_reported_total_usd':rc['reported_usd']+jc['reported_usd'],
        'cost_note':'Incremental replay spend excludes previously paid cached predictions. It is not an uncached production cost. Full-flow comparison cost included multiple experimental passes and is not an equal-work baseline.',
        'limitations':['Reconstructed routed replay with compatible cached judgments, not an independent rejudgment or a lookahead-free historical signal.','Shared DeepSeek batches expose other target text; limited prior retrieval can miss repeats.','Reference high coverage uses prior model labels, not independent truth.'],
        'Telegram_requests':0,'Oil_recalculated':False,'MCP_restarted':False,'published_results_changed':False}
    assert len(routes)==len(inputs['source_rows'])==len({r['id'] for r in routes})
    assert len(rows)==sum(r['route'] in ('J','U') for r in routes)
    judge.save(root/'summary.json',summary);print(json.dumps(summary,indent=2))


def run(root,key):
    root.mkdir(parents=True,exist_ok=True);inputs=freeze(root)
    recipe={'router_model':QWEN,'router_prompt':router.PROMPT,'judge_model':judge.MODEL,'judge_version':judge.VERSION,
        'input_hash':judge.sha(inputs),'router_batch_size':50,'judge_batch_size':20,'cache_policy':inputs['cache_policy']}
    if (root/'recipe.json').exists() and json.loads((root/'recipe.json').read_text(encoding='utf8'))!=recipe:raise ValueError('Frozen routed pilot changed; use another directory')
    judge.save(root/'recipe.json',recipe)
    print(json.dumps({'unique':len(inputs['source_rows']),'routes_reused_or_local':len(inputs['initial_routes']),'new_routing_targets':len(inputs['routing_targets'])}),flush=True)
    routes=route(root,key,inputs);rows=assess(root,key,inputs,routes);export(root,inputs,routes,rows)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--key-file',type=Path,required=True)
    a=p.parse_args();run(a.output,a.key_file)
