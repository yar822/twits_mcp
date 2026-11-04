"""Release only the latest owning request, once, with positive no-delivery proof."""
import json
from pathlib import Path

from llm_backend.files import now,digest
from .transport_recovery_v1 import no_delivery

VERSION='light-transport-reconciliation-v2.0-owned-idempotent'


def reconcile_unsent(run,state):
    run=Path(run);evidence=[];released=[]
    if state.db.in_transaction:
        raise ValueError('Reconciliation requires its own atomic transaction')
    with state.db:
        state.db.execute('BEGIN IMMEDIATE')
        previous=set(state.get('transport_released_requests',[]))
        requests=[dict(r)for r in state.db.execute('SELECT rowid AS submission_order,* FROM requests ORDER BY rowid')]
        latest={}
        for request in requests:
            if request['status']!='not_submitted':
                for sid in json.loads(request['sources']):latest[sid]=request['token']
        for request in requests:
            token=request['token']
            if token in previous or request['status']!='done' or not request['outcome']:continue
            outcome=json.loads(request['outcome'])
            if not outcome.get('backend_stop'):continue
            ids=json.loads(request['sources']);candidates=[]
            for sid in ids:
                row=state.db.execute('SELECT * FROM sources WHERE id=?',(sid,)).fetchone()
                own_hold=outcome.get('held',{}).get(str(sid),{})
                if (row is None or row['status']!='held' or row['scope']!='backend_stop'
                        or latest.get(sid)!=token or own_hold.get('scope')!='backend_stop'):continue
                if request['phase']=='correction' and (row['corrections']<1 or row['last_pass']!=request['pass']):
                    evidence.append(dict(request_token=token,source_id=sid,safe=False,reason='correction_counter_owner_mismatch'))
                    continue
                if request['phase']not in('initial','correction'):continue
                candidates.append(sid)
            if not candidates:continue
            records=list((run/'requests'/token/'execution/requests').glob('*/result.json'))
            safe,reason=no_delivery(records[0],token,ids)if len(records)==1 else(False,'missing_unique_execution_record')
            proof=dict(request_token=token,source_ids=candidates,safe=safe,reason=reason)
            evidence.append(proof)
            if not safe:continue
            for sid in candidates:
                if request['phase']=='initial':
                    state.db.execute("UPDATE sources SET status='untouched',initial_done=0,error=NULL,scope=NULL WHERE id=?",(sid,))
                else:
                    state.db.execute("UPDATE sources SET status='technical',error='Proven pre-delivery transport retry',scope=NULL,corrections=corrections-1,last_pass=? WHERE id=?",(request['pass']-1,sid))
            previous.add(token)
            released.append(dict(**proof,at_utc=now(),record_hash=json.loads(records[0].read_bytes())['record_hash']))
        state.set('transport_released_requests',sorted(previous))
        state.set('transport_release_ledger',state.get('transport_release_ledger',[])+released)
    changed=[sid for entry in released for sid in entry['source_ids']]
    assert len(changed)==len(set(changed)),'A source was released twice in one transaction'
    return dict(version=VERSION,released_sources=len(changed),evidence=evidence)
