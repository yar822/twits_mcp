"""Lifecycle integration with fake processes/RPC; never starts MCP or Relay."""
import ast
from contextlib import contextmanager
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from types import SimpleNamespace
from unittest.mock import Mock
import pytest

from llm_backend.relay.mcp_lifecycle import RelayProcess,owner_lock

ROOT=Path(__file__).resolve().parents[1]

class Child:
    def __init__(self,stuck=False):
        self.pid=424242;self.stdin=io.BytesIO();self.returncode=None;self.stuck=stuck
        self.waits=[];self.terminated=False;self.killed=False
    def poll(self):return self.returncode
    def wait(self,timeout):
        self.waits.append(timeout)
        if self.stuck and not self.terminated:raise subprocess.TimeoutExpired('owned child',timeout)
        self.returncode=0;return 0
    def terminate(self):self.terminated=True;self.returncode=-15
    def kill(self):self.killed=True;self.returncode=-9

@pytest.fixture
def installed(tmp_path):
    root=tmp_path/'project';(root/'config').mkdir(parents=True)
    release=root/'llm_backend/relay/releases/relay-1.3.0'
    shutil.copytree(ROOT/'llm_backend/relay/releases/relay-1.3.0',release)
    for name in ('relay_policy.json','relay_provider_policies.json'):
        shutil.copyfile(ROOT/'config'/name,root/'config'/name)
    config=dict(active_release='relay-1.3.0',release_manifest='llm_backend/relay/releases/relay-1.3.0/manifest.json',
        manifest_sha256=hashlib.sha256((release/'manifest.json').read_bytes()).hexdigest(),
        policy='config/relay_policy.json',provider_policies='config/relay_provider_policies.json',runtime='llm_backend/runtime/relay')
    (root/'config/relay.json').write_text(json.dumps(config))
    return root

def fake(root,**options):
    child=Child(options.pop('stuck',False));state={'spawned':False,'calls':[]};clock=[0.]
    def popen(command,**kwargs):
        state.update(spawned=True,command=command,kwargs=kwargs)
        return child
    def control(action):
        state['calls'].append(action)
        if not state['spawned']:raise FileNotFoundError()
        status=dict(contract='relay-rpc-v1',release='relay-1.3.0',status='running',pid=child.pid,instance='child-instance',
            policy_sha256=hashlib.sha256((root/'config/relay_policy.json').read_bytes()).hexdigest(),
            provider_policy_sha256=hashlib.sha256((root/'config/relay_provider_policies.json').read_bytes()).hexdigest(),
            mcp_parent_pid=os.getpid(),mcp_parent_instance=state['command'][state['command'].index('--mcp-parent-instance')+1])
        if options.get('mismatch'):status['provider_policy_sha256']='wrong'
        return status
    manager=RelayProcess(root,shutdown_grace_seconds=2,popen=popen,control=control,monitor=False,
        clock=lambda:clock[0],sleep=lambda seconds:clock.__setitem__(0,clock[0]+seconds))
    return manager,child,state

def test_host_owns_one_hidden_child_and_keeps_parent_pipe_open(installed,capsys):
    manager,child,state=fake(installed)
    with manager:
        assert not child.stdin.closed
        assert state['kwargs']['stdin']==subprocess.PIPE
        assert state['kwargs']['creationflags']==getattr(subprocess,'CREATE_NO_WINDOW',0)
        assert state['command'][state['command'].index('--mcp-parent-pid')+1]==str(os.getpid())
    assert child.stdin.closed and not child.terminated
    assert state['calls']==['status','status','status','shutdown']
    assert capsys.readouterr().out==''

def test_cleanup_even_if_mcp_raises(installed):
    manager,child,state=fake(installed)
    with pytest.raises(ValueError):
        with manager:raise ValueError('MCP test exception')
    assert 'shutdown'in state['calls'] and child.stdin.closed


def test_startup_message_uses_ready_release_and_backend_profiles(installed,capsys):
    manager,child,state=fake(installed)
    original=manager._injected_control
    def control(action):
        result=original(action)
        result['provider_policies']={'claude_cli':{},'zcode_cli':{}}
        return result
    manager._injected_control=control
    other=installed/'llm_backend/relay/releases/relay-1.4.0'
    other.mkdir()
    (other/'manifest.json').write_text(json.dumps({'release':'relay-1.4.0','files':{}}))
    with manager:pass
    captured=capsys.readouterr()
    assert captured.out==''
    assert 'Relay running: relay-1.3.0 (PID 424242)' in captured.err
    assert 'configured backends: claude_cli, zcode_cli' in captured.err
    assert 'other installed releases' not in captured.err
    assert 'relay-1.4.0' not in captured.err

def test_grace_timeout_only_terminates_the_owned_child(installed):
    manager,child,state=fake(installed,stuck=True)
    with manager:pass
    assert child.terminated and child.waits[0]==7
    audit=(manager.runtime/'mcp_lifecycle.jsonl').read_text()
    assert 'unknown_preserve_existing_leases'in audit

def test_wrong_ready_identity_aborts_own_child_and_releases_lock(installed):
    manager,child,state=fake(installed,mismatch=True)
    with pytest.raises(RuntimeError,match='owner/release/configuration'):
        with manager:pytest.fail('must fail before MCP serves')
    assert child.terminated
    with owner_lock(manager.runtime/'mcp_owner.lock'):pass

def test_preexisting_standalone_is_not_adopted_or_stopped(installed):
    popen=Mock()
    manager=RelayProcess(installed,popen=popen,control=lambda action:dict(pid=111,status='running'),monitor=False)
    with pytest.raises(RuntimeError,match='outside this MCP'):
        with manager:pass
    popen.assert_not_called()

