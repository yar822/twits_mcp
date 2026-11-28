from tests.asset_reader_test_support import preserved_asset_tool
import copy
import importlib.util
import json
from dataclasses import replace
from pathlib import Path

import pytest

from twits_mcp import worldview_harness as h
from twits_mcp.config import load_settings
from twits_mcp.topic_router_benchmark import digest as artifact_hash
from twits_mcp.worldview_v2_archive import WorldviewV2Archive, publish, FILES

ROOT = Path(__file__).resolve().parents[1]
ARGS = dict(start='2026-10-12T00:00:00Z', end='2026-10-18T23:59:59.999999Z')


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    monkeypatch.setattr(h.urllib.request, 'urlopen', lambda *a, **k: pytest.fail('No network permitted'))
    monkeypatch.delenv('GOLD_WORLDVIEW_V2_DATASET', raising=False)


def setup(tmp_path):
    """Independent small completed/reviewed source, not production artifacts."""
    src = tmp_path / 'analysis'
    world = {'instrument': 'GC1!', 'state_as_of_utc': '2026-10-12T00:00:00Z',
             'topics': [{'id': 'rates', 'name': 'Rates', 'hypothesis': 'Conditional Gold rates channel'}]}
    artifact = {'available_at_utc': '2026-10-22T08:00:00Z', 'provenance': {'original_model': 'pro'}}
    world_file = tmp_path / 'worldview.json'
    h.save(world_file, artifact)
    inputs = {'instrument': 'GC1!', 'channel': 'marketfeed', 'wire_protocol': 'story-v2-simple',
              'worldview': world, 'weeks': [{'id': 'week'}],
              'provenance': {'worldview_file': str(world_file), 'worldview_hash': artifact_hash(artifact),
                             'raw_headlines': 20, 'sent_to_semantic_selection': 10, 'prefilter_excluded': 10}}
    recipe = {'input_hash': h.digest(inputs), 'protocol_version': 'story-v2.1',
              'policy': {'model': 'judge', 'providers': ['fp8'], 'batch_size': 20}}
    execution = {'completed': True}
    h.save(src / 'run/inputs.json', inputs)
    h.save(src / 'run/recipe.json', recipe)
    h.save(src / 'run/summary.json', execution)
    h.save(src / 'run/complete.json', {'recipe_hash': h.digest(recipe), 'summary_hash': h.digest(execution)})
    rows = []
    dates = ['12T13:44:18', '14T12:30:22', '14T12:52:37', '14T12:30:38',
             '15T10:00:00', '17T03:56:23', '18T10:00:00', '16T10:00:00']
    for j, level in enumerate(['high', 'high', 'high', 'medium', 'low', 'high', 'pending', 'low']):
        rows.append({'id': f'marketfeed:{101+j}', 'channel': 'marketfeed', 'channel_id': -1001263412188,
            'publication_time': '2026-10-' + dates[j] + 'Z', 'text': 'Cached source ' + str(j),
            'strength': level, 'processing_status': 'completed', 'impact_kind': 'market_reaction' if j == 2 else 'fundamental',
            'direction': 'unclear', 'relation': 'supports', 'topic': 'rates', 'novelty': 'new',
            'reason': 'Source-based conditional significance', 'claim_status': 'reported', 'canonical_event_id': None,
            'classification_context_cutoff_utc': '2026-10-18T23:00:00Z',
            'classification_available_at_utc': '2026-10-22T08:00:00Z',
            'worldview_as_of_utc': world['state_as_of_utc'], 'model': 'judge',
            'prompt_version': 'story-v2.1', 'prompt_hash': 'hash',
            'permalink': f'https://t.me/marketfeed/{101+j}', 'dedup_review_required': False})
    h.rows(src / 'run/judgments.jsonl', rows)
    reviewed = copy.deepcopy(rows[:-1])
    for i, r in enumerate(reviewed):
        r.update(materiality_strength=r['strength'], effective_classification=r['strength'],
                 source_review_available_at_utc='2026-10-22T09:00:00Z',
                 review_event_id='incident' if i == 0 else 'cpi' if i in (1, 2, 3) else None)
        if i == 5:
            r.update(effective_classification='pending', freshness_status='unresolved',
                     pending_reasons=['freshness_unresolved'])
    summary = {'original_judgments_hash': h.digest(rows), 'reviewed_retained': 7,
               'effective_counts': {'high': 3, 'medium': 1, 'low': 1, 'pending': 2},
               'period_start_utc': ARGS['start'], 'period_end_exclusive_utc': '2026-10-19T00:00:00Z',
               'reviewed_at_utc': '2026-10-22T09:00:00Z'}
    events = [
        {'event_id': 'incident', 'title': 'Tanker incident', 'earliest_cached_report_utc': rows[0]['publication_time'],
         'high_headline_ids': [rows[0]['id']], 'fundamental_ids': [rows[0]['id']], 'market_reaction_ids': [],
         'important_update_ids': [], 'messages': [rows[0]]},
        {'event_id': 'cpi', 'title': 'CPI release and reaction', 'earliest_cached_report_utc': rows[1]['publication_time'],
         'high_headline_ids': [rows[1]['id'], rows[2]['id']], 'fundamental_ids': [rows[1]['id']],
         'market_reaction_ids': [rows[2]['id']], 'important_update_ids': [rows[3]['id']],
         'messages': [rows[1], rows[3], rows[2]]},
    ]
    h.rows(src / 'source_reviewed/judgments.jsonl', reviewed)
    h.save(src / 'source_reviewed/summary.json', summary)
    h.save(src / 'source_reviewed/events.json', events)
    h.rows(src / 'source_reviewed/dedup_resolutions.jsonl', [{
        'id': rows[-1]['id'], 'prior_id': rows[4]['id'], 'novelty': 'repeat',
        'publication_time_utc': rows[-1]['publication_time'], 'prior_publication_time_utc': rows[4]['publication_time']}])
    h.save(src / 'source_reviewed/freshness_review.json', {'reviews': [{'id': rows[5]['id']}]})
    h.rows(src / 'run/weeks/week/routes.jsonl', [{
        **rows[4], 'id': 'marketfeed:200', 'pending': True, 'selection': {'action': 'Q'},
        'exact_text_relevance_inherited': False}])
    out = tmp_path / 'worldview_output/gold_worldview_v2'
    publish(src, out, tmp_path)
    return src, out


