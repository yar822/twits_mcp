"""Recover a completed terminal model stream, never an uncertain partial answer."""
import hashlib
import json
from pathlib import Path

from llm_backend.sse_terminal_response_v1 import terminal
from twits_mcp import workflow_settings as settings
from . import evidence_selection as selection
from .background_recovery_v1 import recover_completed


def prepare_seed(run,resolved,*,project):
    name=resolved['asset_settings'].get('terminal_seed_receipt_resource')
    if not name:return None
    def copied(key):
        resource=resolved['resources'][key]
        if resource['snapshot']!='copy':raise ValueError('Copied terminal evidence required')
        return settings.local_path(run,resource['run_path'])
    receipt=settings.read(copied(name))
    parent=settings.local_path(project,receipt['parent_run'])
    from worldview_judge.job import frozen_protocol
    frozen_protocol(parent)
    if selection.sha(parent/'protocol.json')!=receipt['parent_protocol_sha256']:raise ValueError('Parent protocol changed')
    if selection.sha(Path(run)/'selection/selection_prompt.txt')!=receipt['prompt_sha256']:raise ValueError('Reconciliation prompt differs')
    raw=copied('terminal_seed_stream').read_bytes()
    if hashlib.sha256(raw).hexdigest()!=receipt['raw_stream_sha256'] or not terminal(raw):raise ValueError('Nonterminal or changed stream')
    events=[]
    for line in raw.decode('utf8').splitlines():
        if line.startswith('data:'):
            try:events.append(json.loads(line[5:].strip()))
            except ValueError:pass
    text=''.join(e['delta'].get('text','') for e in events if e.get('type')=='content_block_delta' and e.get('delta',{}).get('type')=='text_delta')
    if text!=receipt['text'] or hashlib.sha256(text.encode()).hexdigest()!=receipt['text_sha256']:raise ValueError('Response text mismatch')
    request_path=parent/'execution/requests/requests'/receipt['request_id']
    record=settings.read(request_path/'request.json')['request']
    attempt=settings.read(request_path/'attempt.json')
    if attempt.get('http_status')!=200:raise ValueError('Terminal recovery requires observed HTTP200')
    payload=json.loads(next(m['content'] for m in record['body']['messages'] if m['role']=='user'))
    current=settings.read(Path(run)/'selection/inputs.json')['sources'];by_id={r['source_id']:r for r in current}
    batch=[by_id[sid] for sid in receipt['source_ids']]
    if selection.headline_payload(batch)!=payload:raise ValueError('Response request does not match exact original inputs')
    old_prompt=next(m['content'] for m in record['body']['messages'] if m['role']=='system')
    if old_prompt!=(Path(run)/'selection/selection_prompt.txt').read_text(encoding='utf8'):raise ValueError('Original request prompt differs')
    old_pending={r['source_id']:r for r in selection.rows(parent/'pending.jsonl')}
    if any(sid not in old_pending or old_pending[sid].get('correction_attempts')!=0 for sid in receipt['source_ids']):raise ValueError('Unexpected prior correction budget')
    result=recover_completed(text,batch)
    if (len(result['valid']),len(result['pending']))!=(receipt['valid_count'],receipt['pending_count']):raise ValueError('Recovery counts changed')
    for row in result['valid']:
        row.update(execution_request_id=receipt['request_id'],selection_available_at_utc=receipt['reconciled_at_utc'],
            terminal_stream_recovered_from=dict(parent_run=receipt['parent_run'],raw_stream_sha256=receipt['raw_stream_sha256']))
    outcome=dict(source_ids=receipt['source_ids'],**result,held=[],request_id=receipt['request_id'],correction_submitted=False,
        reconciliation='Completed HTTP200 model end_turn stream; original HTTP framing failed; no model replay.')
    path=Path(run)/'reconciled_seed.json';path.write_bytes(settings.encoded(outcome))
    return dict(path='reconciled_seed.json',sha256=selection.sha(path),valid=len(result['valid']),pending=len(result['pending']))
