"""Freeze a Claude comparison; execute only through the existing grouped harness."""
import argparse
import json
import shutil
import time
from pathlib import Path

from . import worldview_harness as h
from .cli_rate_limit import RATE_POLICY, scoped_rate_directory
from .gold_group_week import grouped_tasks, run, validate
from .gold_role_pilot import file_hash, guards
from .prompt_layout import FIXED, fixed_messages, prefix_hash

VERSION = 'v2_son55_low'
MODEL = 'claude-sonnet-5-5'
PROFILE = Path('config/worldview_harness_claude.json')


def selected_policy(path=PROFILE):
    policy = h.policy_from_json(h.load(path))
    if (policy.backend,policy.model,policy.reasoning_effort,policy.workers,policy.batch_size) != (
            'claude_cli',MODEL,'low',8,20):
        raise ValueError('This run requires the pinned Sonnet 5.5 Low eight-worker Claude profile')
    return policy


def plan(root):
    root = Path(root)
    guards(root)
    manifest,inputs = h.load(root/'manifest.json'),h.load(root/'inputs.json')
    policy = selected_policy(root/'policy.json')
    if manifest['version'] != VERSION or manifest['input_hash'] != h.digest(inputs):
        raise ValueError('Prepared Claude run identity or inputs changed')
    validate(inputs,start=manifest['start_utc'],end=manifest['end_exclusive_utc'])
    prompt = h.protocol_for(inputs['data']).prompt('judge','GC1!',inputs['data']['criteria']['judge'])
    if prompt != (root/'judge_prompt.txt').read_text(encoding='utf8') or h.digest(prompt) != manifest['prompt_hash']:
        raise ValueError('Frozen full-v2 prompt changed')
    tasks = grouped_tasks(inputs)
    recipe = dict(policy=h.policy_json(policy),prompt_version=manifest['protocol_version'],prompt_hash=manifest['prompt_hash'])
    if h.load(root/'recipe.json') != recipe:
        raise ValueError('Frozen backend/policy differs; use another run directory')
    preview = h.request_body(tasks[0],inputs['data'],policy.providers[0],policy)
    assert preview['model'] == MODEL and preview['reasoning_effort'] == 'low'
    expected = (fixed_messages(prompt,tasks[0].payload) if policy.prompt_layout==FIXED else
        [{'role':'system','content':prompt},{'role':'user','content':json.dumps(tasks[0].payload,ensure_ascii=False,separators=(',',':'))}])
    assert preview['max_tokens'] == 32768 and preview['messages'] == expected
    h.save(root/'request_preview.json',preview)
    h.save(root/'batch_plan.json',[dict(task_hash=t.identity,phase=t.phase,stage=t.stage,
        targets=len(t.source_ids),source_ids=list(t.source_ids.values())) for t in tasks])
    result = dict(version=VERSION,mode='plan_only',backend='claude_cli',model=MODEL,reasoning_effort='low',
        instrument='GC1!',channel='marketfeed',start_utc=manifest['start_utc'],
        end_exclusive_utc=manifest['end_exclusive_utc'],latest_cached_headline_utc=manifest['latest_cached_headline_utc'],
        judgment_units=len(inputs['payload']['targets']),main_batches=len(tasks),workers=policy.workers,
        batch_size=policy.batch_size,max_output_tokens=32768,timeout_seconds=policy.timeout_seconds,
        max_failed_only_review_batches=len(tasks),passes=['main','failed_only_review'],
        LLM_calls=0,claude_cli_launches=0,worldview_recalibrated=False,selection_dedup='reused_cached',
        upstream_pending_preserved=True,published_results_modified=False,mcp_restarted=False,
        future_mcp_view=VERSION,rate_controller=str(scoped_rate_directory('claude_cli',root/'run')),
        prompt_layout=policy.prompt_layout,system_prompt_hash=prefix_hash(preview['messages']),
        rate_policy=RATE_POLICY,authentication='Saved official Claude Pro login; execution preflight required',
        backend_fallback=False,prepared_at_utc=h.now())
    h.save(root/'plan.json',result)
    return result


