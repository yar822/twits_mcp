from dataclasses import replace
import json
from pathlib import Path

import pytest

from twits_mcp import config, workflow_settings
from twits_mcp.mapping import InstrumentMapping
from twits_mcp.service import TwitsService
from worldview_create import background_publication as store


def publish_fixture(project, revision, identifier, instrument='GC1!'):
    folder = project / revision
    folder.mkdir()
    text = f'Original Gold headline {identifier}'
    row = dict(source_id=f'marketfeed:{identifier}', publication_time='2026-10-20T01:00:00Z',
               text=text, source_text_sha256=workflow_settings.digest(text.encode()),
               decision='include', reason='Reported measured Gold flow.',
               execution_request_id='request-id', selection_available_at_utc='2026-11-11T01:00:00Z',
               permalink=f'https://t.me/marketfeed/{identifier}')
    decisions = folder / 'decisions.jsonl'
    decisions.write_text(json.dumps(row) + '\n', encoding='utf8')
    def ref(path):
        return dict(path=path.relative_to(project).as_posix(), sha256=workflow_settings.digest(path.read_bytes()))
    scope = dict(start_utc='2026-10-20T00:00:00Z', end_exclusive_utc='2026-10-21T00:00:00Z')
    summary = folder / 'summary.json'
    summary.write_bytes(workflow_settings.encoded(dict(
        scope=scope, files={'decisions.jsonl': ref(decisions)['sha256']}, pending=0, candidate_count=1,
        counts={'include': 1}, prompt='generic_asset_v6_2_9_draft', candidate_preparation='v3.4',
        backend='zcode_cli', model='GLM-5.3', reasoning='low')))
    descriptor = folder / 'publication.json'
    descriptor.write_bytes(workflow_settings.encoded(dict(
        schema=store.SCHEMA if instrument == 'GC1!' else store.ASSET_SCHEMA,
        status='complete', revision=revision, instrument=instrument, channel='marketfeed',
        channel_id=-1001263412188, scope=scope, published_at_utc='2026-11-11T02:00:00Z',
        run_id='test-run', pipeline_version='test-runner', summary=ref(summary), decisions=ref(decisions),
        message_filter={'digest_version': 'marketfeed-digest-v2-structure'})))
    return {'active_revision': revision, 'snapshot': ref(descriptor)}


def test_same_service_hot_loads_new_pointer_and_checks_hashes(tmp_path):
    first = publish_fixture(tmp_path, 'v4-first', 1)
    second = publish_fixture(tmp_path, 'v4-second', 2)
    index_path = tmp_path / store.INDEX
    index_path.parent.mkdir(parents=True)
    index = {'gold_marketfeed_default': 'v4', 'v3': {'active_revision': store.LEGACY_REVISION}}
    index_path.write_bytes(workflow_settings.encoded({**index, 'v4': first}))
    cfg = config.load_settings(Path(__file__).resolve().parents[1] / 'config.yaml').for_channel('marketfeed')
    cfg = replace(cfg, project_root=tmp_path, database_path=tmp_path / 'missing.sqlite3')
    service = TwitsService(cfg, None, None, InstrumentMapping(cfg.mapping_path))
    def read(version=None, as_of='2026-10-21'):
        return service.get_asset_background('COMEX:GC1!', 'marketfeed', '2026-10-20',
                                            '2026-10-20T23:59:59.999999Z', as_of, version)
    assert read()['messages'][0]['source_id'] == 'marketfeed:1'
    assert read()['messages'][0]['duplicate_count'] is None
    assert read()['duplicate_count_status']['available'] is False
    index_path.write_bytes(workflow_settings.encoded({**index, 'v4': second}))
    assert read()['messages'][0]['source_id'] == 'marketfeed:2'
    assert read('v4')['dataset']['revision'] == 'v4-second'
    assert read(as_of='2026-10-20T01:00:00Z')['count'] == 0
    data = tmp_path / 'v4-second' / 'decisions.jsonl'
    data.write_bytes(data.read_bytes() + b' ')
    with pytest.raises(ValueError, match='decisions changed'):
        read()


