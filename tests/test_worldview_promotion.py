import copy
import json
from pathlib import Path

import pytest

from twits_mcp import worldview_promotion as p
from twits_mcp import worldview_store as s
from twits_mcp import workflow_settings as settings


@pytest.fixture
def accepted(tmp_path):
    folder = tmp_path / 'accepted'
    folder.mkdir()
    w = {'summary': 'Conditional monetary transmission.', 'coverage_gaps': ['Isolated effect unknown.'], 'topics': [{
        'id': 'policy', 'name': 'Policy rates', 'scope': 'US monetary policy', 'subtopics': ['Fed guidance'],
        'mechanism': 'Easier policy can lower yields and support gold.',
        'positive_change': {'scenario': 'Policy eases', 'effect': 'May support gold', 'basis': 'supported'},
        'negative_change': {'scenario': 'Policy tightens', 'effect': 'May weigh on gold', 'basis': 'inferred'},
        'business_as_usual': 'Guidance continues.', 'ambiguity': 'Other drivers may offset.',
        'evidence_limits': 'No isolated response.', 'observed_strength': [],
        'keyword_rules': [[['Fed'], ['rates']]], 'evidence_ids': [1]}]}
    s.write(folder / 'reviewed.json', w)
    s.write(folder / 'worldview.json', {'version': 'reviewed-v1', 'prompt_version': 'prompt-v1', 'asset': 'gold',
        'cutoff_exclusive_utc': '2025-10-20T00:00:00Z', 'start_inclusive_utc': '2025-04-20T00:00:00Z',
        'available_at_utc': '2026-10-31T21:00:00Z', 'result': w})
    s.write(folder / 'checks.json', {'schema_valid': True, 'worldview_sha256': s.sha(folder / 'reviewed.json')})
    s.write(folder / 'final_review.json', {'decision': 'accept_reviewed_research_result', 'blocking_issues': [],
        'accepted_sha256': s.sha(folder / 'reviewed.json'), 'diagnostics_sha256': s.sha(folder / 'checks.json')})
    text = 'Gold rises as the Fed eases rates.'
    s.write(folder / 'topic_evidence.json', {'1': {'source_id': 'marketfeed:1', 'text': text,
        'source_text_sha256': settings.digest(text.encode()), 'publication_time': '2025-06-01T00:00:00Z'}})
    (tmp_path / 'config').mkdir()
    s.write(tmp_path / p.PUBLICATION, {'version': 'worldview-publication-v1', 'current': {}})
    return tmp_path, folder / 'worldview.json'


def configure(root, other=False):
    workflow = {'version': 'fixture', 'validation_status': 'offline', 'resources': ['publication'],
                'defaults': {'batch_size': 20}, 'asset_settings': {'instrument': 'GC1!'}}
    data = {'schema_version': settings.SCHEMA, 'resources': {'publication': {
        'path': p.PUBLICATION.as_posix(), 'sha256': s.sha(root / p.PUBLICATION), 'snapshot': 'copy'}},
        'instruments': {'gold': {'workflows': {name: copy.deepcopy(workflow) for name in settings.WORKFLOWS}}}}
    if other:
        data['instruments']['oil'] = copy.deepcopy(data['instruments']['gold'])
    settings.promote(data, reason='Fixture setup', project=root)


def test_register_promote_idempotent_pins_and_private_filtering(accepted):
    root, source = accepted
    configure(root)
    s.write(root / p.PUBLICATION, s.read(root / p.PUBLICATION))
    before = source.read_bytes()
    r = p.register_accepted('gold', source, project=root)
    assert r['status'] == 'promoted'
    current = s.public_worldview(asset='gold', as_of='2025-10-20', project=root)
    assert current['manifest']['worldview_id'] == r['worldview_id']
    assert s.public_worldview_list('gold', project=root)['worldviews'][0]['is_default']
    assert s.public_worldview(asset='gold', as_of='2025-10-19', project=root)['worldview'] is None
    for detail in ('topics', 'compact', 'evidence', 'full'):
        public = s.public_worldview(r['worldview_id'], detail, project=root)
        assert 'keyword_rules' not in json.dumps(public)
    active = settings.load_active(project=root)
    assert active['resources']['publication']['sha256'] == s.sha(root / p.PUBLICATION)
    assert p.register_accepted('gold', source, project=root)['status'] == 'already_default'
    assert settings.load_active(project=root)['revision'] == active['revision']
    assert source.read_bytes() == before


