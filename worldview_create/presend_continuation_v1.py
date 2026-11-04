"""Audited same-input continuation only after proven absent model delivery.

Run a copied, hash-sealed instance with --plan. Never edits a frozen runtime,
failed response or shared gate. Connectivity recovery remains a separate step.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

VERSION = 'construction-presend-continuation-v1.0'

def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def load(p):return json.loads(Path(p).read_text(encoding='utf8'))

def prove_absent(record, audit, response_text, metadata, stderr):
    a=record.get('attempt',{})
    if record.get('status')!='failed' or a.get('raw') is not None or a.get('http_status') is not None or a.get('timed_out'):
        raise ValueError('No conclusive absent-delivery evidence')
    if response_text.strip() or any(metadata.get(k) for k in ('stop_reason','usage','content','thinking','text')):
        raise ValueError('Partial response must be held')
    sent=[e for e in audit if e.get('event')=='model_request']
    slots=[e for e in audit if e.get('event')=='rate_slot']
    errors=[e for e in audit if e.get('event')=='transport_error']
    if not any(e.get('event')=='guard_installed' for e in audit):raise ValueError('Missing transport guard audit')
    if not sent and not slots and a.get('inference_requests')==0 and a.get('connection_attempts')==0 and 'Selected backend stopped; no further request sent' in stderr:
        return 'gate_blocked_before_dispatch'
    if a.get('delivery_status')=='not_sent' and sent and len(sent)==len(errors)==len(slots) and all(e.get('safePreSend') is True for e in errors):
        return 'all_connection_attempts_proven_presend'
    raise ValueError('Uncertain delivery; do not replay')

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--plan',type=Path,required=True)
    parser.add_argument('--key-file',type=Path,required=True)
    args=parser.parse_args();plan=load(args.plan);run=Path(plan['run']).resolve()
    if sha(__file__)!=plan['script_sha256']:raise ValueError('Continuation script hash mismatch')
    for name,expected in plan['files'].items():
        p=(run/name).resolve()
        if not p.is_relative_to(run) or sha(p)!=expected:raise ValueError('Continuation evidence changed: '+name)
    parent=run/plan['failed_result'];folder=parent.parent/'attempt'
    proof=prove_absent(load(parent),[json.loads(s) for s in (folder/'audit.jsonl').read_text().splitlines() if s],
        (folder/'response_text.txt').read_text(),load(folder/'response_metadata.json'),(folder/'stderr.redacted.txt').read_text())
    if proof!=plan['proof']:raise ValueError('Delivery proof changed')
    sys.path[:0]=[str(run/'runtime'),str(run/'runtime/src')]
    from worldview_create import construction_v2 as runner
    from research.llm_benchmarks.worldview_budget_execution_v1 import execute,build_body
    runner.verify(run)
    stage=plan['stage'];messages=runner.messages_for(run,stage)
    if build_body(runner.execution_config(load(run/'protocol.json')),messages)!=load(parent)['request']['body']:
        raise ValueError('Continuation input differs')
    if (run/'outputs'/('draft.json' if stage=='construct' else 'refined.json')).exists():
        raise ValueError('Stage output already exists; do not replay')
    def continued(config,messages,**kwargs):
        kwargs['root']=args.plan.resolve().parent/'execution'
        kwargs['provenance']={**kwargs['provenance'],'continuation_version':VERSION,
            'plan_sha256':sha(args.plan),'parent_request_id':load(parent)['request_id'],'absent_delivery_proof':proof}
        return execute(config,messages,**kwargs)
    print(json.dumps(runner.process(run,stage,args.key_file.resolve(),resume=True,execute_fn=continued)))

if __name__=='__main__':main()
