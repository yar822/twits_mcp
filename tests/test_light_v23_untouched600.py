from llm_backend.files import save
from worldview_judge.light_v23_untouched600 import complete_invalid_json

def test_only_completed_200_invalid_json_can_be_isolated(tmp_path):
    save(tmp_path/'attempt/response_metadata.json',{'stop_reason':'end_turn'})
    r={'status':'failed','attempt':{'http_status':200,'error':'Incomplete or invalid JSON output','timed_out':False}}
    assert complete_invalid_json(r,tmp_path)
    r['attempt']['http_status']=429
    assert not complete_invalid_json(r,tmp_path)
    r['attempt']['http_status']=401
    assert not complete_invalid_json(r,tmp_path)

def test_partial_unknown_or_timeout_is_not_bypassed(tmp_path):
    r={'status':'failed','attempt':{'http_status':200,'error':'Incomplete or invalid JSON output'}}
    assert not complete_invalid_json(r,tmp_path)
    save(tmp_path/'attempt/response_metadata.json',{'stop_reason':'max_tokens'})
    assert not complete_invalid_json(r,tmp_path)
    save(tmp_path/'attempt/response_metadata.json',{'stop_reason':'end_turn'})
    r['attempt']['timed_out']=True
    assert not complete_invalid_json(r,tmp_path)