def test_register_only_keeps_default_and_older_exact_id(accepted):
    root, source = accepted
    first = p.register_accepted('gold', source, project=root)
    d = s.read(source)
    d['version'] = 'reviewed-v2'
    s.write(source, d)
    result = p.register_accepted('gold', source, keep_default=True, project=root)
    assert result['status'] == 'registered_only'
    assert s.resolve_default_construction_version('gold', project=root) == 'prompt-v1'
    assert s.get_worldview(result['worldview_id'], project=root)[0]['version'] == 'reviewed-v2'
    assert len(s.public_worldview_list('gold', project=root)['worldviews']) == 2


def test_scoped_schema_registration_and_private_negatives(accepted):
    root, source = accepted
    doc = s.read(source)
    doc['schema_version'] = 'light-worldview-v2.5.8'
    doc['prompt_version'] = 'light-worldview-v2.5.8'
    doc['result']['topics'][0]['keyword_rules'] = [{'include': [['Fed'], ['rates']],
        'exclude': [[['PRIVATE_OTHER_SENSE']]], 'unless': [[['PRIVATE_EXCEPTION']]]}]
    s.write(source, doc)
    s.write(source.parent / 'reviewed.json', doc['result'])
    checks = s.read(source.parent / 'checks.json')
    checks['worldview_sha256'] = s.sha(source.parent / 'reviewed.json')
    s.write(source.parent / 'checks.json', checks)
    review = s.read(source.parent / 'final_review.json')
    review.update(accepted_sha256=checks['worldview_sha256'], diagnostics_sha256=s.sha(source.parent / 'checks.json'))
    s.write(source.parent / 'final_review.json', review)
    result = p.register_accepted('gold', source, project=root)
    for detail in ('topics','compact','evidence','full'):
        public = json.dumps(s.public_worldview(result['worldview_id'], detail, project=root))
        assert 'keyword_rules' not in public and 'PRIVATE_' not in public


@pytest.mark.parametrize('bad', ['draft', 'wrong_asset', 'unbound_review', 'after_cutoff', 'bad_text', 'bad_schema'])
def test_rejections_before_registration(accepted, bad):
    root, source = accepted
    if bad == 'draft':
        r = s.read(source.parent / 'final_review.json');r['decision'] = 'pending';s.write(source.parent / 'final_review.json', r)
    elif bad == 'wrong_asset':
        d = s.read(source);d['asset'] = 'oil';s.write(source, d)
    elif bad == 'unbound_review':
        r = s.read(source.parent / 'final_review.json');r['accepted_sha256'] = 'wrong';s.write(source.parent / 'final_review.json', r)
    elif bad in ('after_cutoff', 'bad_text'):
        e = s.read(source.parent / 'topic_evidence.json')
        e['1']['publication_time' if bad == 'after_cutoff' else 'text'] = '2025-10-20T00:00:00Z' if bad == 'after_cutoff' else 'Changed'
        s.write(source.parent / 'topic_evidence.json', e)
    else:
        d = s.read(source);d['result']['topics'][0]['evidence_ids'] = [999];s.write(source, d)
        s.write(source.parent / 'reviewed.json', d['result'])
        checks = {'schema_valid': True, 'worldview_sha256': s.sha(source.parent / 'reviewed.json')}
        s.write(source.parent / 'checks.json', checks)
        review = s.read(source.parent / 'final_review.json')
        review.update(accepted_sha256=s.sha(source.parent / 'reviewed.json'),
                      diagnostics_sha256=s.sha(source.parent / 'checks.json'))
        s.write(source.parent / 'final_review.json', review)
    with pytest.raises(ValueError):
        p.register_accepted('gold', source, project=root)
    assert s.list_worldviews(project=root) == []