def test_effective_thresholds_materiality_pending_and_utc(tmp_path):
    _, out = setup(tmp_path)
    archive = WorldviewV2Archive(out)
    for level, count in [('high', 3), ('medium', 4), ('low', 5)]:
        q = archive.query(**ARGS, classification=level)
        assert q['view'] == 'worldview_v2' and q['total_count'] == count
        assert len(q['review_pending']) == 2 and all(r['classification'] is None for r in q['review_pending'])
        assert q['judgment_pending_summary'] == {
            'total': 2, 'processing_failed': 0, 'semantic_uncertainty': 1, 'freshness_unresolved': 1}
        fresh = next(r for r in q['review_pending'] if r['materiality_strength'] == 'high')
        assert fresh['source_headline_id'] == 'marketfeed:106'
        assert fresh['classification_available_at_utc'] == '2026-10-22T09:00:00Z'
        assert fresh['original_classification_available_at_utc'] == '2026-10-22T08:00:00Z'
        assert q['upstream_pending_summary']['total'] == 1
        assert q['upstream_review_pending'][0]['classification'] is None
        assert q['sync']['fetched'] == 0 and q['worldview_summary']['coverage_complete']
        assert not q['worldview_summary']['complete']


def test_period_groups_no_later_members_and_cumulative_updates(tmp_path):
    _, out = setup(tmp_path)
    reader = WorldviewV2Archive(out)
    q = reader.query(start='2026-10-14T15:30:22+03:00', end='2026-10-14T15:30:22+03:00')
    assert q['total_count'] == 1 and len(q['event_groups']) == 1
    g = q['event_groups'][0]
    assert g['high_headline_ids'] == ['-1001263412188:102']
    assert g['market_reaction_ids'] == [] and g['important_update_ids'] == []
    q = reader.query(**ARGS, classification='medium')
    assert q['event_groups'][1]['important_update_ids'] == ['-1001263412188:104']
    assert q['event_groups'][1]['fundamental_ids'] != q['event_groups'][1]['market_reaction_ids']
    gap = reader.query(start='2026-10-01', end='2026-10-20')
    assert not gap['worldview_summary']['coverage_complete'] and gap['worldview_summary']['coverage_gaps']


