from tests.asset_reader_test_support import preserved_asset_tool
import copy
import importlib.util
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from twits_mcp import worldview_harness as h
from twits_mcp.config import load_settings
from twits_mcp.worldview_v22_archive import WorldviewV22Archive, publish
from twits_mcp.gold_v22_reconcile import REVIEW_VERSION, reconcile
from twits_mcp.worldview_archive import jsonbytes, sha

ROOT=Path(__file__).resolve().parents[1]
PERIOD={'start':'2026-08-03T00:00:00Z','end':'2026-08-04T00:00:00Z'}


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(h.urllib.request,'urlopen',lambda *a,**k:pytest.fail('No network allowed'))
    monkeypatch.delenv('GOLD_WORLDVIEW_V22_DATASET',raising=False)


def setup(tmp_path,monkeypatch):
    import twits_mcp.gold_group_backfill as backfill
    src=tmp_path/'source';pilot=tmp_path/'pilot';out=tmp_path/'worldview_output/gold_worldview_v2_2'
    monkeypatch.setattr(backfill,'WEEK',pilot)
    rows=[];targets=[]
    for i,level in enumerate(['high','medium','low','pending','pending','medium']):
        ident='event:speech' if i==0 else 'marketfeed:'+str(i+2)
        at=f'2026-08-03T12:0{i+1}:00Z'
        r={'id':ident,'publication_time':at,'text':'Exact source '+str(i),'strength':level,
           'effective_classification':level,'model':'judge','prompt_version':'judge-v4','prompt_hash':'hash',
           'classification_available_at_utc':'2026-10-22T13:00:00Z',
           'classification_context_cutoff_utc':'2026-10-12T00:00:00Z',
           'headline_context_cutoff_utc':at,'worldview_as_of_utc':'2026-10-12T00:00:00Z',
           'processing_status':'processing_failed' if i==3 else 'completed','processing_error':'Invalid code' if i==3 else None,
           'freshness_pending':i==4,'pending':level=='pending','direction':'negative','relation':'supports',
           'impact_kind':'fundamental','topic':'rates','reason':'Conditional significance','evidence_role':'driver_change'}
        if i==4:r['strength']='high'
        if i==5:r['evidence_role_status']='pending_validation'
        t={'source_id':ident}
        if i==0:
            members=[{'id':'marketfeed:1','at':'2026-08-03T12:00:00Z','text':'First exact fragment'},
                     {'id':'marketfeed:2','at':at,'text':'Second exact fragment'}]
            t['event_packet']={'members':members,'baseline':[]}
        targets.append(t);rows.append(r)
    inputs={'data':{'worldview':{'state_as_of_utc':'2026-10-12T00:00:00Z','topics':[]}},'payload':{'targets':targets}}
    summary={'start_utc':PERIOD['start'],'end_exclusive_utc':PERIOD['end'],
             'latest_cached_headline_utc':rows[-1]['publication_time'],'model':'judge',
             'counts':dict(Counter(r['effective_classification'] for r in rows)),'high_units_with_review_flags':0}
    h.save(src/'inputs.json',inputs);h.save(pilot/'inputs.json',{'payload':{'targets':[]}})
    h.save(src/'complete.json',{'judgments_hash':h.digest(rows),'summary_hash':h.digest(summary),
            'input_hash':h.digest(inputs),'october_hash':h.digest([])})
    h.save(src/'manifest.json',{'protocol_version':'judge-v4'})
    h.save(src/'combined/summary.json',summary);h.rows(src/'combined/judgments.jsonl',rows)
    h.rows(src/'reused_october.jsonl',[])
    h.rows(src/'combined/high_events.jsonl',[{'event_id':'speech','high_unit_ids':['event:speech'],
            'source_ids':['marketfeed:1','marketfeed:2']}])
    h.rows(src/'combined/upstream_pending.jsonl',[{'id':'marketfeed:99','publication_time':rows[1]['publication_time'],'text':'Unresolved source'}])
    publish(src,out)
    return src,out


