import json

import pytest

from twits_mcp import judge_story_context
from twits_mcp.gold_story_rules import FED_INDEPENDENCE
from twits_mcp.judge_story_context import SOURCE_FIELDS, query
from twits_mcp.judged_messages import digest


@pytest.fixture
def history_collection(published_story):
    root = published_story
    original = json.loads((root / 'manifest.json').read_bytes())
    rows = [json.loads(line) for line in (root / 'messages.jsonl').read_text().splitlines()]
    registry = json.loads((root / 'config/judge_publication.json').read_bytes())
    registry['datasets']['gold'] = {}
    members = []
    for did, start, end, selected in (
        ('earlier', '2026-01-01T00:00:00Z', '2026-02-01T00:00:00Z', rows[:2]),
        ('current', '2026-02-01T00:00:00Z', '2026-03-01T00:00:00Z', rows[2:]),
    ):
        from datetime import timedelta
        from twits_mcp.judged_messages import instant
        messages = root / (did + '.jsonl')
        messages.write_text(''.join(json.dumps(row) + '\n' for row in selected))
        segment = dict(original['segments'][0], publication_start_utc=start, publication_end_exclusive_utc=end)
        manifest = dict(original, dataset_id=did, snapshot_id=did, messages_path=messages.name,
                        messages_sha256=digest(messages.read_bytes()), total_sources=2,
                        status_counts={'judged': 2}, publication_start_utc=start,
                        publication_end_inclusive_utc=(instant(end)-timedelta(microseconds=1)).isoformat(),
                        segments=[segment])
        path = root / (did + '.json')
        path.write_text(json.dumps(manifest))
        pin = digest(path.read_bytes())
        registry['datasets']['gold'][did] = dict(configuration_version='cfg',
            manifest_path=path.name, manifest_sha256=pin, registered_at_utc='2026-11-15T19:55:00Z')
        members.append(dict(dataset_id=did, manifest_sha256=pin, start_utc=start, end_exclusive_utc=end))
    (root / 'config/judge_publication.json').write_text(json.dumps(registry))
    collection = dict(version='judge-story-history-v1', collection_id='chain-v1', asset='gold',
                      created_at_utc='2026-11-15T20:00:00Z', members=members, topic_aliases={})
    path = root / 'collection.json'
    path.write_text(json.dumps(collection))
    (root / 'config/judge_story_history.json').write_text(json.dumps(dict(
        version='judge-story-history-v1', defaults={'gold': {'current': 'chain-v1'}},
        collections={'chain-v1': dict(path=path.name, sha256=digest(path.read_bytes()))})))
    return root


def test_history_crosses_dataset_boundary_and_preserves_anchor(history_collection):
    options = dict(dataset_id='current', source_ids=[3, 2], project=history_collection)
    result = query(**options)
    linked, missing_anchor = result['contexts']
    assert result['history_collection_id'] == 'chain-v1'
    assert missing_anchor['status'] == 'unknown_source'
    assert [r['source_id'] for r in linked['story']['reports']] == [1, 2, 3]
    assert [r['dataset_id'] for r in linked['story']['reports']] == ['earlier', 'earlier', 'current']
    assert linked['story']['last_material_update_at'] == '2026-01-30T11:49:26Z'
    assert query(**options)['snapshot']['cache_hit']
    assert query(**options, lookback_days=1)['contexts'][0]['status'] == 'no_linked_story'
    assert query(**options, cutoff='2026-02-13T12:47:04Z')['contexts'][0]['status'] == 'after_cutoff'
    strict = query(**options, availability_mode='strict_available')
    assert strict['contexts'][0]['status'] == 'not_available_as_of'
    with pytest.raises(ValueError, match='Unknown history_collection_id'):
        query(**options, history_collection_id='missing')


def test_history_rejects_gap_and_hash_changes(history_collection):
    path = history_collection / 'collection.json'
    data = json.loads(path.read_bytes())
    data['members'][1]['start_utc'] = '2026-02-02T00:00:00Z'
    path.write_text(json.dumps(data))
    options = dict(dataset_id='current', source_ids=[3], project=history_collection)
    with pytest.raises(ValueError, match='collection hash mismatch'):
        query(**options)
    registry = history_collection / 'config/judge_story_history.json'
    config = json.loads(registry.read_bytes())
    config['collections']['chain-v1']['sha256'] = digest(path.read_bytes())
    registry.write_text(json.dumps(config))
    with pytest.raises(ValueError, match='date gap, overlap or scope mismatch'):
        query(**options)


