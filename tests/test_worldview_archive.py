from tests.asset_reader_test_support import preserved_asset_tool
import importlib.util
import json
from dataclasses import replace
from pathlib import Path

import pytest

from twits_mcp.config import load_settings
from twits_mcp.service import TwitsService
from twits_mcp.worldview_archive import WorldviewArchive,publish,OIL_VERSION,MX_VERSION,SI_VERSION,BTC_VERSION,GOLD_VERSION,BTC_SOURCES,MX_SOURCES,jsonbytes,sha,FILES

ROOT=Path(__file__).resolve().parents[1]


def put(path,value):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(value),encoding='utf8')


def source(root):
    opening={'state_as_of_utc':'2026-10-12T00:00:00Z','construction_model':'pro-model',
             'classification_available_at_utc':'2026-10-20T15:00:00Z','topics':[{
                 'id':'ai_returns','name':'AI returns','hypothesis':'AI demand supports earnings',
                 'prominence':'dominant','sensitivity':'high'}]}
    put(root/'source_inputs.json',{'start_utc':'2026-10-12T00:00:00Z',
        'end_exclusive_utc':'2026-10-19T00:00:00Z','opening':opening})
    put(root/'summary.json',{'model':'judge-model','provider':'fp8','batch_size':20,
                           'version':'reviewed-v1','selection_counts':{'K':4,'Q':1}})
    put(root/'worldview/recipe.json',{'version':'reviewed-v1'})
    rows=[]
    for i,level in enumerate(('high','high','medium','low','pending')):
        rows.append({'id':f'-1001263412188:{100+i}','publication_time':f'2026-10-{12+i}T10:00:00Z',
            'text':f'Cached headline {i}','strength':level,'impact_kind':'market_reaction' if i==1 else 'fundamental',
            'direction':'negative','relation':'challenges','topic':'ai_returns','novelty':'new',
            'reason':'Concrete AI development','evidence':'Cached headline','claim_status':'unconfirmed',
            'processing_status':'processing_failed' if level=='pending' else 'completed',
            'classification_context_cutoff_utc':f'2026-10-{12+i}T11:00:00+00:00',
            'classification_available_at_utc':'2026-10-20T16:00:00+00:00',
            'worldview_as_of_utc':'2026-10-12T00:00:00Z','model':'judge-model',
            'prompt_version':'reviewed-v1','prompt_hash':'frozen-hash','event_id':'provisional-event',
            'dedup_review_required':i==2,'permalink':f'https://t.me/marketfeed/{100+i}'})
    write_rows(root,rows)
    (root/'worldview/upstream_pending.jsonl').write_text(json.dumps({
        'id':'-1001263412188:200','publication_time':'2026-10-17T10:00:00Z',
        'selection':{'decision':'Q'}})+'\n')
    groups=[{'group_id':f'group-{i}','title':f'Event {i}','impact_kind':rows[i]['impact_kind'],
             'first_retained_high_publication_utc':rows[i]['publication_time'],
             'headline_ids':[rows[i]['id']],'headline_count':1,'identity_status':'provisional',
             'worldview_interpretation':'Challenges AI returns'} for i in range(2)]
    put(root/'grouped_events.json',{'groups':groups})
    return rows


