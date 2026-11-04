import json
from types import SimpleNamespace

import pytest

from twits_mcp.claude_adapter import ClaudeCLI, subscription_environment, standalone_cli
from twits_mcp import worldview_harness as h


class FakeController:
    instances=[]
    def __init__(self,*args,**kwargs):
        self.actions=[]
        self.instances.append(self)
    def acquire(self):
        self.actions.append('acquire')
        return {'startedMs':1,'intervalMs':10000}
    def success(self,slot):self.actions.append('success')
    def limited(self,seconds=0):self.actions.append(('limited',seconds))
    def transport(self,code):
        self.actions.append(('transport',code))
        return False
    def fatal(self,status,code):self.actions.append(('fatal',status,code))


@pytest.fixture(autouse=True)
def local_rate_controller(monkeypatch):
    FakeController.instances=[]
    monkeypatch.setattr('twits_mcp.claude_adapter.CLIRateController',FakeController)


def test_default_executable_ignores_stale_path(tmp_path,monkeypatch):
    from pathlib import Path
    import os
    monkeypatch.setattr(Path,'home',classmethod(lambda cls:tmp_path))
    monkeypatch.setenv('PATH','old-cline-directory')
    with pytest.raises(ValueError,match='standalone'):
        standalone_cli()
    executable=tmp_path/'.local/bin'/('claude.exe' if os.name=='nt' else 'claude')
    executable.parent.mkdir(parents=True)
    executable.touch()
    assert standalone_cli()==str(executable)


def test_removes_keys_and_injection(monkeypatch):
    for name in ('ANTHROPIC_API_KEY','ANTHROPIC_AUTH_TOKEN','ANTHROPIC_BASE_URL',
                 'CLAUDE_CODE_OAUTH_TOKEN','NODE_OPTIONS','CLAUDE_CODE_USE_VERTEX'):
        monkeypatch.setenv(name,'secret')
        assert name not in subscription_environment()


@pytest.mark.parametrize('model',['claude-sonnet-4-6','claude-haiku-5-5','claude-sonnet-5-5'])
@pytest.mark.parametrize('layout',['legacy','fixed_system_v1'])
def test_transport_subscription_only(tmp_path,monkeypatch,model,layout):
    account=tmp_path/'account.json'
    account.write_text(json.dumps({'oauthAccount':{'hasExtraUsageEnabled':False}}))
    calls=[]
    def fake(command,**kwargs):
        calls.append((command,kwargs))
        if 'auth' in command:
            return SimpleNamespace(returncode=0,stdout=json.dumps(dict(loggedIn=True,
                authMethod='claude.ai',apiProvider='firstParty',subscriptionType='pro')))
        assert '--fallback-model' not in command
        assert kwargs['input']=='unchanged frozen prompt'
        if layout!='legacy':
            from pathlib import Path
            assert Path(command[command.index('--system-prompt-file')+1]).read_text(encoding='utf8')=='Full fixed instructions and worldview'
        assert kwargs['env']['CLAUDE_CODE_MAX_RETRIES']=='0'
        return SimpleNamespace(returncode=0,stdout=json.dumps(dict(result='{"r":[]}',
            is_error=False,stop_reason='end_turn',num_turns=1,
            modelUsage={model:{}},usage={'input_tokens':10,'output_tokens':5})))
    monkeypatch.setattr('twits_mcp.claude_adapter.subprocess.run',fake)
    body={'model':model,'prompt':'unchanged frozen prompt'}
    if layout!='legacy':body={'model':model,'messages':[
        {'role':'system','content':'Full fixed instructions and worldview'},
        {'role':'user','content':'unchanged frozen prompt'}]}
    result=ClaudeCLI('fake.exe',str(account))((body,h.claude_policy().providers[0],None,
        tmp_path/'request.json',60,0,{'prompt_layout':layout}))
    assert result['raw']=={'r':[]}
    assert not result['fatal_backend']
    assert result['usage']['cost_basis']=='subscription_quota_unreported'
    assert len(calls)==2  # auth status + one inference invocation
    assert FakeController.instances[0].actions==['acquire','success']


@pytest.mark.parametrize('enabled',[True,None])
def test_extra_usage_fails_closed(tmp_path,monkeypatch,enabled):
    account=tmp_path/'account.json'
    account.write_text(json.dumps({'oauthAccount':{'hasExtraUsageEnabled':enabled}}))
    monkeypatch.setattr('twits_mcp.claude_adapter.subprocess.run',lambda *a,**k:pytest.fail('Must not send'))
    result=ClaudeCLI('fake',str(account))(({'model':'claude-sonnet-4-6','prompt':'x'},
        h.claude_policy().providers[0],None,tmp_path/'request.json',60,0,{}))
    assert result['fatal_backend'] and result['raw'] is None


