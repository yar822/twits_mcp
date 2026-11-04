"""Source-bound no-delivery proof, including an admission cancelled before send."""
import json
from pathlib import Path
from llm_backend.files import digest
from .transport_recovery_v1 import no_delivery as previous

def no_delivery(path,token,ids):
    safe,reason=previous(path,token,ids)
    if safe:return safe,reason
    try:
        p=Path(path);r=json.loads(p.read_bytes());spec=r['request']
        if r['record_hash']!=digest({k:v for k,v in r.items()if k!='record_hash'}):return False,'bad_record_hash'
        if spec['provenance']['request_token']!=token:return False,'wrong_owner'
        if {x['source_id']for x in json.loads(spec['body']['messages'][1]['content'].split('\n\n')[-1])['sources']}!=set(ids):return False,'wrong_ids'
        events=[json.loads(l)for l in(p.parent/'attempt/audit.jsonl').read_text().splitlines()if l.strip()]
        if any(e.get('event')in('model_request','model_response','response_finished')for e in events):return False,'possible_delivery'
        if r['attempt'].get('admission_denied')and any(e.get('event')=='admission_denied'for e in events):return True,'scheduler_cancelled_before_send'
    except (OSError,KeyError,ValueError,TypeError):pass
    return False,reason