def test_startup_timeout_is_bounded_and_cleans_child(installed):
    clock=[0.];child=Child()
    def missing(action):raise FileNotFoundError()
    manager=RelayProcess(installed,popen=lambda *a,**kw:child,control=missing,startup_timeout=1,monitor=False,
        clock=lambda:clock[0],sleep=lambda seconds:clock.__setitem__(0,clock[0]+seconds))
    with pytest.raises(TimeoutError):
        with manager:pass
    assert child.terminated and clock[0]<2

def test_second_host_cannot_take_lifecycle_lock(installed):
    manager,child,state=fake(installed)
    second,other,_=fake(installed)
    with manager:
        with pytest.raises(RuntimeError,match='Another MCP'):
            with second:pass
    assert not other.terminated

def test_unexpected_child_exit_requests_mcp_shutdown(installed):
    manager,child,state=fake(installed);callback=Mock();manager.on_child_exit=callback
    with manager:
        child.returncode=17;manager._watch()
    callback.assert_called_once_with()

def test_manifest_corruption_fails_before_any_process(installed):
    manager,child,state=fake(installed)
    (installed/'llm_backend/relay/releases/relay-1.3.0/server.cjs').write_text('corrupt')
    with pytest.raises(ValueError,match='file hash mismatch'):
        with manager:pass
    assert not state['spawned']

def test_standalone_start_directs_operator_to_mcp(installed,monkeypatch):
    from llm_backend.relay import __main__ as cli
    popen=Mock();monkeypatch.setattr(cli,'ROOT',installed)
    monkeypatch.setattr(cli.subprocess,'Popen',popen)
    monkeypatch.setattr(sys,'argv',['relay','start'])
    with pytest.raises(RuntimeError,match='owned by MCP'):cli.main()
    popen.assert_not_called()

def test_prior_mcp_child_is_allowed_to_finish_its_shutdown(installed):
    manager,child,state=fake(installed)
    original=manager._injected_control;calls=[0]
    def control(action):
        if not state['spawned']:
            calls[0]+=1
            if calls[0]==1:return dict(pid=111,mcp_parent_pid=123,shutdown_grace_ms=200,status='draining')
        return original(action)
    manager._injected_control=control;manager.is_alive=lambda pid:False
    with manager:pass
    assert state['spawned']

def test_mcp_help_does_not_start_relay(monkeypatch):
    import argparse
    tree=ast.parse((ROOT/'src/twits_mcp/server.py').read_text(encoding='utf-8-sig'))
    main=next(node for node in tree.body if isinstance(node,ast.FunctionDef)and node.name=='main')
    lifecycle=Mock()
    ns=dict(argparse=argparse,settings=SimpleNamespace(host='127.0.0.1',port=8020),RelayProcess=lifecycle)
    exec(compile(ast.Module(body=[main],type_ignores=[]),'server.main','exec'),ns)
    monkeypatch.setattr(sys,'argv',['twits-mcp','--help'])
    with pytest.raises(SystemExit)as result:ns['main']()
    assert result.value.code==0;lifecycle.assert_not_called()

def test_real_parent_exit_closes_child_pipe_without_a_server(tmp_path):
    # Finite OS pipe drill, not a Relay/MCP service or listening socket.
    from llm_backend.rate_limit import NODE
    output=tmp_path/'parent_loss.json'
    module=ROOT/'llm_backend/relay/releases/relay-1.3.0/mcp_lifecycle.cjs'
    node="const fs=require('node:fs');const {lifecycle}=require(process.argv[1]);const events=[];const c=lifecycle({graceMs:100,inspect:()=>[],audit:x=>events.push(x),close:()=>{fs.writeFileSync(process.argv[2],JSON.stringify(events));process.exit(0);}});c.bind(process.stdin);setTimeout(()=>process.exit(2),5000);"
    parent="import os,subprocess,sys;subprocess.Popen(sys.argv[1:],stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,close_fds=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0));os._exit(0)"
    result=subprocess.run([sys.executable,'-c',parent,NODE,'-e',node,str(module),str(output)],capture_output=True,timeout=10)
    assert result.returncode==0
    deadline=time.monotonic()+7
    while not output.exists()and time.monotonic()<deadline:time.sleep(.05)
    assert output.exists(),'Finite child did not observe OS pipe closure'
    events=json.loads(output.read_text())
    assert events[0]['reason']=='mcp_parent_pipe_closed' and events[-1]['forced']is False

@pytest.mark.parametrize('transport',['stdio','streamable-http'])
@pytest.mark.parametrize('error',[None,ValueError('MCP transport failure')])
def test_actual_mcp_main_wraps_both_transports_once_without_session_hooks(tmp_path,monkeypatch,transport,error):
    import argparse
    tree=ast.parse((ROOT/'src/twits_mcp/server.py').read_text(encoding='utf-8-sig'))
    main=next(node for node in tree.body if isinstance(node,ast.FunctionDef)and node.name=='main')
    events=[]
    @contextmanager
    def lifecycle(root,grace):
        assert root==tmp_path and grace==30;events.append('relay_start')
        try:yield
        finally:events.append('relay_stop')
    def serve(*args):
        events.append('mcp_serve')
        if error:raise error
    ns=dict(argparse=argparse,settings=SimpleNamespace(project_root=tmp_path,host='127.0.0.1',port=8020),
        RelayProcess=lifecycle,mcp=SimpleNamespace(run=serve,settings=SimpleNamespace()),run_http=serve)
    exec(compile(ast.Module(body=[main],type_ignores=[]),str(ROOT/'src/twits_mcp/server.py'),'exec'),ns)
    monkeypatch.setattr(sys,'argv',['twits-mcp',transport])
    if error:
        with pytest.raises(ValueError):ns['main']()
    else:ns['main']()
    assert events==['relay_start','mcp_serve','relay_stop']
