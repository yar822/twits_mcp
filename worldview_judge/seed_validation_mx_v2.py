from .mx_prior_evidence_v1 import wire_source
"""Persist a fully validated native batch across transport-only recovery."""
import hashlib
import importlib
import json
from pathlib import Path
from llm_backend.files import digest,now
from .unattended_recovery_v1 import recover
from .weekly_context_v1 import prefix_path

VERSION='mx-v14-durable-seed-validation-v1.0-two-source'

def read(p):return json.loads(Path(p).read_bytes())
def sha(p):return hashlib.sha256(Path(p).read_bytes()).hexdigest()
def binding(run,p):
    c=p['effective_settings']
    return digest(dict(relay_backend=p['relay_backend'],model=c['model'],reasoning=c['reasoning'],backend=c['backend'],
        provider=c['provider_slug'],weekly_prefix_hashes={week: sha(Path(run)/entry['prefix']) for week, entry in p['weekly_context']['weeks'].items()},
        reference_sha256=sha(Path(run)/p['reference']),worldview_sha256=p['worldview_sha256'],
        input_layout=c['input_layout'],output_layout=c['output_layout'],validator_sha256=p['resource_hashes']['judge_validator']))

def inspect(run,p,request):
    """Read-only replay of native evidence; never changes a parent attempt."""
    run=Path(run);token=request['token']
    if request['status']!='done' or not request['outcome']:return None
    outcome=json.loads(request['outcome']);ids=json.loads(request['sources'])
    if not outcome.get('native_completion')or outcome.get('errors')or outcome.get('held')or len(outcome.get('valid',[]))!=len(ids):return None
    records=list((run/'requests'/token/'execution/requests').glob('*/result.json'))
    if len(records)!=1:return None
    record=read(records[0]);spec=record['request'];attempt=record['attempt']
    if record['record_hash']!=digest({k:v for k,v in record.items()if k!='record_hash'}):return None
    if digest(spec)!=record['request_id']or attempt.get('http_status')!=200 or attempt.get('timed_out'):return None
    if spec['provenance']['protocol_sha256']!=sha(run/'protocol.json')or spec['provenance']['request_token']!=token:return None
    c=p['effective_settings']
    if any(spec['config'][k]!=c[v]for k,v in [('model','model'),('reasoning_effort','reasoning'),('backend','backend')]):return None
    source_map={r['source_id']:r for r in [json.loads(l)for l in(run/'inputs/sources.jsonl').read_text(encoding='utf8').splitlines()if l.strip()]}
    sources=[dict(source_id=i,text=source_map[i]['text'])for i in ids]
    messages=spec['body']['messages']
    if messages[0]!=dict(role='system',content=prefix_path(run, p, ids).read_text(encoding='utf8')):return None
    if json.loads(messages[1]['content'].split('\n\n')[-1])!={'sources':[wire_source(s, p['source_channels'][str(s['source_id'])], p['prior_reports'].get(str(s['source_id']))) for s in sources]}:return None
    folder=records[0].parent/'attempt'
    if read(folder/'response_metadata.json').get('stop_reason')!='end_turn':return None
    contract=importlib.import_module(p['validator_module']);names={t['name']for t in read(run/p['reference'])['topics']}
    result=recover((folder/'response_text.txt').read_text(encoding='utf8'),sources,names,contract)
    if result['errors']or result['extras']or len(result['valid'])!=len(ids):return None
    return dict(version=VERSION,binding=binding(run,p),validated_at_utc=now(),origin_run=str(run),
        request_token=token,source_ids=ids,request_id=record['request_id'],record_sha256=sha(records[0]))

def restore(run,p,state):
    receipt=state.get('validated_seed')
    if receipt:
        # A mismatch fails closed: do not borrow a receipt from another model/prompt.
        origin=Path(receipt['origin_run'])/'requests'/receipt['request_token']/'execution/requests'/receipt['request_id']/'result.json'
        return receipt if (receipt.get('binding')==binding(run,p)and origin.exists()
                           and sha(origin)==receipt['record_sha256'])else None
    for request in state.requests():
        receipt=inspect(run,p,request)
        if receipt:
            with state.db:state.set('validated_seed',receipt)
            return receipt
    return None

def mark(run,p,state,request):
    request=next(r for r in state.requests()if r['token']==request['token'])
    receipt=inspect(run,p,request)
    if receipt is None:raise ValueError('Successful seed lacks complete validated native evidence')
    with state.db:state.set('validated_seed',receipt)
    return receipt
