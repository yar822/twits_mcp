from tests.asset_reader_test_support import preserved_asset_tool
import importlib.util
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from twits_mcp.config import load_settings
from twits_mcp.nq_major_archive import NqMajorArchive
from twits_mcp.oil_major import MODEL, digest
from twits_mcp.service import TwitsService

ROOT = Path(__file__).resolve().parents[1]


def publish(root, extra=False):
    root.mkdir(parents=True, exist_ok=True)
    rows=[]
    for i,major in enumerate((True,True,False,None)):
        status='pending' if major is None else 'major' if major else 'minor'
        rows.append(dict(id=f'-1001263412188:{i}', instrument='NQ1!',
            channel='marketfeed',channel_id=-1001263412188,
            ts=f'2026-10-{12+i}T10:00:00Z',publication_time=f'2026-10-{12+i}T10:00:00Z',
            classification_context_cutoff=f'2026-10-{12+i}T11:00:00Z',
            classification_available_at='2026-10-20T16:00:00+00:00',
            classification_availability_status='recorded_processing_time_not_historical',
            relevance={'tier':'direct' if i in (0,3) else 'macro'},
            model=MODEL,classification_model=MODEL,prompt_version='nq-major-v5',
            classification_prompt_version='nq-major-v5',prompt_hash='frozen-hash',
            classification_prompt_hash='frozen-hash',major=major,classification_status=status,
            pending=major is None,pending_reason='Material consequence unclear' if major is None else None,
            decision_source='review_hold' if major is None else 'llm',
            reason='Named new change',new_information='New financing condition',
            credibility='attributed_report',claim_status='unconfirmed',impact_channel='credit',
            direction='not_assessed',actionable=None,novelty_status='update',
            event_id='frozen-event',permalink=f'https://t.me/marketfeed/{i}'))
    if extra:
        rows.append({**rows[0],'id':'-1001263412188:99'})
    write(root,rows)
    return rows


