"""Read versioned story context for exact published High judge headlines."""
from datetime import datetime, timedelta, timezone
from functools import cache
import json
from pathlib import Path
import time

from worldview_judge.unattended_state_v2 import run_lock

from . import gold_story_review, gold_story_rules
from .judged_datasets_v2 import MODES, eligible, registry, resolve, segments, validate_entry
from .judged_messages import PROJECT, PUBLICATION, digest, instant, local, read_snapshot
from .workflow_settings import atomic_write

STORY_PUBLICATION = 'config/judge_story_publication.json'
STORY_CACHE = 'data/judge_story_cache'
CACHE_VERSION = 'judge-story-cache-v1'
RULES_SHA256 = digest(b'\x00'.join(Path(module.__file__).read_bytes()
                      for module in (gold_story_rules, gold_story_review)))
SOURCE_FIELDS = ('source_id', 'text', 'publication_time', 'judge_version', 'strength', 'direction')
MATERIAL_ROLES = {'first_report', 'material_update'}
REPORT_FIELDS = (*SOURCE_FIELDS, 'facts', 'new_facts', 'role')


def cutoff_time(value):
    try:
        parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if parsed.utcoffset() is not None:
            return parsed.astimezone(timezone.utc)
    except (AttributeError, TypeError, ValueError):
        pass
    raise ValueError('cutoff must be an ISO-8601 timestamp with a UTC offset')


def verified_json(project, entry):
    raw = local(project, entry['path']).read_bytes()
    if digest(raw) != entry['sha256']:
        raise ValueError('Published story artifact hash mismatch')
    return json.loads(raw)


def story_index(stories, rows):
    """Check that the saved links refer to the exact published evidence."""
    indexed = {}
    identities = set()
    for story in stories:
        key = (story['tag'], *story['story_key'])
        if key in identities or len(story['reports']) < 2:
            raise ValueError('Invalid or duplicate published story identity')
        identities.add(key)
        previous = None
        known_facts = set()
        for report in story['reports']:
            sid = report['source_id']
            row = rows.get(sid)
            order = (instant(report['publication_time']), sid)
            facts = set(report['facts'].items())
            new_facts = facts - known_facts
            role = 'first_report' if previous is None else 'material_update' if new_facts else 'repeat'
            if (row is None or row['status'] != 'judged' or row['strength'] not in {'medium', 'high'}
                    or any(report[field] != row[field] for field in SOURCE_FIELDS) or sid in indexed
                    or previous is not None and order <= previous
                    or not facts or report['role'] != role or dict(new_facts) != report['new_facts']):
                raise ValueError('Published story report does not match its Judge row or chronology')
            previous = order
            known_facts.update(facts)
            indexed[sid] = story
    return indexed


def canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()


def rules_cache(project, dataset_id, manifest_hash, manifest, rows):
    """Build once per immutable Judge manifest and rules implementation."""
    binding = dict(version=CACHE_VERSION, dataset_id=dataset_id,
                   judge_manifest_sha256=manifest_hash, rules_sha256=RULES_SHA256)
    cache_key = digest(canonical_json(binding))
    directory = local(project, STORY_CACHE) / cache_key
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / 'stories.json'

    def read():
        cached = json.loads(path.read_bytes())
        if (cached['binding'] != binding
                or digest(canonical_json(cached['stories'])) != cached['stories_sha256']):
            raise ValueError('Generated story cache integrity mismatch')
        return cached

    if path.exists():
        return read(), True
    deadline = time.monotonic() + 10
    while True:
        try:
            with run_lock(directory):
                if path.exists():
                    return read(), True
                start = manifest['publication_start_utc']
                end = instant(manifest['publication_end_inclusive_utc'], end=True) + timedelta(microseconds=1)
                _, _, groups, _, _ = gold_story_rules.recover(rows, start, end.isoformat())
                stories = [dict(tag=key[0], story_key=list(key[1:]), reports=reports)
                           for key, reports in groups.items() if len(reports) > 1]
                cached = dict(binding=binding, snapshot_id='rules-' + cache_key[:24],
                    built_at_utc=datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'),
                    recovery_version=gold_story_rules.VERSION,
                    stories_sha256=digest(canonical_json(stories)), stories=stories)
                atomic_write(path, canonical_json(cached))
                return cached, False
        except ValueError as error:
            if str(error) != 'This job already has a running owner' or time.monotonic() >= deadline:
                raise
            time.sleep(.05)


