"""Bounded same-context review of high NQ financing claims, not a new backfill."""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path
import argparse
import json
import multiprocessing
import re
import time

from . import nq_reconciled_pipeline as replay
from . import nq_fp8_worldview as flow
from . import nq_qwen_pipeline as rules
from .topic_router_benchmark import digest,save

ADDENDUM='''
FINANCING BASELINE VALIDATION: Reassess the current targets under the established financing rubric; do not force downgrades. A large loan/IPO valuation, a quoted yield, a planned investment, or two banks underwriting only part of an issue is NOT by itself proof that the rest is unfunded, that funding access worsened, or that terms changed exceptionally versus an earlier baseline. Do not infer broad distress from a missing comparator. Without consequential changed access, exceptional pricing versus baseline, impaired expected returns, or independently specified broad-sector credit stress, a relevant isolated proposed financing deal is normally medium rather than high. Preserve its reported/proposed status. In contrast explicit distressed bonds, record/broad CDS deterioration or credible funding loss across major AI/technology names can remain high; actual default is not required. Use only the ORIGINAL target and its ORIGINAL earlier evidence, not later outcomes or later pilot judgments. Explain only incremental facts present in the target. Return the same complete schema; strict citation rules remain unchanged.'''

REPAIR_ADDENDUM='''
FINAL PROCESSING REPAIR: Earlier output failed schema/reference validation. Return ALL targets and ALL required fields. strength must be high, medium, low or pending; repeat belongs only in novelty and must NEVER appear as strength. High with novelty repeat/unknown is invalid: repeated information may have low/medium current materiality, without denying original event importance. Do not force high or force a downgrade; identify any actual new delta from the original target and its own earlier context. prior_ids may contain ONLY that target's p0/p1/p2 and the provided rolling w aliases; never a target ID or an alias from another target. Quote an exact continuous current-text span <=180 characters. Retain pending if genuinely unresolved. No later evidence, outside knowledge or peer targets.'''


def run(root,key,mode='financing',transport_policy=None):
    started=time.monotonic();folder=root/'worldview';inputs=replay.load(folder/'inputs.json')
    rows=rules.read_rows(folder/'decisions.jsonl');targets=rules.read_rows(folder/'deduplicated.jsonl')
    reviewfolder=root/f'{mode}_review'
    original=reviewfolder/'original_decisions.jsonl'
    if original.exists():rows=rules.read_rows(original)
    else:
        original.parent.mkdir(parents=True,exist_ok=True);rules.write_rows(original,rows)
    byindex={str(i):r for i,r in enumerate(targets)}
    candidate_ids={r['id'] for r in rows if r['strength']=='high' and r['impact_kind']=='fundamental'
        and r['topic']=='ai_semis_demand_valuation' and re.search(r'\b(?:loans?|financing|funding|debt|cds|bonds?|ipo|underwrit\w*)\b',r['text'],re.I)}
    if mode=='processing':candidate_ids={r['id'] for r in rows if r['processing_status']=='processing_failed'}
    cfg=replay.config(inputs['opening']);cfg['prompt']+=ADDENDUM if mode=='financing' else REPAIR_ADDENDUM
    if transport_policy:cfg['transport_policy']=transport_policy
    payloads=replay.load(folder/'judge_payloads.json');jobs=[];mappings={}
    for i,payload in enumerate(payloads):
        selected=[t for t in payload['targets'] if byindex[t['id']]['id'] in candidate_ids]
        if not selected:continue
        jobfolder=reviewfolder/'batches'/f'{i:04d}'
        jobs.append(('judge',str(jobfolder),str(key),{**payload,'targets':selected},cfg))
        mappings[str(jobfolder)]={t['id']:byindex[t['id']]['id'] for t in selected}
    if len(candidate_ids)>30:raise RuntimeError('Review unexpectedly large; inspect candidates before more calls')
    result={}
    with ProcessPoolExecutor(max_workers=4,mp_context=multiprocessing.get_context('spawn')) as pool:
        responses=list(pool.map(flow.batch_job,jobs))
    aliases=replay.load(folder/'judge_aliases.json');changes=[]
    for job,response in zip(jobs,responses):
        for entry in response['rows']:
            ident=mappings[job[1]][entry['id']];decision=entry['result']
            result[ident]=(entry,decision)
    for row in rows:
        if row['id'] not in result:continue
        entry,decision=result[row['id']]
        before={k:row[k] for k in ('strength','direction','relation','reason','impact_kind','novelty','prior_ids')}
        row[f'original_judgment_before_{mode}_review']={**before,'classification_available_at_utc':row['classification_available_at_utc']}
        if decision:
            row.update({k:v for k,v in decision.items() if k not in ('id','prior_ids')})
            row['prior_ids']=[aliases[entry['id']][i] for i in decision['prior_ids']]
        else:
            row.update(strength='pending',reason=entry['error'],impact_kind='uncertain')
        row.update(classification_available_at_utc=entry['validation_available_at_utc'],
            model_response_available_at_utc=entry['available_at_utc'],
            processing_status='completed' if decision else 'processing_failed',validation_error=entry['error'],
            **{f'{mode}_review_prompt_hash':digest(cfg['prompt']),f'{mode}_review_context_policy':'Original target/earlier context only; no later judgments used.'})
        changes.append({'id':row['id'],'text':row['text'],'before':before,
                        'after':{k:row[k] for k in before},'classification_available_at_utc':row['classification_available_at_utc']})
    # This republishes only this experiment's derived files; raw requests and
    # original decisions remain intact. Medium/high rolling facts were already
    # earlier context; this is not a second chronological replay.
    rules.write_rows(folder/'decisions.jsonl',rows)
    summary=replay.load(folder/'summary.json')
    flow.export(folder,inputs,rules.read_rows(folder/'dedup_decisions.jsonl'),targets,
        rules.read_rows(folder/'preperiod_references.jsonl'),rows,summary['dedup_wall_seconds'],
        summary['judge_wall_seconds'],summary['total_wall_seconds'],replay.VERSION)
    save(reviewfolder/'changes.json',{'changes':changes,'prompt':cfg['prompt'],
          'reviewed_at_utc':flow.api.now(),'review_seconds':time.monotonic()-started,
          'scope':'Bounded final validation, same original temporal contexts. Downstream rolling context was not replayed.'})
    print(json.dumps([{'id':c['id'],'before':c['before']['strength'],'after':c['after']['strength']} for c in changes],indent=2))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('--key-file',type=Path,required=True)
    p.add_argument('--mode',choices=['financing','processing'],default='financing')
    a=p.parse_args();run(a.output,a.key_file,a.mode)
