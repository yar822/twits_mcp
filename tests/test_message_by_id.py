import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from twits_mcp.models import ChannelMessage
from twits_mcp.service import TwitsService
from twits_mcp.storage import MessageStorage


class NoExternalWork:
    def __getattr__(self,name):
        raise AssertionError('Lookup must not call synchronization/models: '+name)


@pytest.fixture
def services(tmp_path):
    storage=MessageStorage(tmp_path/'archive.sqlite3')
    source_text='ICYMI: #Gold falls after CME margin change.\n"Full text" 🟡\nhttps://example.com/source'
    at=datetime(2025,12,29,18,6,31,tzinfo=timezone(timedelta(hours=3)))
    storage.upsert_messages([
        ChannelMessage(-1001,855763,at,source_text,12,('#Gold',),('https://example.com/source',)),
        ChannelMessage(-1002,855763,at,'Different source, same ID',3,()),
        ChannelMessage(-1002,900000,at,'Only in markettwits',1,()),
    ])
    values={}
    for source,channel_id in [('marketfeed',-1001),('markettwits',-1002)]:
        service=TwitsService.__new__(TwitsService)
        service.settings=SimpleNamespace(default_channel=source,channel_id=channel_id,channel_username=source)
        service.storage=storage;service.synchronizer=NoExternalWork();service.oil_major_judge=NoExternalWork()
        values[source]=service
    for service in values.values():service.channel_services=values
    return values,source_text


def test_exact_source_and_id_return_full_unmodified_text_and_utc(services):
    values,text=services
    response=values['markettwits'].get_message_by_id('marketfeed',855763)
    assert response['found']
    message=response['message']
    assert message['text']==text
    assert message['source']=='marketfeed' and message['source_id']==855763
    assert message['publication_time']=='2025-12-29T15:06:31Z'
    assert message['permalink']=='https://t.me/marketfeed/855763'
    assert message['hashtags']==['#Gold'] and message['urls']==['https://example.com/source']
    assert response['telegram_fetches']==response['new_model_calls']==0
    assert values['marketfeed'].get_message_by_id('markettwits',855763)['message']['text']=='Different source, same ID'


def test_missing_message_never_falls_back_to_another_source(services):
    values,_=services
    result=values['markettwits'].get_message_by_id('marketfeed',900000)
    assert result['found'] is False and result['message'] is None
    assert result['source']=='marketfeed' and result['message_id']==900000
    assert result['telegram_fetches']==0


@pytest.mark.parametrize('source',['','all','unknown','@marketfeed',None])
def test_source_is_required_and_exact(services,source):
    with pytest.raises(ValueError):services[0]['markettwits'].get_message_by_id(source,855763)


@pytest.mark.parametrize('ident',[0,-1,True,1.0,'855763',2**63])
def test_invalid_ids_rejected_before_storage(services,ident):
    with pytest.raises(ValueError):services[0]['marketfeed'].get_message_by_id('marketfeed',ident)


def test_lookup_uses_read_only_connection_without_topic_or_text_processing(services,monkeypatch):
    values,text=services;storage=values['marketfeed'].storage
    def forbidden(*args,**kwargs):raise AssertionError('Write-capable connection/topic processing is forbidden')
    monkeypatch.setattr(storage,'_connect',forbidden)
    monkeypatch.setattr(storage,'ensure_topics',forbidden)
    assert values['marketfeed'].get_message_by_id('marketfeed',855763)['message']['text']==text


def test_mcp_registration_and_call_with_required_source_and_id(services,monkeypatch):
    from twits_mcp import server
    monkeypatch.setattr(server,'service',services[0]['markettwits'])
    async def check():
        tool=next(t for t in await server.mcp.list_tools()if t.name=='get_message_by_id')
        assert set(tool.inputSchema['required'])=={'source','message_id'}
        result=await server.mcp.call_tool('get_message_by_id',{'source':'marketfeed','message_id':855763})
        structured=result[1] if isinstance(result,tuple) else json.loads(result[0].text)
        assert structured['found'] and structured['message']['text']==services[1]
        missing=await server.mcp.call_tool('get_message_by_id',{'source':'marketfeed','message_id':900000})
        missing_data=missing[1] if isinstance(missing,tuple) else json.loads(missing[0].text)
        assert missing_data['found'] is False
    asyncio.run(check())