def test_btc_and_gold_defaults_are_isolated_and_hot_loaded(tmp_path):
    from twits_mcp.worldview_toolkit import _background_versions
    gold = publish_fixture(tmp_path, 'v4-gold', 1)
    first = publish_fixture(tmp_path, 'v4-btc-first', 2, 'BTCUSD')
    second = publish_fixture(tmp_path, 'v4-btc-second', 3, 'BTCUSD')
    path = tmp_path / store.INDEX; path.parent.mkdir(parents=True)
    index = dict(gold_marketfeed_default='v4', v4=gold,
        v3={'active_revision':store.LEGACY_REVISION},
        v1={'active_revision':'v1-patterns-r4','method':'patterns','rule_version':'test'},
        asset_publications={'BTCUSD/marketfeed':dict(instrument='BTCUSD',channel='marketfeed',
            channel_id=store.BTC_SCOPE[2],default_version='v4',v4=first)})
    path.write_bytes(workflow_settings.encoded(index))
    cfg = config.load_settings(Path(__file__).resolve().parents[1] / 'config.yaml').for_channel('marketfeed')
    service = TwitsService(replace(cfg,project_root=tmp_path,database_path=tmp_path/'absent.db'),None,None,InstrumentMapping(cfg.mapping_path))
    def read(asset='BTCUSD', **kw):
        return service.get_asset_background(asset,'marketfeed','2026-10-20','2026-10-20T23:59:59.999999Z',kw.get('as_of','2026-10-21'),kw.get('version'))
    assert read()['messages'][0]['source_id'] == 'marketfeed:2'
    assert read('GC1!')['messages'][0]['source_id'] == 'marketfeed:1'
    assert read(as_of='2026-10-20T01:00:00Z')['count'] == 0
    listing = _background_versions(tmp_path,'btc',{'marketfeed':store.BTC_SCOPE[2]})['assets'][0]
    assert listing['default_version'] == read()['background_version'] == 'v4'
    assert next(v for v in listing['versions'] if v['is_default'])['snapshot_id'] == read()['rule_version']
    assert 'messages' not in json.dumps(listing)
    index['asset_publications']['BTCUSD/marketfeed']['v4'] = second
    path.write_bytes(workflow_settings.encoded(index))
    assert read()['messages'][0]['source_id'] == 'marketfeed:3'
    assert read('GC1!')['messages'][0]['source_id'] == 'marketfeed:1'
    listing = _background_versions(tmp_path,'btc',{'marketfeed':store.BTC_SCOPE[2]})['assets'][0]
    assert next(v for v in listing['versions'] if v['is_default'])['snapshot_id'] == 'v4-btc-second'
    index['asset_publications']['BTCUSD/marketfeed']['v4'] = gold
    path.write_bytes(workflow_settings.encoded(index))
    with pytest.raises(ValueError,match='another instrument'):
        read()
    with pytest.raises(ValueError,match='binding mismatch'):
        _background_versions(tmp_path,'btc',{'marketfeed':store.BTC_SCOPE[2]})
    assert store.default_version(index,('BRN1!','marketfeed',store.BTC_SCOPE[2])) == 'v1'


def test_btc_partial_day_does_not_claim_future_coverage(tmp_path):
    entry = publish_fixture(tmp_path,'v4-btc-partial',2,'BTCUSD')
    descriptor_path = tmp_path / entry['snapshot']['path']
    descriptor = json.loads(descriptor_path.read_bytes())
    descriptor['observed_through_exclusive_utc'] = '2026-10-20T12:00:00Z'
    descriptor_path.write_bytes(workflow_settings.encoded(descriptor))
    entry['snapshot']['sha256'] = workflow_settings.digest(descriptor_path.read_bytes())
    index = {'asset_publications':{'BTCUSD/marketfeed':{'v4':entry}}}
    result = store.get_asset_background(*store.BTC_SCOPE,'2026-10-20','2026-10-20T23:59:59Z','2026-10-21',index=index,project=tmp_path)
    assert result['count'] == 1
    assert not result['coverage']['complete']
    assert result['coverage']['gaps'][0]['start'] == '2026-10-20T12:00:00Z'
    assert result['new_model_calls'] == result['telegram_fetches'] == 0