def test_thresholds_pending_sources_roles_and_group_cutoff(tmp_path,monkeypatch):
    _,out=setup(tmp_path,monkeypatch);reader=WorldviewV22Archive(out)
    for level,count in [('high',1),('medium',3),('low',4)]:
        q=reader.query(**PERIOD,classification=level)
        assert q['view']=='worldview_v2.2' and q['total_count']==count
        assert len(q['review_pending'])==2 and all(r['classification'] is None for r in q['review_pending'])
        assert q['upstream_pending_summary']['total']==1 and q['upstream_review_pending'][0]['pending']
        assert q['judgment_pending_summary']=={'total':2,'processing_failed':1,'freshness_unresolved':1}
        assert len(q['metadata_review_pending'])==1 and q['sync']['fetched']==0
        assert q['metadata_review_pending'][0]['evidence_role'] is None
        assert q['metadata_review_pending'][0]['model_evidence_role']=='driver_change'
        assert not q['worldview_summary']['complete']
    earlier=reader.query(start='2026-08-03T12:00:00Z',end='2026-08-03T12:00:00Z')
    assert earlier['total_count']==0  # First fragment is not complete-group availability.
    q=reader.query(start='2026-08-03T15:01:00+03:00',end='2026-08-03T15:01:00+03:00')
    assert q['total_count']==1 and q['messages'][0]['source_headline_id'] is None
    assert q['messages'][0]['source_messages'][0]['publication_time']=='2026-08-03T12:00:00Z'
    assert q['messages'][0]['classification_available_at_utc']=='2026-10-22T13:00:00Z'


def test_pagination_query_binding_and_immutable_republication(tmp_path,monkeypatch):
    src,out=setup(tmp_path,monkeypatch);reader=WorldviewV22Archive(out)
    first=reader.query(**PERIOD,classification='low',limit=2)
    second=reader.query(**PERIOD,classification='low',limit=2,cursor=first['next_cursor'])
    assert not ({r['id'] for r in first['messages']}&{r['id'] for r in second['messages']})
    assert first['total_count']==second['total_count']==4 and second['next_cursor'] is None
    with pytest.raises(ValueError,match='cursor'):reader.query(**PERIOD,classification='high',limit=2,cursor=first['next_cursor'])
    publish(src,out)
    with pytest.raises(ValueError,match='cursor'):reader.query(**PERIOD,classification='low',limit=2,cursor=first['next_cursor'])


def test_integrity_missing_and_coverage_no_fallback(tmp_path,monkeypatch):
    with pytest.raises(ValueError,match='unavailable'):WorldviewV22Archive(tmp_path/'absent').query()
    src,out=setup(tmp_path,monkeypatch);q=WorldviewV22Archive(out).query(start='2026-08-01',end='2026-08-10',format='text')
    assert not q['worldview_summary']['coverage_complete'] and isinstance(q['messages'][0],str)
    manifest=h.load(out/'manifest.json');(out/manifest['snapshot_id']/'decisions.jsonl').write_text('tampered')
    with pytest.raises(ValueError,match='integrity'):WorldviewV22Archive(out).query()
    other=tmp_path/'legacy';h.save(other/'manifest.json',{'version':'old-view'})
    with pytest.raises(ValueError,match='overwrite'):publish(src,other)


async def test_schema_and_dispatch_in_process_no_server(tmp_path,monkeypatch):
    import twits_mcp.config as config
    setup(tmp_path,monkeypatch)
    settings=replace(load_settings(ROOT/'config.yaml'),project_root=tmp_path,database_path=tmp_path/'db.sqlite3')
    monkeypatch.setattr(config,'load_settings',lambda:settings)
    spec=importlib.util.spec_from_file_location('twits_mcp._v22_test_server',ROOT/'src/twits_mcp/server.py')
    server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    class NoSync:
        async def ensure_range(self,*a,**k):pytest.fail('Snapshot query must not sync')
    for service in server.services.values():service.synchronizer=NoSync()
    asset_tool = await preserved_asset_tool(server)
    schema = asset_tool.inputSchema
    assert 'worldview_v2.2' in schema['properties']['view']['enum']
    assert 'source_messages' in schema['properties']['view']['description']
    for channel in (None,'all','marketfeed'):
        result=await asset_tool.call_tool('asset_twits',dict(instrument='COMEX:GC1!',view='worldview_v2.2',channel=channel,format='structured',**PERIOD))
        q=json.loads(result[0].text);assert q['total_count']==1 and len(q['review_pending'])==2
    with pytest.raises(ValueError,match='GC1!'):await server.services['marketfeed'].asset_twits('NQ1!',view='worldview_v2.2')
    with pytest.raises(ValueError,match='marketfeed'):await server.services['markettwits'].asset_twits('GC1!',view='worldview_v2.2',channel='markettwits')
    with pytest.raises(ValueError,match='legacy'):await server.services['marketfeed'].asset_twits('GC1!',view='worldview_v2.2',min_relevance='direct')


