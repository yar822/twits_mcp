"""Offline progress/results export; no CLI, model, Telegram or publication calls."""
import argparse
from collections import Counter
from pathlib import Path

from . import worldview_harness as h
from .gold_role_pilot import file_hash, guards
from .gold_story_judge import read_jsonl


def report(root, *, allow_external_export_changes=False):
    root=Path(root)
    def check_protected():
        changed=[path for path,digest in h.load(root/'protected_files.json').items() if file_hash(Path(path))!=digest]
        exports=Path('worldview_output').resolve()
        if changed and (not allow_external_export_changes or any(exports not in Path(p).resolve().parents for p in changed)):
            raise ValueError('Protected source/adapter/publication changed: '+changed[0])
        return changed
    external_changes=check_protected()
    inputs,manifest,execution=[h.load(root/n) for n in ('inputs.json','manifest.json','execution.json')]
    if h.digest(inputs)!=manifest['input_hash']:raise ValueError('Frozen inputs changed')
    outcomes=[];accepted={};errors={}
    for phase in ('main','review'):
        for path in (root/'run/batches').glob('*/'+phase+'.json'):
            out=h.load(path)
            if h.digest({k:v for k,v in out.items() if k!='outcome_hash'})!=out['outcome_hash']:
                raise ValueError('Checkpoint hash mismatch')
            outcomes.append(out)
            for alias,row in out['valid'].items():
                ident=out['task']['source_ids'][alias];accepted[ident]=(row,out);errors.pop(ident,None)
            for alias,error in out['errors'].items():errors[out['task']['source_ids'][alias]]=error
    responses=[h.load(p) for p in (root/'run/requests').glob('*/1.json')]
    attempts={}
    for response in sorted(responses,key=lambda r:r['available_at_utc']):
        if (response['body']['model'],response['body']['reasoning_effort'])!=(manifest['model'],'low'):
            raise ValueError('Mixed model or reasoning effort')
        if response.get('inference_attempts',0) not in (None,0,1):raise ValueError('Unexpected CLI relaunch')
        for ident in response['source_ids'].values():attempts[ident]=response
    audit={r['id']:r for r in read_jsonl(root/'unit_audit.jsonl')};rows=[]
    inherited=h.load(root/'inherited_checkpoints.json') if (root/'inherited_checkpoints.json').exists() else {}
    for name,digest in inherited.items():
        if file_hash(root/name)!=digest:raise ValueError('Inherited checkpoint changed')
    for target in inputs['payload']['targets']:
        ident=target['source_id'];value,out=accepted.get(ident,({},{}));attempt=attempts.get(ident,{})
        fresh=bool(audit[ident].get('freshness_pending'));level='pending' if fresh else value.get('strength','pending')
        category=None
        if level=='pending':
            category=('freshness_uncertainty' if fresh else 'semantic_or_novelty_uncertainty' if value else
                'response_or_schema_validation_failure' if ident in errors and attempt.get('http_status')==200 else
                'rate_limit' if attempt.get('error_type')=='rate_limit' else
                'quota' if attempt.get('error_type')=='quota' else
                'backend_connection_failure' if attempt.get('error_type') in ('connection','transport_exhausted') or attempt.get('transport_error_code') else
                'backend_failure' if attempt.get('inference_attempts') else
                'blocked_before_inference' if attempt else 'not_attempted')
        packet=target.get('event_packet');members=packet['members'] if packet else [dict(id=ident,at=target['at'],text=target['text'])]
        priors=inputs['prior_ids'][str(target['i'])]
        rows.append({**value,'id':ident,'text':target['text'],'publication_time':target['at'],
            'strength':value.get('strength','pending'),'effective_classification':level,
            'classification':None if level=='pending' else level,'pending':level=='pending','pending_category':category,
            'freshness_pending':fresh,'processing_status':'completed' if value else 'processing_failed' if attempt else 'not_attempted',
            'processing_error':errors.get(ident) or attempt.get('error') if not value else None,
            'model':manifest['model'],'backend':'claude_cli','reasoning_effort':'low','run_version':manifest['version'],
            'prompt_layout':out.get('prompt_layout','legacy'),
            'inherited_from_parent':f"run/batches/{out.get('task_hash')}/{out.get('task',{}).get('phase')}.json" in inherited,
            'prompt_version':manifest['protocol_version'],'prompt_hash':manifest['prompt_hash'],
            'source_task_id':out.get('task_hash'),'processing_phase':out.get('task',{}).get('phase'),
            'classification_available_at_utc':out.get('available_at_utc'),
            'processing_failure_available_at_utc':attempt.get('available_at_utc') if not value else None,
            'headline_context_cutoff_utc':target['at'],
            'classification_context_cutoff_utc':max(h.utc(target['at']),h.utc(inputs['data']['worldview']['state_as_of_utc'])),
            'worldview_as_of_utc':inputs['data']['worldview']['state_as_of_utc'],
            'worldview_context_hash':h.digest(inputs['data']['worldview']),'retrospective':True,
            'source_ids':[m['id'] for m in members],
            'earliest_publication_time_utc':min(h.utc(m['at']) for m in members),
            'canonical_event_id':audit[ident].get('canonical_event_id') or ident,
            'source_novelty_status':audit[ident].get('source_novelty_status'),
            'source_novelty_detail':audit[ident].get('source_novelty_detail'),
            'prior_ids':[priors[str(i)] for i in value.get('prior_aliases',[])],
            'published':False})
    rows.sort(key=lambda r:(r['publication_time'],r['id']))
    completed=execution['status']=='completed_main_and_failed_only_review'
    filename='judgments.jsonl' if completed else 'partial_judgments.jsonl'
    if completed:
        before={r['id']:r for r in read_jsonl(root/filename)}
        if any(before[r['id']]['effective_classification']!=r['effective_classification'] or
               before[r['id']]['strength']!=r['strength'] for r in rows):
            raise ValueError('Offline export must not change a classification')
    h.rows(root/filename,rows);h.rows(root/'high.jsonl',[r for r in rows if r['effective_classification']=='high'])
    h.rows(root/'pending.jsonl',[r for r in rows if r['pending']])
    bytask={o['task_hash']:o for o in outcomes}
    for out in outcomes:
        if out['task']['phase']=='review':
            assert set(out['task']['source_ids'])<=set(bytask[out['task']['original_id']]['errors'])
    snapshots=[]
    for path in (root/'connection_recovery').glob('*/checkpoints_before.json'):
        prior=h.load(path)
        if not all(file_hash(Path(p))==digest for p,digest in prior.items()):raise ValueError('Original checkpoint changed')
        snapshots.append(len(prior))
    counts=dict(Counter(r['effective_classification'] for r in rows))
    usage=Counter()
    for response in responses:
        for key in ('prompt_tokens','completion_tokens','cached_input_tokens','cache_write_input_tokens'):
            usage[key]+=response['usage'].get(key,0) or 0
    summary=dict(version=manifest['version'],status=execution['status'],backend='claude_cli',model=manifest['model'],reasoning_effort='low',
        period=[manifest['start_utc'],manifest['end_exclusive_utc']],counts=counts,
        pending_categories=dict(Counter(r['pending_category'] for r in rows if r['pending'])),
        main_checkpoints=sum(o['task']['phase']=='main' for o in outcomes),review_checkpoints=sum(o['task']['phase']=='review' for o in outcomes),
        total_main_batches=manifest['main_batches'],native_inference_launches=sum(r.get('inference_attempts',0) or 0 for r in responses),
        response_records=len(responses),usage=dict(usage),actual_subscription_quota_delta=None,actual_cash_cost_usd=None,
        nominal_api_value_usd=sum(r.get('nominal_api_value_usd',0) or 0 for r in responses),
        nominal_value_is_actual_charge=False,upstream_pending_count=len(read_jsonl(root/'upstream_pending.jsonl')),
        preserved_original_checkpoint_sets=snapshots,protected_files_unchanged=not external_changes,
        external_export_changes=external_changes,frozen_processing_inputs_unchanged=True,failed_only_review_scope_verified=True,
        elapsed_seconds_this_invocation=execution.get('elapsed_seconds'),fallback_used=False,published=False,mcp_restarted=False)
    summary.update(inherited_checkpoints_verified=len(inherited),prompt_layout_counts=dict(Counter(
        r['prompt_layout'] for r in rows if r['processing_status']=='completed')),
        cache_metrics_by_layout={layout:{'responses':len(selected),
            'cache_read_tokens':sum(r.get('usage',{}).get('cached_input_tokens',0) or 0 for r in selected),
            'cache_write_tokens':sum(r.get('usage',{}).get('cache_write_input_tokens',0) or 0 for r in selected)}
            for layout in ('legacy','fixed_system_v1')
            for selected in [[r for r in responses if r.get('http_status')==200 and r.get('prompt_layout','legacy')==layout]]})
    check_protected();h.save(root/'summary.json',summary)
    h.save(root/'artifact_hashes.json',{name:file_hash(root/name) for name in (filename,'summary.json','high.jsonl','pending.jsonl')})
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=Path('research/headline_judging/gold/v2_son55_low'))
    print(report(parser.parse_args().output))
