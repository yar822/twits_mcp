"""Sol Medium flags, frozen identity and durable execution, with fake native delivery."""
import json
from types import SimpleNamespace
import pytest
from llm_backend import construction_execution_v1 as execution
from llm_backend.adapters import codex_construction_v1 as adapter


class Scheduler:
    def __init__(self):self.calls=[]
    def call(self, method, *args):
        self.calls.append((method,args))
        return dict(status='started',relay=dict(release='fixture-relay'))


@pytest.mark.parametrize('completed',[True,False])
def test_sol_medium_has_explicit_flags_and_never_replays_unknown(tmp_path,monkeypatch,completed):
    monkeypatch.setattr(adapter,'verify',lambda binding:None)
    calls=[];scheduler=Scheduler()
    def native(argv,**kwargs):
        calls.append(argv)
        if argv[-2:]==['login','status']:
            return SimpleNamespace(returncode=0,stdout='Logged in using ChatGPT',stderr='')
        assert '--model' in argv and 'gpt-6.1-sol' in argv
        assert 'model_reasoning_effort="medium"' in argv
        assert 'model_reasoning_effort="low"' not in argv
        events=[dict(type='item.completed',item=dict(type='agent_message',text='{"fixture":true}')),
                dict(type='turn.completed',usage={})] if completed else []
        return SimpleNamespace(returncode=0 if completed else 1,stdout='\n'.join(map(json.dumps,events)),stderr='')
    transport=adapter.CodexConstruction(dict(model='gpt-6.1-sol',cli_executable='disabled-cli'),scheduler,'fixture-lease',native)
    config=execution.ExecutionConfig(backend='codex_cli',model='gpt-6.1-sol',reasoning_effort='medium',
        provider_slug='codex-cli',provider_response_name='OpenAI ChatGPT subscription')
    messages=[dict(role='system',content='Use supplied evidence only.'),dict(role='user',content='Fixture construction request.')]
    kwargs=dict(root=tmp_path,provenance=dict(stage='construct'),transport=transport,rate_controller_directory=tmp_path)
    if completed:
        result=execution.execute(config,messages,**kwargs)
        assert result.record['attempt']['reasoning']=='medium'
        assert execution.execute(config,messages,**kwargs).reused
    else:
        with pytest.raises(execution.ExecutionFailure):execution.execute(config,messages,**kwargs)
        with pytest.raises(execution.ExecutionFailure):execution.execute(config,messages,**kwargs)
    assert len(calls)==2
    assert any(method=='release' for method,args in scheduler.calls)


def test_sol_cannot_silently_use_low_or_terra():
    for model,effort in [('gpt-6.1-sol','low'),('gpt-6.1-terra','medium')]:
        with pytest.raises(ValueError):
            execution.ExecutionConfig(backend='codex_cli',model=model,reasoning_effort=effort,
                provider_slug='codex-cli',provider_response_name='OpenAI ChatGPT subscription')