def review_fixture(tmp_path,monkeypatch):
    _,out=setup(tmp_path,monkeypatch)
    meta,rows,_,_,_,sid,_,_=WorldviewV22Archive(out).load()
    first=rows[0];later=rows[1]
    evidence={'source_id':first['source_messages'][0]['id'],
        'publication_time':first['source_messages'][0]['publication_time'],
        'text':first['source_messages'][0]['text'],'role':'fact'}
    reviews=[]
    for row,novelty in ((first,'new'),(later,'repeat')):
        entry={'unit_id':row['id'],'source_unit_hash':sha(jsonbytes(row)),
            'novelty':novelty,'novelty_status':'validated','baseline_status':'reviewed',
            'refreshes_driver_state':novelty=='new','canonical_event_id':first['id'],
            'reason':'Fixture source review','confidence':'moderate','evidence':[evidence]}
        if novelty=='repeat':entry['repeat_of_unit_id']=first['id']
        reviews.append(entry)
    review={'version':REVIEW_VERSION,'source_snapshot_id':sid,
        'review_available_at_utc':'2026-10-22T14:00:00Z','reviews':reviews}
    path=tmp_path/'review.json';h.save(path,review)
    return out,path,review,rows,sid


def test_reconciliation_preserves_materiality_provenance_and_packet_clock(tmp_path,monkeypatch):
    out,path,review,old,sid=review_fixture(tmp_path,monkeypatch)
    original={p.name:p.read_bytes() for p in (out/sid).iterdir()}
    result=reconcile(out,path)
    assert result['source_snapshot_id']==sid and result['snapshot_id']!=sid
    reader=WorldviewV22Archive(out)
    _,rows,_,_,_,_,_,_=reader.load()
    for before,after in zip(old,rows):
        for key in ('strength','effective_classification','direction','classification_available_at_utc',
                    'classification_context_cutoff_utc','publication_time','source_messages','pending'):
            assert after[key]==before[key]
    assert rows[1]['novelty']=='repeat' and not rows[1]['refreshes_driver_state']
    assert rows[1]['event_anchor_publication_time_utc']==rows[0]['publication_time']
    assert rows[2]['novelty_status']=='unvalidated' and not rows[2]['refreshes_driver_state']
    assert all((out/sid/n).read_bytes()==b for n,b in original.items())
    q=reader.query(**PERIOD,classification='low',limit=1)
    assert q['novelty_summary']['validated']==2 and q['novelty_summary']['repeats']==1
    assert q['novelty_summary']['unvalidated']==2 and len(q['novelty_review_pending'])==2
    assert q['judgment_pending_summary']['total']==2  # Novelty pending is independent.
    assert reader.query(start='2026-08-03T12:00:00Z',end='2026-08-03T12:00:59Z')['count']==0
    text=reader.query(**PERIOD,format='text')['messages'][0]
    assert 'novelty_status=validated' in text and 'refreshes_driver_state=True' in text
    with pytest.raises(ValueError,match='source snapshot'):reconcile(out,path)


