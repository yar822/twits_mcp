"""Isolated three-batch GLM layout test, with no publication or full-run resume."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
import multiprocessing
from pathlib import Path

from . import worldview_harness as h
from .gold_group_week import grouped_tasks
from .gold_role_pilot import file_hash
from .gold_story_judge import read_jsonl
from .prompt_layout import FIXED, prefix_hash


def run(source,root,key_file):
    source,root=Path(source),Path(root)
    if root.exists():raise ValueError('Use a fresh pilot directory; do not replay the test')
    inputs=h.load(source/'inputs.json');source_manifest=h.load(source/'manifest.json')
    if h.digest(inputs)!=source_manifest['input_hash']:raise ValueError('Source inputs changed')
    tasks=grouped_tasks(inputs)
    selected=[tasks[0]]
    for ident in ('gold-event:warsh-20261016','gold-event:treasury-buyback-20261015'):
        selected.append(next(t for t in tasks if ident in t.source_ids.values()))
    if len({t.identity for t in selected})!=3 or any(len(t.source_ids)!=20 for t in selected):
        raise ValueError('Pilot requires exactly three distinct batches of20')
    policy=replace(h.zcode_policy('low'),workers=1,prompt_layout=FIXED)
    bodies=[h.request_body(t,inputs['data'],policy.providers[0],policy) for t in selected]
    if len({prefix_hash(b['messages']) for b in bodies})!=1:raise ValueError('Static prefixes differ')
    protected={str(p.resolve()):file_hash(p) for p in Path('worldview_output').rglob('*') if p.is_file()}
    for p in (source/'inputs.json',source/'judgments.jsonl',source/'manifest.json',source/'judge_prompt.txt'):
        protected[str(p.resolve())]=file_hash(p)
    root.mkdir(parents=True)
    h.save(root/'protected_files.json',protected)
    h.save(root/'policy.json',h.policy_json(policy))
    h.save(root/'recipe.json',dict(version='fixed-system-cache-pilot-v1',source_input_hash=source_manifest['input_hash'],
        source_prompt_hash=source_manifest['prompt_hash'],task_hashes=[t.identity for t in selected],
        policy=h.policy_json(policy),max_cli_requests=3,review_pass=False,
        system_prompt_hash=prefix_hash(bodies[0]['messages']),published=False,mcp_restarted=False))
    h.save(root/'tasks.json',[dict(task_hash=t.identity,payload=t.payload,source_ids=t.source_ids,prior_ids=t.prior_ids) for t in selected])
    baseline={r['id']:r for r in read_jsonl(source/'judgments.jsonl')}
    summary=dict(status='running',backend='zcode_cli',model='GLM-5.3',reasoning_effort='low',
        prompt_layout=FIXED,batch_size=20,workers=1,max_requests=3,batches=[],published=False,mcp_restarted=False)
    h.save(root/'summary.json',summary)
    dispatcher=h.Dispatcher(root/'run',inputs['data'],policy,key_file)
    comparisons=[]
    try:
        with ProcessPoolExecutor(max_workers=1,mp_context=multiprocessing.get_context('spawn')) as pool:
            for number,task in enumerate(selected,1):
                outcome=dispatcher.run([task],pool)[0]
                response=h.load(root/'run/requests'/task.identity/'1.json')
                if response.get('http_status')!=200:raise RuntimeError('Selected backend failed; no fallback or retry')
                sent=h.load(root/'run/requests'/task.identity/'1/outbound_prompt.json')
                if sent['system'][0]['text']!=bodies[number-1]['messages'][0]['content']:
                    raise ValueError('Actual outbound system differs from shared layout')
                if sent['messages'][0]['content'][0]['text']!=bodies[number-1]['messages'][1]['content']:
                    raise ValueError('Actual outbound batch differs')
                before_counts=Counter();after_counts=Counter();disagreements=[];fields=Counter();valid_count=0
                for alias,ident in task.source_ids.items():
                    before=baseline[ident];after=outcome['valid'].get(str(alias));valid_count+=bool(after)
                    before_level=before['effective_classification']
                    after_level=after['strength'] if after else 'pending'
                    before_counts[before_level]+=1;after_counts[after_level]+=1
                    if before_level!=after_level:disagreements.append(ident)
                    changed={k:dict(before=before.get(k),after=after.get(k) if after else None) for k in
                        ('strength','direction','evidence_role','state_scope','novelty') if before.get(k)!=(after.get(k) if after else None)}
                    fields.update(changed.keys())
                    comparisons.append(dict(id=ident,text=before['text'],before=before_level,after=after_level,
                        processing_valid=after is not None,changes=changed,baseline=before,new=after))
                metrics=response.get('cache_metrics',{})
                previous=h.load(source/'run/requests'/task.identity/'1.json')
                result=dict(batch=number,role='warmup' if number==1 else 'reuse',
                    task_hash=task.identity,cache_read_tokens=metrics.get('cache_read_tokens'),
                    cache_write_tokens=metrics.get('cache_write_tokens'),cache_hit=metrics.get('cache_hit'),
                    reported_input_tokens=response['usage'].get('prompt_tokens'),output_tokens=response['usage'].get('completion_tokens'),
                    seconds=response['elapsed_seconds'],requests=response['inference_requests'],
                    valid=valid_count,validation_errors=outcome['errors'],before_counts=dict(before_counts),after_counts=dict(after_counts),
                    classification_agreement=20-len(disagreements),classification_disagreements=disagreements,field_disagreements=dict(fields))
                result.update(legacy_cache_read_tokens=previous.get('usage',{}).get('cached_input_tokens'),
                    legacy_reported_input_tokens=previous.get('usage',{}).get('prompt_tokens'),
                    legacy_seconds=previous.get('elapsed_seconds'))
                summary['batches'].append(result)
                h.rows(root/'comparisons.jsonl',comparisons);h.save(root/'summary.json',summary)
                print(result,flush=True)
        summary['status']='completed'
    except Exception as error:
        summary.update(status='stopped_on_failure',error_type=type(error).__name__)
        raise
    finally:
        summary['finished_at_utc']=h.now()
        summary['protected_files_unchanged']=all(file_hash(Path(p))==digest for p,digest in protected.items())
        summary['completed_requests']=len(summary['batches'])
        h.save(root/'summary.json',summary)
        if not summary['protected_files_unchanged']:raise ValueError('A protected file changed during pilot; outputs retained')


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute',action='store_true',required=True)
    parser.add_argument('--source',type=Path,default=Path('research/headline_judging/gold/v2_glm53_low'))
    parser.add_argument('--output',type=Path,default=Path('research/llm_benchmarks/glm53_low_fixed_system_cache_pilot'))
    parser.add_argument('--key-file',type=Path,required=True)
    args=parser.parse_args();run(args.source,args.output,args.key_file)
