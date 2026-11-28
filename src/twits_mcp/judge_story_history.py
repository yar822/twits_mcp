"""Explicit, hash-bound dated Judge collections for deterministic story history."""
from datetime import timedelta
from functools import cache
import json
from pathlib import Path

from . import gold_story_rules as rules
from .judged_datasets_v2 import eligible, segments, validate_entry
from .judged_messages import digest, instant, local, read_snapshot

REGISTRY = 'config/judge_story_history.json'
VERSION = 'judge-story-history-v1'


def selection(project, asset, dataset_id, collection_id):
    path = project / REGISTRY
    if not path.exists():
        if collection_id:
            raise ValueError('Unknown history_collection_id')
        return None
    registry = json.loads(path.read_bytes())
    if registry['version'] != VERSION:
        raise ValueError('Unsupported story history registry')
    collection_id = collection_id or registry['defaults'].get(asset, {}).get(dataset_id)
    if collection_id is None:
        return None
    reference = registry['collections'].get(collection_id)
    if reference is None:
        raise ValueError('Unknown history_collection_id')
    raw = local(project, reference['path']).read_bytes()
    if digest(raw) != reference['sha256']:
        raise ValueError('Story history collection hash mismatch')
    collection = json.loads(raw)
    if (collection['version'] != VERSION or collection['collection_id'] != collection_id
            or collection['asset'] != asset
            or dataset_id not in {m['dataset_id'] for m in collection['members']}):
        raise ValueError('History collection does not contain the requested asset and dataset')
    return collection, reference['sha256']


def load(project, registrations, asset, collection):
    datasets = registrations['datasets'][asset]
    loaded, by_id = {}, {}
    previous_end = None
    for member in collection['members']:
        did = member['dataset_id']
        if did in loaded:
            raise ValueError('Duplicate history collection dataset')
        entry = datasets.get(did)
        if not entry or entry['manifest_sha256'] != member['manifest_sha256']:
            raise ValueError('History member differs from the published Judge manifest')
        path = local(project, entry['manifest_path'])
        manifest = json.loads(path.read_bytes())
        messages = local(project, manifest['messages_path'])
        stat = lambda p: (p.stat().st_mtime_ns, p.stat().st_size)
        manifest, rows = read_snapshot(str(project), entry['manifest_path'], entry['manifest_sha256'],
                                      stat(path), stat(messages))
        validate_entry(registrations, asset, did, entry, manifest)
        start, end = instant(member['start_utc']), instant(member['end_exclusive_utc'])
        actual_end = instant(manifest['publication_end_inclusive_utc']) + timedelta(microseconds=1)
        if (start != instant(manifest['publication_start_utc']) or end != actual_end
                or start >= end or previous_end is not None and start != previous_end):
            raise ValueError('History collection has a date gap, overlap or scope mismatch')
        previous_end = end
        loaded[did] = (entry, manifest)
        for saved in rows:
            row = dict(saved, judge_version=saved.get('judge_version', manifest['judge_version']),
                       dataset_id=did)
            if not start <= instant(row['publication_time']) < end:
                raise ValueError('History source is outside its member dates')
            sid = row['source_id']
            if sid in by_id:
                raise ValueError('Duplicate or conflicting source ID across history members')
            by_id[sid] = row
    return loaded, by_id


def query(project, registrations, result, collection, collection_hash, source_ids, cutoff, mode, lookback_days):
    from . import judge_story_context as context

    asset, dataset_id = result['asset'], result['dataset_id']
    loaded, rows = load(project, registrations, asset, collection)
    aliases = collection['topic_aliases']
    normalized = [dict(row, topics=[aliases.get(topic, topic) for topic in row['topics']])
                  for row in rows.values()]
    first, last = collection['members'][0], collection['members'][-1]
    # Every member pin, alias and collection revision participates in this cache identity.
    binding = dict(collection_sha256=collection_hash, implementation_sha256=digest(Path(__file__).read_bytes()))
    combined_hash = digest(context.canonical_json(binding))
    manifest = dict(publication_start_utc=first['start_utc'],
                    publication_end_inclusive_utc=(instant(last['end_exclusive_utc']) -
                                                   timedelta(microseconds=1)).isoformat())
    saved, reused = context.rules_cache(project, collection['collection_id'], combined_hash, manifest, normalized)
    stories = context.story_index(saved['stories'], rows)
    strict = mode == 'strict_available'
    story_available = max(instant(saved['built_at_utc']), instant(collection['created_at_utc']))
    result.update(retrospective=True, history_collection_id=collection['collection_id'],
                  history_collection_sha256=collection_hash, lookback_days=lookback_days,
                  mixed_model_history=collection.get('mixed_model_history', False),
                  history_datasets=[dict(dataset_id=did, manifest_sha256=entry['manifest_sha256'],
                                         configuration_version=entry['configuration_version'])
                                    for did, (entry, _) in loaded.items()],
                  snapshot=dict(source='history_collection_cache', cache_hit=reused,
                                snapshot_id=saved['snapshot_id'], built_at_utc=saved['built_at_utc'],
                                stories_sha256=saved['stories_sha256'], recovery_version=rules.VERSION))

    @cache
    def allowed(did, boundary):
        entry, member_manifest = loaded[did]
        return {s['segment_id'] for s in segments(member_manifest)
                if eligible(s, boundary, mode, member_manifest, entry)}

    def visible(row, boundary):
        availability = row.get('classification_available_at_utc')
        return (instant(row['publication_time']) <= boundary
                and row.get('segment_id', 'legacy') in allowed(row['dataset_id'], boundary)
                and (not strict or story_available <= boundary
                     and bool(availability and instant(availability) <= boundary)))

    for sid in dict.fromkeys(source_ids):
        row = rows.get(sid)
        item = dict(source_id=sid, story=None)
        result['contexts'].append(item)
        if row is None or row['dataset_id'] != dataset_id:
            item['status'] = 'unknown_source'
            continue
        published = instant(row['publication_time'])
        boundary = cutoff or published
        lower = published - timedelta(days=lookback_days)
        item.update(cutoff=boundary.isoformat().replace('+00:00', 'Z'),
                    history_coverage_complete=lower >= instant(first['start_utc'])
                    and boundary < instant(last['end_exclusive_utc']))
        if published > boundary:
            item['status'] = 'after_cutoff'
        elif not visible(row, boundary):
            item['status'] = 'not_available_as_of'
        elif row['status'] != 'judged' or row['strength'] != 'high':
            item['status'] = 'not_high'
        else:
            item.update(status='no_linked_story', headline={k: row[k] for k in context.SOURCE_FIELDS},
                        anchor_dataset_id=dataset_id)
            story = stories.get(sid)
            reports = [dict(report, dataset_id=rows[report['source_id']]['dataset_id'])
                       for report in story['reports']
                       if instant(report['publication_time']) >= lower
                       and visible(rows[report['source_id']], boundary)] if story else []
            if len(reports) > 1:
                known = set()
                for report in reports:
                    facts = set(report['facts'].items())
                    new = facts - known
                    report['role'] = 'first_report' if not known else 'material_update' if new else 'repeat'
                    report['new_facts'] = dict(new)
                    known.update(facts)
                latest = next(r for r in reversed(reports) if r['role'] in context.MATERIAL_ROLES)
                item.update(status='linked', story=dict(tag=story['tag'], story_key=story['story_key'],
                            first_report_at=reports[0]['publication_time'],
                            last_material_update_at=latest['publication_time'], reports=reports))
    return dict(result, status='ok', count=len(result['contexts']))
