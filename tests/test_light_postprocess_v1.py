import json
from types import SimpleNamespace
import pytest
from llm_backend.files import save
from llm_backend.execution import ExecutionFailure
from worldview_judge import light_postprocess_v1 as job


def setup(root):
    (root/'system_prompt.txt').write_text('Stable frozen prefix',encoding='utf8')
    (root/'sources.jsonl').write_text(json.dumps({'source_id':'marketfeed:1','text':'Original source','timestamp':'local only'})+'\n',encoding='utf8')
    save(root/'reference_payload.json',{'topics':[{'name':'Rates'}]})
    save(root/'protocol.json',{'version':'test'})


def result(root, item, *, error=None, stop='end_turn'):
    folder=root/'execution/requests/request1'
    save(folder/'attempt/response_metadata.json',{'stop_reason':stop})
    (folder/'attempt/response_text.txt').write_text(json.dumps({'results':[item]}),encoding='utf8')
    record={'request_id':'request1','available_at_utc':'2026-10-28T00:00:00Z',
            'attempt':{'http_status':200,'error':error}}
    return SimpleNamespace(record=record)


def row(**changes):
    r={'source_id':1,'text':'Original source','topics':['Rates'],'reason':'Reported fact and mechanism',
       'direction':'positive','kind':'driver_information','strength':'medium'}
    r.update(changes);return r


def test_isolated_request_uses_stable_prefix_and_only_id_text(tmp_path,monkeypatch):
    setup(tmp_path);sent=[]
    def execute(config,messages,**kwargs):
        sent.append(messages)
        assert config.backend=='zcode_cli' and config.reasoning_effort=='low'
        assert messages[0]=={'role':'system','content':'Stable frozen prefix'}
        payload=json.loads(messages[1]['content'].split('\n\n')[-1])
        assert payload=={'sources':[{'source_id':1,'text':'Original source'}]}
        return result(tmp_path,row())
    monkeypatch.setattr(job,'execute',execute)
    assert job.correct_one(tmp_path,{},'marketfeed:1',1,'Missing text') is None
    assert len(sent)==1


def test_wrong_echo_is_persisted_for_next_round(tmp_path,monkeypatch):
    setup(tmp_path)
    monkeypatch.setattr(job,'execute',lambda *a,**kw:result(tmp_path,row(text='Other item')))
    assert job.correct_one(tmp_path,{},'marketfeed:1',1,'Missing text')=='Source text changed beyond whitespace'
    assert json.loads((tmp_path/'corrections/01/1.json').read_text())['valid']==[]


def test_auth_failure_stops_and_is_not_converted_to_retry(tmp_path,monkeypatch):
    setup(tmp_path)
    record={'request_id':'request1','attempt':{'http_status':401,'error':'Authentication failed'}}
    def fail(*a,**kw):raise ExecutionFailure('request1',record)
    monkeypatch.setattr(job,'execute',fail)
    with pytest.raises(ExecutionFailure):job.correct_one(tmp_path,{},'marketfeed:1',1,'Missing text')
    assert json.loads((tmp_path/'corrections/01/1.json').read_text())['blocked']


def test_incomplete_output_stops_not_semantic_retry(tmp_path,monkeypatch):
    setup(tmp_path)
    monkeypatch.setattr(job,'execute',lambda *a,**kw:result(tmp_path,row(),stop='max_tokens'))
    with pytest.raises(ValueError,match='uncertain delivery'):
        job.correct_one(tmp_path,{},'marketfeed:1',1,'Missing text')