def prepare(source,root,profile=PROFILE):
    source,root = Path(source),Path(root)
    if root.exists():
        raise ValueError('Use a fresh output; --plan verifies an existing preparation')
    policy = selected_policy(profile)
    original = h.load(source/'manifest.json')
    inputs = h.load(source/'inputs.json')
    if original['version'] != 'v2_glm53_low' or h.digest(inputs) != original['input_hash']:
        raise ValueError('Expected the saved full-v2 comparison inputs')
    prompt = (source/'judge_prompt.txt').read_text(encoding='utf8')
    if (h.digest(prompt) != original['prompt_hash'] or
            prompt != h.protocol_for(inputs['data']).prompt('judge','GC1!',inputs['data']['criteria']['judge'])):
        raise ValueError('Saved full-v2 prompt mismatch')
    validate(inputs,start=original['start_utc'],end=original['end_exclusive_utc'])
    root.mkdir(parents=True)
    copies = {'inputs.json':'inputs.json','judge_prompt.txt':'judge_prompt.txt',
        'unit_audit.jsonl':'unit_audit.jsonl','upstream_pending.jsonl':'upstream_pending.jsonl',
        'judgments.jsonl':'baseline_v2_glm53_low.jsonl','baseline_deepseek.jsonl':'baseline_deepseek.jsonl'}
    for old,new in copies.items():
        shutil.copyfile(source/old,root/new)
    h.save(root/'worldview.json',inputs['data']['worldview'])
    h.save(root/'policy.json',h.policy_json(policy))
    tasks = grouped_tasks(inputs)
    manifest = {**original,'version':VERSION,'backend':'claude_cli','model':MODEL,'reasoning_effort':'low',
        'workers':8,'batch_size':20,'judge_units':len(inputs['payload']['targets']),'main_batches':len(tasks),
        'comparison_source':str(source.resolve()),'source_run_version':'v2_glm53_low',
        'source_input_hash':original['input_hash'],'future_mcp_view':VERSION,
        'selection_dedup':'Reused unchanged cached selection/dedup, packets, own earlier context and target aliases',
        'rate_policy':'Shared native Claude launch gate; 10/30-second pacing; no fallback',
        'published':False,'classification_started':False,'created_at_utc':h.now()}
    h.save(root/'manifest.json',manifest)
    h.save(root/'recipe.json',dict(policy=h.policy_json(policy),prompt_version=manifest['protocol_version'],prompt_hash=manifest['prompt_hash']))
    protected = {str(p.resolve()):file_hash(p) for p in Path('worldview_output').rglob('*') if p.is_file()}
    for p in [*(source/name for name in copies),*(root/name for name in copies.values()),
              root/'worldview.json',root/'policy.json',root/'manifest.json',root/'recipe.json']:
        protected[str(p.resolve())] = file_hash(p)
    h.save(root/'protected_files.json',protected)
    return plan(root)


def execute(root):
    """No new queue: explicit execution delegates to the existing shared harness."""
    plan(root)
    root = Path(root);start = time.monotonic()
    result = dict(version=VERSION,backend='claude_cli',model=MODEL,reasoning_effort='low',
                  started_at_utc=h.now(),status='running',published=False,mcp_restarted=False)
    h.save(root/'execution.json',result)
    try:
        run(root,None,policy=selected_policy(root/'policy.json'))
        result['status'] = 'completed_main_and_failed_only_review'
    except Exception as error:
        result.update(status='stopped_on_failure',error_type=type(error).__name__)
        raise
    finally:
        result.update(finished_at_utc=h.now(),elapsed_seconds=time.monotonic()-start)
        h.save(root/'execution.json',result)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=Path,default=Path('research/headline_judging/gold/v2_glm53_low'))
    parser.add_argument('--output',type=Path,default=Path('research/headline_judging/gold/v2_son55_low'))
    parser.add_argument('--policy',type=Path,default=PROFILE)
    parser.add_argument('--recover-connection',action='store_true',
        help='Explicitly archive and recover audited legacy connection stops; requires --execute')
    mode=parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--prepare',action='store_true')
    mode.add_argument('--plan',action='store_true')
    mode.add_argument('--execute',action='store_true')
    args=parser.parse_args()
    if args.recover_connection and not args.execute:
        parser.error('--recover-connection requires --execute')
    if args.execute:
        if args.recover_connection:
            plan(args.output)
            from .claude_connection_recovery import recover
            print(recover(args.output),flush=True)
        execute(args.output)
    else:
        print(prepare(args.source,args.output,args.policy) if args.prepare else plan(args.output))
