from collections import Counter
from dataclasses import replace
import hashlib
import importlib.util
import json
from pathlib import Path
import socket

import pytest

from worldview_create import background_evidence as reader, background_publication
from worldview_create.background import get_asset_background
from twits_mcp import config
from twits_mcp.mapping import InstrumentMapping
from twits_mcp.service import TwitsService
from twits_mcp.storage import MessageStorage


@pytest.fixture
def dataset(tmp_path,monkeypatch):
    monkeypatch.setattr(reader,'PROJECT',tmp_path)
    folder=tmp_path/'dataset';folder.mkdir()
    rows=[]
    for ident,decision,at in [(1,'include','2026-08-28T00:00:00Z'),
        (2,'uncertain','2026-08-28T12:00:00Z'),(3,'exclude','2026-08-28T13:00:00Z'),
        (4,'include','2026-08-28T23:59:59.999999Z')]:
        text=f'Original source {ident}: Gold response and policy context.'
        rows.append({'source_id':f'marketfeed:{ident}','publication_time':at,'text':text,
            'source_text_sha256':hashlib.sha256(text.encode()).hexdigest(),
            'decision':decision,'reason':'Saved original model reasoning.',
            'origin_prompt_version':'generic_asset_v6_2_1_draft',
            'permalink':f'https://t.me/marketfeed/{ident}',
            'selection_available_at_utc':'2026-10-27T00:00:00Z',
            'execution_request_id':'original-request','cache_path':'original/cache.json',
            'provenance':{'kind':'new_inference'},
            'consolidation_provenance':{'source_run_records':[{'run_id':'original','line_number':ident}]}})
    (folder/'decisions.jsonl').write_text(''.join(json.dumps(r)+'\n' for r in rows))
    summary={'sources':4,'counts':dict(Counter(r['decision'] for r in rows)), 'pending':0,
        'prompt':'generic_asset_v6_2_1_draft','pipeline':'source-evidence-selection-v2.11',
        'filter':'gold-evidence-candidates-v2.5','backend':'zcode_cli','model':'GLM-5.3',
        'reasoning_effort':'low','dataset_version':'test-v3'}
    coverage={'processed_start_inclusive_utc':'2026-08-28T00:00:00Z',
        'processed_through_inclusive_utc':'2026-08-28T23:59:59.999999Z','processing_pending':0}
    for name,value in [('summary.json',summary),('coverage.json',coverage),('judgment_contract.json',{})]:
        (folder/name).write_text(json.dumps(value))
    sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    (folder/'manifest.json').write_text(json.dumps({'status':'complete','dataset_version':'test-v3',
        'files':{p.name:sha(p) for p in folder.iterdir()}}))
    version=tmp_path/reader.MANIFEST;version.parent.mkdir(parents=True)
    version.write_text(json.dumps({'revision':'test-v3-r1','dataset_version':'test-v3',
        'dataset_manifest':{'path':'dataset/manifest.json','sha256':sha(folder/'manifest.json')}}))
    return folder


def query(**kwargs):
    args={'database':Path('never-open.sqlite3'),'instrument':'GC1!','channel':'marketfeed',
        'channel_id':-1001263412188,'username':'marketfeed','start':'2026-08-28',
        'end':'2026-08-28T23:59:59.999999Z','as_of':'2026-08-29'}
    args.update(kwargs)
    return get_asset_background(**args)


def test_default_gold_is_readonly_strict_includes_with_original_provenance(dataset,monkeypatch):
    def forbidden(*args,**kwargs):
        pytest.fail('V3 must not open SQLite or network')
    monkeypatch.setattr('sqlite3.connect',forbidden)
    monkeypatch.setattr(socket,'create_connection',forbidden)
    result=query()
    assert result['background_version']=='v3'
    assert [r['source_id'] for r in result['messages']]==['marketfeed:4','marketfeed:1']
    assert result['source_status_counts']=={'include':2,'uncertain':1,'exclude':1}
    assert result['processing_pending_count']==0 and result['review_pending']==[]
    assert result['coverage']['complete']
    assert result['new_model_calls']==result['telegram_fetches']==0
    row=result['messages'][0]
    assert row['reason_type']=='llm_summary' and row['explanation_spans']==[]
    assert row['selection_available_at_utc']=='2026-10-27T00:00:00Z'
    assert row['consolidation_provenance']['source_run_records'][0]['line_number']==4


def test_boundaries_offsets_and_publication_asof_not_judgment_availability(dataset):
    assert query(end='2026-08-28T00:00:00Z')['count']==1
    assert query(as_of='2026-08-28T00:00:00Z')['count']==0
    assert query(start='2026-08-28T03:00:00+03:00')['count']==2
    result=query(as_of='2026-08-27')
    assert result['count']==0 and result['coverage']['effective_end'] is None
    assert result['coverage']['complete']


