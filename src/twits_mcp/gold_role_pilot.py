"""Finite cached 20-headline judge-only comparison. Never run trading adapters."""
import argparse
import copy
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import json
import multiprocessing
from pathlib import Path

from . import worldview_harness as h
from .gold_story_judge import read_jsonl
from .worldview_archive import sha

BACKFILL=Path('research/headline_judging/gold/gold_story_v2_aug03_latest_fp8_20261022')
PILOT=Path('research/headline_judging/gold/gold_story_v2_1_oct12_18_fp8_20261022')
SAMPLES=[
 ('1026988','missed_driver','D','fed_policy'),
 ('1031675','missed_driver','D','us_employment'),
 ('1026329','missed_driver','D','fed_policy'),
 ('1048971','driver_control','D','us_inflation'),
 ('1014405','driver_control','D','us_employment'),
 ('1050858','driver_control','D','us_employment'),
 ('1021276','driver_control','D','treasury_funding'),
 ('1034589','driver_control','D','treasury_funding'),
 ('1028330','observation_control','M','treasury_yields'),
 ('1037677','observation_control','M','treasury_yields'),
 ('1034343','observation_control','M','treasury_yields'),
 ('1027031','observation_control','M','market_rate_expectations'),
 ('1038635','auction_control','T','treasury_funding'),
 ('1025407','auction_control','T','treasury_funding'),
 ('1035562','auction_control','T','treasury_funding'),
 ('1030924','routine_policy_control','C','fed_policy'),
 ('1030970','routine_policy_control','C','fed_policy'),
 ('1033980','forecast_control','C','treasury_funding'),
 ('1035164','calendar_control','C','unknown'),
 ('1059706','fiscal_boundary','D','fiscal_confidence'),
]


def file_hash(p):return sha(p.read_bytes())


def guards(root):
    for path,digest in h.load(root/'protected_files.json').items():
        if file_hash(Path(path))!=digest:raise ValueError('Protected source/adapter/publication changed: '+path)


def prepare(root):
    if root.exists():raise ValueError('Use a new pilot directory')
    before={r['source_headline_id']:r for r in read_jsonl(BACKFILL/'combined/judgments.jsonl')}
    targets=[];identities={};priors={};audit=[]
    original_data=h.load(PILOT/'run/inputs.json')
    for i,(num,category,expected_role,expected_scope) in enumerate(SAMPLES):
        ident='marketfeed:'+num;source=before[ident]
        run=PILOT/'run' if '2026-10-12'<=source['publication_time'][:10]<'2026-10-19' else BACKFILL/'new_weeks/run'
        outcome=h.load(run/'batches'/source['source_task_id']/(source['processing_phase']+'.json'))
        task=outcome['task'];alias=next(k for k,v in task['source_ids'].items() if v==ident)
        target=copy.deepcopy(next(t for t in task['payload']['targets'] if t['i']==int(alias)))
        target['i']=i
        earlier=copy.deepcopy(task['payload'].get('earlier_evidence_updates',[]))
        assert all(h.utc(r['at'])<h.utc(target['at']) for r in earlier)
        target['earlier_driver_context']=earlier
        targets.append(target);identities[i]=ident
        priors[i]={int(k) if str(k).isdigit() else k:v for k,v in task['prior_ids'][alias].items()}
        audit.append({'id':ident,'category':category,'expected_role':expected_role,'expected_scope':expected_scope,
            'publication_time':source['publication_time'],'text':source['text'],'published_strength':source['strength'],
            'published_materiality':source['materiality_strength'],'cached_judge_task':source['source_task_id'],
            'cached_novelty_assessment':target['dedup_assessment']})
    new_profile=h.load(Path('config/worldview_judging/gold_story_v2_2.json'))
    data=copy.deepcopy(original_data);data.pop('weeks',None)
    data['criteria']=new_profile['criteria'];data['wire_protocol']='story-v2-roles'
    payload={'worldview':h.protocol_for(data).wire_worldview(data['worldview']),'targets':targets}
    protected={}
    external=Path('D:/PY/202607_algo_llm/agent-loop')
    files=list((external/'parallel_selector/research_scripts/gold_worldview_v2_20261022').glob('*.py'))
    files += [external/'outputs/gold_worldview_v2_20261022'/n for n in ('PROTOCOL.json','labels.json','manifest.json','REPORT.md')]
    files += list(Path('worldview_output').glob('*/manifest.json'))
    files += [Path('config/worldview_judging/gold_story_v2_1.json'),Path(original_data['provenance']['worldview_file']),
              Path('src/twits_mcp/worldview_story_simple.py')]
    for p in files:protected[str(p.resolve())]=file_hash(p)
    h.save(root/'protected_files.json',protected)
    h.save(root/'inputs.json',{'data':data,'payload':payload,'source_ids':identities,'prior_ids':priors})
    h.rows(root/'sample_audit.jsonl',audit)
    for name,criteria,mode in [('old_control',original_data['criteria'],'story-v2-simple'),
                                ('candidate',data['criteria'],'story-v2-roles')]:
        d={**data,'criteria':criteria,'wire_protocol':mode}
        (root/(name+'_prompt.txt')).write_text(h.protocol_for(d).prompt('judge','GC1!',criteria['judge']),encoding='utf8')
    h.save(root/'manifest.json',{'model':h.DEFAULT_MODEL,'provider':'inference-net/fp8','batch_size':20,
        'sample_count':20,'sample_selection':'Predeclared source-semantic missed-driver and ordinary controls; no return-based relabeling',
        'scope':'judge-only matched inputs; cached novelty/own earlier facts, no selection/dedup replay',
        'context_note':'Own earlier rolling context is copied per target, not combined across targets. Published-label comparison differs in packing; old-prompt control shares candidate inputs.',
        'adapter_run':False,'full_history_rerun':False,'publication_changed':False,
        'input_hash':h.digest(h.load(root/'inputs.json'))})
    guards(root)