def test_saved_relationship_overlay_preserves_clocks_and_obeys_visibility(published_story):
    root = published_story
    publication = json.loads((root / 'config/judge_publication.json').read_bytes())
    entry = publication['datasets']['gold']['dataset']
    rows = [json.loads(line) for line in (root / 'messages.jsonl').read_text().splitlines()]
    anchor, earlier = rows[2], rows[0]
    packet = dict(dataset_id='dataset', source_id=3,
                  anchor={k: anchor[k] for k in ('text', 'publication_time')},
                  reports=[dict(source_id=1, text=earlier['text'],
                    publication_time=earlier['publication_time'],
                    judge_provenance=[dict(dataset_id='dataset', strength='medium', status='judged')],
                    assessment=dict(pair_id=1, relationship='same_event', event_role='repeat',
                      earlier_quote=earlier['text'], anchor_quote=anchor['text'], reason='Same claim'))])
    references = {}
    for name, data in (
        ('packets', [packet]),
        ('evidence', dict(corpus=dict(messages=[dict(source_id='marketfeed:1',
             text=earlier['text'], publication_time=earlier['publication_time'], permalink='test')]))),
        ('review', dict(concerns=[])),
    ):
        path = root / (name + '.json')
        path.write_text(json.dumps(data))
        references[name] = dict(path=path.name, sha256=digest(path.read_bytes()))
    binding = dict(version='pilot-v1', judge_manifest_sha256=entry['manifest_sha256'],
                   published_at_utc='2026-11-15T20:00:00Z', model='claude-sonnet-5-5',
                   reasoning='low', **references)
    (root / 'config/judge_story_relationships.json').write_text(json.dumps(dict(
        version='judge-story-relationships-publication-v1', datasets={'gold': {'dataset': binding}})))
    options = dict(dataset_id='dataset', source_ids=[3, 4], project=root)
    result = query(**options)
    context, fallback = result['contexts']
    assert context['relationship_status'] == 'available'
    report = context['story_relationships']['reports'][0]
    assert report['provisional_event_role'] == 'repeat'
    assert report['judge_provenance'][0]['dataset_id'] == 'dataset'
    assert context['story']['last_material_update_at'] == '2026-01-30T11:49:26Z'
    assert 'story_relationships' not in fallback
    assert query(**options, lookback_days=1)['contexts'][0]['relationship_status'] == 'no_visible_relationships'
    early = query(**options, cutoff='2026-02-13T12:47:04Z')['contexts'][0]
    assert early['status'] == 'after_cutoff' and 'story_relationships' not in early
    strict = query(**options, cutoff='2026-11-15T19:56:00Z', availability_mode='strict_available')
    assert strict['contexts'][0]['relationship_status'] == 'not_available_as_of'
    available = query(**options, cutoff='2026-11-16T00:00:00Z', availability_mode='strict_available')
    assert available['contexts'][0]['relationship_status'] == 'available'
    (root / 'packets.json').write_text('[]')
    with pytest.raises(ValueError, match='artifact hash mismatch'):
        query(**options)


@pytest.fixture
def published_story(tmp_path):
    def write(relative, value):
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding='utf8')
        return digest(path.read_bytes())

    registered = '2026-11-15T19:55:00Z'
    dates = ['2026-01-30T02:17:16Z', '2026-01-30T11:49:26Z', '2026-02-13T12:47:05Z']
    texts = ('Trump preparing to nominate Warsh for Fed chair',
             'I am nominating Warsh for Fed chair',
             'Trump preparing to nominate Warsh for Fed chair', 'Unlinked')
    rows = [dict(source_id=i, text=text, publication_time=at, judge_version='judge-test',
                 strength='medium' if i == 1 else 'high', direction='mixed', status='judged',
                 classification_available_at_utc=registered, segment_id='period', topics=[FED_INDEPENDENCE])
            for i, text, at in zip((1, 2, 3, 4), texts, [*dates, dates[-1]])]
    messages = tmp_path / 'messages.jsonl'
    messages.write_text(''.join(json.dumps(row) + '\n' for row in rows), encoding='utf8')
    config = dict(judge_version='judge-test', model='test', backend='test', reasoning='low',
                  worldview_construction_version='worldview-test')
    segment = dict(segment_id='period', publication_start_utc='2026-01-01T00:00:00Z',
        publication_end_exclusive_utc='2026-03-01T00:00:00Z',
        worldview_cutoff_exclusive_utc='2026-01-01T00:00:00Z',
        worldview_available_at_utc='2026-01-01T00:00:00Z', judgments_available_at_utc=registered)
    pin = write('manifest.json', dict(config, asset='gold', snapshot_id='dataset', dataset_id='dataset',
        configuration_version='cfg', published_at_utc=registered, segments=[segment],
        publication_start_utc='2026-01-01T00:00:00Z', publication_end_inclusive_utc='2026-02-28T23:59:59.999999Z',
        messages_path='messages.jsonl', messages_sha256=digest(messages.read_bytes()),
        total_sources=4, status_counts={'judged': 4}))
    write('config/judge_publication.json', dict(version='light-judge-publication-v2',
        configurations={'gold': {'cfg': config}}, datasets={'gold': {'dataset':
            dict(configuration_version='cfg', manifest_path='manifest.json', manifest_sha256=pin,
                 registered_at_utc=registered)}}))
    proposed, announced = {'preparation': 'reported'}, {'nomination': 'official'}
    reports = [dict({k: row[k] for k in SOURCE_FIELDS}, role=role, facts=fact, new_facts=added)
               for row, role, fact, added in zip(rows, ('first_report', 'material_update', 'repeat'),
                   (proposed, announced, proposed), (proposed, announced, {}))]
    stories = write('stories.json', [dict(tag='nomination', story_key=['fed_chair'], reports=reports)])
    summary = write('summary.json', dict(dataset_id='dataset', manifest_sha256=pin,
                                         version='rules-test', linked_stories=1))
    write('config/judge_story_publication.json', dict(version='judge-story-publication-v1',
        datasets={'gold': {'dataset': dict(snapshot_id='story-test', judge_manifest_sha256=pin,
            recovery_version='rules-test', registered_at_utc=registered,
            stories=dict(path='stories.json', sha256=stories), summary=dict(path='summary.json', sha256=summary))}}))
    return tmp_path