def test_pagination_text_and_snapshot_bound_cursors(tmp_path):
    _, out = setup(tmp_path)
    reader = WorldviewV2Archive(out)
    a = reader.query(**ARGS, limit=1)
    b = reader.query(**ARGS, limit=1, cursor=a['next_cursor'])
    assert a['messages'][0]['id'] != b['messages'][0]['id']
    assert len(a['event_groups']) == len(b['event_groups']) == 2
    for changed in ({'classification': 'low'}, {'format': 'text'}, {'limit': 2}):
        with pytest.raises(ValueError, match='cursor'):
            reader.query(**ARGS, **{'limit': 1, **changed}, cursor=a['next_cursor'])
    text = reader.query(**ARGS, format='text')
    assert isinstance(text['messages'][0], str) and text['review_pending'][0]['classification'] is None
    (out / 'decisions.jsonl').write_text('corrupt', encoding='utf8')
    with pytest.raises(ValueError, match='hash'):
        reader.query(**ARGS)


def test_publication_rejects_source_changes_and_legacy_destination(tmp_path):
    src, out = setup(tmp_path)
    with pytest.raises(ValueError, match='existing worldview'):
        publish(src, tmp_path / 'worldview_output/gold_worldview', tmp_path)
    path = src / 'source_reviewed/judgments.jsonl'
    rows = [json.loads(s) for s in path.read_text().splitlines()]
    rows[0]['text'] = 'Changed source headline'
    h.rows(path, rows)
    with pytest.raises(ValueError, match='original source'):
        publish(src, tmp_path / 'another', tmp_path)
    assert WorldviewV2Archive(out).query(**ARGS)['total_count'] == 3


def test_republication_invalidates_old_cursor(tmp_path):
    src, out = setup(tmp_path)
    reader = WorldviewV2Archive(out)
    old = reader.query(**ARGS, limit=1)
    publish(src, out, tmp_path)
    with pytest.raises(ValueError, match='cursor'):
        reader.query(**ARGS, limit=1, cursor=old['next_cursor'])


def test_missing_snapshot_and_wrong_channel_do_not_fetch(tmp_path):
    archive = WorldviewV2Archive(tmp_path / 'missing')
    with pytest.raises(ValueError, match='unavailable'):
        archive.query(**ARGS)
    with pytest.raises(ValueError, match='marketfeed'):
        archive.query(**ARGS, source_channel='markettwits')


async def test_mcp_schema_and_real_dispatch_in_process_only(tmp_path, monkeypatch):
    import twits_mcp.config as config
    setup(tmp_path)
    settings = replace(load_settings(ROOT / 'config.yaml'), project_root=tmp_path,
                       database_path=tmp_path / 'db.sqlite3')
    monkeypatch.setattr(config, 'load_settings', lambda: settings)
    spec = importlib.util.spec_from_file_location('twits_mcp._v2_test_server', ROOT / 'src/twits_mcp/server.py')
    server = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(server)
    class NoSync:
        async def ensure_range(self, *a, **kw):
            pytest.fail('Cached v2 must never call Telegram synchronization')
    for svc in server.services.values():
        svc.synchronizer = NoSync()
    asset_tool = await preserved_asset_tool(server)
    schema = asset_tool.inputSchema
    assert 'worldview_v2' in schema['properties']['view']['enum']
    assert 'materiality_strength' in schema['properties']['classification']['description']
    assert 'freshness' in schema['properties']['classification']['description'].lower()
    for channel in (None, 'all', 'marketfeed'):
        result = await asset_tool.call_tool('asset_twits', dict(
            instrument='COMEX:GC1!', view='worldview_v2', channel=channel, format='structured', **ARGS))
        q = json.loads(result[0].text)
        assert q['view'] == 'worldview_v2' and q['total_count'] == 3 and len(q['event_groups']) == 2
    with pytest.raises(ValueError, match='GC1!'):
        await server.services['marketfeed'].asset_twits('NQ1!', view='worldview_v2')
    with pytest.raises(ValueError, match='marketfeed'):
        await server.services['markettwits'].asset_twits('GC1!', view='worldview_v2', channel='markettwits')
    with pytest.raises(ValueError, match='legacy'):
        await server.services['marketfeed'].asset_twits('GC1!', view='worldview_v2', min_relevance='direct')