def test_scoped_pin_failure_rolls_back_pointer(accepted, monkeypatch):
    root, source = accepted
    configure(root)
    before = (root / p.PUBLICATION).read_bytes()
    def fail(*args, **kwargs):
        raise ValueError('Concurrent configuration changed')
    monkeypatch.setattr(settings, 'promote', fail)
    with pytest.raises(ValueError, match='Concurrent'):
        p.register_accepted('gold', source, project=root)
    assert (root / p.PUBLICATION).read_bytes() == before
    assert settings.load_active(project=root)
    events = [json.loads(line) for line in (root / p.JOURNAL).read_text().splitlines()]
    assert events[-1]['event'] == 'promotion_failed' and events[-1]['pointer_rolled_back']


def test_shared_pin_rejected_without_collateral_change(accepted):
    root, source = accepted
    configure(root, other=True)
    before = (root / p.PUBLICATION).read_bytes()
    with pytest.raises(ValueError, match='another instrument'):
        p.register_accepted('gold', source, project=root)
    assert (root / p.PUBLICATION).read_bytes() == before
    settings.load_active(project=root)


def test_other_asset_registry_update_refreshes_single_pin_owner_only(accepted):
    root, source = accepted
    configure(root)
    before = settings.load_active(project=root)
    doc = s.read(source)
    doc['asset'] = 'btc'
    s.write(source, doc)
    result = p.register_accepted('btc', source, project=root)
    assert result['status'] == 'promoted'
    after = settings.load_active(project=root)
    assert after['instruments']['gold']['workflows'] == before['instruments']['gold']['workflows']
    assert after['resources']['publication']['sha256'] == s.sha(root / p.PUBLICATION)
    assert s.read(root / p.PUBLICATION)['default_construction_versions'] == {'btc': 'prompt-v1'}
    events = [json.loads(line) for line in (root / settings.LOG).read_text().splitlines()]
    assert events[-1]['instrument'] == 'gold'


def test_concurrent_pointer_guard(accepted):
    root, source = accepted
    registered = p.register_accepted('gold', source, keep_default=True, project=root)
    with pytest.raises(ValueError, match='concurrently'):
        p.promote_default('gold', registered['worldview_id'], reason='test', expected_publication_sha256='stale', project=root)
    assert s.read(root / p.PUBLICATION)['current'] == {}


def test_advancing_default_preserves_previous_cutoff_choice(accepted):
    root, source = accepted
    first = p.register_accepted('gold', source, project=root)
    doc = s.read(source)
    doc['version'] = 'older-variant'
    s.write(source, doc)
    p.register_accepted('gold', source, keep_default=True, project=root)
    # Same-cutoff ambiguity exists, but the explicit current choice wins.
    assert s.public_worldview(asset='gold', as_of='2025-11-20', project=root)['manifest']['worldview_id'] == first['worldview_id']
    doc['version'] = 'february-view'
    doc['cutoff_exclusive_utc'] = '2026-02-20T00:00:00Z'
    s.write(source, doc)
    second = p.register_accepted('gold', source, project=root)
    assert second['worldview_id'] != first['worldview_id']
    old_date = s.public_worldview(asset='gold', as_of='2025-11-20', project=root)
    assert old_date['manifest']['worldview_id'] == first['worldview_id']
    assert old_date['selection']['selected_construction_version'] == 'prompt-v1'
    assert s.public_worldview(asset='gold', as_of='2026-02-20', project=root)['manifest']['worldview_id'] == second['worldview_id']
    assert s.public_worldview(asset='gold', as_of='2025-08-20', project=root)['worldview'] is None
    config = s.read(root / p.PUBLICATION)
    assert config['version'] == 'worldview-publication-v3'
    config['snapshot_preferences']['gold']['prompt-v1']['2025-10-20T00:00:00Z']['worldview_sha256'] = 'wrong'
    s.write(root / p.PUBLICATION, config)
    with pytest.raises(ValueError, match='preference binding mismatch'):
        s.public_worldview(asset='gold', as_of='2025-11-20', project=root)