def write(root,rows):
    recipe=dict(instrument='NQ1!',model=MODEL,batch_size=20,profile_version='nq-major-v5',
                start='2026-10-12T00:00:00Z',end_exclusive='2026-10-19T00:00:00Z')
    summary={**recipe,'candidate_messages':len(rows),'source_hash':'frozen-source',
             'prompt_hash':'frozen-hash','counts':dict(Counter(r['classification_status'] for r in rows))}
    for name,obj in [('recipe',recipe),('summary',summary)]:
        (root/f'{name}.json').write_text(json.dumps(obj),encoding='utf8')
    (root/'decisions.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows),encoding='utf8')
    manifest={'recipe_hash':digest(recipe),'source_hash':'frozen-source',
              'output_hashes':{name:digest((root/name).read_bytes().hex()) for name in ('summary.json','decisions.jsonl')}}
    (root/'export_manifest.json').write_text(json.dumps(manifest),encoding='utf8')


def test_period_pagination_pending_and_utc_preserve_frozen_metadata(tmp_path):
    original=publish(tmp_path);reader=NqMajorArchive(tmp_path)
    args=dict(start='2026-10-12T03:00:00+03:00',end='2026-10-18T23:59:59.999999Z',limit=1)
    a=reader.query(**args);b=reader.query(**args,cursor=a['next_cursor'])
    assert a['start']=='2026-10-12T00:00:00Z' and a['timezone']=='UTC'
    assert a['total_count']==2 and a['count']==b['count']==1
    assert a['messages'][0]['id']!=b['messages'][0]['id'] and not b['has_more']
    pending=a['review_pending'][0]
    assert pending['major'] is None and pending['pending'] and pending['classification_status']=='pending'
    assert pending['decision_source']=='review_hold' and pending['pending_reason']
    assert a['major_summary']['pending_updates']==1 and a['major_summary']['minor_updates']==1
    assert a['major_summary']['coverage_complete'] and not a['major_summary']['complete']
    row=a['messages'][0]
    assert row['event_id']=='frozen-event' and row['novelty_status']=='update'
    assert row['impact_channel']=='credit' and row['channel']=='marketfeed'
    assert row['classification_available_at']=='2026-10-20T16:00:00Z'
    assert row['classification_prompt_hash']=='frozen-hash' and row['direction']=='not_assessed'
    row['event_id']='caller-mutated'
    assert reader.query(**args)['messages'][0]['event_id']=='frozen-event'
    assert original[0]['classification_available_at'].endswith('+00:00')
    assert reader.query()['end']=='2026-10-18T23:59:59.999999Z'
    narrow=reader.query(start='2026-10-12',end='2026-10-12T10:00:00Z',min_relevance='direct',format='text')
    assert narrow['count']==1 and 'classification_available_at=2026-10-20T16:00:00Z' in narrow['messages'][0]
    assert narrow['major_summary']['complete'] and narrow['review_pending']==[]


def test_empty_pending_only_and_unavailable_windows_are_distinct(tmp_path):
    publish(tmp_path);reader=NqMajorArchive(tmp_path)
    empty=reader.query(start='2026-10-17',end='2026-10-18')
    assert empty['count']==0 and empty['major_summary']['complete']
    pending=reader.query(start='2026-10-15',end='2026-10-16')
    assert pending['count']==0 and pending['major_summary']['pending_updates']==1
    assert pending['review_pending'] and pending['truncated']
    gap=reader.query(start='2026-08-03',end='2026-10-20')
    assert len(gap['major_summary']['coverage_gaps'])==2
    assert not gap['sync']['requested_range_covered'] and gap['sync']['fetched']==0
    assert gap['major_summary']['new_api_calls']==0


def test_query_bound_cursors_and_dataset_changes(tmp_path):
    publish(tmp_path);reader=NqMajorArchive(tmp_path)
    args=dict(start='2026-10-12',limit=1)
    cursor=reader.query(**args)['next_cursor']
    for change in [dict(min_relevance='direct'),dict(format='text'),dict(end='2026-10-17')]:
        with pytest.raises(ValueError,match='cursor'):
            reader.query(**args,**change,cursor=cursor)
    publish(tmp_path,extra=True)
    with pytest.raises(ValueError,match='cursor'):
        reader.query(**args,cursor=cursor)


@pytest.mark.parametrize('problem',['hash','wrong_asset','wrong_channel','bad_pending','wrong_prompt','bad_time','duplicate','bad_model'])
def test_invalid_exports_fail_closed(tmp_path,problem):
    rows=publish(tmp_path)
    if problem=='hash':
        (tmp_path/'decisions.jsonl').write_text('{}\n')
    else:
        if problem=='wrong_asset':rows[0]['instrument']='BRN1!'
        elif problem=='wrong_channel':rows[0]['channel_id']=-1
        elif problem=='bad_pending':rows[-1]['pending']=False
        elif problem=='wrong_prompt':rows[0]['prompt_hash']='foreign'
        elif problem=='bad_time':rows[0]['classification_context_cutoff']='2026-10-11T00:00:00Z'
        elif problem=='duplicate':rows.append(rows[0])
        else:rows[0]['model']='foreign'
        write(tmp_path,rows)
    with pytest.raises(ValueError):NqMajorArchive(tmp_path).query()


class NoSync:
    async def ensure_range(self,*a,**k):
        pytest.fail('Cached major must not sync Telegram')


async def test_service_routes_nq_before_storage_sync_or_judge(tmp_path,monkeypatch):
    settings=replace(load_settings(ROOT/'config.yaml'),project_root=tmp_path)
    monkeypatch.setenv('NQ_MAJOR_BATCH_DATASET','data/nq')
    publish(tmp_path/'data/nq')
    registry={key:TwitsService(settings.for_channel(key),None,NoSync(),None) for key in settings.channels}
    for service in registry.values():service.channel_services=registry
    result=await registry['markettwits'].asset_twits('CME_MINI:NQ1!',channel='marketfeed',
        start='2026-10-12',end='2026-10-19',view='major',format='structured',major_limit=1)
    assert result['instrument']=='NQ1!' and result['total_count']==2 and result['review_pending']
    assert registry['marketfeed'].oil_major_judge is None
    with pytest.raises(ValueError,match='oil-only'):
        await registry['marketfeed'].asset_twits('NQ1!',view='major',major_source='single')
    with pytest.raises(ValueError,match='marketfeed'):
        await registry['markettwits'].asset_twits('NQ1!',view='major')
    with pytest.raises(ValueError,match='unavailable'):
        await TwitsService(replace(settings.for_channel('marketfeed'),project_root=tmp_path/'missing'),None,NoSync(),None).asset_twits('NQ1!',view='major')


async def test_mcp_schema_and_dispatch_without_starting_server(tmp_path,monkeypatch):
    import twits_mcp.config as config
    settings=replace(load_settings(ROOT/'config.yaml'),project_root=tmp_path,
                     database_path=tmp_path/'messages.sqlite3')
    monkeypatch.setattr(config,'load_settings',lambda:settings)
    publish(tmp_path/'research/major/nq_deepseek20_aug03_v5')
    spec=importlib.util.spec_from_file_location('twits_mcp._nq_mcp_test_server',ROOT/'src/twits_mcp/server.py')
    server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    for service in server.services.values():service.synchronizer=NoSync()
    asset_tool = await preserved_asset_tool(server)
    schema = asset_tool
    assert 'NQ1!' in schema.inputSchema['properties']['view']['description']
    result=await asset_tool.call_tool('asset_twits',dict(instrument='NQ1!',channel='marketfeed',
        start='2026-10-12',end='2026-10-18T23:59:59Z',view='major',format='structured'))
    structured=json.loads(result[0].text)
    assert structured['instrument']=='NQ1!' and structured['total_count']==2
    assert structured['review_pending'][0]['major'] is None
    assert structured['sync']['fetched']==0