def test_btc_promotion_cas_idempotence_and_gold_preservation(tmp_path, monkeypatch):
    from twits_mcp import background_promotion_btc_v1 as promotion
    from worldview_create.background import instant
    gold = publish_fixture(tmp_path,'v4-gold',1)
    fixture = publish_fixture(tmp_path,'v4-btc-input',2,'BTCUSD')
    descriptor = json.loads((tmp_path / fixture['snapshot']['path']).read_bytes())
    summary = json.loads((tmp_path / descriptor['summary']['path']).read_bytes())
    summary['lineage'] = {}
    monkeypatch.setattr(promotion,'validate',lambda *a,**k:(summary,tmp_path/descriptor['decisions']['path'],instant('2026-10-21'),descriptor['message_filter']))
    path = tmp_path / store.INDEX; path.parent.mkdir(parents=True)
    initial = dict(gold_marketfeed_default='v4',v4=gold,v3={'active_revision':store.LEGACY_REVISION},unrelated={'keep':True})
    path.write_bytes(workflow_settings.encoded(initial))
    args = dict(reason='Publish authorized BTC',project=tmp_path)
    with pytest.raises(ValueError,match='index changed'):
        promotion.publish(tmp_path,'v4-btc-published',expected_index_sha256='wrong',**args)
    assert json.loads(path.read_bytes()) == initial
    first = promotion.publish(tmp_path,'v4-btc-published',expected_index_sha256=store.read_index(tmp_path)[1],**args)
    index, identity = store.read_index(tmp_path)
    assert {k:v for k,v in index.items() if k!='asset_publications'} == initial
    assert store.default_version(index,store.BTC_SCOPE) == 'v4'
    journal = tmp_path / promotion.JOURNAL
    before = journal.read_bytes()
    assert promotion.publish(tmp_path,'v4-btc-published',expected_index_sha256=identity,**args) == first
    assert journal.read_bytes() == before


def mx_fixture(project, revision, number, source):
    entry=publish_fixture(project,revision+'-'+source,number,'MX1!')
    path=project/entry['snapshot']['path'];descriptor=json.loads(path.read_bytes())
    decisions=project/descriptor['decisions']['path'];row=json.loads(decisions.read_text())
    row.update(source_id=f'{source}:{number}',permalink=f'https://t.me/{source}/{number}')
    decisions.write_text(json.dumps(row)+'\n')
    descriptor.update(revision=revision,channel=source,channel_id=dict((s[1],s[2]) for s in store.MX_SCOPES)[source])
    descriptor['message_filter']['deduplication_enabled']=source!='markettwits'
    descriptor['decisions']['sha256']=workflow_settings.digest(decisions.read_bytes())
    summary_path=project/descriptor['summary']['path'];summary=json.loads(summary_path.read_bytes())
    summary['files']['decisions.jsonl']=descriptor['decisions']['sha256'];summary_path.write_bytes(workflow_settings.encoded(summary))
    descriptor['summary']['sha256']=workflow_settings.digest(summary_path.read_bytes());path.write_bytes(workflow_settings.encoded(descriptor))
    entry.update(active_revision=revision,snapshot=dict(path=path.relative_to(project).as_posix(),sha256=workflow_settings.digest(path.read_bytes())))
    return entry


