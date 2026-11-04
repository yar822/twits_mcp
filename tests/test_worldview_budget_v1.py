import json
from pathlib import Path
import subprocess
import pytest
from llm_backend import execution as original
from research.llm_benchmarks import worldview_budget_execution_v1 as ex
from research.llm_benchmarks import worldview_budget_zcode_v1 as adapter


def config(cap):
    return ex.ExecutionConfig(backend='zcode_cli',model='GLM-5.3',provider_slug='zcode-cli',
        provider_response_name='Z.ai via ZCode CLI',reasoning_effort='max',max_output_tokens=cap)


def test_effective_body_uses_explicit_larger_cap_shared_default_unchanged():
    messages=[{'role':'system','content':'stable'},{'role':'user','content':'task'}]
    body=ex.build_body(config(65536),messages)
    assert body['max_tokens']==65536 and body['reasoning_effort']=='max'
    ordinary=original.ExecutionConfig(backend='zcode_cli',model='GLM-5.3',provider_slug='zcode-cli',provider_response_name='Z.ai via ZCode CLI')
    assert original.build_body(ordinary,messages)['max_tokens']==32768
    with pytest.raises(ValueError):config(128001)


def test_cli_guard_receives_actual_cap_and_existing_guard(monkeypatch,tmp_path):
    def run(command,**kwargs):
        spec=json.loads(Path(kwargs['env']['TWITS_ZCODE_SPEC']).read_text())
        assert spec['maxOutputTokens']==65536 and spec['effort']=='max'
        assert 'llm_backend' in command[2] and Path(command[2]).is_file()
        events=[{'type':'content_block_delta','delta':{'type':'text_delta','text':'{"ok":true}'}},
                {'type':'message_delta','delta':{'stop_reason':'end_turn'}}]
        Path(spec['responseFile']).write_text(''.join('data: '+json.dumps(e)+'\n\n' for e in events))
        Path(spec['audit']).write_text(json.dumps({'event':'model_request'})+'\n'+json.dumps({'event':'model_response','status':200})+'\n')
        return subprocess.CompletedProcess(command,0,stdout=b'',stderr=b'')
    monkeypatch.setattr(adapter.subprocess,'run',run)
    monkeypatch.setattr(adapter,'api_key_rate_directory',lambda *args:tmp_path/'shared-controller')
    key=tmp_path/'key';key.write_text('synthetic-key-012345678901234567890')
    body=ex.build_body(config(65536),[{'role':'system','content':'stable'},{'role':'user','content':'task'}])
    result=adapter.ZCodeCLI()((body,ex.Provider('zcode-cli','Z.ai via ZCode CLI'),key,tmp_path/'attempt.json',10,0,{}))
    assert result['raw']=={'ok':True}
    assert result['connection_attempts']==1


def test_executor_records_effective_budget_without_network(tmp_path):
    def fake(job):
        assert job[0]['max_tokens']==65536
        return {'raw':{'ok':True},'http_status':200}
    result=ex.execute(config(65536),[{'role':'system','content':'stable'},{'role':'user','content':'task'}],
        root=tmp_path,provenance={'intent':'explicit output-budget recovery'},transport=fake)
    assert result.record['request']['config']['max_output_tokens']==65536
    assert result.record['request']['body']['max_tokens']==65536
