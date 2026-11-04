import json
from pathlib import Path
from types import SimpleNamespace
import socket
import pytest
from llm_backend.adapters.python_api_relay_v1 import PythonAPI,wire_body

class Relay:
    def __init__(self,deny=False):self.calls=[];self.deny=deny
    def call(self,operation,*args):
        self.calls.append((operation,args))
        return dict(status='denied' if self.deny else 'started',relay={'contract':'relay-rpc-v1'})

class Response:
    def __init__(self,status=200,text='',read_error=False):self.status=status;self.data=text.encode();self.read_error=read_error
    def getheader(self,name):return '2' if name=='Retry-After' else None
    def isclosed(self):return False
    def read1(self,n):
        if self.data:r=self.data;self.data=b'';return r
        if self.read_error:raise ConnectionResetError('after partial stream')
        return b''

class Connection:
    def __init__(self,response=None,connect_error=None,send_error=None):
        self.response=response;self.connect_error=connect_error;self.send_error=send_error;self.requests=[]
        self.sock=SimpleNamespace(settimeout=lambda t:None)
    def connect(self):
        if self.connect_error:raise self.connect_error
    def request(self,*args,**kwargs):
        self.requests.append((args,kwargs))
        if self.send_error:raise self.send_error
    def getresponse(self):return self.response
    def close(self):pass

BODY=dict(model='GLM-5.3',messages=[dict(role='system',content='stable prefix'),dict(role='user',content='news')],
    max_tokens=32768,thinking={'type':'enabled'},reasoning_effort='low')

def stream():
    return '\n'.join('data: '+json.dumps(x) for x in [
      dict(type='message_start',message=dict(usage=dict(input_tokens=8,cache_read_input_tokens=5))),
      dict(type='content_block_delta',delta=dict(type='text_delta',text='{"answer":1}')),
      dict(type='message_delta',delta=dict(stop_reason='end_turn'),usage=dict(output_tokens=4))])+'\n'

def send(tmp_path,conn,relay=None):
    key=tmp_path/'key';key.write_text('fake-test-key-not-a-real-secret-123456')
    output=tmp_path/'request.json';relay=relay or Relay()
    api=PythonAPI('lease',{},scheduler=relay,connection_factory=lambda *a,**kw:conn)
    result=api((BODY,SimpleNamespace(slug='zcode-cli'),key,output,10,0,{}))
    assert 'fake-test-key' not in output.read_text()
    return result,relay,output

def test_wire_matches_current_guard_contract():
    w=wire_body(BODY)
    assert w['system']==[dict(type='text',text='stable prefix',cache_control={'type':'ephemeral'})]
    assert w['messages']==[dict(role='user',content=[dict(type='text',text='news')])]
    assert w['thinking']=={'type':'enabled'} and w['output_config']=={'effort':'low'}
    assert w['max_tokens']==32768 and w['stream'] and w['model']=='GLM-5.3'
    assert 'tools' not in w and 'tool_choice' not in w

def test_complete_stream_receipt_usage_and_release(tmp_path):
    conn=Connection(Response(text=stream()));r,relay,path=send(tmp_path,conn)
    assert r['raw']=={'answer':1} and r['http_status']==200 and not r['timed_out']
    assert r['usage']['cached_input_tokens']==5
    assert [c[0] for c in relay.calls]==['begin','heartbeat','release']
    assert relay.calls[-1][1][1]['kind']=='http_complete'
    assert json.loads(conn.requests[0][1]['body'])==wire_body(BODY)
    assert (path.with_suffix('')/'response.sse').read_text()==stream()

@pytest.mark.parametrize('error,code',[(TimeoutError(),'ETIMEDOUT'),(socket.gaierror(),'ENOTFOUND'),(ConnectionRefusedError(),'ECONNREFUSED')])
def test_connect_failures_proven_unsent_one_attempt(tmp_path,error,code):
    conn=Connection(connect_error=error);r,relay,_=send(tmp_path,conn)
    assert r['delivery_status']=='not_sent' and r['transport_error_code']==code and not conn.requests
    assert r['connection_attempts']==1 and relay.calls[-1][1][1]['kind']=='not_sent'
    assert r['transport_failures'][0]['safePreSend'] is True

def test_send_reset_unknown_no_retry(tmp_path):
    r,relay,_=send(tmp_path,Connection(send_error=ConnectionResetError()))
    assert r['delivery_status']=='unknown' and not r['retryable']
    assert relay.calls[-1][1][1]['kind']=='uncertain_delivery'

def test_partial_stream_with_stop_reason_still_not_complete(tmp_path):
    r,relay,_=send(tmp_path,Connection(Response(text=stream(),read_error=True)))
    assert r['raw'] is None and r['timed_out']
    assert r['delivery_status']=='unknown' and relay.calls[-1][1][1]['kind']=='uncertain_delivery'

@pytest.mark.parametrize('status,code,kind',[(429,'1302','rate_limited'),(429,'quota','protected_stop'),(401,'auth','protected_stop'),(500,'server','server_cooldown')])
def test_http_outcomes_use_same_relay_policy(tmp_path,status,code,kind):
    r,relay,_=send(tmp_path,Connection(Response(status,json.dumps({'error':{'code':code}}))))
    assert r['http_status']==status and r['code']==code and r['retry_after_seconds']==2
    assert relay.calls[-1][1][1]['kind']==kind

def test_admission_denied_sends_nothing(tmp_path):
    conn=Connection();r,relay,_=send(tmp_path,conn,Relay(deny=True))
    assert r['admission_denied'] and r['inference_requests']==0 and not conn.requests
    assert [c[0] for c in relay.calls]==['begin']


def test_default_http_module_factory_is_not_shadowed(tmp_path,monkeypatch):
    import llm_backend.adapters.python_api_relay_v1 as adapter
    conn=Connection(Response(text=stream()))
    monkeypatch.setattr(adapter.http.client,'HTTPSConnection',lambda *args,**kwargs:conn)
    key=tmp_path/'key';key.write_text('fake-test-key-not-a-real-secret-123456')
    api=PythonAPI('lease',{},scheduler=Relay()) # No injected connection_factory.
    r=api((BODY,SimpleNamespace(slug='zcode-cli'),key,tmp_path/'default.json',10,0,{}))
    assert r['http_status']==200 and r['raw']=={'answer':1}
    assert len(conn.requests)==1
