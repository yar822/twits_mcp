"""Hot-loaded, instrument-scoped Background publications. Reads sealed data only."""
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
BTC_SCOPE = ('BTCUSD', 'marketfeed', -1001263412188)
NQ_SCOPE = ('NQ1!', 'marketfeed', -1001263412188)
MX_SCOPES = (('MX1!', 'markettwits', -1001203560567), ('MX1!', 'marketfeed', -1001263412188))
USDRUB_SCOPES = (('USDRUB', 'markettwits', -1001203560567), ('USDRUB', 'marketfeed', -1001263412188))
MULTISOURCE_SCOPES = {'MX1!': MX_SCOPES, 'USDRUB': USDRUB_SCOPES}
ASSET_SCOPES = (BTC_SCOPE, *MX_SCOPES, NQ_SCOPE, *USDRUB_SCOPES)
PUBLISHED_SCOPES = (SCOPE, *ASSET_SCOPES)
ASSET_SCHEMA = 'asset-background-publication-v1'


def publication_entry(index, scope):
    if scope == SCOPE:
        return index.get('v4')
    if scope in ASSET_SCOPES:
        return index.get('asset_publications', {}).get('/'.join(scope[:2]), {}).get('v4')
    return None


def read_index(project=PROJECT):
    raw = (Path(project) / INDEX).read_bytes()
    index = json.loads(raw)
    if index.get('v3', {}).get('active_revision') != LEGACY_REVISION:
        raise ValueError('Invalid Gold Background legacy revision')
    default = index.get('gold_marketfeed_default', 'v3')
    if default not in ('v3', 'v4') or (default == 'v4' and not index.get('v4')):
        raise ValueError('Invalid Gold Background default')
    for scope in ASSET_SCOPES:
        entry = index.get('asset_publications', {}).get('/'.join(scope[:2]))
        if entry is not None and (entry.get('default_version') != 'v4' or not entry.get('v4')
                or (entry.get('instrument'),entry.get('channel'),entry.get('channel_id')) != scope):
            raise ValueError(f'Invalid Background publication binding: {scope[0]}/{scope[1]}')
    return index, digest(raw)


def default_version(index, scope):
    if scope == SCOPE:
        return index.get('gold_marketfeed_default', 'v3')
    if scope in ASSET_SCOPES:
        return index.get('asset_publications', {}).get('/'.join(scope[:2]), {}).get('default_version', 'v1')
    return 'v1'


def checked_bytes(project, reference, label):
    path = local_path(project, reference['path'])
    raw = path.read_bytes()
    if digest(raw) != reference['sha256']:
        raise ValueError(f'Published Background {label} changed')
    return raw


def read_metadata(reference, *, project=PROJECT):
    descriptor = json.loads(checked_bytes(project, reference, 'descriptor'))
    scope = (descriptor.get('instrument'), descriptor.get('channel'), descriptor.get('channel_id'))
    if (descriptor.get('schema') not in (SCHEMA, ASSET_SCHEMA) or descriptor.get('status') != 'complete'
            or scope not in PUBLISHED_SCOPES
            or (descriptor.get('schema') == SCHEMA and scope != SCOPE)
            or not re.fullmatch(r'v4-[a-z0-9-]+', descriptor.get('revision', ''))):
        raise ValueError('Invalid Background publication descriptor')
    summary = json.loads(checked_bytes(project, descriptor['summary'], 'summary'))
    if (summary['files']['decisions.jsonl'] != descriptor['decisions']['sha256']
            or summary['pending'] != 0 or summary['scope'] != descriptor['scope']):
        raise ValueError('Gold Background summary or coverage mismatch')
    begin = instant(descriptor['scope']['start_utc'])
    end = instant(descriptor['scope']['end_exclusive_utc'])
    instant(descriptor['published_at_utc'])
    if begin >= end:
        raise ValueError('Invalid Gold Background coverage')
    observed = instant(descriptor.get('observed_through_exclusive_utc', descriptor['scope']['end_exclusive_utc']))
    if not begin < observed <= end:
        raise ValueError('Invalid observed Background coverage')
    return descriptor, summary


def read_snapshot(reference, *, project=PROJECT):
    descriptor, summary = read_metadata(reference, project=project)
    raw = checked_bytes(project, descriptor['decisions'], 'decisions')
    begin = instant(descriptor['scope']['start_utc'])
    end = instant(descriptor['scope']['end_exclusive_utc'])
    observed = instant(descriptor.get('observed_through_exclusive_utc', descriptor['scope']['end_exclusive_utc']))
    rows = []
    seen = set()
    for line in raw.splitlines():
        row = json.loads(line)
        identifier = row['source_id']
        manual_review = (descriptor['instrument'] == NQ_SCOPE[0]
                         and row.get('addition_source') == 'manual_review_original_filter_miss'
                         and row['decision'] == 'include')
        if descriptor['instrument'] == 'USDRUB':
            manual_review = row.get('decision_provenance') == 'manual_source_review_after_technical_recovery'
            if row['decision'] == 'include' and (
                row.get('evidence_type') not in ('explained_move', 'driver_evidence')
                or row.get('benchmark_scope') not in ('usd_rub', 'broad_rub_fx', 'other_rub_pair')
                or row.get('evidence_status') not in ('observed', 'announced', 'expected')
                or (row['evidence_type'] == 'explained_move' and row['evidence_status'] != 'observed')
            ):
                raise ValueError('Invalid USD/RUB evidence labels')
        if (not re.fullmatch(re.escape(descriptor['channel'])+r':[1-9][0-9]*', identifier) or identifier in seen
                or row['decision'] not in ('include', 'exclude', 'uncertain')
                or not row['reason'].strip()
                or (bool(row.get('execution_request_id')) == manual_review)
                or digest(row['text'].encode('utf8')) != row['source_text_sha256']
                or not begin <= instant(row['publication_time']) < min(end, observed)):
            raise ValueError('Invalid published Gold Background source or judgment')
        instant(row['selection_available_at_utc'])
        seen.add(identifier)
        rows.append(row)
    if len(rows) != summary['candidate_count'] or dict(Counter(row['decision'] for row in rows)) != summary['counts']:
        raise ValueError('Gold Background result count mismatch')
    return descriptor, summary, rows


