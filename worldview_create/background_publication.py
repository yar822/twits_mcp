"""Hot-loaded Gold Background publication for MCP. Reads sealed local data only."""
from collections import Counter
from datetime import timedelta
import json
from pathlib import Path
import re

from twits_mcp.workflow_settings import digest, local_path

from .background import instant, utc

PROJECT = Path(__file__).resolve().parents[1]
INDEX = Path('worldview_create/background_versions/index.json')
LEGACY_REVISION = 'v3-evidence-v621-r5'
SCHEMA = 'gold-background-publication-v1'
SCOPE = ('GC1!', 'marketfeed', -1001263412188)


def read_index(project=PROJECT):
    raw = (Path(project) / INDEX).read_bytes()
    index = json.loads(raw)
    if index.get('v3', {}).get('active_revision') != LEGACY_REVISION:
        raise ValueError('Invalid Gold Background legacy revision')
    default = index.get('gold_marketfeed_default', 'v3')
    if default not in ('v3', 'v4') or (default == 'v4' and not index.get('v4')):
        raise ValueError('Invalid Gold Background default')
    return index, digest(raw)


def default_version(index, scope):
    return index.get('gold_marketfeed_default', 'v3') if scope == SCOPE else 'v1'


def checked_bytes(project, reference, label):
    path = local_path(project, reference['path'])
    raw = path.read_bytes()
    if digest(raw) != reference['sha256']:
        raise ValueError(f'Published Background {label} changed')
    return raw


def read_metadata(reference, *, project=PROJECT):
    descriptor = json.loads(checked_bytes(project, reference, 'descriptor'))
    if (descriptor.get('schema') != SCHEMA or descriptor.get('status') != 'complete'
            or (descriptor.get('instrument'), descriptor.get('channel'), descriptor.get('channel_id')) != SCOPE
            or not re.fullmatch(r'v4-[a-z0-9-]+', descriptor.get('revision', ''))):
        raise ValueError('Invalid Gold Background publication descriptor')
    summary = json.loads(checked_bytes(project, descriptor['summary'], 'summary'))
    if (summary['files']['decisions.jsonl'] != descriptor['decisions']['sha256']
            or summary['pending'] != 0 or summary['scope'] != descriptor['scope']):
        raise ValueError('Gold Background summary or coverage mismatch')
    begin = instant(descriptor['scope']['start_utc'])
    end = instant(descriptor['scope']['end_exclusive_utc'])
    instant(descriptor['published_at_utc'])
    if begin >= end:
        raise ValueError('Invalid Gold Background coverage')
    return descriptor, summary


def read_snapshot(reference, *, project=PROJECT):
    descriptor, summary = read_metadata(reference, project=project)
    raw = checked_bytes(project, descriptor['decisions'], 'decisions')
    begin = instant(descriptor['scope']['start_utc'])
    end = instant(descriptor['scope']['end_exclusive_utc'])
    rows = []
    seen = set()
    for line in raw.splitlines():
        row = json.loads(line)
        identifier = row['source_id']
        if (not re.fullmatch(r'marketfeed:[1-9][0-9]*', identifier) or identifier in seen
                or row['decision'] not in ('include', 'exclude', 'uncertain')
                or not row['reason'].strip() or not row['execution_request_id']
                or digest(row['text'].encode('utf8')) != row['source_text_sha256']
                or not begin <= instant(row['publication_time']) < end):
            raise ValueError('Invalid published Gold Background source or judgment')
        instant(row['selection_available_at_utc'])
        seen.add(identifier)
        rows.append(row)
    if len(rows) != summary['candidate_count'] or dict(Counter(row['decision'] for row in rows)) != summary['counts']:
        raise ValueError('Gold Background result count mismatch')
    return descriptor, summary, rows