def _query(*, dataset_id, source_ids, cutoff=None, availability_mode='historical_cutoff',
          asset='gold', project=PROJECT, history_collection_id=None, lookback_days=21):
    """Use a shared assessment cutoff or each High's own publication time."""
    if not dataset_id:
        raise ValueError('Exact dataset_id is required')
    if not 1 <= len(source_ids) <= 500 or any(type(sid) is not int or sid <= 0 for sid in source_ids):
        raise ValueError('source_ids must contain 1–500 positive numeric IDs')
    if availability_mode not in MODES:
        raise ValueError('Unknown availability_mode')
    if type(lookback_days) is not int or not 1 <= lookback_days <= 365:
        raise ValueError('lookback_days must be an integer from 1 to 365')
    assessment_cutoff = cutoff_time(cutoff) if cutoff is not None else None
    project = Path(project).resolve()
    result = dict(dataset_id=dataset_id, asset=asset,
                  cutoff=assessment_cutoff.isoformat().replace('+00:00', 'Z') if assessment_cutoff else None,
                  cutoff_mode='assessment' if assessment_cutoff else 'anchor_publication',
                  availability_mode=availability_mode, contexts=[], new_model_calls=0, telegram_fetches=0)
    published = json.loads((project / PUBLICATION).read_bytes())
    registrations = registry(published, project)
    bound, error = resolve(registrations, asset, None, dataset_id)
    if error:
        return dict(result, status=error)
    _, _, entry = bound
    from . import judge_story_history
    history = judge_story_history.selection(project, asset, dataset_id, history_collection_id)
    if history:
        collection, collection_hash = history
        return judge_story_history.query(project, registrations, result, collection, collection_hash,
                                         source_ids, assessment_cutoff, availability_mode, lookback_days)
    registry_path = project / STORY_PUBLICATION
    snapshots = (json.loads(registry_path.read_bytes()) if registry_path.exists()
                 else dict(version='judge-story-publication-v1', datasets={}))
    if snapshots['version'] != 'judge-story-publication-v1':
        raise ValueError('Unsupported story publication registry')
    snapshot = snapshots['datasets'].get(asset, {}).get(dataset_id)
    if snapshot is None and asset != 'gold':
        return dict(result, status='no_published_story_context')
    result['retrospective'] = True
    strict = availability_mode == 'strict_available'

    manifest_path = local(project, entry['manifest_path'])
    manifest = json.loads(manifest_path.read_bytes())
    path = local(project, manifest['messages_path'])
    stat = lambda p: (p.stat().st_mtime_ns, p.stat().st_size)
    manifest, rows = read_snapshot(str(project), entry['manifest_path'], entry['manifest_sha256'],
                                   stat(manifest_path), stat(path))
    validate_entry(registrations, asset, dataset_id, entry, manifest)
    # Legacy snapshots stored the judge version on the manifest only.
    rows = [row if 'judge_version' in row else dict(row, judge_version=manifest['judge_version'])
            for row in rows]
    if snapshot:
        if snapshot['judge_manifest_sha256'] != entry['manifest_sha256']:
            raise ValueError('Published story snapshot is bound to a different Judge manifest')
        metadata = verified_json(project, snapshot['summary'])
        if (metadata['dataset_id'] != dataset_id or metadata['manifest_sha256'] != entry['manifest_sha256']
                or metadata['version'] != snapshot['recovery_version']):
            raise ValueError('Published story provenance mismatch')
        stories = verified_json(project, snapshot['stories'])
        if len(stories) != metadata['linked_stories']:
            raise ValueError('Published story count mismatch')
        available_at = snapshot['registered_at_utc']
        result['snapshot'] = {k: snapshot[k] for k in (
            'snapshot_id', 'judge_manifest_sha256', 'recovery_version', 'registered_at_utc')}
        result['snapshot'].update(source='registered_snapshot', stories_sha256=snapshot['stories']['sha256'])
    else:
        cached, reused = rules_cache(project, dataset_id, entry['manifest_sha256'], manifest, rows)
        stories, available_at = cached['stories'], cached['built_at_utc']
        result['snapshot'] = {k: cached[k] for k in (
            'snapshot_id', 'recovery_version', 'stories_sha256', 'built_at_utc')}
        result['snapshot'].update(source='rules_cache', cache_hit=reused,
            rules_sha256=RULES_SHA256, judge_manifest_sha256=entry['manifest_sha256'])
    story_available_at = cutoff_time(available_at) if strict else None
    if story_available_at and assessment_cutoff and story_available_at > assessment_cutoff:
        return dict(result, status='not_available_as_of')
    rows = {row['source_id']: row for row in rows}
    indexed = story_index(stories, rows)
    saved_segments = segments(manifest)

    @cache
    def visible_segments(boundary):
        return {s['segment_id'] for s in saved_segments
                if eligible(s, boundary, availability_mode, manifest, entry)}

    def visible(row, boundary):
        available = row.get('classification_available_at_utc')
        return (instant(row['publication_time']) <= boundary
                and row.get('segment_id', 'legacy') in visible_segments(boundary)
                and (story_available_at is None or story_available_at <= boundary)
                and (not strict or bool(available and instant(available) <= boundary)))

    for sid in dict.fromkeys(source_ids):
        row = rows.get(sid)
        context = dict(source_id=sid, story=None)
        if row is None:
            context['status'] = 'unknown_source'
            result['contexts'].append(context)
            continue
        published_at = instant(row['publication_time'])
        boundary = assessment_cutoff or published_at
        if assessment_cutoff is None:
            context['cutoff'] = published_at.isoformat().replace('+00:00', 'Z')
        if published_at > boundary:
            context['status'] = 'after_cutoff'
        elif not visible(row, boundary):
            context['status'] = 'not_available_as_of'
        elif row['status'] != 'judged' or row['strength'] != 'high':
            context['status'] = 'not_high'
        else:
            context['status'] = 'no_linked_story'
            context['headline'] = {key: row[key] for key in SOURCE_FIELDS}
            story = indexed.get(sid)
            reports = [item for item in story['reports']
                       if visible(rows[item['source_id']], boundary)] if story else []
            if len(reports) > 1:
                last_update = next((item for item in reversed(reports) if item['role'] in MATERIAL_ROLES), None)
                context.update(status='linked', story=dict(tag=story['tag'], story_key=story['story_key'],
                    first_report_at=reports[0]['publication_time'],
                    last_material_update_at=last_update['publication_time'] if last_update else None,
                    reports=[{key: item[key] for key in REPORT_FIELDS} for item in reports]))
        result['contexts'].append(context)
    return dict(result, status='ok', count=len(result['contexts']))


def query(*, dataset_id, source_ids, cutoff=None, availability_mode='historical_cutoff',
          asset='gold', project=PROJECT, history_collection_id=None, lookback_days=21):
    result = _query(dataset_id=dataset_id, source_ids=source_ids, cutoff=cutoff,
                    availability_mode=availability_mode, asset=asset, project=project,
                    history_collection_id=history_collection_id, lookback_days=lookback_days)
    if result['status'] != 'ok':
        return result
    from . import judge_story_relationships
    project = Path(project).resolve()
    registrations = registry(json.loads((project / PUBLICATION).read_bytes()), project)
    selected, error = resolve(registrations, asset, None, dataset_id)
    if error:
        raise ValueError('Judge publication changed during story lookup')
    return judge_story_relationships.attach(result, project, registrations, selected[2],
        cutoff_time(cutoff) if cutoff else None, availability_mode, lookback_days)