def get_asset_background(instrument, channel, channel_id, start, end, as_of, *, index, project=PROJECT):
    scope = (instrument, channel, channel_id)
    if scope not in PUBLISHED_SCOPES:
        raise ValueError('Background v4 requires a published instrument/source binding')
    begin, finish, cutoff = map(instant, (start, end, as_of))
    if begin > finish:
        raise ValueError('start must not be later than end')
    entry = publication_entry(index, scope)
    if not entry:
        raise ValueError('No Background v4 publication')
    reference = entry['snapshot']
    descriptor, summary, rows = read_snapshot(reference, project=project)
    if (descriptor['instrument'], descriptor['channel'], descriptor['channel_id']) != scope:
        raise ValueError('Background snapshot belongs to another instrument/source')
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
        request_id = row.get('execution_request_id')
        reviewed = instrument == 'USDRUB' and row.get('source_review')
        messages.append({'id': f'{channel_id}:{number}', 'source_id': row['source_id'],
            'ts': utc(published), 'channel': channel, 'channel_id': channel_id,
            'text': row['text'], 'raw_text': row['text'], 'permalink': row['permalink'],
            'decision': 'include', 'reason': row['reason'],
            'reason_type': 'source_review' if not request_id or reviewed else 'llm_summary',
            **{field: row[field] for field in ('evidence_type', 'benchmark_scope', 'evidence_status') if field in row},
            'explanation_spans': [], 'selection_available_at_utc': row['selection_available_at_utc'],
            'execution_request_id': request_id, 'cache_path': None,
            'provenance': provenance, 'consolidation_provenance': {
                'source_run_records': [{'run_id': row.get('origin_run_id', descriptor['run_id']),
                                        'execution_request_id': request_id}]}})
    messages.sort(key=lambda row: (instant(row['ts']), int(row['id'].split(':')[-1])), reverse=True)
    tick = timedelta(microseconds=1)
    low = instant(descriptor['scope']['start_utc'])
    high = instant(descriptor.get('observed_through_exclusive_utc', descriptor['scope']['end_exclusive_utc'])) - tick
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
            'scope': 'classified instrument candidates after frozen shared source eligibility',
            'note': descriptor.get('coverage_note', 'Cached coverage is not proof of complete upstream history.')},
        'dataset': {'status': 'complete', 'revision': revision, 'version': revision,
            'manifest_path': reference['path'], 'manifest_sha256': reference['sha256'],
            'published_at_utc': descriptor['published_at_utc'],
            'prompt_version': summary['prompt'], 'pipeline_version': descriptor['pipeline_version'],
            **({'asset_profile_version': summary['asset_profile_version'],
                'rendered_prompt_sha256': summary['rendered_prompt_sha256']}
               if summary.get('asset_profile_version') else {}),
            'filter_version': summary['candidate_preparation'], 'backend': summary['backend'],
            'model': summary['model'], 'reasoning_effort': summary['reasoning'],
            'source_count': summary['candidate_count'], 'counts': summary['counts'], 'retrospective': True,
            **({'reviewed_source_count': summary['reviewed_source_count']}
               if 'reviewed_source_count' in summary else {}),
            'background_exclusion_policy': descriptor['message_filter']['digest_version']},
        'as_of_policy': 'publication_time_exclusive; judgment and dataset availability are reported separately',
        'new_model_calls': 0, 'telegram_fetches': 0}


def combine_sources(results):
    """Combine an atomic registry view, retaining channel identities and coverage."""
    if not results:
        raise ValueError('Background source results required')
    first = results[0]
    scopes = MULTISOURCE_SCOPES.get(first['instrument'], ())
    if not scopes or len(results) != len(scopes) or {
        (r['instrument'], r['channel']) for r in results
    } != {(scope[0], scope[1]) for scope in scopes}:
        raise ValueError('Background source bindings differ')
    for field in ('start','end','as_of','background_version','rule_version'):
        if any(r[field] != first[field] for r in results):
            raise ValueError('MX source snapshots differ')
    messages = [m for r in results for m in r['messages']]
    if len({m['source_id'] for m in messages}) != len(messages):
        raise ValueError('Duplicate Background source identity')
    messages.sort(key=lambda m:(instant(m['ts']),m['source_id']),reverse=True)
    counts = Counter()
    for r in results: counts.update(r['source_status_counts'])
    dataset_counts = Counter()
    for r in results: dataset_counts.update(r['dataset']['counts'])
    return {**first, 'channel':'all','count':len(messages),'messages':messages,
        'source_status_counts':dict(counts),
        'message_filter':{'by_source':{r['channel']:r['message_filter'] for r in results}},
        'headline_policy':'source_specific_frozen_eligibility',
        'coverage':{'complete':all(r['coverage']['complete'] for r in results),
                    'gaps':[dict(g,channel=r['channel']) for r in results for g in r['coverage']['gaps']],
                    'by_source':{r['channel']:r['coverage'] for r in results}},
        'dataset':{**first['dataset'],'source_count':sum(r['dataset']['source_count'] for r in results),
                   'counts':dict(dataset_counts),'sources':{r['channel']:r['dataset'] for r in results}},
        'duplicate_count_status':{'by_source':{r['channel']:r.get('duplicate_count_status') for r in results}}}
