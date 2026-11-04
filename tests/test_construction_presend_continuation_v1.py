import pytest
from worldview_create.presend_continuation_v1 import prove_absent

def test_gate_absent_requires_complete_evidence():
    r={'status':'failed','attempt':{'raw':None,'http_status':None,'inference_requests':0,'connection_attempts':0}}
    a=[{'event':'guard_installed'}];s='Selected backend stopped; no further request sent'
    assert prove_absent(r,a,'',{},s)=='gate_blocked_before_dispatch'
    for response,metadata,audit in [('partial',{},a),('',{'stop_reason':'max_tokens'},a),('',{},a+[{'event':'model_request'}]),('',{},[])]:
        with pytest.raises(ValueError):prove_absent(r,audit,response,metadata,s)

def test_safe_transport_requires_every_attempt_and_no_response():
    r={'status':'failed','attempt':{'delivery_status':'not_sent'}}
    a=[{'event':'guard_installed'},{'event':'model_request'},{'event':'rate_slot'},{'event':'transport_error','safePreSend':True}]
    assert prove_absent(r,a,'',{},'')=='all_connection_attempts_proven_presend'
    a[-1]['safePreSend']=False
    with pytest.raises(ValueError):prove_absent(r,a,'',{},'')