@pytest.mark.parametrize('error', ['future','unsafe_refresh','missing_review','source_hash','repeat_anchor'])
def test_reconciliation_rejects_unsafe_or_unbound_review(tmp_path,monkeypatch,error):
    out,path,review,old,sid=review_fixture(tmp_path,monkeypatch)
    if error=='future':review['reviews'][0]['evidence'][0]['publication_time']='2026-08-04T00:00:00Z'
    if error=='unsafe_refresh':review['reviews'][1]['refreshes_driver_state']=True
    if error=='missing_review':review['reviews'][0]['missing_baseline_review']=True
    if error=='source_hash':review['reviews'][0]['source_unit_hash']='bad'
    if error=='repeat_anchor':review['reviews'][1]['repeat_of_unit_id']=old[-1]['id']
    h.save(path,review)
    with pytest.raises(ValueError):reconcile(out,path)
    assert h.load(out/'manifest.json')['snapshot_id']==sid


def test_incremental_review_preserves_existing_validated_results_and_model_values(tmp_path,monkeypatch):
    out,path,initial,_,_=review_fixture(tmp_path,monkeypatch)
    initial['reviews'][0].update(novelty='uncertain',novelty_status='unvalidated',refreshes_driver_state=False)
    h.save(path,initial);reconcile(out,path)
    _,before,_,_,_,sid,_,_=WorldviewV22Archive(out).load()
    target=before[0]
    entry={**initial['reviews'][0],'source_unit_hash':sha(jsonbytes(target)),
        'novelty':'repeat','novelty_status':'validated','novelty_detail':'reaffirmation',
        'driver_state_effect':'reinforces_driver','refreshes_driver_state':False}
    review={'version':REVIEW_VERSION,'review_scope':'remaining_high','source_snapshot_id':sid,
        'review_available_at_utc':'2026-10-22T15:00:00Z','reviews':[entry]}
    h.save(path,review);reconcile(out,path)
    meta,after,_,_,_,_,_,_=WorldviewV22Archive(out).load()
    assert after[1:]==before[1:]  # No reset of previous reviews or model metadata.
    assert after[0]['model_novelty']==before[0]['model_novelty']
    assert after[0]['novelty_review_history'][0]['novelty_status']=='unvalidated'
    assert len(meta['reconciliation_history'])==1
    q=WorldviewV22Archive(out).query(**PERIOD)
    assert q['novelty_summary']['reaffirmations']==1
    assert q['novelty_summary']['state_refresh_eligible']==0
    assert q['novelty_summary']['unvalidated']==0


def test_incremental_review_requires_exact_remaining_high_set(tmp_path,monkeypatch):
    out,path,initial,_,_=review_fixture(tmp_path,monkeypatch)
    initial['reviews'][0].update(novelty='uncertain',novelty_status='unvalidated',refreshes_driver_state=False)
    h.save(path,initial);reconcile(out,path)
    sid=h.load(out/'manifest.json')['snapshot_id']
    initial.update(review_scope='remaining_high',source_snapshot_id=sid,reviews=[])
    h.save(path,initial)
    with pytest.raises(ValueError,match='exactly remaining'):reconcile(out,path)
    assert h.load(out/'manifest.json')['snapshot_id']==sid


def test_incremental_repeat_rejects_future_anchor_despite_old_self_anchor(tmp_path,monkeypatch):
    out,path,initial,_,_=review_fixture(tmp_path,monkeypatch)
    # The fixture High already has a self-anchor from its first review.
    initial['reviews'][0].update(novelty='uncertain',novelty_status='unvalidated',refreshes_driver_state=False)
    h.save(path,initial);reconcile(out,path)
    _,before,_,_,_,sid,_,_=WorldviewV22Archive(out).load()
    # Reuse the High unit as a later repeat cannot anchor to future data.
    entry={**initial['reviews'][0],'source_unit_hash':sha(jsonbytes(before[0])),
        'novelty':'repeat','novelty_status':'validated','novelty_detail':'same_event_repeat',
        'repeat_of_unit_id':before[2]['id'],'canonical_event_id':before[2]['canonical_event_id']}
    h.save(path,{'version':REVIEW_VERSION,'review_scope':'remaining_high','source_snapshot_id':sid,
        'review_available_at_utc':'2026-10-22T15:00:00Z','reviews':[entry]})
    with pytest.raises(ValueError,match='future repeat anchor'):reconcile(out,path)
