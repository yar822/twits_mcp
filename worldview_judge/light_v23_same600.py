"""Finite v2.3 worldview substitution on exactly the prior 600 source/batch items."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from pathlib import Path
import argparse
import json
import shutil
import time

from llm_backend.execution import execute, dependency_hashes
from llm_backend.adapters.zcode import ZCodeCLI
from llm_backend.files import save, now, digest
from . import light_pipeline as base

PROJECT=Path(__file__).resolve().parents[1]
OLD=base.ROOT.with_name(base.ROOT.name+'_untouched1')
WORLD=PROJECT/'research/worldview_construction/gold/gold_light_worldview_v2_3_20251020_max_v1'
ROOT=PROJECT/'worldview_judge/results/gold/gold_light_v23_same600_low_20261027_v1'
TOPIC_MAP={'fed_independence':'2','fed_policy_us_data':'2','us_tariffs_trade':'1',
    'gold_bar_tariffs':'5','geopolitical_conflicts':'4','official_sector_flows':'5',
    'private_investment_positioning':'5','us_fiscal_shutdown':'6','financial_stress':'6'}

def cards(world):
    # Explicit field allowlist: all semantic v2.3 guidance; no retrieval/audit ID lists.
    names=('id','name','scope','subtopics','mechanism','positive_change','negative_change',
        'business_as_usual','ambiguity','potentially_strong_when','usually_weak_when')
    topics=[]
    for t in world['result']['topics']:
        topics.append({**{k:t[k] for k in names},'strength_evidence':{
            k:t['strength_evidence'][k] for k in ('summary','strong_basis','weak_basis')}})
    return {'summary':world['result']['summary'],'topics':topics,'coverage_gaps':world['result']['coverage_gaps']}

def baseline_sources(old=OLD):
    outcomes=[base.load(f) for f in sorted((old/'validated').glob('*.json'))]
    sources={r['source_id']:r for r in base.rows(old/'candidates.jsonl')}
    batches=[];seen=set();baseline=[];parents={}
    for v in outcomes:
        batch=base.load(old/'batches'/f"{v['batch']:04d}.json")
        ids={f"marketfeed:{s['source_id']}" for s in batch['sources']}
        if ids!=set(v['errors'])|{r['source_id'] for r in v['valid']}:raise ValueError('Incomplete baseline membership')
        if ids & seen:raise ValueError('Repeated baseline source')
        seen.update(ids)
        if batch!=base.minimal([sources[f"marketfeed:{s['source_id']}"] for s in batch['sources']]):raise ValueError('Baseline source text changed')
        batches.append((v['batch'],batch));parents[str(old/'validated'/f"{v['batch']:04d}.json")]=base.sha(old/'validated'/f"{v['batch']:04d}.json")
        baseline.extend({**sources[r['source_id']],**r,'baseline_status':'valid','baseline_batch':v['batch']} for r in v['valid'])
        baseline.extend({**sources[sid],'baseline_status':'validation_failed','baseline_error':error,'baseline_batch':v['batch']} for sid,error in v['errors'].items())
    stop=base.load(old/'user_stop.json')
    if len(seen)!=stop['validated_sources'] or len(seen)!=600 or len(batches)!=30:raise ValueError('Expected exact stopped 600/30')
    ordered=[sources[f"marketfeed:{s['source_id']}"] for _,b in batches for s in b['sources']]
    return batches,ordered,baseline,parents

def prepare():
    if ROOT.exists():raise ValueError('Fresh versioned output required')
    batches,sources,baseline,parents=baseline_sources()
    w=base.load(WORLD/'worldview.json')
    if w['version']!='light-worldview-v2.3':raise ValueError('Wrong worldview')
    if min(base.instant(s['publication_time']) for s in sources)<base.instant(w['cutoff_exclusive_utc']):raise ValueError('Lookahead cutoff')
    old_prompt=(OLD/'instructions.txt').read_text(encoding='utf8')
    reference=cards(w)
    system=old_prompt+'\n\nFROZEN TOPIC CARDS:\n'+json.dumps(reference,ensure_ascii=False,separators=(',',':'))
    ROOT.mkdir(parents=True)
    shutil.copyfile(__file__,ROOT/'frozen_driver.py')
    shutil.copyfile(WORLD/'worldview.json',ROOT/'worldview.json')
    shutil.copyfile(OLD/'instructions.txt',ROOT/'instructions.txt')
    (ROOT/'system_prompt.txt').write_text(system,encoding='utf8')
    save(ROOT/'reference_payload.json',reference)
    base.write_rows(ROOT/'sources.jsonl',sources);base.write_rows(ROOT/'baseline.jsonl',baseline)
    for i,b in batches:save(ROOT/'batches'/f'{i:04d}.json',b)
    protected={str(f):base.sha(f) for folder in (OLD,WORLD) for f in folder.rglob('*') if f.is_file()}
    save(ROOT/'protected_inputs.json',protected)
    p=dict(version='light-judge-same600-worldview-substitution-v1',created_at_utc=now(),
        authorization='User explicitly requested v2.3 on the same600 items after the prior stopped run.',
        sources=600,batches=[i for i,_ in batches],batch_membership='Identical source IDs,full texts,item order and peer batching to each original completed batch; no old failed/unknown-delivery batches.',
        old_root=str(OLD),old_worldview='gold-light-worldview-v1.1',new_worldview=w['version'],worldview_cutoff=w['cutoff_exclusive_utc'],
        actual_worldview_available_at_utc=w['available_at_utc'],worldview_sha256=base.sha(ROOT/'worldview.json'),
        scope_actual_publication_min=min(s['publication_time'] for s in sources),scope_actual_publication_max=max(s['publication_time'] for s in sources),
        retrieval='No new filtering,deduplication or event reconstruction. Exact old600 include original escape/audit lanes.',
        input_layout='numeric source_id/full original text only; provenance/timestamps/routing remain local.',
        reference_projection='All v2.3 semantic fields including subtopics,strong/weak conditions,strength evidence summary/bases; exclude keyword_rules/evidence-ID arrays and artifact metadata. Embedded citations in verbatim evidence notes remain reference context,not source evidence.',
        instruction_sha256=base.sha(ROOT/'instructions.txt'),old_instruction_sha256=base.sha(OLD/'instructions.txt'),
        backend='zcode_cli',model='GLM-5.3',reasoning_effort='low',workers=2,batch_size=20,max_output_tokens=32768,
        transport=dict(normal_interval_ms=1000,max_connect_attempts=6,max_transport_failures=12,fatal_reset=False,fallback=False),
        schedule='Real seed must have at least one valid source before followers; isolated validation failures stay pending,execution failures stop all new submissions.',
        invalid_output='No automatic model rejudgment/replay. Retain independent valid rows and explicit source failures.',
        comparison='Same sample,prompt,backend,effort,batching,validator. Only worldview reference changes. One rerun;stochastic variation is not controlled. Paired changes are not accuracy estimates.',
        topic_map=TOPIC_MAP,parent_validated_hashes=parents,driver_sha256=base.sha(__file__),
        validator_sha256=base.sha(Path(base.__file__)),dependencies=dependency_hashes('zcode_cli'),
        published=False,retrospective=True,frozen_files={str(f.relative_to(ROOT)):base.sha(f) for f in ROOT.rglob('*') if f.is_file()})
    assert p['instruction_sha256']==p['old_instruction_sha256']
    save(ROOT/'protocol.json',p)
    print(json.dumps({k:p[k] for k in ('sources','batches','scope_actual_publication_min','scope_actual_publication_max')}),flush=True)
    return p

def verified():
    p=base.load(ROOT/'protocol.json')
    if p['driver_sha256']!=base.sha(__file__) or p['validator_sha256']!=base.sha(Path(base.__file__)) or p['dependencies']!=dependency_hashes('zcode_cli'):raise ValueError('Frozen implementation changed')
    for n,h in p['frozen_files'].items():
        if base.sha(ROOT/n)!=h:raise ValueError('Frozen input changed:'+n)
    return p

def one(i,p):
    payload=base.load(ROOT/'batches'/f'{i:04d}.json')
    result=execute(base.CONFIG,[{'role':'system','content':(ROOT/'system_prompt.txt').read_text(encoding='utf8')},
        {'role':'user','content':json.dumps(payload,ensure_ascii=False,separators=(',',':'))}],
        root=ROOT/'execution',key_file=PROJECT/'_secrets/zcode_api.txt',
        provenance={'protocol_sha256':base.sha(ROOT/'protocol.json'),'batch':i},
        transport=ZCodeCLI(normal_interval_ms=1000,max_connect_attempts=6,max_transport_failures=12,allow_json_commentary=True))
    sources=[{'source_id':f"marketfeed:{r['source_id']}",'text':r['text']} for r in payload['sources']]
    good,errors,extras=base.partition(result.record['attempt']['raw'],sources,{t['id'] for t in base.load(ROOT/'worldview.json')['result']['topics']})
    out=dict(batch=i,request_id=result.request_id,available_at_utc=result.record['available_at_utc'],valid=good,errors=errors,extras=extras)
    save(ROOT/'validated'/f'{i:04d}.json',out)
    print(json.dumps({'batch':i,'valid':len(good),'validation_pending':len(errors),'extras':len(extras)}),flush=True)
    return out

def report(status='checkpoint',elapsed=None):
    p=verified();sources=base.rows(ROOT/'sources.jsonl');byid={r['source_id']:r for r in sources}
    old={r['source_id']:r for r in base.rows(ROOT/'baseline.jsonl')};new={};errors={};request_ids=set()
    for f in sorted((ROOT/'validated').glob('*.json')):
        v=base.load(f);errors.update(v['errors']);request_ids.add(v['request_id'])
        for r in v['valid']:new[r['source_id']]={**byid[r['source_id']],**r,'classification_available_at_utc':v['available_at_utc'],'execution_request_id':v['request_id'],'novelty_status':'not_semantically_validated','retrospective':True}
    paired=[];transitions=Counter();field_changes=Counter();comparisons=[]
    for s in sources:
        sid=s['source_id'];before=old[sid];after=new.get(sid)
        row={**s,'before':before,'after':after,'after_validation_error':errors.get(sid),
             'after_status':'valid' if after else 'validation_failed' if sid in errors else 'not_completed'}
        if before['baseline_status']=='valid' and after:
            changes=[f for f in ('strength','relevance','direction','role','claim_status','increment','worldview_fit','scenario','worldview_feedback') if before[f]!=after[f]]
            old_topics=sorted({TOPIC_MAP[t] for t in before['topics']})
            if old_topics!=sorted(after['topics']):changes.append('mapped_topics')
            row['changed_fields']=changes;field_changes.update(changes)
            transitions[(before['strength'],after['strength'])]+=1;paired.append(row)
        comparisons.append(row)
    outcomes=[base.load(f) for f in (ROOT/'execution/requests').glob('*/result.json')]
    summary=dict(status=status,at_utc=now(),sources=600,completed_batches=len(list((ROOT/'validated').glob('*.json'))),
        total_batches=30,valid=len(new),validation_pending=len(errors),not_completed=600-len(new)-len(errors),
        old_materiality=dict(Counter(r['strength'] for r in old.values() if r['baseline_status']=='valid')),
        new_materiality=dict(Counter(r['strength'] for r in new.values())),
        old_valid=sum(r['baseline_status']=='valid' for r in old.values()),old_validation_pending=sum(r['baseline_status']!='valid' for r in old.values()),
        jointly_valid=len(paired),same_strength=sum(r['before']['strength']==r['after']['strength'] for r in paired),
        strength_transitions=[{'before':a,'after':b,'count':n} for (a,b),n in sorted(transitions.items())],
        paired_field_changes=dict(field_changes),
        new_relevance=dict(Counter(r['relevance'] for r in new.values())),new_feedback=dict(Counter(r['worldview_feedback'] for r in new.values())),
        request_count=len(outcomes),connection_attempts=sum(o['attempt'].get('connection_attempts',0) for o in outcomes),
        cache_hits=sum(bool((o['attempt'].get('cache_metrics') or {}).get('cache_hit')) for o in outcomes),
        usage=[o['attempt'].get('cache_metrics') for o in outcomes],
        elapsed_seconds=elapsed,cost_usd=None,published=False,
        limitations=['Same600 are a stopped-run convenience sample,not the full October–December interval.',
          'No retrieval/dedup change;this does not test v2.3 keyword recall/precision.',
          'No semantic novelty validation or developing-story reconstruction. Several headlines can be one event.',
          'Single run/version;differences include stochastic variation,not isolated causal effect or accuracy.',
          'Old invalid rows have no accepted baseline classification. Paired metrics exclude either-side validation failures.',
          'Worldview retrospective availability is2026;precutoff evidence boundary is2025. No publication.'])
    save(ROOT/'summary.json',summary)
    base.write_rows(ROOT/'decisions.jsonl',new.values())
    base.write_rows(ROOT/'comparison.jsonl',comparisons)
    base.write_rows(ROOT/'changed.jsonl',[r for r in paired if r['changed_fields']])
    base.write_rows(ROOT/'pending.jsonl',[{**byid[sid],'error':error} for sid,error in errors.items()])
    lines=['Gold light-worldview-v2.3: same600 headline comparison',f'Generated {now()}',
        f"Status {status}; {summary['completed_batches']}/30 batches; {len(new)} valid; {len(errors)} validation pending; {summary['not_completed']} not completed.",
        'Baseline: gold-light-worldview-v1.1. Candidate: light-worldview-v2.3. Judge: GLM-5.3 Low / ZCode CLI.',
        'Same numeric IDs,full text,peer batching,judgment instructions and strict source validator. New semantic strength fields are supplied.',
        'Baseline counts: '+json.dumps(summary['old_materiality'])+';487 accepted /113 invalid.',
        'Candidate counts: '+json.dumps(summary['new_materiality']),
        f"Paired accepted {len(paired)};same strength {summary['same_strength']};changes "+json.dumps(summary['paired_field_changes']),
        'Transitions: '+json.dumps(summary['strength_transitions']),
        '', 'EXAMPLES OF MATERIALITY CHANGES (not automatically improvements)']
    examples=[r for r in paired if r['before']['strength']!=r['after']['strength']]
    examples.sort(key=lambda r:(r['before']['strength']!='high' and r['after']['strength']!='high',r['source_id']))
    for r in examples[:16]:lines += [r['source_id']+' | '+r['text'],
        'BEFORE '+r['before']['strength']+': '+r['before']['reason'],
        'AFTER '+r['after']['strength']+': '+r['after']['reason'],'']
    lines += ['LIMITATIONS']+summary['limitations']
    (ROOT/'REPORT.txt').write_text('\n'.join(lines)+'\n',encoding='utf8')
    print(json.dumps({k:summary[k] for k in ('status','completed_batches','valid','validation_pending','not_completed','new_materiality','jointly_valid')}),flush=True)
    return summary

def run():
    p=verified()
    for f in (ROOT/'execution/requests').glob('*/request.json'):
        if not f.with_name('result.json').exists() or base.load(f.with_name('result.json'))['status']!='completed':raise ValueError('Unresolved/failed request; no replay')
    todo=[i for i in p['batches'] if not (ROOT/'validated'/f'{i:04d}.json').exists()]
    started=time.monotonic();status='running'
    save(ROOT/'job_state.json',dict(status=status,at_utc=now(),remaining_batches=len(todo)))
    try:
        if todo and not list((ROOT/'validated').glob('*.json')):
            seed=one(todo.pop(0),p)
            if not seed['valid']:raise ValueError('No validated seed sources; no followers submitted')
        with ThreadPoolExecutor(max_workers=2) as pool:
            active={}
            while todo or active:
                while todo and len(active)<2:
                    i=todo.pop(0);active[pool.submit(one,i,p)]=i
                done,_=wait(active,return_when=FIRST_COMPLETED)
                for f in done:active.pop(f);f.result()
                save(ROOT/'job_state.json',dict(status='running',at_utc=now(),remaining_batches=len(todo)+len(active)))
        status='completed_with_explicit_pending'
    except BaseException as e:
        status='stopped_on_failure'
        save(ROOT/'failure.json',dict(at_utc=now(),error_type=type(e).__name__,message=str(e)[:200]))
        raise
    finally:
        s=report(status,time.monotonic()-started)
        save(ROOT/'job_state.json',{k:s[k] for k in ('status','at_utc','valid','validation_pending','not_completed')})

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('mode',choices=['prepare','run','report']);a=parser.parse_args()
    if a.mode=='prepare':prepare()
    elif a.mode=='run':run()
    else:report()

if __name__=='__main__':main()