def test_gaps_are_classification_coverage_not_later_raw_archive(dataset):
    result=query(start='2026-08-27',end='2026-08-30',as_of='2026-08-31')
    assert result['coverage']['gaps']==[
        {'start':'2026-08-27T00:00:00Z','end':'2026-08-27T23:59:59.999999Z'},
        {'start':'2026-08-29T00:00:00Z','end':'2026-08-30T00:00:00Z'}]
    assert not result['coverage']['complete']


@pytest.mark.parametrize('filename',['manifest.json','decisions.jsonl','coverage.json'])
def test_modified_dataset_fails_without_fallback(dataset,filename):
    path=dataset/filename
    path.write_text(path.read_text()+' ')
    with pytest.raises(ValueError,match='changed'):
        query()


@pytest.mark.parametrize('changes',[{'start':'bad'},{'start':'2026-08-30'},
    {'version':'v3','instrument':'BTCUSD'},{'version':'v3','channel':'markettwits'},
    {'version':'v3','channel_id':123}])
def test_invalid_or_unsupported_explicit_requests(dataset,changes):
    with pytest.raises(ValueError):
        query(**changes)


def test_other_assets_keep_pattern_default(tmp_path):
    storage=MessageStorage(tmp_path/'archive.sqlite3')
    result=query(database=storage.database_path,instrument='BTCUSD')
    assert result['background_version']=='v1'


async def test_service_normalization_and_mcp_omitted_version(dataset,tmp_path,monkeypatch):
    monkeypatch.setattr(background_publication, 'read_index', lambda project: ({'gold_marketfeed_default': 'v3'}, None))
    root=Path(__file__).resolve().parents[1]
    settings=replace(config.load_settings(root/'config.yaml'),database_path=tmp_path/'archive.sqlite3')
    storage=MessageStorage(settings.database_path)
    class NoSync:
        def __getattr__(self,name):
            raise AssertionError('No synchronization on background read')
    services={key:TwitsService(settings.for_channel(key),storage,NoSync(),InstrumentMapping(settings.mapping_path))
              for key in settings.channels}
    for service in services.values():service.channel_services=services
    result=services['markettwits'].get_asset_background('COMEX:GC1!','marketfeed','2026-08-28','2026-08-29','2026-08-29')
    assert result['background_version']=='v3' and result['count']==2
    monkeypatch.setattr(config,'load_settings',lambda:settings)
    spec=importlib.util.spec_from_file_location('twits_mcp._background_v3_test',root/'src/twits_mcp/server.py')
    server=importlib.util.module_from_spec(spec);spec.loader.exec_module(server)
    result=await server.mcp.call_tool('get_asset_background',{'instrument':'GC1!','channel':'marketfeed',
        'start':'2026-08-28','end':'2026-08-29','as_of':'2026-08-29'})
    assert json.loads(result[0].text)['background_version']=='v3'


def test_actual_pinned_dataset_counts_and_five_price_only_regressions():
    result=query(start='2025-03-01',end='2026-10-20T11:44:14.977930Z',as_of='2026-10-21')
    assert result['count']==553 and result['coverage']['complete']
    assert result['source_status_counts']=={'exclude':2784,'include':553,'uncertain':142}
    excluded={809709,809776,809779,809785,809806}
    assert not excluded & {int(r['source_id'].split(':')[-1]) for r in result['messages']}
    assert query(start='2025-03-01',end='2026-10-20T23:59:59Z',as_of='2026-10-21')['coverage']['gaps']


def test_background_defense_excludes_mislabeled_digest_before_return(dataset,monkeypatch):
    version,data=reader.load_dataset()
    data['decisions.jsonl'][0]['text']='Market News Digest\n\nGold rose after CPI.\n\nOil fell after inventory data.'
    monkeypatch.setattr(reader,'load_dataset',lambda:(version,data))
    result=query()
    assert result['count']==1
    assert result['source_status_counts']=={'include':1,'exclude':2,'uncertain':1}


def test_filtered_snapshot_matches_accepted_excel_without_sql_or_network(monkeypatch):
    monkeypatch.setattr('sqlite3.connect',lambda *a,**kw:pytest.fail('Frozen read must not open SQL'))
    monkeypatch.setattr(socket,'create_connection',lambda *a,**kw:pytest.fail('Frozen read must not use network'))
    result=query(start='2025-03-01',end='2026-10-20T11:44:14.977930Z',as_of='2026-10-21')
    assert result['rule_version']=='v3-evidence-v621-r5'
    assert result['message_filter']['counts']=={'keep':553,'digest':42,'duplicate':24}
    assert result['message_filter']['threshold_percent']==80
    assert result['message_filter']['window_minutes']==120
    selected={r['source_id'] for r in result['messages']}
    assert 'marketfeed:821550' in selected
    assert 'marketfeed:1037241' not in selected
    assert len(result['display_exclusions'])==66


def test_frozen_filter_snapshot_tampering_fails_closed(monkeypatch):
    original=Path.read_bytes
    def changed(path):
        raw=original(path)
        return raw+b' ' if path.name=='message_filters.json' else raw
    monkeypatch.setattr(Path,'read_bytes',changed)
    with pytest.raises(ValueError,match='filter snapshot changed'):
        query()
