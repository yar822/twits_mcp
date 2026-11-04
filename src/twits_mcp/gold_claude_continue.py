"""Explicit fixed-layout continuation, preserving the parent run and all decisions."""
import argparse
from pathlib import Path
import shutil

from . import worldview_harness as h
from .gold_claude_prepare import selected_policy, plan, execute
from .gold_group_week import grouped_tasks
from .gold_role_pilot import file_hash
from .prompt_layout import FIXED


def prepare(source,root):
    source,root=Path(source).resolve(),Path(root).resolve()
    if root.exists():raise ValueError('Use a new continuation directory')
    execution=h.load(source/'execution.json');previous=h.load(source/'summary.json')
    if execution['status']!='stopped_on_failure':raise ValueError('Expected the stopped Sonnet parent')
    reset=previous.get('reported_reset_time')
    if previous.get('stop_reason')=='Claude subscription session quota exhausted' and (not reset or h.utc(h.now())<h.utc(reset)):
        raise ValueError('Reported quota reset has not passed; no launch allowed')
    changed=[];exports=Path('worldview_output').resolve()
    for name,digest in h.load(source/'protected_files.json').items():
        if file_hash(Path(name))!=digest:
            if exports not in Path(name).parents:raise ValueError('Parent processing source changed: '+name)
            changed.append(name)
    policy=selected_policy()
    if policy.prompt_layout!=FIXED:raise ValueError('Fixed-system profile required')
    inputs=h.load(source/'inputs.json');manifest=h.load(source/'manifest.json')
    if h.digest(inputs)!=manifest['input_hash']:raise ValueError('Parent inputs changed')
    tasks=grouped_tasks(inputs);bytask={t.identity:t for t in tasks}
    # Snapshot first. No parent file, fatal latch or journal is modified/reset.
    parent_files={str(p):file_hash(p) for p in source.rglob('*') if p.is_file()}
    root.mkdir(parents=True)
    for name in ('inputs.json','judge_prompt.txt','worldview.json','unit_audit.jsonl','upstream_pending.jsonl',
                 'baseline_v2_glm53_low.jsonl','baseline_deepseek.jsonl'):
        shutil.copyfile(source/name,root/name)
    shutil.copytree(source/'run/requests',root/'run/requests')
    shutil.copytree(source/'run/batches',root/'run/batches')
    inherited={str(p.relative_to(source)):file_hash(p) for p in (source/'run/batches').glob('*/*.json')}
    accepted={}
    for path in (root/'run/batches').glob('*/*.json'):
        out=h.load(path)
        if out['task_hash'] not in bytask or out['task']['phase']!='main':
            raise ValueError('Unexpected parent task/phase')
        if out['outcome_hash']!=h.digest({k:v for k,v in out.items() if k!='outcome_hash'}):
            raise ValueError('Parent checkpoint corrupt')
        for alias,value in out['valid'].items():accepted[out['task']['source_ids'][alias]]=value
    # Offline checkpointing of previously blocked/failed attempts. Main attempts
    # stay consumed; only their failed IDs may enter one subsequent review.
    dispatcher=h.Dispatcher(root/'run',inputs['data'],policy,None)
    seeded=0
    for journal in (root/'run/requests').glob('*/1.journal.json'):
        task=bytask[journal.parent.name]
        if dispatcher.result_path(task).exists():continue
        response_path=journal.with_name('1.json')
        if not response_path.exists():raise ValueError('Unresolved parent request; inspect before continuation')
        response=h.load(response_path)
        dispatcher.finish(task,response);seeded+=1
    h.save(root/'policy.json',h.policy_json(policy))
    new_manifest={**manifest,'prompt_layout':FIXED,'parent_run':str(source),'continuation_created_at_utc':h.now(),
        'inherited_layout':'legacy','mixed_layout_provenance_explicit':True,'parent_export_drift_observed':changed,
        'inherited_checkpoint_count':len(inherited),'inherited_valid_judgments':len(accepted),
        'offline_failed_main_checkpoints_added':seeded,'workers':8,'batch_size':20,
        'published':False,'classification_started':False}
    h.save(root/'manifest.json',new_manifest)
    h.save(root/'recipe.json',dict(policy=h.policy_json(policy),prompt_version=manifest['protocol_version'],prompt_hash=manifest['prompt_hash']))
    h.save(root/'inherited_checkpoints.json',inherited)
    h.save(root/'inherited_decisions.json',accepted)
    protected={str(p.resolve()):file_hash(p) for p in exports.rglob('*') if p.is_file()}
    protected.update(parent_files)
    for name in ('inputs.json','judge_prompt.txt','worldview.json','unit_audit.jsonl','upstream_pending.jsonl',
                 'policy.json','manifest.json','recipe.json','inherited_checkpoints.json','inherited_decisions.json'):
        protected[str(root/name)]=file_hash(root/name)
    h.save(root/'protected_files.json',protected)
    result=plan(root)
    result.update(inherited_checkpoints=len(inherited),inherited_valid_judgments=len(accepted),
        main_batches_requiring_new_requests=len(tasks)-len(list((root/'run/batches').glob('*/main.json'))),
        offline_failed_attempts_checkpointed=seeded,parent_unchanged=True)
    h.save(root/'continuation_plan.json',result)
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path('research/headline_judging/gold/v2_son55_low'))
    parser.add_argument('--output',type=Path,default=Path('research/headline_judging/gold/v2_son55_low_fixed_system'))
    parser.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    print(prepare(args.source,args.output),flush=True)
    if args.execute:execute(args.output)
