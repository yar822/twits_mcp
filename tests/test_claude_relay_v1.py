import hashlib
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace
import pytest

from llm_backend.adapters.claude_relay_v1 import ClaudeCLI
from llm_backend.relay_backend_v1 import freeze

class Relay:
    def __init__(self, deny=False):self.calls=[];self.deny=deny
    def call(self, operation, *args):
        self.calls.append((operation,args))
        return dict(status='denied' if self.deny else 'started',relay={'release':'relay-1.1.0','instance':'mock'})

@pytest.fixture
def fixture(tmp_path):
    cli=tmp_path/'claude.exe';cli.write_bytes(b'nonexecutable mock CLI')
    account=tmp_path/'account.json'
    account.write_text(json.dumps({'oauthAccount':dict(accountUuid='account',organizationUuid='org',hasExtraUsageEnabled=False)}))
    config=dict(backend='claude_cli',model='claude-sonnet-4-6',reasoning='low')
    binding=freeze(config,cli=cli,account_file=account)
    return binding,account

def send(tmp_path,fixture,reply=None,error=None,auth=None,deny=False):
    binding,account=fixture;relay=Relay(deny);commands=[]
    if reply is None:reply=dict(result='{"results":[]}',stop_reason='end_turn',num_turns=1,modelUsage={'claude-sonnet-4-6':{}},usage={'input_tokens':4,'output_tokens':3})
    def native(command,**kwargs):
        commands.append((command,kwargs))
        if command[1:]==['auth','status']:
            return SimpleNamespace(returncode=0,stdout=json.dumps(auth or dict(loggedIn=True,authMethod='claude.ai',apiProvider='firstParty',subscriptionType='pro')))
        if error:raise error
        return SimpleNamespace(returncode=0,stdout=reply if isinstance(reply,str) else json.dumps(reply))
    adapter=ClaudeCLI(binding,relay,'lease',run_cli=native,account_file=account)
    body=dict(model='claude-sonnet-4-6',reasoning_effort='low',max_tokens=32768,
              messages=[dict(role='system',content='stable system'),dict(role='user',content='original text')])
    output=tmp_path/'attempt.json'
    result=adapter((body,SimpleNamespace(slug='claude-cli'),None,output,10,0,{}))
    return result,relay,commands,output.with_suffix('')

def test_native_runtime_and_no_legacy_gate(tmp_path,fixture):
    result,relay,commands,folder=send(tmp_path,fixture)
    assert result['raw']=={'results':[]} and result['http_status']==200
    assert result['relay']['release']=='relay-1.1.0'
    assert [op for op,args in relay.calls]==['begin','release']
    assert relay.calls[-1][1][1]['kind']=='http_complete'
    assert commands[-1][0][0]==fixture[0]['cli_executable']
    assert commands[-1][1]['env']['CLAUDE_CODE_MAX_RETRIES']=='0'
    assert '--tools'in commands[-1][0] and '--no-session-persistence'in commands[-1][0]
    assert (folder/'response_metadata.json').exists()

def test_completed_malformed_content_preserved_for_local_recovery(tmp_path,fixture):
    reply=dict(result='malformed { complete output',stop_reason='end_turn',num_turns=1,modelUsage={'claude-sonnet-4-6':{}})
    result,relay,_,folder=send(tmp_path,fixture,reply=reply)
    assert result['http_status']==200 and result['raw']is None and result['completion_confirmed']
    assert (folder/'response_text.txt').read_text()==reply['result']
    assert relay.calls[-1][1][1]['kind']=='http_complete'

@pytest.mark.parametrize('error',[subprocess.TimeoutExpired('mock',1,output=b'partial'),ConnectionResetError()])
def test_post_launch_unknown_never_retried(tmp_path,fixture,error):
    result,relay,commands,_=send(tmp_path,fixture,error=error)
    assert result['delivery_status']=='unknown' and not result['retryable']
    assert len(commands)==2 and relay.calls[-1][1][1]['kind']=='uncertain_delivery'

def test_malformed_cli_envelope_held_and_original_saved(tmp_path,fixture):
    result,relay,_,folder=send(tmp_path,fixture,reply='partial native envelope')
    assert result['delivery_status']=='unknown'
    assert (folder/'cli_stdout.txt').read_text()=='partial native envelope'

def test_admission_denial_never_launches_model(tmp_path,fixture):
    result,relay,commands,_=send(tmp_path,fixture,deny=True)
    assert result['admission_denied'] and result['inference_requests']==0
    assert len(commands)==1

def test_authentication_stops_account_before_model(tmp_path,fixture):
    result,relay,commands,_=send(tmp_path,fixture,auth=dict(loggedIn=False))
    assert result['fatal_backend'] and result['delivery_status']=='not_sent'
    assert len(commands)==1 and relay.calls[-1][1][1]['kind']=='protected_stop'

@pytest.mark.parametrize('reply,kind',[
    (dict(is_error=True,api_error_status=429,result='temporarily busy',retry_after_seconds=2),'rate_limited'),
    (dict(is_error=True,result='Weekly usage limit reached'),'protected_stop'),
    (dict(is_error=True,api_error_status=401,result='not authenticated'),'protected_stop'),
    (dict(is_error=True,api_error_status=400,result='request rejected'),'http_complete'),
    (dict(is_error=True,api_error_status=503,result='unavailable',retry_after_seconds=30),'server_cooldown'),
    (dict(is_error=True,api_error_status=429,result='partial',usage={'output_tokens':3}),'uncertain_delivery'),
])
def test_failure_scope_and_cooldowns(tmp_path,fixture,reply,kind):
    result,relay,_,folder=send(tmp_path,fixture,reply=reply)
    assert relay.calls[-1][1][1]['kind']==kind
    if kind=='server_cooldown':assert relay.calls[-1][1][1]['retryAfterMs']==30000
    if kind=='rate_limited':
        assert result['retryable'] and result['code']=='1302'
        assert (folder/'response_text.txt').read_text()==''
        assert json.loads((folder/'cli_result.json').read_text())==reply

def test_changed_account_or_binary_fails_before_subprocess(tmp_path,fixture):
    binding,account=fixture
    Path(binding['cli_executable']).write_bytes(b'changed')
    result,relay,commands,_=send(tmp_path,fixture)
    assert not commands and result['inference_requests']==0
    assert relay.calls[-1][1][1]['kind']=='cancelled_before_send'

def test_extra_usage_enabled_rejected(tmp_path,fixture):
    binding,account=fixture
    value=json.loads(account.read_text());value['oauthAccount']['hasExtraUsageEnabled']=True
    account.write_text(json.dumps(value))
    with pytest.raises(ValueError,match='extra usage'):freeze(dict(backend='claude_cli',model='claude-sonnet-4-6',reasoning='low'),cli=binding['cli_executable'],account_file=account)
