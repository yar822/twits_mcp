import copy
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from llm_backend.adapters.openrouter_relay_v1 import OpenRouter
from llm_backend.relay_backend_v2 import freeze,execution_kwargs
from llm_backend.execution import ExecutionConfig,build_body
from tests.test_python_api_relay_v1 import Relay,Response,Connection

ROOT=Path(__file__).resolve().parents[1]
PROFILE=json.loads((ROOT/'config/openrouter_relay_v1.json').read_bytes())
CONFIG=dict(backend='openrouter',model=PROFILE['model'],provider_slug=PROFILE['provider_slug'],
    provider_response_name=PROFILE['provider_response_name'],reasoning='low',max_output_tokens=32768)
BINDING=freeze(CONFIG,openrouter_policy=PROFILE)
EXECUTION=ExecutionConfig(backend='openrouter',model=PROFILE['model'],provider_slug=PROFILE['provider_slug'],
    provider_response_name=PROFILE['provider_response_name'],**execution_kwargs(BINDING))
BODY=build_body(EXECUTION,[dict(role='system',content='Frozen instructions'),dict(role='user',content='Original evidence')])

def reply(text='{"answer":1}',provider='InferenceNet',finish='stop'):
    return dict(model=PROFILE['model'],provider=provider,choices=[dict(finish_reason=finish,message={'content':text})],
        usage=dict(prompt_tokens=10,completion_tokens=4,cost=.000003,prompt_tokens_details={'cached_tokens':2}))

def send(tmp_path,connection,relay=None,body=None):
    key=tmp_path/'key';key.write_text('fake-openrouter-secret-for-offline-tests-12345')
    relay=relay or Relay();output=tmp_path/'attempt.json'
    adapter=OpenRouter(BINDING,relay,'lease',connection_factory=lambda *a,**kw:connection)
    result=adapter((body or BODY,SimpleNamespace(slug=PROFILE['provider_slug']),key,output,10,0,{}))
    assert 'fake-openrouter-secret'not in output.read_text()
    return result,relay,output.with_suffix('')

def test_direct_python_wire_route_price_caps_and_release(tmp_path):
    connection=Connection(Response(text=json.dumps(reply())))
    result,relay,folder=send(tmp_path,connection)
    assert result['raw']=={'answer':1} and result['actual_transport']=='python-openrouter-relay/v1'
    assert result['usage']['cost']==.000003 and result['cache_metrics']['cache_read_tokens']==2
    assert [call[0]for call in relay.calls]==['begin','release']
    assert relay.calls[-1][1][1]['kind']=='http_complete'
    args,kwargs=connection.requests[0]
    assert args==('POST','/api/v1/chat/completions')
    wire=json.loads(kwargs['body']);assert wire['provider']['only']==['inference-net/fp8']
    assert wire['provider']['allow_fallbacks']is False and wire['reasoning']=={'enabled':False}
    assert (folder/'response_text.txt').read_text()=='{"answer":1}'

def test_complete_malformed_model_json_is_local_recovery_target(tmp_path):
    result,relay,folder=send(tmp_path,Connection(Response(text=json.dumps(reply('complete malformed {')))))
    assert result['completion_confirmed']and result['raw']is None
    assert json.loads((folder/'response_metadata.json').read_text())['stop_reason']=='end_turn'

@pytest.mark.parametrize('status,body,kind',[
    (429,{'error':{'code':429,'message':'rate limit'}},'rate_limited'),
    (401,{'error':{'code':401}},'protected_stop'),
    (402,{'error':{'code':402}},'protected_stop'),
    (403,{'error':{'message':'Moderation flagged input'}},'http_complete'),
    (503,{'error':{'code':503}},'server_cooldown'),
])
def test_backend_outcomes_and_retry_after(tmp_path,status,body,kind):
    result,relay,_=send(tmp_path,Connection(Response(status,json.dumps(body))))
    assert relay.calls[-1][1][1]['kind']==kind and result['retry_after_seconds']==2
    if status==403:assert result['request_rejected']and not result['fatal_backend']
    if status==429:assert result['code']=='1302'and result['retryable']

@pytest.mark.parametrize('phase',['connect','send','partial'])
def test_delivery_proof_not_generic_retry(tmp_path,phase):
    connection=Connection(connect_error=TimeoutError())if phase=='connect'else Connection(send_error=TimeoutError())if phase=='send'else Connection(Response(text='{"partial":',read_error=True))
    result,relay,folder=send(tmp_path,connection)
    assert result['delivery_status']==('not_sent'if phase=='connect'else'unknown')
    assert result['retryable']==(phase=='connect')
    assert relay.calls[-1][1][1]['kind']==('not_sent'if phase=='connect'else'uncertain_delivery')
    if phase=='partial':assert (folder/'response_body.bin').read_bytes()==b'{"partial":'

def test_provider_mismatch_refused_including_local_recovery_metadata(tmp_path):
    result,_,folder=send(tmp_path,Connection(Response(text=json.dumps(reply(provider='Unexpected upstream')))))
    assert result['routing_error']and result['raw']is None
    assert json.loads((folder/'response_metadata.json').read_text())['stop_reason']=='routing_mismatch'

def test_admission_denial_never_opens_provider_connection(tmp_path):
    connection=Connection();result,_,_=send(tmp_path,connection,Relay(deny=True))
    assert not connection.requests and result['admission_denied']and result['inference_requests']==0

def test_connection_close_response_does_not_lose_socket_handle(tmp_path):
    class ClosingConnection(Connection):
        def getresponse(self):
            response=self.response;self.sock=None;return response
    result,_,_=send(tmp_path,ClosingConnection(Response(text=json.dumps(reply()))))
    assert result['raw']=={'answer':1}and result['completion_confirmed']

@pytest.mark.parametrize('mutate',[lambda b:b['provider'].update(allow_fallbacks=True),lambda b:b['provider'].update(max_price={}),lambda b:b.update(model='unapproved-model')])
def test_modified_policy_rejected_before_lease_or_network(tmp_path,mutate):
    body=copy.deepcopy(BODY);mutate(body)
    with pytest.raises(ValueError,match='frozen routing'):send(tmp_path,Connection(),body=body)
