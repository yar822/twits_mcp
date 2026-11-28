from dataclasses import replace
from datetime import timedelta
import json
import sqlite3
import pytest

from tests.test_message_filter_pipeline import baseline,upgrade,msg,CHANNEL,HEADLINE,DIGEST,BASE
from twits_mcp.config import load_settings
from twits_mcp.mapping import InstrumentMapping
from twits_mcp.service import TwitsService
from twits_mcp.sync import HistorySynchronizer
from twits_mcp.message_loader_query import query_messages
from tests.test_channels import ROOT

START=BASE.isoformat();END=(BASE+timedelta(hours=4)).isoformat()


@pytest.fixture
def feed(baseline):
    db,storage,out=upgrade(baseline)
    settings=replace(load_settings(ROOT/'config.yaml').for_channel('marketfeed'),database_path=db,audit_path=out.parent/'audit.csv')
    class Provider:
        def __init__(self):self.requests=[]
        async def iter_range(self,start,end):
            self.requests.append((start,end))
            for row in [msg(1,DIGEST),msg(2,HEADLINE,1),msg(3,HEADLINE,2),msg(4,DIGEST,180),msg(5,HEADLINE,181),msg(6,HEADLINE,182)]:
                if start<=row.message_datetime<=end:yield row
    provider=Provider()
    service=TwitsService(settings,storage,HistorySynchronizer(settings,provider,storage),InstrumentMapping(settings.mapping_path))
    return service,storage,provider


async def test_download_filters_before_pagination_counts_and_raw_compatibility(feed):
    service,storage,provider=feed
    first=await service.get_messages('marketfeed',START,END,limit=1,filtered=True)
    assert first['count']==1 and first['total_matches']==2 and first['has_more']
    assert first['messages'][0]['id'].endswith(':5')
    assert first['messages'][0]['raw_text']==HEADLINE
    assert first['messages'][0]['duplicate_count']==1
    assert first['sync']['duplicate_filter']['processed_total']==3
    assert first['message_filter']['counts']=={'raw_matches':6,'eligible_matches':2,'digest_excluded':2,'duplicate_excluded':2}
    second=await service.get_messages('marketfeed',limit=1,cursor=first['next_cursor'],filtered=True)
    assert second['messages'][0]['id'].endswith(':2') and second['count']==1
    assert not second['has_more']and second['next_cursor']is None and second['total_matches']==2
    raw=await service.get_messages('marketfeed',START,END)
    assert raw['count']==raw['total_matches']==6 and raw['filtered']is False
    assert all('duplicate_count' not in message for message in raw['messages'])
    assert len(provider.requests)==1


async def test_duplicate_count_uses_channel_links_outside_search_window(feed):
    service, storage, _ = feed
    await service.get_messages('marketfeed', START, END, filtered=True)
    original = (BASE + timedelta(minutes=1)).isoformat()
    reprint = (BASE + timedelta(minutes=2)).isoformat()
    result = await service.search_messages(
        'marketfeed', 'Gold climbs', original, original, filtered=True,
    )
    assert result['total_matches'] == 1
    assert result['messages'][0]['duplicate_count'] == 1
    earlier = await service.search_messages(
        'marketfeed', 'Gold climbs', original, original, filtered=True, as_of=original,
    )
    assert earlier['messages'][0]['duplicate_count'] == 0
    boundary = await service.get_messages(
        'marketfeed', original, original, filtered=True, as_of=reprint,
    )
    assert boundary['messages'][0]['duplicate_count'] == 1
    storage.upsert_messages([msg(7, HEADLINE, 183)])
    storage.process_duplicate_pending(CHANNEL)
    latest = await service.get_messages('marketfeed', START, END, filtered=True)
    assert latest['messages'][0]['duplicate_count'] == 2


async def test_duplicate_cutoff_is_inherited_by_cursor(feed):
    service, _, _ = feed
    cutoff = (BASE + timedelta(minutes=1)).isoformat()
    first = await service.get_messages(
        'marketfeed', START, END, limit=1, filtered=True, as_of=cutoff,
    )
    page = await service.get_messages(
        'marketfeed', limit=1, filtered=True, cursor=first['next_cursor'],
    )
    assert page['messages'][0]['duplicate_count'] == 0
    assert page['message_filter']['duplicate_count_as_of'] == cutoff.replace('+00:00', 'Z')
    with pytest.raises(ValueError, match='cursor'):
        await service.get_messages(
            'marketfeed', limit=1, filtered=True, cursor=first['next_cursor'], as_of=END,
        )


async def test_search_filters_literal_text_and_all_excluded_is_empty(feed):
    service,_,_=feed
    raw=await service.search_messages('marketfeed','market news digest',START,END)
    assert raw['total_matches']==2
    clean=await service.search_messages('marketfeed','market news digest',START,END,filtered=True)
    assert clean['count']==clean['total_matches']==0 and not clean['has_more']and clean['next_cursor']is None
    assert clean['message_filter']['counts']['digest_excluded']==2
    clean=await service.search_messages('marketfeed','GOLD CLIMBS',START,END,limit=1,filtered=True)
    assert clean['total_matches']==2 and clean['count']==1
    next_page=await service.search_messages('marketfeed','GOLD CLIMBS',limit=1,cursor=clean['next_cursor'],filtered=True)
    assert next_page['count']==1 and not next_page['has_more']