def test_same_prompt_new_date_does_not_change_construction_default(accepted):
    root,source=accepted
    first=p.register_accepted('gold',source,project=root)
    assert first['default_changed']
    doc=s.read(source);doc['version']='reviewed-feb-v1';doc['cutoff_exclusive_utc']='2026-02-20T00:00:00Z'
    s.write(source,doc)
    second=p.register_accepted('gold',source,project=root)
    assert not second['default_changed']
    assert second['construction_version']=='prompt-v1'
    assert s.public_worldview(asset='gold',as_of='2025-11-20',project=root)['manifest']['worldview_id']==first['worldview_id']
    assert s.public_worldview(asset='gold',as_of='2026-03-20',project=root)['manifest']['worldview_id']==second['worldview_id']
    # An accepted new construction version advances the version default, without date fallback.
    doc['version']='reviewed-new-prompt';doc['prompt_version']='prompt-v2';s.write(source,doc)
    third=p.register_accepted('gold',source,project=root)
    assert third['default_changed']
    assert s.public_worldview(asset='gold',as_of='2025-11-20',project=root)['worldview'] is None
    assert s.public_worldview(first['worldview_id'],project=root)['manifest']['worldview_id']==first['worldview_id']


def test_migrate_v2_preserves_october_and_february_under_same_prompt(accepted):
    root,source=accepted
    first=p.register_accepted('gold',source,keep_default=True,project=root)
    doc=s.read(source);doc['version']='reviewed-feb';doc['cutoff_exclusive_utc']='2026-02-20T00:00:00Z';s.write(source,doc)
    second=p.register_accepted('gold',source,keep_default=True,project=root)
    def pointer(result):
        m=s.get_worldview(result['worldview_id'],project=root)[1]
        return {'worldview_id':m['worldview_id'],'worldview_sha256':m['worldview_sha256'],'status':'reviewed_research_reference'}
    s.write(root/p.PUBLICATION,{'version':'worldview-publication-v2','current':{'gold':pointer(second)},
       'preferred_by_cutoff':{'gold':{'2025-10-20T00:00:00Z':pointer(first),'2026-02-20T00:00:00Z':pointer(second)}}})
    p.promote_default('gold',second['worldview_id'],reason='User corrected default semantics',expected_publication_sha256=s.sha(root/p.PUBLICATION),project=root)
    config=s.read(root/p.PUBLICATION)
    assert 'current' not in config and config['default_construction_versions']=={'gold':'prompt-v1'}
    assert len(config['snapshot_preferences']['gold']['prompt-v1'])==2
    assert s.public_worldview(asset='gold',as_of='2025-11-20',project=root)['manifest']['worldview_id']==first['worldview_id']
    assert p.register_accepted('gold',source,project=root)['status']=='already_default'


def test_gold_migration_preserves_unrelated_instrument_map(accepted):
    root,source=accepted
    config=s.read(root/p.PUBLICATION)
    config['default_construction_versions']={'oil':'oil-prompt-v1'}
    config['snapshot_preferences']={'oil':{'oil-prompt-v1':{'2025-10-20T00:00:00Z':{
        'worldview_id':'oil/untouched','worldview_sha256':'unchanged'}}}}
    s.write(root/p.PUBLICATION,config)
    configure(root)
    p.register_accepted('gold',source,project=root)
    after=s.read(root/p.PUBLICATION)
    assert after['default_construction_versions']['oil']=='oil-prompt-v1'
    assert after['snapshot_preferences']['oil']==config['snapshot_preferences']['oil']