def run(root,key):
    guards(root);inputs=h.load(root/'inputs.json');data=inputs['data']
    if h.digest(inputs)!=h.load(root/'manifest.json')['input_hash']:raise ValueError('Frozen pilot input changed')
    source_ids={int(k):v for k,v in inputs['source_ids'].items()}
    prior_ids={int(k):{int(p) if str(p).isdigit() else p:v for p,v in d.items()} for k,d in inputs['prior_ids'].items()}
    policy=h.Policy(workers=2,providers=(h.Provider('inference-net/fp8','InferenceNet',2,'fp8'),),max_cost_usd=.50)
    results={}
    with ProcessPoolExecutor(max_workers=2,mp_context=multiprocessing.get_context('spawn')) as pool:
        for arm in ('old_control','candidate'):
            d=copy.deepcopy(data)
            if arm=='old_control':
                d['wire_protocol']='story-v2-simple';d['criteria']=h.load(PILOT/'run/inputs.json')['criteria']
            actual_prompt=h.protocol_for(d).prompt('judge','GC1!',d['criteria']['judge'])
            if actual_prompt!=(root/(arm+'_prompt.txt')).read_text(encoding='utf8'):
                raise ValueError('Frozen arm prompt changed; use a new pilot revision')
            h.save(root/arm/'recipe.json',{'policy':json.loads(json.dumps(h.asdict(policy))),
                'protocol_version':h.protocol_for(d).VERSION,'prompt_hash':h.digest(h.protocol_for(d).prompt('judge','GC1!',d['criteria']['judge'])),
                'payload_hash':h.digest(inputs['payload']),'passes':['main','failed-only review']})
            dispatcher=h.Dispatcher(root/arm,d,policy,key)
            task=h.Task('sample20','judge','main',inputs['payload'],source_ids,prior_ids)
            outcome=dispatcher.run([task],pool)[0]
            valid=dict(outcome['valid']);errors=dict(outcome['errors'])
            if errors:
                review=h.review_task(task,errors)
                fixed=dispatcher.run([review],pool)[0]
                valid.update(fixed['valid']);errors=fixed['errors']
            rows=[]
            for i,ident in source_ids.items():
                v=valid.get(str(i))
                rows.append({'id':ident,**(v or {'strength':'pending'}),
                    'processing_status':'completed' if v else 'processing_failed','processing_error':errors.get(str(i)),
                    'protocol_version':h.protocol_for(d).VERSION})
            h.rows(root/arm/'judgments.jsonl',rows)
            ledgers=[h.load(p) for p in (root/arm/'requests').glob('*/*.json') if not p.name.endswith('.journal.json')]
            summary={'counts':dict(Counter(r['strength'] for r in rows)),
                'validation_failures':sum(r['processing_status']=='processing_failed' for r in rows),
                'reported_cost_usd':sum(r['usage']['cost'] for r in ledgers if r['usage']['cost_basis']=='reported'),
                'unknown_charge_reserve_usd':sum(r['usage']['cost'] for r in ledgers if r['usage']['cost_basis']!='reported'),
                'requests':len(ledgers),'role_counts':dict(Counter(r.get('evidence_role','not_in_old_schema') for r in rows))}
            h.save(root/arm/'summary.json',summary);results[arm]=summary
            print(json.dumps({arm:summary}),flush=True)
    guards(root)
    h.save(root/'execution_summary.json',results)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True)
    p.add_argument('--execute',action='store_true');p.add_argument('--key-file',type=Path)
    a=p.parse_args()
    if a.execute:
        if not a.key_file or not a.key_file.is_file():raise ValueError('Private key file required for execution')
        run(a.output,a.key_file)
    else:prepare(a.output)
