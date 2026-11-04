import json
from pathlib import Path
import sqlite3

import pytest
from llm_backend.files import digest,save
from worldview_judge.transport_recovery_v1 import no_delivery,reconcile_unsent,supervise
from worldview_judge.unattended_state_v2 import State


def execution(run,token='token',ids=None,kind='presend'):
    ids=ids or [1]
    folder=Path(run)/'requests'/token/'execution/requests/identity';attempt=folder/'attempt';attempt.mkdir(parents=True)
    events=[dict(event='guard_installed')]
    a=dict(http_status=None,raw=None,timed_out=False,inference_requests=1,connection_attempts=1,delivery_status='not_sent')
    stderr=''
    if kind=='presend':events+=[dict(event='model_request'),dict(event='transport_error',safePreSend=True)]
    elif kind=='gate':
        a.update(inference_requests=0,connection_attempts=0,delivery_status='unknown')
        stderr='Selected backend stopped; no further request sent'
    elif kind=='partial':
        events+=[dict(event='model_request'),dict(event='model_response',status=200)]
        a.update(http_status=200,delivery_status='http_response_received')
    elif kind=='unknown':a.update(delivery_status='unknown');events.append(dict(event='model_request'))
    elif kind=='auth':a.update(http_status=401);events.append(dict(event='model_response',status=401))
    (attempt/'audit.jsonl').write_text(''.join(json.dumps(e)+'\n'for e in events))
    (attempt/'response_text.txt').write_text('partial'if kind=='partial'else'')
    (attempt/'stderr.redacted.txt').write_text(stderr)
    spec=dict(body=dict(messages=[dict(role='system',content='frozen'),dict(role='user',content=json.dumps(dict(sources=[dict(source_id=i,text=f'News{i}')for i in ids])))]),provenance=dict(request_token=token))
    record=dict(request=spec,request_id=digest(spec),attempt=a)
    record['record_hash']=digest(record);save(folder/'result.json',record)
    return folder/'result.json'


@pytest.mark.parametrize('kind,safe',[('presend',True),('gate',True),('partial',False),('unknown',False),('auth',False)])
def test_only_positive_no_delivery_evidence_allows_retry(tmp_path,kind,safe):
    assert no_delivery(execution(tmp_path,kind=kind))[0]is safe


def test_corrupt_or_mismatched_record_cannot_authorize_retry(tmp_path):
    p=execution(tmp_path)
    assert no_delivery(p,expected_token='other',expected_ids=[1])[0]is False
    d=json.loads(p.read_text());d['attempt']['delivery_status']='unknown';p.write_text(json.dumps(d))
    assert no_delivery(p)[0]is False


@pytest.fixture
def state(tmp_path):
    protocol=dict(effective_settings=dict(max_correction_rounds=3,max_transport_recoveries=3))
    save(tmp_path/'protocol.json',protocol)
    s=State(tmp_path);s.initialize([dict(source_id=i,text=f'News{i}')for i in range(1,5)])
    yield tmp_path,s,protocol
    s.close()


def hold(s,ids,scope='backend_stop'):
    token=s.claim(ids,'initial',0)
    with s.db:
        s.db.execute("UPDATE requests SET status='done',outcome=? WHERE token=?",(json.dumps(dict(backend_stop=True,held={str(i):dict(scope=scope,reason='transport')for i in ids})),token))
        for i in ids:s.db.execute("UPDATE sources SET status='held',initial_done=1,scope=?,error='transport'WHERE id=?",(scope,i))
    return token


def test_reconciliation_preserves_accepted_rejected_and_unknown(state):
    run,s,_=state
    safe=hold(s,[1]);execution(run,safe,[1])
    unknown=hold(s,[2]);execution(run,unknown,[2],kind='unknown')
    rejected=hold(s,[3],scope='request_rejected');execution(run,rejected,[3])
    with s.db:s.db.execute("UPDATE sources SET status='accepted',initial_done=1,judgment=? WHERE id=4",(json.dumps(dict(source_id=4,text='News4')),))
    result=reconcile_unsent(run,s)
    assert result['released_sources']==1
    assert s.counts()=={'untouched':1,'held':2,'accepted':1}
    assert s.get('transport_released_requests')==[safe]


def test_supervisor_recovers_and_resumes_without_duplicate_accepted_rows(state):
    run,s,protocol=state;calls=[];recoveries=[]
    def engine(run,key_file):
        calls.append(1)
        if len(calls)==1:
            token=hold(s,[1]);execution(run,token,[1])
            return dict(status='blocked_backend',error='ECONNRESET')
        assert s.db.execute('SELECT status FROM sources WHERE id=1').fetchone()[0]=='untouched'
        return dict(status='completed',error=None)
    def recover(*args,**kwargs):recoveries.append(1);return dict(status='recovered')
    result=supervise(run,run/'dummy',engine,lambda _:protocol,recover=recover)
    assert result['status']=='completed' and len(calls)==2 and len(recoveries)==1


def test_supervisor_does_not_loop_forever_when_other_job_cleared_gate(state):
    run,s,protocol=state;calls=[]
    def engine(*args,**kwargs):calls.append(1);return dict(status='blocked_backend',error='ECONNRESET')
    result=supervise(run,run/'dummy',engine,lambda _:protocol,recover=lambda *a,**k:dict(status='not_stopped'))
    assert result['status']=='blocked_backend' and len(calls)==4
    assert s.get('transport_recovery_epochs')==3


def test_auth_failure_never_calls_transport_recovery(state):
    run,s,protocol=state
    with s.db:s.db.execute("UPDATE sources SET status='held',scope='backend_stop',error='Backend failure: HTTP 401' WHERE id=1")
    def forbidden(*args,**kwargs):raise AssertionError('Must not recover authentication')
    result=supervise(run,run/'dummy',lambda *a,**k:dict(status='blocked_backend',error='HTTP 401'),lambda _:protocol,recover=forbidden)
    assert result['status']=='blocked_backend'
