import json
from dataclasses import replace
from pathlib import Path

import pytest

from twits_mcp.config import load_settings
from twits_mcp.oil_major import MODEL
from twits_mcp.oil_major_archive import OilMajorArchive, coverage_gaps
from twits_mcp.service import TwitsService
from twits_mcp.storage import parse_utc

ROOT = Path(__file__).resolve().parents[1]


def publish(root, extra=False):
    root.mkdir(parents=True,exist_ok=True)
    rows=[]
    for i,major in enumerate((True,True,False,None)):
        rows.append({'id':f'-1001263412188:{i}','ts':f'2026-08-0{i+3}T10:00:00Z',
            'evaluation_available_at':f'2026-08-0{i+3}T11:00:00Z',
            'channel':'supply','channel_id':-1001263412188,
            'relevance':{'tier':'direct' if i==0 else 'macro'},'major':major,
            'new_information':'Terminal interruption','reason':'Named supply disruption',
            'credibility':'attributed_report','claim_status':'unconfirmed',
            'permalink':f'https://t.me/marketfeed/{i}'})
    if extra:
        rows.append({**rows[0],'id':'-1001263412188:99'})
    summary={'exports_written':True,'all_windows_attempted':True,'dry_run':False,
        'instrument':'BRN1!','channel':'marketfeed','model':MODEL,'batch_size':20,
        'start':'2026-08-03T00:00:00Z','end':'2026-10-20T11:44:14Z',
        'total_messages':len(rows),'counts':{'major':2+int(extra),'minor':1,'pending':1},
        'weekly':[{'start':'2026-08-03T00:00:00Z','end':'2026-10-20T11:44:14Z'}]}
    (root/'summary.json').write_text(json.dumps(summary),encoding='utf8')
    (root/'decisions.jsonl').write_text(''.join(json.dumps(d)+'\n' for d in rows),encoding='utf8')
    return summary


def test_full_history_pagination_counts_and_information_timestamps(tmp_path):
    publish(tmp_path)
    reader=OilMajorArchive(tmp_path)
    query={'start':'2026-08-03','end':'2026-10-20T11:44:14Z','limit':1}
    a=reader.query(**query)
    b=reader.query(**query,cursor=a['next_cursor'])
    assert a['count']==b['count']==1 and a['total_count']==2
    assert a['messages'][0]['id']!=b['messages'][0]['id']
    assert not b['has_more'] and b['next_cursor'] is None
    assert len(a['review_pending'])==1 and a['review_pending'][0]['major'] is None
    assert a['major_summary']['minor_updates']==1
    assert a['major_summary']['coverage_complete'] and not a['major_summary']['complete']
    assert a['major_summary']['new_api_calls']==0
    assert a['messages'][0]['channel']=='marketfeed'
    assert a['messages'][0]['impact_channel']=='supply'
    assert a['messages'][0]['evaluation_available_at'].endswith('11:00:00Z')
    assert a['messages'][0]['direction']=='not_assessed'
    assert a['messages'][0]['classification_available_at'] is None
    assert a['messages'][0]['classification_context_cutoff']==a['messages'][0]['evaluation_available_at']
    assert a['review_pending'][0]['pending'] and a['review_pending'][0]['classification_status']=='pending'
    assert a['major_summary']['metadata_version']=='oil-major-metadata-v1'


def test_default_cutoff_direct_filter_and_text_keep_availability(tmp_path):
    published=publish(tmp_path); reader=OilMajorArchive(tmp_path)
    assert reader.query()['end']==published['end']
    result=reader.query(start='2026-08-03',min_relevance='direct',format='text')
    assert result['total_count']==1
    assert 'available_at=2026-08-03T11:00:00Z' in result['messages'][0]
    with pytest.raises(ValueError,match='weak'):
        reader.query(min_relevance='weak')