def test_policy_and_dispatcher(tmp_path):
    policy=h.claude_policy()
    assert h.policy_from_json(h.policy_json(policy))==policy
    dispatch=h.Dispatcher(tmp_path,{},policy,None)
    assert isinstance(dispatch.transport,ClaudeCLI)
    with pytest.raises(ValueError):
        from dataclasses import replace
        replace(policy,workers=9)
    assert replace(policy,workers=4).workers==4
    assert policy.workers==8


def test_auth_failure_never_attempts_inference(tmp_path,monkeypatch):
    account=tmp_path/'account.json'
    account.write_text(json.dumps({'oauthAccount':{'hasExtraUsageEnabled':False}}))
    calls=[]
    def fake(command,**kwargs):
        calls.append(command)
        assert 'auth' in command
        return SimpleNamespace(returncode=1,stdout='{"loggedIn":false}')
    monkeypatch.setattr('twits_mcp.claude_adapter.subprocess.run',fake)
    result=ClaudeCLI('fake',str(account))(({'model':'claude-sonnet-4-6','prompt':'x'},
        h.claude_policy().providers[0],None,tmp_path/'request.json',60,0,{}))
    assert result['fatal_backend'] and result['raw'] is None and len(calls)==1


@pytest.mark.parametrize('quota',[False,True])
def test_claude_rate_limit_vs_subscription_quota(tmp_path,monkeypatch,quota):
    account=tmp_path/'account.json'
    account.write_text(json.dumps({'oauthAccount':{'hasExtraUsageEnabled':False}}))
    def fake(command,**kwargs):
        if 'auth' in command:
            return SimpleNamespace(returncode=0,stdout=json.dumps(dict(loggedIn=True,
                authMethod='claude.ai',apiProvider='firstParty',subscriptionType='pro')))
        return SimpleNamespace(returncode=1,stdout=json.dumps(dict(is_error=True,
            api_error_status=429, num_turns=1, retry_after_seconds=42,
            result="You've hit your weekly usage limit" if quota else 'Temporary rate_limit_error')))
    monkeypatch.setattr('twits_mcp.claude_adapter.subprocess.run',fake)
    result=ClaudeCLI('fake',str(account))(({'model':'claude-sonnet-5-5','prompt':'x'},
        h.claude_policy().providers[0],None,tmp_path/'request.json',60,0,{}))
    assert result['retryable'] is not quota
    assert result['fatal_backend'] is quota
    assert result['inference_attempts']==1
    assert result['raw'] is None
    actions=FakeController.instances[0].actions
    assert ('fatal',429,'quota') in actions if quota else ('limited',42) in actions


@pytest.mark.parametrize('mode',['reset','timeout','exhausted','auth_timeout'])
def test_connection_recovery_is_bounded_without_inline_relaunch(tmp_path,monkeypatch,mode):
    import subprocess
    account=tmp_path/'account.json'
    account.write_text(json.dumps({'oauthAccount':{'hasExtraUsageEnabled':False}}))
    calls=[]
    if mode=='exhausted':
        def exhausted(self,code):self.actions.append(('transport',code));return True
        monkeypatch.setattr(FakeController,'transport',exhausted)
    def fake(command,**kwargs):
        calls.append(command)
        if 'auth' in command:
            if mode=='auth_timeout':raise subprocess.TimeoutExpired(command,30)
            return SimpleNamespace(returncode=0,stdout=json.dumps(dict(loggedIn=True,
                authMethod='claude.ai',apiProvider='firstParty',subscriptionType='pro')))
        if mode=='timeout':raise subprocess.TimeoutExpired(command,600)
        return SimpleNamespace(returncode=1,stdout=json.dumps(dict(is_error=True,
            stop_reason='stop_sequence',num_turns=1,result='API Error: Connection dropped (ECONNRESET)')))
    monkeypatch.setattr('twits_mcp.claude_adapter.subprocess.run',fake)
    result=ClaudeCLI('fake',str(account))(({'model':'claude-sonnet-5-5','prompt':'Frozen request'},
        h.claude_policy('claude-sonnet-5-5').providers[0],None,tmp_path/'request.json',600,0,{}))
    assert result['retryable']==(mode in ('reset','timeout'))
    assert result['fatal_backend']==(mode in ('exhausted','auth_timeout'))
    assert len([c for c in calls if 'auth' not in c])==(0 if mode=='auth_timeout' else 1)
    actions=FakeController.instances[0].actions
    if mode!='auth_timeout':
        assert ('transport','ETIMEDOUT' if mode=='timeout' else 'ECONNRESET') in actions
    if mode in ('reset','timeout'):assert not any(a[0]=='fatal' for a in actions if isinstance(a,tuple))