async def test_cursor_binds_mode_limit_and_results(feed):
    service,storage,provider=feed
    first=await service.get_messages('marketfeed',START,END,limit=1,filtered=True)
    n=len(provider.requests)
    with pytest.raises(ValueError,match='cursor'):
        await service.get_messages('marketfeed',limit=1,cursor=first['next_cursor'])
    assert len(provider.requests)==n
    with pytest.raises(ValueError,match='restart pagination'):
        await service.get_messages('marketfeed',limit=2,cursor=first['next_cursor'],filtered=True)
    storage.upsert_messages([msg(7,'Euro rallies after a surprise monetary policy announcement.',190)])
    storage.process_duplicate_pending(CHANNEL)
    with pytest.raises(ValueError,match='restart pagination'):
        await service.get_messages('marketfeed',limit=1,cursor=first['next_cursor'],filtered=True)


async def test_pending_flags_fail_closed_but_raw_remains_available(feed):
    service,storage,_=feed
    await service.get_messages('marketfeed',START,END)
    storage.upsert_messages([msg(7,'Fresh standalone news.',190)])
    # A normal successful refresh drains this queue; simulate an unfinished job.
    class NoDrain:
        async def ensure_range(self,*args):return {'fetched':0}
    service.synchronizer=NoDrain()
    with pytest.raises(ValueError,match='pending'):
        await service.get_messages('marketfeed',START,END,filtered=True)
    assert (await service.get_messages('marketfeed',START,END))['total_matches']==7


async def test_cursor_rejects_policy_change_and_malformed_binding(feed):
    import base64
    service,storage,provider=feed
    first=await service.get_messages('marketfeed',START,END,limit=1,filtered=True)
    token=json.loads(base64.urlsafe_b64decode(first['next_cursor']))
    broken={**token,'message_filter':'bad'}
    with pytest.raises(ValueError,match='cursor'):
        await service.get_messages('marketfeed',limit=1,filtered=True,cursor=base64.urlsafe_b64encode(json.dumps(broken).encode()).decode())
    with sqlite3.connect(storage.database_path)as c:
        c.execute("UPDATE message_filters_current SET build_id='next-build' WHERE channel_id=?",(CHANNEL,))
        c.execute("UPDATE message_duplicate_filter_state SET build_id='next-build' WHERE channel_id=?",(CHANNEL,))
    with pytest.raises(ValueError,match='restart pagination'):
        await service.get_messages('marketfeed',limit=1,filtered=True,cursor=first['next_cursor'])


async def test_legacy_raw_cursor_without_mode_still_works(feed):
    import base64
    service,_,_=feed
    first=await service.get_messages('marketfeed',START,END,limit=1)
    token=json.loads(base64.urlsafe_b64decode(first['next_cursor']));token.pop('filtered')
    page=await service.get_messages('marketfeed',limit=1,cursor=base64.urlsafe_b64encode(json.dumps(token).encode()).decode())
    assert page['count']==1 and page['total_matches']==6 and not page['filtered']


def test_other_channel_preserves_its_duplicate_only_policy(baseline):
    db,s,out=upgrade(baseline)
    result=query_messages(db,channel_id=2,start=START,end=END)
    assert result['total_matches']==1
    assert result['message_filter']['digest_policy']=='not_applied'
    assert result['message_filter']['counts']['digest_excluded']==0


def test_query_exact_inclusive_boundary_and_unicode_literal(baseline):
    db,s,out=upgrade(baseline)
    text='Straße 100%_ headline with complete original text.'
    s.upsert_messages([msg(4,text,180)]);s.process_duplicate_pending(CHANNEL)
    at=(BASE+timedelta(minutes=180)).isoformat()
    result=query_messages(db,channel_id=CHANNEL,start=at,end=at,query='STRASSE 100%_',limit=1)
    assert result['total_matches']==1 and result['rows'][0]['message']==text
    with sqlite3.connect(db)as c:c.execute("UPDATE message_filters_current SET input_hash='bad' WHERE channel_id=? AND message_id=4",(CHANNEL,))
    with pytest.raises(ValueError,match='Stale'):query_messages(db,channel_id=CHANNEL,start=at,end=at)


async def test_mcp_registration_schema_and_filtered_call(feed,monkeypatch):
    from twits_mcp import server
    service,_,_=feed;monkeypatch.setattr(server,'service',service)
    tools={t.name:t for t in await server.mcp.list_tools()}
    assert 'asset_twits'not in tools
    for name in ('get_messages','search_messages'):
        assert tools[name].inputSchema['properties']['filtered']['default']is False
        response=await server.mcp.call_tool(name,{'channel':'marketfeed','start':START,'end':END,'filtered':True})
        result=response[1]if isinstance(response,tuple)else json.loads(response[0].text)
        assert result['filtered']is True and result['total_matches']==2
    from mcp.server.fastmcp.exceptions import ToolError
    with pytest.raises(ToolError,match='Unknown tool'):
        await server.mcp.call_tool('asset_twits',{'instrument':'GC1!'})