def get_asset_background(instrument, channel, channel_id, start, end, as_of, *, index, project=PROJECT):
    if (instrument, channel, channel_id) != SCOPE:
        raise ValueError('Background v4 supports GC1!/marketfeed only')
    begin, finish, cutoff = map(instant, (start, end, as_of))
    if begin > finish:
        raise ValueError('start must not be later than end')
    entry = index.get('v4')
    if not entry:
        raise ValueError('No Background v4 publication')
    reference = entry['snapshot']
    descriptor, summary, rows = read_snapshot(reference, project=project)
    revision = descriptor['revision']
    if revision != entry['active_revision']:
        raise ValueError('Gold Background registry revision mismatch')
    messages, counts = [], Counter()
    provenance = {'kind': 'published_cached_llm_selection', 'prompt_version': summary['prompt'],
                  'pipeline_version': descriptor['pipeline_version'], 'dataset_revision': revision}
    for row in rows:
        published = instant(row['publication_time'])
        if not begin <= published <= finish or published >= cutoff:
            continue
        counts[row['decision']] += 1
        if row['decision'] != 'include':
            continue
        number = row['source_id'].split(':')[-1]
        messages.append({'id': f'{channel_id}:{number}', 'source_id': row['source_id'],
            'ts': utc(published), 'channel': channel, 'channel_id': channel_id,
            'text': row['text'], 'raw_text': row['text'], 'permalink': row['permalink'],
            'decision': 'include', 'reason': row['reason'], 'reason_type': 'llm_summary',
            'explanation_spans': [], 'selection_available_at_utc': row['selection_available_at_utc'],
            'execution_request_id': row['execution_request_id'], 'cache_path': None,
            'provenance': provenance, 'consolidation_provenance': {
                'source_run_records': [{'run_id': descriptor['run_id'],
                                        'execution_request_id': row['execution_request_id']}]}})
    messages.sort(key=lambda row: (instant(row['ts']), int(row['id'].split(':')[-1])), reverse=True)
    tick = timedelta(microseconds=1)
    low = instant(descriptor['scope']['start_utc'])
    high = instant(descriptor['scope']['end_exclusive_utc']) - tick
    effective_end = min(finish, cutoff - tick)
    gaps = []
    if begin <= effective_end:
        if begin < low:
            gaps.append({'start': utc(begin), 'end': utc(min(effective_end, low - tick))})
        if effective_end > high:
            gaps.append({'start': utc(max(begin, high + tick)), 'end': utc(effective_end)})
    return {'instrument': instrument, 'channel': channel, 'start': utc(begin), 'end': utc(finish),
        'as_of': utc(cutoff), 'timezone': 'UTC', 'background_version': 'v4',
        'rule_version': revision, 'selection_method': 'cached_llm_evidence_selection',
        'count': len(messages), 'messages': messages, 'source_status_counts': dict(counts),
        'processing_pending_count': 0, 'review_pending': [], 'display_exclusions': [],
        'headline_policy': descriptor['message_filter']['digest_version'],
        'message_filter': descriptor['message_filter'],
        'coverage': {'complete': not gaps, 'gaps': gaps,
            'effective_end': utc(effective_end) if effective_end >= begin else None,
            'processed_start_inclusive_utc': utc(low), 'processed_through_inclusive_utc': utc(high),
            'scope': 'classified Gold candidates after frozen shared MarketFeed eligibility'},
        'dataset': {'status': 'complete', 'revision': revision, 'version': revision,
            'manifest_path': reference['path'], 'manifest_sha256': reference['sha256'],
            'published_at_utc': descriptor['published_at_utc'],
            'prompt_version': summary['prompt'], 'pipeline_version': descriptor['pipeline_version'],
            'filter_version': summary['candidate_preparation'], 'backend': summary['backend'],
            'model': summary['model'], 'reasoning_effort': summary['reasoning'],
            'source_count': summary['candidate_count'], 'counts': summary['counts'], 'retrospective': True,
            'background_exclusion_policy': descriptor['message_filter']['digest_version']},
        'as_of_policy': 'publication_time_exclusive; judgment and dataset availability are reported separately',
        'new_model_calls': 0, 'telegram_fetches': 0}