def write_rows(root,rows):
    (root/'worldview/decisions.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='utf8')


def setup(tmp_path):
    src=tmp_path/'analysis';rows=source(src);out=tmp_path/'published';publish(src,out)
    return src,out,rows


def oil_publication(tmp_path):
    """Small independently identified Oil snapshot, never using production cache."""
    src=tmp_path/'oil-analysis';source(src);out=tmp_path/'worldview_output/oil_worldview';publish(src,out)
    metadata=json.loads((out/'metadata.json').read_text())
    metadata.update(version=OIL_VERSION,instrument='BRN1!')
    put(out/'metadata.json',metadata)
    hashes={name:sha((out/name).read_bytes()) for name in FILES}
    put(out/'manifest.json',{'version':OIL_VERSION,'files':hashes,'snapshot_id':sha(jsonbytes(hashes))})
    return out


def mx_publication(tmp_path):
    src=tmp_path/'mx-analysis';source(src);out=tmp_path/'worldview_output/mx_worldview';publish(src,out)
    metadata=json.loads((out/'metadata.json').read_text())
    metadata.update(version=MX_VERSION,instrument='MX1!',channel='all',channel_id=None,source_channels=MX_SOURCES,
        source_coverage={name:{'ranges':[{'start':'2026-10-12T00:00:00Z',
            'end':'2026-10-17T23:59:59.999999Z' if name=='markettwits' else '2026-10-18T23:59:59.999999Z'}]}
            for name in MX_SOURCES})
    put(out/'metadata.json',metadata)
    rows=[json.loads(s) for s in (out/'decisions.jsonl').read_text().splitlines()]
    for i,row in enumerate(rows):
        channel='markettwits' if i in (1,2,4) else 'marketfeed'
        ident=100 if i==1 else 100+i
        row.update(id=f'{MX_SOURCES[channel]}:{ident}',channel=channel,channel_id=MX_SOURCES[channel],
                   permalink=f'https://t.me/{channel}/{ident}')
    (out/'decisions.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
    (out/'upstream_pending.jsonl').write_text(json.dumps({'id':'-1001263412188:200',
        'channel':'marketfeed','channel_id':-1001263412188,'publication_time':'2026-10-17T10:00:00Z','selection':{'action':'Q'}})+'\n')
    put(out/'groups.json',[])
    hashes={name:sha((out/name).read_bytes()) for name in FILES}
    put(out/'manifest.json',{'version':MX_VERSION,'files':hashes,'snapshot_id':sha(jsonbytes(hashes))})
    return out


def si_publication(tmp_path):
    import shutil
    mx=mx_publication(tmp_path)
    out=tmp_path/'worldview_output/si_worldview'
    shutil.copytree(mx,out)
    metadata=json.loads((out/'metadata.json').read_text())
    metadata.update(version=SI_VERSION,instrument='USDRUB',
        direction_convention={'positive':'USD/RUB rises','negative':'USD/RUB falls'},target_exposure='RUB per USD')
    put(out/'metadata.json',metadata)
    hashes={name:sha((out/name).read_bytes()) for name in FILES}
    put(out/'manifest.json',{'version':SI_VERSION,'files':hashes,'snapshot_id':sha(jsonbytes(hashes))})
    return out


def btc_publication(tmp_path):
    src=tmp_path/'btc-analysis';source(src);out=tmp_path/'worldview_output/btc_worldview';publish(src,out)
    metadata=json.loads((out/'metadata.json').read_text())
    metadata.update(version=BTC_VERSION,instrument='BTCUSD',source_channels=BTC_SOURCES,
        source_coverage={'marketfeed':{'ranges':[{'start':metadata['start_utc'],'end':'2026-10-18T23:59:59.999999Z'}]}},
        direction_convention={'positive':'BTC/USD up','negative':'BTC/USD down'})
    put(out/'metadata.json',metadata)
    for name in ('decisions.jsonl','upstream_pending.jsonl'):
        rs=[json.loads(x) for x in (out/name).read_text().splitlines()]
        for row in rs:row.update(channel='marketfeed',channel_id=-1001263412188)
        (out/name).write_text(''.join(json.dumps(row)+'\n' for row in rs))
    hashes={name:sha((out/name).read_bytes()) for name in FILES}
    put(out/'manifest.json',{'version':BTC_VERSION,'files':hashes,'snapshot_id':sha(jsonbytes(hashes))})
    return out


def gold_publication(tmp_path):
    import shutil
    base=btc_publication(tmp_path/'gold-fixture')
    out=tmp_path/'worldview_output/gold_worldview'
    shutil.copytree(base,out)
    metadata=json.loads((out/'metadata.json').read_text())
    metadata.update(version=GOLD_VERSION,instrument='GC1!',
        direction_convention={'positive':'USD gold price up','negative':'USD gold price down'})
    put(out/'metadata.json',metadata)
    hashes={name:sha((out/name).read_bytes()) for name in FILES}
    put(out/'manifest.json',{'version':GOLD_VERSION,'files':hashes,'snapshot_id':sha(jsonbytes(hashes))})
    return out


@pytest.mark.parametrize('instrument',['BTCUSD','GC1!'])
def test_btc_single_source_thresholds_pending_pagination_and_identity(tmp_path,instrument):
    out=(gold_publication if instrument=='GC1!' else btc_publication)(tmp_path)
    reader=WorldviewArchive(out,expected_instrument=instrument)
    args=dict(start='2026-10-12',end='2026-10-18T23:59:59.999999Z')
    for level,count in [('high',2),('medium',3),('low',4)]:
        first=reader.query(**args,classification=level,limit=1)
        assert first['total_count']==count and first['channel']=='marketfeed'
        assert first['source_channels']==BTC_SOURCES
        assert first['judgment_pending_summary']['processing_failed']==1
        assert first['review_pending'][0]['classification'] is None
        second=reader.query(**args,classification=level,limit=1,cursor=first['next_cursor'])
        assert first['messages'][0]['id']!=second['messages'][0]['id']
        with pytest.raises(ValueError,match='cursor'):
            reader.query(**args,classification=level,limit=1,source_channel='marketfeed',cursor=first['next_cursor'])
    assert reader.query(start='2026-10-12',end='2026-10-12T23:59:59Z')['total_count']==1
    with pytest.raises(ValueError,match='source channel'):reader.query(**args,source_channel='markettwits')
    with pytest.raises(ValueError,match='identity'):WorldviewArchive(out,expected_instrument='NQ1!').load()
    rs=[json.loads(x) for x in (out/'decisions.jsonl').read_text().splitlines()]
    rs[0].update(channel='markettwits',channel_id=-1001203560567)
    (out/'decisions.jsonl').write_text(''.join(json.dumps(row)+'\n' for row in rs))
    hashes={name:sha((out/name).read_bytes()) for name in FILES}
    put(out/'manifest.json',{'version':BTC_VERSION,'files':hashes,'snapshot_id':sha(jsonbytes(hashes))})
    with pytest.raises(ValueError,match='identity'):WorldviewArchive(out,expected_instrument=instrument).load()


@pytest.mark.parametrize('instrument', ['MX1!', 'USDRUB'])
def test_mx_multisource_filters_cursors_pending_and_partial_channel_coverage(tmp_path,instrument):
    out=(mx_publication if instrument=='MX1!' else si_publication)(tmp_path)
    reader=WorldviewArchive(out,expected_instrument=instrument)
    args=dict(start='2026-10-12',end='2026-10-18T23:59:59.999999Z',classification='low')
    result=reader.query(**args)
    assert result['total_count']==4 and result['channel']=='all' and result['channel_id'] is None
    assert len({r['id'] for r in result['messages']})==4
    assert result['judgment_pending_summary']['total']==1 and result['upstream_pending_summary']['total']==1
    assert not result['worldview_summary']['coverage_complete']
    assert result['worldview_summary']['source_coverage_gaps']['markettwits']
    mf=reader.query(**args,source_channel='marketfeed')
    mt=reader.query(**args,source_channel='markettwits')
    assert mf['total_count']==mt['total_count']==2
    assert mf['worldview_summary']['coverage_complete'] and mf['sync']['requested_range_covered']
    assert not mf['review_pending'] and mf['upstream_pending_summary']['total']==1
    assert len(mt['review_pending'])==1 and mt['upstream_pending_summary']['total']==0
    assert all(r['channel']=='markettwits' for r in mt['messages'])
    assert not reader.query(start='2026-10-18',end='2026-10-18T23:59:59Z')['worldview_summary']['complete']
    page=reader.query(**args,limit=1)
    with pytest.raises(ValueError,match='cursor'):reader.query(**args,limit=1,source_channel='marketfeed',cursor=page['next_cursor'])
    with pytest.raises(ValueError,match='identity'):WorldviewArchive(out).load()


@pytest.mark.parametrize("instrument", ["MX1!", "USDRUB", "BTCUSD", "GC1!"])
def test_mx_file_publisher_preserves_sources_and_uses_cached_failed_task_metadata(tmp_path,instrument):
    from twits_mcp.mx_worldview_publish import publish as publish_multi
    from functools import partial
    publish_mx=partial(publish_multi,instrument=instrument)
    rows=source(tmp_path/'nq-source');src=tmp_path/'mx-source';out=tmp_path/'mx-export'
    document={'source_review':{'decision':'accept'}};put(tmp_path/'reviewed.json',document)
    worldview_hash=sha(json.dumps(document,sort_keys=True,ensure_ascii=False).encode())
    worldview={'instrument':instrument,'source_worldview_hash':worldview_hash,
        'state_as_of_utc':'2026-10-12T00:00:00Z','constructed_at_utc':'2026-10-20T15:00:00Z',
        'construction_model':'pro-model','topics':[{'id':'test','name':'Test','hypothesis':'Test MX access','prominence':'active'}]}
    put(src/'new_weeks/inputs.json',{'worldview':worldview,'provenance':{'worldview_file':'reviewed.json','positive_direction':'USD/RUB rises','negative_direction':'USD/RUB falls','target_exposure':'RUB per USD'}})
    recipe={'version':'test-harness','protocol_version':'compact-test','prompt_hashes':{'judge':'cached-prompt'},
        'review_scope':'One failed-only review.', 'policy':{'model':'judge-model','providers':['fp8'],'batch_size':20}}
    put(src/'new_weeks/recipe.json',recipe)
    for i,row in enumerate(rows):
        name='markettwits' if instrument not in ('BTCUSD','GC1!') and (i%2 or i==4) else 'marketfeed'
        row.update(id=f'{name}:{100+i}',channel=name,channel_id=MX_SOURCES[name])
    rows[-1]={k:rows[-1][k] for k in ('id','channel','channel_id','publication_time','text','strength','processing_status','permalink')}
    rows[-1]['processing_error']={'error':'Invalid reference','task_hash':'failed-task','phase':'review'}
    put(src/'new_weeks/batches/failed-task/review.json',{
        'task':{'source_ids':{'0':rows[-1]['id']},'stage':'judge',
                'payload':{'worldview':worldview,'targets':[{'at':rows[-1]['publication_time']}]}},
        'model':'judge-model','available_at_utc':'2026-10-20T16:00:00Z',
        'validation_available_at_utc':'2026-10-20T16:00:01Z'})
    (src/'combined').mkdir()
    path=src/'combined/judgments.jsonl';path.write_text(''.join(json.dumps(r)+'\n' for r in rows))
    (src/'combined/topic_pending.jsonl').write_text('')
    put(src/'combined/summary.json',{'counts':{'high':2,'medium':1,'low':1,'pending':1,'retained_before_local_compaction':5},'limitations':['Provisional']})
    put(src/'combined/source_pilot_audit.json',{'flags':[]})
    put(src/'combined/release_duplicates.json',[])
    put(src/'combined/quality_review_flags.json',[])
    put(src/'combined/backfill_audit.json',{'flags':['Preserved direction concern']})
    put(src/'backfill_manifest.json',{'worldview_hash':worldview_hash,'pilot_root':'pilot','preserved_pilot_files':{},
        'start_utc':'2026-10-12T00:00:00Z','end_exclusive_utc':'2026-10-19T00:00:00Z',
        'weeks':[{'start_utc':'2026-10-12T00:00:00Z','end_exclusive_utc':'2026-10-19T00:00:00Z','reused':False}],
        'source_coverage':{name:{'ranges':[{'start':'2026-10-12T00:00:00Z','end':'2026-10-18T23:59:59.999999Z'}]} for name in (BTC_SOURCES if instrument in ('BTCUSD','GC1!') else MX_SOURCES)}})
    put(src/'backfill_complete.json',{'status':'complete','instrument':instrument,
        'files':{str(p.relative_to(src)):sha(p.read_bytes()) for p in (src/'combined').iterdir()}})
    original=path.read_bytes();publish_mx(src,out,tmp_path)
    result=WorldviewArchive(out,expected_instrument=instrument).query(start='2026-10-12')
    assert result['total_count']==2 and path.read_bytes()==original
    assert result['worldview_summary']['quality']['backfill_audit']['flags']==['Preserved direction concern']
    if instrument=='USDRUB':
        assert result['worldview_summary']['direction_convention']['positive']=='USD/RUB rises'
    assert {r['channel'] for r in result['messages']}==set(BTC_SOURCES if instrument in ('BTCUSD','GC1!') else MX_SOURCES)
    pending=result['review_pending'][0]
    assert pending['source_headline_id']==('marketfeed:104' if instrument in ('BTCUSD','GC1!') else 'markettwits:104')
    assert pending['id']==('-1001263412188:104' if instrument in ('BTCUSD','GC1!') else '-1001203560567:104')
    assert pending['classification'] is None and pending['metadata_enriched_from_cached_task']
    assert pending['classification_available_at_utc']=='2026-10-20T16:00:01Z'
    assert pending['direction']=='unclear' and pending['prompt_hash']=='cached-prompt'
    _,nq,_=setup(tmp_path/'other')
    with pytest.raises(ValueError,match='different instrument'):publish_mx(src,nq,tmp_path)
    path.write_text('{}\n')
    with pytest.raises(ValueError,match='hash mismatch'):publish_mx(src,out,tmp_path)


def test_oil_identity_thresholds_pending_pagination_and_asset_isolation(tmp_path):
    out=oil_publication(tmp_path);reader=WorldviewArchive(out,expected_instrument='BRN1!')
    args=dict(start='2026-10-12',end='2026-10-18T23:59:59Z')
    for level,count in [('high',2),('medium',3),('low',4)]:
        result=reader.query(**args,classification=level,limit=1)
        assert result['instrument']=='BRN1!' and result['total_count']==count
        assert result['judgment_pending_summary']==dict(total=1,processing_failed=1,semantic_uncertainty=0)
        assert result['review_pending'][0]['classification'] is None
        second=reader.query(**args,classification=level,limit=1,cursor=result['next_cursor'])
        assert result['messages'][0]['id']!=second['messages'][0]['id']
    with pytest.raises(ValueError,match='identity'):WorldviewArchive(out).query()
    _,nq,_=setup(tmp_path/'nq')
    with pytest.raises(ValueError,match='identity'):WorldviewArchive(nq,expected_instrument='BRN1!').query()


def test_file_only_oil_publisher_preserves_decisions_and_failed_provenance(tmp_path):
    from twits_mcp.oil_worldview_publish import publish as publish_oil
    rows=source(tmp_path/'nq-source')
    src=tmp_path/'oil-source';out=tmp_path/'oil-export'
    context={'model':'pro-model','drivers':[{'id':'ai_returns','name':'Test oil driver','sensitivity':'high'}]}
    put(tmp_path/'opening.json',context)
    context_hash=sha(json.dumps(context,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode())
    worldview={'instrument':'BRN1!','state_as_of_utc':'2026-10-12T00:00:00Z',
        'constructed_at_utc':'2026-10-20T15:00:00Z','source_context_hash':context_hash,
        'topics':[{'id':'ai_returns','hypothesis':'Frozen oil hypothesis','prominence':'active'}]}
    recipe={'version':'harness-test','protocol_version':'compact-test','prompt_hashes':{'judge':'cached-prompt'},
        'review_scope':'One failed-only review.', 'policy':{'model':'judge-model','providers':['fp8'],'batch_size':20}}
    put(src/'new_weeks/inputs.json',{'worldview':worldview,'provenance':{'worldview_file':'opening.json'}})
    put(src/'new_weeks/recipe.json',recipe)
    for row in rows:row['id']=row['id'].replace('-1001263412188:','marketfeed:')
    rows[-1]={k:rows[-1][k] for k in ('id','publication_time','text','strength','processing_status','permalink')}
    rows[-1]['processing_error']={'error':'Invalid earlier reference','task_hash':'failed-task','phase':'review'}
    put(src/'new_weeks/batches/failed-task/review.json',{
        'task':{'source_ids':{'0':rows[-1]['id']},'stage':'judge',
                'payload':{'worldview':worldview,'targets':[{'at':rows[-1]['publication_time']}]}},
        'model':'judge-model','available_at_utc':'2026-10-20T16:00:00Z',
        'validation_available_at_utc':'2026-10-20T16:00:01Z'})
    (src/'combined').mkdir()
    decisions=src/'combined/judgments.jsonl'
    decisions.write_text(''.join(json.dumps(row)+'\n' for row in rows))
    (src/'combined/topic_pending.jsonl').write_text('')
    put(src/'combined/manual_audit.json',{'flags':[]})
    put(src/'combined/summary.json',{'counts':{'high':2,'medium':1,'low':1,'pending':1},'limitations':['Provisional']})
    put(src/'backfill_manifest.json',{'start_utc':'2026-10-12T00:00:00Z','end_exclusive_utc':'2026-10-19T00:00:00Z',
        'worldview_source_context_hash':context_hash,'weeks':[{'start_utc':'2026-10-12T00:00:00Z',
          'end_exclusive_utc':'2026-10-19T00:00:00Z','reused':False}]})
    put(src/'backfill_complete.json',{'status':'complete','instrument':'BRN1!',
        'files':{str(p.relative_to(src)):sha(p.read_bytes()) for p in (src/'combined').iterdir()}})
    original=decisions.read_bytes()
    publish_oil(src,out,tmp_path)
    result=WorldviewArchive(out,expected_instrument='BRN1!').query(start='2026-10-12')
    assert result['total_count']==2 and decisions.read_bytes()==original
    pending=result['review_pending'][0]
    assert pending['classification'] is None and pending['direction']=='unclear'
    assert pending['prompt_hash']=='cached-prompt' and pending['metadata_enriched_from_cached_task']
    assert pending['classification_available_at_utc']=='2026-10-20T16:00:01Z'
    assert result['messages'][0]['direction']=='negative'
    _,nq,_=setup(tmp_path/'other')
    with pytest.raises(ValueError,match='different instrument'):publish_oil(src,nq,tmp_path)
    decisions.write_text('{}\n')
    with pytest.raises(ValueError,match='hash mismatch'):publish_oil(src,out,tmp_path)


def test_fixed_worldview_backfill_requires_explicit_retrospective_metadata(tmp_path):
    src=tmp_path/'analysis';source(src)
    inputs=json.loads((src/'source_inputs.json').read_text())
    inputs['start_utc']='2026-08-03T00:00:00Z'
    put(src/'source_inputs.json',inputs)
    with pytest.raises(ValueError,match='opening cutoff'):
        publish(src,tmp_path/'published')
    inputs['worldview_application']='retrospective_fixed'
    put(src/'source_inputs.json',inputs)
    publish(src,tmp_path/'published')
    result=WorldviewArchive(tmp_path/'published').query(start='2026-08-03',end='2026-10-18')
    assert result['worldview_summary']['worldview_application']=='retrospective_fixed'
    assert result['worldview_summary']['worldview_source_cutoff_utc']=='2026-10-12T00:00:00Z'
    assert result['worldview_summary']['strict_historical_isolation'] is False


def test_cumulative_thresholds_pending_and_utc_metadata(tmp_path):
    _,out,_=setup(tmp_path);reader=WorldviewArchive(out)
    args={'start':'2026-10-12T03:00:00+03:00','end':'2026-10-18T23:59:59.999999Z'}
    assert reader.query(**args)['total_count']==2
    assert reader.query(**args,classification='medium')['total_count']==3
    result=reader.query(**args,classification='Low')
    assert result['total_count']==4 and result['timezone']=='UTC' and result['start']=='2026-10-12T00:00:00Z'
    assert {r['classification'] for r in result['messages']}=={'high','medium','low'}
    assert result['review_pending'][0]['classification'] is None
    assert result['review_pending'][0]['pending']
    assert result['worldview_summary']['classification_counts']['pending']==1
    assert result['upstream_pending_summary']['not_judged']==1
    row=next(r for r in result['messages'] if r['classification']=='high')
    assert row['classification_available_at_utc']=='2026-10-20T16:00:00Z'
    assert row['event_group']['headline_count']==1 and row['event_id']=='provisional-event'
    assert row['prompt_hash']=='frozen-hash' and row['actionable'] is None
    row['event_group']['title']='mutated'
    assert reader.query(**args)['messages'][0]['event_group']['title']!='mutated'
    text=reader.query(**args,format='text')['messages'][0]
    assert 'HIGH market_reaction / negative / challenges' in text


def test_pagination_is_bound_to_threshold_query_and_snapshot(tmp_path):
    src,out,rows=setup(tmp_path);reader=WorldviewArchive(out);args={'start':'2026-10-12','limit':1}
    first=reader.query(**args);cursor=first['next_cursor'];last=reader.query(**args,cursor=cursor)
    assert not last['has_more'] and first['messages'][0]['id']!=last['messages'][0]['id']
    for delta in ({'classification':'medium'},{'end':'2026-10-17'},{'format':'text'}):
        with pytest.raises(ValueError,match='worldview_cursor'):reader.query(**args,**delta,cursor=cursor)
    with pytest.raises(ValueError,match='worldview_cursor'):reader.query(**{**args,'limit':2},cursor=cursor)
    rows[3]['strength']='medium';write_rows(src,rows);publish(src,out)
    with pytest.raises(ValueError,match='worldview_cursor'):reader.query(**args,cursor=cursor)


def test_empty_pending_and_unavailable_periods_never_look_equivalent(tmp_path):
    _,out,_=setup(tmp_path);reader=WorldviewArchive(out)
    empty=reader.query(start='2026-10-18',end='2026-10-18T23:59:59Z')
    assert empty['count']==0 and empty['worldview_summary']['complete']
    pending=reader.query(start='2026-10-16',end='2026-10-16T23:59:59Z')
    assert pending['count']==0 and pending['review_pending'] and not pending['worldview_summary']['complete']
    gap=reader.query(start='2026-08-03',end='2026-10-21')
    assert len(gap['worldview_summary']['coverage_gaps'])==2 and gap['sync']['fetched']==0
    assert not gap['sync']['requested_range_covered'] and gap['worldview_summary']['new_api_calls']==0
    assert reader.query(days=7)['start']=='2026-10-12T00:00:00Z'
    inclusive=reader.query(start='2026-10-12',end='2026-10-12T10:00:00Z')
    assert inclusive['count']==1
    with pytest.raises(ValueError,match='unavailable'):WorldviewArchive(out/'missing').query()


@pytest.mark.parametrize('problem',['bad_strength','duplicate','wrong_channel','foreign_model','future_opening','invalid_group'])
def test_invalid_publications_fail_closed(tmp_path,problem):
    src,out,rows=setup(tmp_path)
    if problem=='bad_strength':rows[0]['strength']='major'
    elif problem=='duplicate':rows.append(rows[0])
    elif problem=='wrong_channel':rows[0]['id']='-1:100'
    elif problem=='foreign_model':rows[0]['model']='unrelated'
    elif problem=='future_opening':
        data=json.loads((src/'source_inputs.json').read_text());data['opening']['state_as_of_utc']='2026-10-13T00:00:00Z';put(src/'source_inputs.json',data)
    else:
        data=json.loads((src/'grouped_events.json').read_text());data['groups'][0]['headline_ids']=['-1001263412188:102'];put(src/'grouped_events.json',data)
    write_rows(src,rows)
    with pytest.raises(ValueError):publish(src,out)
    assert WorldviewArchive(out).query(start='2026-10-12')['total_count']==2


def test_hash_mismatch_and_invalid_filters(tmp_path):
    src,out,_=setup(tmp_path);reader=WorldviewArchive(out);reader.query()
    for kw in ({'classification':'pending'},{'limit':True},{'limit':0},{'format':'unknown'},{'days':False}):
        with pytest.raises(ValueError):reader.query(**kw)
    (out/'decisions.jsonl').write_text('{}\n')
    with pytest.raises(ValueError,match='hash mismatch'):reader.query()
    with pytest.raises(ValueError,match='separate directory'):publish(src,src/'published')


class NoSync:
    async def ensure_range(self,*a,**k):pytest.fail('Worldview must never sync Telegram')


def test_service_prefers_completed_canonical_publication_with_pilot_fallback(tmp_path,monkeypatch):
    monkeypatch.delenv('NQ_WORLDVIEW_DATASET',raising=False)
    settings=replace(load_settings(ROOT/'config.yaml'),project_root=tmp_path)
    legacy=tmp_path/'worldview_output/nq_worldview_oct12_18_v2'
    canonical=tmp_path/'worldview_output/nq_worldview'
    assert TwitsService(settings,None,NoSync(),None).worldview_archive.root==legacy.resolve()
    canonical.mkdir(parents=True)
    assert TwitsService(settings,None,NoSync(),None).worldview_archive.root==legacy.resolve()
    (canonical/'manifest.json').write_text('{}')
    assert TwitsService(settings,None,NoSync(),None).worldview_archive.root==canonical.resolve()
    monkeypatch.setenv('NQ_WORLDVIEW_DATASET','custom')
    assert TwitsService(settings,None,NoSync(),None).worldview_archive.root==(tmp_path/'custom').resolve()


async def test_service_worldview_routes_before_storage_keywords_or_paid_judge(tmp_path,monkeypatch):
    src=tmp_path/'analysis';source(src);publish(src,tmp_path/'data/worldview')
    monkeypatch.setenv('NQ_WORLDVIEW_DATASET','data/worldview')
    settings=replace(load_settings(ROOT/'config.yaml'),project_root=tmp_path)
    registry={key:TwitsService(settings.for_channel(key),None,NoSync(),None) for key in settings.channels}
    for svc in registry.values():svc.channel_services=registry
    result=await registry['markettwits'].asset_twits('CME_MINI:NQ1!',channel='marketfeed',view='worldview',
        start='2026-10-12',classification='medium',format='structured',worldview_limit=1)
    assert result['total_count']==3 and result['count']==1 and result['review_pending']
    assert registry['marketfeed'].oil_major_judge is None
    for kw in ({'min_materiality':'high'},{'min_relevance':'direct'},{'major_source':'single'}):
        with pytest.raises(ValueError,match='defaults'):
            await registry['marketfeed'].asset_twits('NQ1!',view='worldview',**kw)
    with pytest.raises(ValueError,match='marketfeed'):await registry['markettwits'].asset_twits('NQ1!',view='worldview')
    with pytest.raises(ValueError,match='NQ1!'):await registry['marketfeed'].asset_twits('UNKNOWN',view='worldview')
    with pytest.raises(ValueError,match='require view=worldview'):await registry['marketfeed'].asset_twits('NQ1!',classification='low')


async def test_mcp_schema_and_threshold_dispatch_without_starting_server(tmp_path,monkeypatch):
    import twits_mcp.config as config
    settings=replace(load_settings(ROOT/'config.yaml'),project_root=tmp_path,database_path=tmp_path/'messages.sqlite3')
    monkeypatch.setattr(config,'load_settings',lambda:settings)
    src=tmp_path/'analysis';source(src);publish(src,tmp_path/'worldview_output/nq_worldview_oct12_18_v2')
    oil_publication(tmp_path)
    si_publication(tmp_path)
    btc_publication(tmp_path)
    gold_publication(tmp_path)
    monkeypatch.delenv('NQ_WORLDVIEW_DATASET',raising=False)
    monkeypatch.delenv('OIL_WORLDVIEW_DATASET',raising=False)
    monkeypatch.delenv('MX_WORLDVIEW_DATASET',raising=False)
    monkeypatch.delenv('SI_WORLDVIEW_DATASET',raising=False)
    monkeypatch.delenv('BTC_WORLDVIEW_DATASET',raising=False)
    monkeypatch.delenv('GOLD_WORLDVIEW_DATASET',raising=False)
    spec=importlib.util.spec_from_file_location('twits_mcp._worldview_mcp_test_server',ROOT/'src/twits_mcp/server.py')
    server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    for svc in server.services.values():svc.synchronizer=NoSync()
    asset_tool = await preserved_asset_tool(server)
    schema = asset_tool.inputSchema
    assert 'worldview' in schema['properties']['view']['enum']
    assert schema['properties']['classification']['default']=='high'
    assert schema['properties']['classification']['enum']==['high','medium','low']
    assert 'BRN1!' in schema['properties']['view']['description']
    assert 'MX1!' in schema['properties']['view']['description']
    assert 'SI1!' in schema['properties']['view']['description']
    assert 'BTCUSD' in schema['properties']['view']['description']
    assert 'GC1!' in schema['properties']['view']['description']
    for instrument in ('NQ1!','BRN1!','MX1!','USDRUB','SI1!','MOEX:SI1!','BTCUSD','GC1!','COMEX:GC1!'):
        for level,count in [('high',2),('medium',3),('low',4)]:
            result=await asset_tool.call_tool('asset_twits',dict(instrument=instrument,channel='all' if instrument not in ('NQ1!','BRN1!') else 'marketfeed',view='worldview',
                start='2026-10-12',end='2026-10-18T23:59:59Z',classification=level,format='structured'))
            data=json.loads(result[0].text)
            assert data['instrument']==('USDRUB' if 'SI1!' in instrument else 'GC1!' if instrument=='COMEX:GC1!' else instrument)
            assert data['total_count']==count and data['review_pending'][0]['classification'] is None
            assert data['sync']['mode']=='worldview_snapshot_only'
    for channel in (None,'marketfeed','markettwits'):
        result=await asset_tool.call_tool('asset_twits',dict(instrument='SI1!',channel=channel,view='worldview',
            start='2026-10-12',end='2026-10-18T23:59:59Z',classification='low',format='structured'))
        data=json.loads(result[0].text)
        assert data['total_count']==(4 if channel is None else 2)
        assert data['channel']==(channel or 'all')

    for channel in (None,'all','marketfeed'):
        result=await asset_tool.call_tool('asset_twits',dict(instrument='BTCUSD',channel=channel,view='worldview',
            start='2026-10-12',end='2026-10-18T23:59:59Z',classification='low',format='structured'))
        data=json.loads(result[0].text)
        assert data['total_count']==4 and data['channel']=='marketfeed'
        assert data['source_channels']==BTC_SOURCES and data['sync']['fetched']==0
    with pytest.raises(ValueError,match='marketfeed'):
        await server.services['markettwits'].asset_twits('BTCUSD',view='worldview',channel='markettwits')
    for channel in (None,'all','marketfeed'):
        result=await asset_tool.call_tool('asset_twits',dict(instrument='GC1!',channel=channel,view='worldview',
            start='2026-10-12',end='2026-10-18T23:59:59Z',classification='low',format='structured'))
        data=json.loads(result[0].text)
        assert data['total_count']==4 and data['channel']=='marketfeed'
        assert data['source_channels']==BTC_SOURCES and data['sync']['fetched']==0
        assert data['worldview_summary']['direction_convention']['positive']=='USD gold price up'
    with pytest.raises(ValueError,match='marketfeed'):
        await server.services['markettwits'].asset_twits('GC1!',view='worldview',channel='markettwits')
