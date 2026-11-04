from types import SimpleNamespace
import json
import pytest
from llm_backend.execution import ExecutionFailure
from llm_backend.files import save
from worldview_judge.light_failure_scope_v1 import classify,Held
from worldview_judge.light_retry_workflow_v2 import correct_remaining
from worldview_judge import light_postprocess_v2 as post


def test_content_rejection_is_request_scoped_despite_generic_fatal_flag():
    assert classify({'http_status':400,'code':'1301','fatal_backend':True},{})=='request_rejected'


@pytest.mark.parametrize('status',[401,403,429,500])
def test_account_or_unknown_backend_failure_stops(status):
    assert classify({'http_status':status,'fatal_backend':True},{})=='backend_stop'


def test_completed_bad_json_is_output_failure_not_backend_failure():
    assert classify({'http_status':200,'error':'Incomplete or invalid JSON output'},{'stop_reason':'end_turn'})=='completed_output'
    assert classify({'http_status':200},{'stop_reason':'max_tokens'})=='uncertain_delivery'


def test_rejected_seed_does_not_release_followers_or_repeat_it():
    calls=[];rounds=[]
    def one(sid,number,error):
        calls.append((sid,number))
        if sid==1:return Held('Provider rejected')
        if sid==2:return None
        return 'still invalid'if number==1 else None
    result=correct_remaining({1:'a',2:'b',3:'c'},one,lambda *x:rounds.append(x))
    assert result['held'][1]['scope']=='request_rejected'
    assert calls[:2]==[(1,1),(2,1)]
    assert calls.count((1,1))==1 and not any(sid==1 and number>1 for sid,number in calls)
    assert result['retry_exhausted']=={}
    assert [x[:2]for x in rounds]==[(1,'started'),(1,'completed'),(2,'started'),(2,'completed')]


def test_correction_content_rejection_persists_hold_and_returns_without_raising(tmp_path,monkeypatch):
    (tmp_path/'system_prompt.txt').write_text('stable prefix',encoding='utf8')
    (tmp_path/'sources.jsonl').write_text(json.dumps({'source_id':'marketfeed:1','text':'Original source'})+'\n',encoding='utf8')
    save(tmp_path/'protocol.json',{'version':'test'})
    record={'request_id':'request1','available_at_utc':'2026-10-28T00:00:00Z',
            'attempt':{'http_status':400,'code':'1301','fatal_backend':True}}
    save(tmp_path/'execution/requests/request1/attempt/response_metadata.json',{})
    def reject(*a,**kw):raise ExecutionFailure('request1',record)
    monkeypatch.setattr(post,'execute',reject)
    result=post.correct_one(tmp_path,{},'marketfeed:1',1,'Missing text')
    assert isinstance(result,Held)
    saved=json.loads((tmp_path/'corrections/01/1.json').read_text())
    assert saved['held'] and saved['scope']=='request_rejected'


def test_fatal_failure_does_not_become_another_corrective_round():
    calls=[]
    def fail(sid,number,error):
        calls.append((sid,number));raise RuntimeError('quota exhausted')
    with pytest.raises(RuntimeError):correct_remaining({1:'a'},fail,lambda *a:None)
    assert calls==[(1,1)]


def test_completed_parent_rejection_is_held_not_queued_for_model_retry(tmp_path):
    parent=tmp_path/'parent';parent.mkdir();output=tmp_path/'recovery'
    row={'source_id':1,'text':'Original one','topics':['Rates'],'reason':'Fact and mechanism',
         'direction':'positive','kind':'driver_information','strength':'medium'}
    sources=[{'source_id':'marketfeed:1','text':'Original one','publication_time':'2025-10-20T00:00:00Z'},
             {'source_id':'marketfeed:2','text':'Original two','publication_time':'2025-10-20T00:01:00Z'}]
    (parent/'sources.jsonl').write_text(''.join(json.dumps(x)+'\n'for x in sources),encoding='utf8')
    (parent/'judgments.jsonl').write_text(json.dumps(row)+'\n',encoding='utf8')
    (parent/'system_prompt.txt').write_text('Frozen prefix',encoding='utf8')
    save(parent/'summary.json',{'not_attempted':0,'status':'completed_all_initial_batches'})
    save(parent/'reference_payload.json',{'topics':[{'name':'Rates'}]})
    save(parent/'worldview.json',{})
    save(parent/'bundle_manifest.json',{'version':'test'})
    save(parent/'protocol.json',{'judge_version':'test'})
    comparison=[]
    for i,source in enumerate(sources):
        sid=i+1;request=f'request{sid}'
        save(parent/'batches'/f'{i:04d}.json',{'sources':[{'source_id':sid,'text':source['text']}]})
        save(parent/'validated'/f'{i:04d}.json',{'batch':i,'request_id':request})
        attempt={'http_status':200}if sid==1 else{'http_status':400,'code':'1301','fatal_backend':True}
        base=parent/'execution/requests'/request
        save(base/'result.json',{'request_id':request,'available_at_utc':'2026-10-28T00:00:00Z','attempt':attempt})
        save(base/'attempt/response_metadata.json',{'stop_reason':'end_turn'}if sid==1 else{})
        (base/'attempt/response_text.txt').write_text(json.dumps({'results':[row]})if sid==1 else'',encoding='utf8')
        comparison.append({**source,'previous':None,'candidate':row if sid==1 else None,'candidate_error':None})
    (parent/'comparison.jsonl').write_text(''.join(json.dumps(x)+'\n'for x in comparison),encoding='utf8')
    save(parent/'artifact_hashes.json',{})
    post.prepare(parent,output,3)
    assert json.loads((output/'retry_eligible_pending.json').read_text())=={}
    assert json.loads((output/'held_pending.json').read_text())['marketfeed:2']['scope']=='request_rejected'
    assert json.loads((output/'summary.json').read_text())['held_pending']==1


def test_initial_runner_holds_rejection_and_returns_to_untouched_work(tmp_path,monkeypatch):
    from worldview_judge import light_gold_through20260220_v3 as initial
    save(tmp_path/'batches/0007.json',{'sources':[{'source_id':1,'text':'Original source'}]})
    (tmp_path/'system_prompt.txt').write_text('Stable prefix',encoding='utf8')
    save(tmp_path/'protocol.json',{'version':'test'})
    save(tmp_path/'execution/requests/request1/attempt/response_metadata.json',{})
    record={'request_id':'request1','available_at_utc':'2026-10-28T00:00:00Z',
            'attempt':{'http_status':400,'code':'1301','fatal_backend':True}}
    monkeypatch.setattr(initial,'ROOT',tmp_path)
    monkeypatch.setattr(initial,'dependency_hashes',lambda backend:{'test':'fixed'})
    def reject(*a,**kw):raise ExecutionFailure('request1',record)
    monkeypatch.setattr(initial,'execute',reject)
    p={'dependencies':{'test':'fixed'},'driver_sha256':initial.files.sha(initial.__file__),'topic_names':['Rates']}
    result=initial.one(7,p)
    assert result['pending_scope']=='request_rejected' and result['valid']==[]
    assert 'marketfeed:1' in result['errors']