def test_story_cutoff_and_repeat_clock(published_story):
    def read(cutoff, ids):
        return query(dataset_id='dataset', source_ids=ids, cutoff=cutoff, project=published_story)['contexts']

    official, repeat = read('2026-01-30T11:49:26Z', [2, 3])
    assert [r['source_id'] for r in official['story']['reports']] == [1, 2]
    assert repeat == {'source_id': 3, 'story': None, 'status': 'after_cutoff'}
    old, repeated, unlinked = read('2026-02-13T12:47:05Z', [1, 3, 4])
    assert old['status'] == 'not_high'
    assert unlinked['status'] == 'no_linked_story'
    assert repeated['story']['last_material_update_at'] == '2026-01-30T11:49:26Z'
    assert [r['source_id'] for r in repeated['story']['reports']] == [1, 2, 3]


def test_omitted_cutoff_uses_each_anchor_publication_time(published_story):
    options = dict(dataset_id='dataset', source_ids=[2, 3, 99], project=published_story)
    result = query(**options)
    assert result['cutoff_mode'] == 'anchor_publication' and result['cutoff'] is None
    official, repeat, missing = result['contexts']
    assert official['cutoff'] == '2026-01-30T11:49:26Z'
    assert repeat['cutoff'] == '2026-02-13T12:47:05Z'
    assert [r['source_id'] for r in official['story']['reports']] == [1, 2]
    assert [r['source_id'] for r in repeat['story']['reports']] == [1, 2, 3]
    assert missing['status'] == 'unknown_source'
    assert 'cutoff' not in missing

    explicit = query(**options, cutoff='2026-02-13T12:47:05Z')
    assert explicit['cutoff_mode'] == 'assessment'
    assert [r['source_id'] for r in explicit['contexts'][0]['story']['reports']] == [1, 2, 3]
    strict = query(**options, availability_mode='strict_available')
    assert [r['status'] for r in strict['contexts']] == [
        'not_available_as_of', 'not_available_as_of', 'unknown_source']


def test_strict_availability_and_artifact_integrity(published_story):
    options = dict(dataset_id='dataset', source_ids=[2], project=published_story)
    early = query(**options, cutoff='2026-02-01T00:00:00Z', availability_mode='strict_available')
    assert early['status'] == 'not_available_as_of'
    available = query(**options, cutoff='2026-11-15T19:55:00Z', availability_mode='strict_available')
    assert available['contexts'][0]['status'] == 'linked'
    (published_story / 'stories.json').write_text('[]', encoding='utf8')
    with pytest.raises(ValueError, match='artifact hash mismatch'):
        query(**options, cutoff='2026-11-15T19:55:00Z')
    with pytest.raises(ValueError, match='UTC offset'):
        query(**options, cutoff='2026-11-15')


def test_rules_cache_reuses_dataset_across_cutoffs(published_story, monkeypatch):
    (published_story / 'config/judge_story_publication.json').unlink()
    options = dict(dataset_id='dataset', source_ids=[2, 3], project=published_story)
    first = query(**options, cutoff='2026-01-30T11:49:26Z')
    assert first['snapshot']['source'] == 'rules_cache'
    assert first['snapshot']['cache_hit'] is False
    assert [r['source_id'] for r in first['contexts'][0]['story']['reports']] == [1, 2]
    assert first['contexts'][1]['status'] == 'after_cutoff'
    second = query(**options, cutoff='2026-02-13T12:47:05Z')
    assert second['snapshot']['cache_hit'] is True
    assert second['snapshot']['built_at_utc'] == first['snapshot']['built_at_utc']
    assert second['contexts'][1]['story']['last_material_update_at'] == '2026-01-30T11:49:26Z'
    strict = query(**options, cutoff='2026-02-13T12:47:05Z', availability_mode='strict_available')
    assert strict['status'] == 'not_available_as_of'

    monkeypatch.setattr(judge_story_context, 'RULES_SHA256', 'updated-test-rules')
    rebuilt = query(**options, cutoff='2026-02-13T12:47:05Z')
    assert rebuilt['snapshot']['cache_hit'] is False
    assert rebuilt['snapshot']['snapshot_id'] != first['snapshot']['snapshot_id']