def test_mx_combined_sources_metadata_hotload_and_channel_identity(tmp_path):
    from twits_mcp.worldview_toolkit import _background_versions
    entries={s[1]:mx_fixture(tmp_path,'v4-mx-first',1,s[1]) for s in store.MX_SCOPES}
    path=tmp_path/store.INDEX;path.parent.mkdir(parents=True)
    index=dict(v3={'active_revision':store.LEGACY_REVISION},
        v1={'active_revision':'v1-patterns-r4','method':'patterns','rule_version':'test'},asset_publications={})
    for instrument,source,channel_id in store.MX_SCOPES:
        index['asset_publications'][instrument+'/'+source]=dict(instrument=instrument,channel=source,channel_id=channel_id,default_version='v4',v4=entries[source])
    path.write_bytes(workflow_settings.encoded(index))
    cfg=config.load_settings(Path(__file__).resolve().parents[1]/'config.yaml')
    service=TwitsService(replace(cfg,project_root=tmp_path,database_path=tmp_path/'absent.db'),None,None,InstrumentMapping(cfg.mapping_path))
    service.channel_services={source:TwitsService(replace(cfg.for_channel(source),project_root=tmp_path,
        database_path=tmp_path/'absent.db'),None,None,InstrumentMapping(cfg.mapping_path)) for source in entries}
    def read(channel='all',**kw):return service.get_asset_background('MOEX:MX1!',channel,'2026-10-20','2026-10-20T23:59:59Z',kw.get('as_of','2026-10-21'),kw.get('version'))
    result=read();assert result['count']==2
    assert {m['source_id'] for m in result['messages']}=={'markettwits:1','marketfeed:1'}
    assert read('markettwits')['messages'][0]['duplicate_count']==0
    assert result['dataset']['source_count']==2
    listing=_background_versions(tmp_path,'mx',{s[1]:s[2] for s in store.MX_SCOPES})
    combined=next(r for r in listing['assets'] if r['channel']=='all')
    assert combined['versions'][0]['counts']['selected']==result['count']
    assert 'messages' not in json.dumps(listing)
    assert read(as_of='2026-10-20T01:00:00Z')['count']==0
    with pytest.raises(ValueError,match='requires v4'):read(version='v1')
    for source in entries:
        index['asset_publications']['MX1!/'+source]['v4']=mx_fixture(tmp_path,'v4-mx-second',2,source)
    path.write_bytes(workflow_settings.encoded(index))
    assert {m['source_id'] for m in read()['messages']}=={'markettwits:2','marketfeed:2'}
    index['asset_publications']['MX1!/markettwits']['v4']=index['asset_publications']['MX1!/marketfeed']['v4']
    path.write_bytes(workflow_settings.encoded(index))
    with pytest.raises(ValueError,match='another instrument/source'):read()


@pytest.mark.parametrize('publisher_version',['v1','v2'])
def test_mx_publisher_atomic_sources_cas_idempotence(tmp_path,monkeypatch,publisher_version):
    import importlib
    promotion=importlib.import_module('twits_mcp.background_promotion_mx_'+publisher_version)
    data={}
    for source in ['markettwits','marketfeed']:
        entry=mx_fixture(tmp_path,'v4-mx-input',1,source)
        descriptor=json.loads((tmp_path/entry['snapshot']['path']).read_bytes())
        summary=json.loads((tmp_path/descriptor['summary']['path']).read_bytes());summary.pop('files');summary['lineage']={}
        rows=[json.loads((tmp_path/descriptor['decisions']['path']).read_text())]
        data[source]=dict(rows=rows,summary=summary,observed='2026-10-21T00:00:00Z',message_filter=descriptor['message_filter'],channel_id=descriptor['channel_id'])
    monkeypatch.setattr(promotion,'validate',lambda *a,**k:data)
    path=tmp_path/store.INDEX;path.parent.mkdir(parents=True)
    initial=dict(v3={'active_revision':store.LEGACY_REVISION},unrelated={'keep':True});path.write_bytes(workflow_settings.encoded(initial))
    kwargs=dict(reason='Authorized MX publication',project=tmp_path)
    with pytest.raises(ValueError,match='index changed'):promotion.publish(tmp_path,'v4-mx-published',expected_index_sha256='wrong',**kwargs)
    assert json.loads(path.read_bytes())==initial
    promotion.publish(tmp_path,'v4-mx-published',expected_index_sha256=store.read_index(tmp_path)[1],**kwargs)
    index,identity=store.read_index(tmp_path)
    assert index['unrelated']==initial['unrelated']
    assert all(store.default_version(index,scope)=='v4' for scope in store.MX_SCOPES)
    journal=tmp_path/promotion.JOURNAL;before=journal.read_bytes()
    promotion.publish(tmp_path,'v4-mx-published',expected_index_sha256=identity,**kwargs)
    assert journal.read_bytes()==before