def test_empty_covered_window_is_distinct_from_unclassified_interval(tmp_path):
    publish(tmp_path);reader=OilMajorArchive(tmp_path)
    empty=reader.query(start='2026-09-01',end='2026-09-02')
    assert empty['count']==0 and empty['major_summary']['complete']
    outside=reader.query(start='2026-07-01',end='2026-11-01')
    assert outside['count']==2 and outside['truncated']
    assert len(outside['major_summary']['coverage_gaps'])==2
    assert outside['sync']['fetched']==0 and not outside['sync']['requested_range_covered']
    gaps=coverage_gaps(parse_utc('2026-08-01T00:00:00Z'),parse_utc('2026-08-04T00:00:00Z'),
        [(parse_utc('2026-08-01T00:00:00Z'),parse_utc('2026-08-01T23:59:59.999999Z')),
         (parse_utc('2026-08-03T00:00:00Z'),parse_utc('2026-08-04T00:00:00Z'))])
    assert gaps==[{'from':'2026-08-02T00:00:00Z','to':'2026-08-02T23:59:59.999999Z'}]


def test_cursor_cannot_cross_queries_or_changed_datasets(tmp_path):
    publish(tmp_path);reader=OilMajorArchive(tmp_path)
    args={'start':'2026-08-03','limit':1}
    cursor=reader.query(**args)['next_cursor']
    with pytest.raises(ValueError,match='cursor'):
        reader.query(**args,cursor=cursor,min_relevance='direct')
    publish(tmp_path,extra=True)
    with pytest.raises(ValueError,match='cursor'):
        reader.query(**args,cursor=cursor)
    for bad in ('bad token','e30='):
        with pytest.raises(ValueError,match='cursor'):
            reader.query(**args,cursor=bad)


def test_event_roots_are_computed_before_period_filtering_and_pagination(tmp_path):
    publish(tmp_path)
    path=tmp_path/'decisions.jsonl'
    rows=[json.loads(line) for line in path.read_text().splitlines()]
    rows[1].update(novelty='meaningful_update', repeat_of=rows[0]['id'])
    path.write_text(''.join(json.dumps(d)+'\n' for d in rows),encoding='utf8')
    reader=OilMajorArchive(tmp_path)
    wide=reader.query(start='2026-08-03',limit=1)
    narrow=reader.query(start='2026-08-04',end='2026-08-04T23:59:59Z')
    page=reader.query(start='2026-08-03',limit=1,cursor=wide['next_cursor'])
    event=wide['messages'][0]['event_id']
    assert event==narrow['messages'][0]['event_id']==page['messages'][0]['event_id']
    assert narrow['messages'][0]['event_first_headline_id']==rows[0]['id']


def test_unpublished_or_inconsistent_dataset_never_falls_back_to_judging(tmp_path):
    reader=OilMajorArchive(tmp_path)
    with pytest.raises(ValueError,match='unavailable'):
        reader.query()
    summary=publish(tmp_path)
    summary['total_messages']+=1
    (tmp_path/'summary.json').write_text(json.dumps(summary))
    with pytest.raises(ValueError,match='does not match'):
        reader.query()


async def test_service_delegates_to_collected_cache_without_sync_or_judge(tmp_path):
    settings=replace(load_settings(ROOT/'config.yaml'),project_root=tmp_path)
    publish(tmp_path/'research/major/oil_deepseek20_aug03')
    class NoSync:
        async def ensure_range(self,*args):
            raise AssertionError('Collected view must not contact Telegram')
    registry={key:TwitsService(settings.for_channel(key),None,NoSync(),None) for key in settings.channels}
    for service in registry.values():service.channel_services=registry
    result=await registry['markettwits'].asset_twits('BRN1!',channel='marketfeed',
        start='2026-08-03',end='2026-10-20T11:44:14Z',view='major',format='structured',major_limit=1)
    assert result['major_source']=='batch20' and result['total_count']==2
    assert result['count']==1 and result['has_more']
    assert registry['marketfeed'].oil_major_judge is None
