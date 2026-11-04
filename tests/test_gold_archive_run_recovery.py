"""Offline safety checks for the explicitly authorized archive-run wrapper."""
import json
import pytest
from llm_backend.files import save
from worldview_create.evidence_selection import REASON_LAYOUT
from research.llm_benchmarks import gold_v6_2_1_archive_run_20261026 as job


def test_cache_import_permits_only_retrieval_profile_change():
    old={'asset_profile_sha256':'old','prompt_sha256':'same','config':{'model':'GLM-5.3'}}
    new={**old,'asset_profile_sha256':'new'}
    assert job.compatible_scope(old,new)
    assert not job.compatible_scope(old,{**new,'prompt_sha256':'changed'})
    assert not job.compatible_scope(old,{**new,'config':{'model':'other'}})


def test_corrections_are_bounded_and_untouched_work_continues():
    from collections import Counter
    sources=[{'source_id':str(i)} for i in range(4)]
    kind,work,size=job.next_work(sources,{'0':{}},Counter({'1':1,'2':3}))
    assert kind=='correction' and work==[sources[1]] and size==10
    kind,work,size=job.next_work(sources,{'0':{},'1':{}},Counter({'2':3}))
    assert kind=='continuation' and work==[sources[3]] and size==20
    assert job.next_work(sources,{'0':{},'3':{}},Counter({'1':2,'2':3}))[2]==1


def test_unknown_or_partial_delivery_is_not_replayed(tmp_path,monkeypatch):
    monkeypatch.setattr(job,'ROOT',tmp_path)
    request=tmp_path/'phases/000/selection/execution/requests/test'
    request.mkdir(parents=True)
    source={'source_id':'marketfeed:123','text':'Gold fell after CPI.'}
    record={'request':{'body':{'messages':[{}, {'content':json.dumps({'sources':[{'source_id':123,'text':source['text']}]})}]}},
        'attempt':{'http_status':200,'timed_out':False,'raw':{'results':[]}},'available_at_utc':'now'}
    save(request/'result.json',record)
    save(request/'attempt/response_metadata.json',{'stop_reason':'max_tokens'})
    _,hard=job.inspect_requests([source],{'output_layout':REASON_LAYOUT})
    assert hard and hard[0]['reason']=='backend_or_incomplete_stream'
    (request/'result.json').unlink()
    _,hard=job.inspect_requests([source],{'output_layout':REASON_LAYOUT})
    assert hard and hard[0]['reason']=='request_without_terminal_record_delivery_unknown'


def test_complete_saved_rows_recover_locally_but_wrong_ids_do_not(tmp_path,monkeypatch):
    monkeypatch.setattr(job,'ROOT',tmp_path)
    scope={'output_layout':REASON_LAYOUT}
    source={'source_id':'marketfeed:123','text':'Gold fell after CPI.'}
    request=tmp_path/'phases/000/selection/execution/requests/test'
    record={'request':{'body':{'messages':[{}, {'content':json.dumps({'sources':[{'source_id':123,'text':source['text']}]})}]}},
        'attempt':{'http_status':200,'timed_out':False,'raw':{'results':[{'id':124,'reason':'Price-only.','decision':'exclude'}]}},
        'available_at_utc':'now'}
    save(request/'result.json',record);save(request/'attempt/response_metadata.json',{'stop_reason':'end_turn'})
    attempts,hard=job.inspect_requests([source],scope)
    assert attempts[source['source_id']]==1 and not hard and not list((tmp_path/'cache').glob('*.json'))
    record['attempt']['raw']['results']=[{'id':123,'reason':'Observed response linked to CPI.','decision':'include'}]
    save(request/'result.json',record)
    _,hard=job.inspect_requests([source],scope)
    assert not hard and len(list((tmp_path/'cache').glob('*.json')))==1


def test_invalid_source_selection_cannot_enter_cache(tmp_path):
    source={'source_id':'marketfeed:123','text':'Gold fell after CPI.'}
    with pytest.raises((AssertionError,ValueError)):
        job.put_cache(tmp_path,source,{'output_layout':REASON_LAYOUT},
            {'source_id':'marketfeed:124','reason':'Wrong source.','decision':'include'},'request','now',{})


def test_explicit_transport_restore_preserves_cooldowns_and_is_bounded(tmp_path,monkeypatch):
    monkeypatch.setattr(job,'PROJECT',tmp_path)
    monkeypatch.setattr(job,'ROOT',tmp_path/'job');job.ROOT.mkdir()
    controller=tmp_path/'llm_backend/runtime/key/state.json'
    state={'fatal':{'code':'transport_exhausted','status':None},'blockedUntilMs':999,
        'lastStartMs':123,'degraded':True,'cleanSuccesses':0,'transportFailures':12}
    save(controller,state)
    request=tmp_path/'request'
    save(request/'result.json',{'attempt':{'http_status':None,'timed_out':False,
        'delivery_status':'not_sent','transport_failures':[{'safePreSend':True}]}})
    assert not job.reset_transport_stop(controller,[str(request)],None,max_resets=1)
    assert job.reset_transport_stop(controller,[str(request)],'User explicitly said restore and continue',max_resets=1)
    updated=job.load(controller)
    assert updated['fatal'] is None and updated['transportFailures']==0
    assert updated['blockedUntilMs']==999 and updated['lastStartMs']==123
    assert updated['degraded'] and not controller.parent.joinpath('state.lock').exists()
    save(controller,state)
    assert not job.reset_transport_stop(controller,[str(request)],'authorized',max_resets=1)


def test_authentication_and_unknown_delivery_stops_cannot_be_restored(tmp_path,monkeypatch):
    monkeypatch.setattr(job,'PROJECT',tmp_path)
    monkeypatch.setattr(job,'ROOT',tmp_path/'job');job.ROOT.mkdir()
    controller=tmp_path/'llm_backend/runtime/key/state.json'
    save(controller,{'fatal':{'code':'auth','status':401}})
    request=tmp_path/'request'
    save(request/'result.json',{'attempt':{'delivery_status':'not_sent','http_status':None,
        'transport_failures':[{'safePreSend':True}]}})
    assert not job.reset_transport_stop(controller,[str(request)],'authorized')
    save(controller,{'fatal':{'code':'transport_exhausted','status':None}})
    save(request/'result.json',{'attempt':{'delivery_status':'unknown','http_status':None,
        'transport_failures':[{'safePreSend':False}]}})
    assert not job.reset_transport_stop(controller,[str(request)],'authorized')
