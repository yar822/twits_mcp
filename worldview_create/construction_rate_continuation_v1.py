"""One audited recovery of an explicit completed HTTP429 rejection.

Never accepts timeout/partial/unknown delivery, never edits parent runtime or
supervisor state, and never resets Relay stops or budgets. Same frozen body.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import shutil
import time

VERSION = 'construction-rate-rejection-continuation-v1'


def load(p): return json.loads(Path(p).read_text(encoding='utf-8-sig'))
def sha(p): return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def prove_rate_rejection(result, response):
    attempt = result.get('attempt', {})
    error = response.get('error', {})
    if (result.get('status') != 'failed' or attempt.get('http_status') != 429
            or attempt.get('delivery_status') != 'http_response_received'
            or attempt.get('timed_out') or attempt.get('raw') is not None
            or response.get('type') != 'error' or error.get('type') != 'rate_limit_error'
            or str(attempt.get('code')) != str(error.get('code'))
            or 'rate limit' not in error.get('message', '').casefold()):
        raise ValueError('Not a conclusive provider rate rejection; hold uncertain delivery')
    return {'kind': 'explicit_provider_rate_rejection', 'status': 429,
            'code': str(error['code']), 'provider_request_id': response.get('request_id')}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--run', type=Path, required=True)
    ap.add_argument('--stage', choices=['construct', 'refine'], required=True)
    ap.add_argument('--failed-result', type=Path, required=True)
    args = ap.parse_args()
    run = args.run.resolve()
    sys.path[:0] = [str(run/'runtime'), str(run/'runtime/src')]
    from worldview_create.transport_supervisor_v8 import owner
    with owner(run):
        return continue_rejection(args)


def continue_rejection(args):
    run = args.run.resolve(); result_path = args.failed_result.resolve()
    if not result_path.is_relative_to(run): raise ValueError('Parent result outside run')
    result = load(result_path); folder = result_path.parent/'attempt'
    response_path = folder/'response.sse'
    proof = prove_rate_rejection(result, load(response_path))
    protocol = load(run/'protocol.json')
    prior = list((run/'continuations').glob('rate_recovery_*/plan.json'))
    # max_transport_recoveries is the frozen bound, not a new unbounded loop.
    if 1+len(prior) >= protocol['effective_settings']['max_transport_recoveries']:
        raise ValueError('Inherited rate-rejection request budget exhausted')
    root = run/'continuations'/f'rate_recovery_{len(prior)+1:02}'
    root.mkdir(parents=True, exist_ok=False)
    sys.path[:0] = [str(run/'runtime'), str(run/'runtime/src')]
    from twits_mcp import workflow_settings
    workflow_settings.snapshot_run(run, 'worldview_creation', protocol['asset'], resume=True,
                                   project=Path(protocol['project']))
    resolved = load(run/'settings/resolved_settings.json')
    entry = resolved['resources'][protocol['runner_resource']]
    runner_path = run/'runtime'/entry['path']
    if sha(runner_path) != entry['sha256']: raise ValueError('Frozen runner identity mismatch')
    spec = importlib.util.spec_from_file_location('worldview_create._rate_continuation_runner', runner_path)
    runner = importlib.util.module_from_spec(spec); sys.modules[spec.name] = runner
    spec.loader.exec_module(runner); runner.verify(run)
    if (run/'outputs'/('draft.json' if args.stage == 'construct' else 'refined.json')).exists():
        raise ValueError('Existing stage output must not be replayed')
    from research.llm_benchmarks.worldview_budget_execution_v4 import execute, build_body
    from llm_backend.relay_backend_v8 import key_path
    messages = runner.messages_for(run, args.stage)
    if build_body(runner.execution_config(protocol), messages) != result['request']['body']:
        raise ValueError('Recovery request differs from the frozen rejected request')
    finished = datetime.fromisoformat(result['available_at_utc'].replace('Z', '+00:00')).timestamp()
    delay = max(result['attempt'].get('retry_after_seconds') or 0,
                protocol['effective_settings']['transport_cycle_wait_seconds'])
    due = finished+delay
    plan = {'version': VERSION, 'created_at_utc': datetime.now(timezone.utc).isoformat(),
            'parent_request_id': result['request_id'], 'proof': proof, 'stage': args.stage,
            'consumed_rate_requests': 1+len(prior),
            'max_rate_requests': protocol['effective_settings']['max_transport_recoveries'],
            'retry_not_before_utc': datetime.fromtimestamp(due, timezone.utc).isoformat(),
            'parent_result': str(result_path), 'parent_result_sha256': sha(result_path),
            'response_sha256': sha(response_path), 'protocol_sha256': sha(run/'protocol.json'),
            'script_sha256': sha(__file__), 'same_frozen_body': True,
            'parent_supervisor_edited': False, 'shared_gate_reset': False}
    shutil.copyfile(__file__, root/'continuation.py')
    runner.save(root/'plan.json', plan)
    # Timestamped waiting task holds no API lease. Relay enforces additional
    # global pacing, cooldowns and protected stops during actual admission.
    while time.time() < due: time.sleep(min(1, due-time.time()))
    if sha(result_path) != plan['parent_result_sha256'] or sha(response_path) != plan['response_sha256']:
        raise ValueError('Rate rejection evidence changed')
    def continuation(config, outgoing, **kwargs):
        kwargs['root'] = root/'execution'
        kwargs['provenance'] = {**kwargs['provenance'], 'rate_recovery_version': VERSION,
                                'continuation_plan_sha256': sha(root/'plan.json'),
                                'parent_request_id': result['request_id'], 'consumed_rate_requests': 1+len(prior)}
        return execute(config, outgoing, **kwargs)
    # Frozen native request/recovery policy is retained; only the demonstrably
    # wrong legacy classification of a complete rate rejection is bypassed.
    output = runner.process(run, args.stage,
        key_path(protocol['relay_backend'], protocol['project'], None),
        resume=True, execute_fn=continuation)
    runner.save(root/'completion.json', output)
    print(json.dumps(output))


if __name__ == '__main__': main()