def test_backfill_combines_pilot_without_changing_old_availability(tmp_path):
    from twits_mcp.gold_story_backfill import finalize,checksum
    _,out=setup(tmp_path)
    root=tmp_path/'backfill'
    for name in (*FILES,'manifest.json'):
        p=root/'preserved_pilot_export'/name
        p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes((out/name).read_bytes())
    old=WorldviewV2Archive(out).load()[1]
    template=copy.deepcopy(old[0]);template['id']='marketfeed:301'
    template['publication_time']='2026-08-03T10:00:00Z'
    template['text']='Material new policy decision'
    template.pop('source_headline_id',None)
    reaction=copy.deepcopy(template);reaction.update(id='marketfeed:302',text='GOLD FALLS AS YIELDS DOMINATE',impact_kind='market_reaction')
    reaction['publication_time']='2026-08-03T10:10:00Z'
    rows=[template,reaction]
    data={'worldview':{'state_as_of_utc':'2026-10-12T00:00:00Z'},
          'weeks':[{'id':'aug03','messages':rows,'history':[]}]}
    recipe={'input_hash':h.digest(data),'policy':{'providers':['fp8']}}
    execution={'dedup_pending_retained':0,'reported_cost_usd':0,'unknown_charge_reserve_usd':0,'requests':0}
    run=root/'new_weeks/run'
    for name,value in [('inputs.json',data),('recipe.json',recipe),('summary.json',execution),
                       ('complete.json',{'recipe_hash':h.digest(recipe),'summary_hash':h.digest(execution)})]:h.save(run/name,value)
    h.rows(run/'judgments.jsonl',rows);h.rows(run/'weeks/aug03/routes.jsonl',[])
    h.save(root/'protected_sources.json',{str(root/'preserved_pilot_export/manifest.json'):checksum(root/'preserved_pilot_export/manifest.json')})
    h.save(root/'backfill_manifest.json',{'start_utc':'2026-08-03T00:00:00Z','end_exclusive_utc':'2026-10-19T00:00:00Z',
        'latest_cached_headline_utc':'2026-10-18T10:00:00Z','new_raw_messages':2,'new_routed_messages':2,
        'pilot_snapshot_id':h.load(out/'manifest.json')['snapshot_id'],
        'weeks':[{'start_utc':'2026-08-03T00:00:00Z','end_exclusive_utc':'2026-08-10T00:00:00Z','raw_messages':2},
                 {'start_utc':'2026-10-12T00:00:00Z','end_exclusive_utc':'2026-10-19T00:00:00Z','raw_messages':20}]})
    summary=finalize(root,out)
    assert summary['counts']['high']==4 and summary['counts']['pending']==3
    snapshot=WorldviewV2Archive(out).load()
    byid={r['id']:r for r in snapshot[1]}
    assert all(byid[r['id']]==r for r in old)
    q=WorldviewV2Archive(out).query(start='2026-08-03',end=ARGS['end'])
    assert q['total_count']==4 and q['judgment_pending_summary']['freshness_unresolved']==2
    assert byid['-1001263412188:302']['materiality_strength']=='high'


def test_reaction_anchor_requires_explicit_release_and_strictly_earlier_source():
    from twits_mcp.gold_story_backfill import reaction_anchor
    release={'id':'marketfeed:1','publication_time':'2026-08-12T12:30:00Z',
             'text':'US CPI MOM ACTUAL 0.3% (FORECAST 0.2%, PREVIOUS 0.1%)'}
    target={'id':'marketfeed:2','publication_time':'2026-08-12T12:31:00Z','text':'GOLD FALLS 1% AFTER US CPI REPORT'}
    assert reaction_anchor(target,[release])==release
    assert reaction_anchor({**target,'text':'GOLD FALLS AS YIELDS RISE'},[release]) is None
    assert reaction_anchor({**target,'publication_time':'2026-08-12T12:29:00Z'},[release]) is None
