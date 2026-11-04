"""Background v2: read a pinned partial judge extraction, never run inference."""
from collections import Counter
from datetime import timedelta
import hashlib
import json
from pathlib import Path

from .background import instant, utc

PROJECT = Path(__file__).resolve().parents[1]
MANIFEST = 'worldview_create/background_versions/v2-judge-r1/version.json'


def load_dataset():
    manifest = json.loads((PROJECT / MANIFEST).read_text(encoding='utf8'))
    loaded = {}
    for name, ref in manifest['references'].items():
        path = (PROJECT / ref['path']).resolve()
        if not path.is_relative_to(PROJECT.resolve()):
            raise ValueError('Unsafe background dataset reference')
        content = path.read_bytes()
        if hashlib.sha256(content).hexdigest() != ref['sha256']:
            raise ValueError('Background v2 cached evidence changed: ' + name)
        loaded[name] = ([json.loads(line) for line in content.decode('utf8').splitlines() if line.strip()]
                        if path.suffix == '.jsonl' else json.loads(content))
    return manifest, loaded


def get_asset_background(instrument, channel, channel_id, start, end, as_of):
    if instrument != 'GC1!' or channel != 'marketfeed':
        raise ValueError('Background v2 currently has saved GC1!/marketfeed metadata only; no inference or fallback')
    begin, finish, cutoff = map(instant, (start, end, as_of))
    if begin > finish:
        raise ValueError('start must not be later than end')
    manifest, data = load_dataset()
    expected = {}
    for target in data['inputs']['payload']['targets']:
        members = target.get('event_packet', {}).get('members')
        members = members or [{'id': target['source_id'], 'at': target['at'], 'text': target['text']}]
        for source in members:
            if source['id'] in expected:
                raise ValueError('Duplicate v2 source identity')
            expected[source['id']] = source
    saved = {}
    for row in data['metadata']:
        ident = row['source_id']
        if ident in saved or ident not in expected:
            raise ValueError('Invalid v2 metadata identity')
        source = expected[ident]
        if row['text'] != source['text'] or instant(row['publication_time']) != instant(source['at']):
            raise ValueError('V2 source text/time differs from frozen inputs')
        if row['eligible'] != (row['status'] == 'explained_move'):
            raise ValueError('V2 status and eligibility differ')
        for observation in row['observations']:
            for key in ('move', 'cause', 'link', 'reported_period'):
                span = observation[key]
                if span and source['text'][span['start']:span['end']] != span['text']:
                    raise ValueError('V2 quotation is not verbatim')
        saved[ident] = row
    def in_window(value):
        at = instant(value)
        return begin <= at <= finish and at < cutoff
    messages, pending, counts = [], [], Counter()
    for ident, source in expected.items():
        if not in_window(source['at']):
            continue
        public = {'id': f"{channel_id}:{ident.split(':')[-1]}", 'ts': utc(instant(source['at'])),
                  'channel': channel, 'channel_id': channel_id, 'text': source['text'],
                  'raw_text': source['text'], 'permalink': 'https://t.me/marketfeed/' + ident.split(':')[-1]}
        row = saved.get(ident)
        if row is None:
            counts['processing_pending'] += 1
            pending.append({**public, 'status': 'processing_pending', 'eligible': None,
                            'reason': 'Saved judge metadata unresolved; no automatic inference'})
            continue
        counts[row['status']] += 1
        if row['eligible']:
            messages.append({**public, 'asset_background': row['observations'],
                'explanation_spans': [{**o['link'], 'rule': 'judge_exact_source_quote'} for o in row['observations']],
                'metadata_available_at_utc': row['metadata_available_at_utc'],
                'metadata_context_cutoff_utc': row['metadata_context_cutoff_utc'],
                'judge_processing_status': row['judge_processing_status']})
    effective_end = min(finish, cutoff - timedelta(microseconds=1))
    dataset_start, dataset_end = instant(manifest['start_utc']), instant(manifest['end_exclusive_utc'])
    gaps = []
    if begin <= effective_end:
        if begin < dataset_start:
            gaps.append({'start': utc(begin), 'end': utc(min(effective_end, dataset_start - timedelta(microseconds=1)))})
        if effective_end >= dataset_end:
            gaps.append({'start': utc(max(begin, dataset_end)), 'end': utc(effective_end)})
    messages.sort(key=lambda r: (instant(r['ts']), int(r['id'].split(':')[-1])), reverse=True)
    pending.sort(key=lambda r: (instant(r['ts']), int(r['id'].split(':')[-1])), reverse=True)
    return {'instrument': instrument, 'channel': channel, 'start': utc(begin), 'end': utc(finish),
            'as_of': utc(cutoff), 'timezone': 'UTC', 'background_version': 'v2',
            'selection_method': 'cached_updated_judge', 'rule_version': manifest['judge_protocol'],
            'count': len(messages), 'messages': messages, 'review_pending': pending,
            'source_status_counts': dict(counts),
            'coverage': {'complete': not gaps and not pending, 'gaps': gaps,
                         'effective_end': utc(effective_end) if effective_end >= begin else None,
                         'scope': 'frozen cached judge targets plus archive controls; not full raw archive'},
            'dataset': {'status': manifest['status'], 'revision': manifest['revision'],
                        'start_utc': manifest['start_utc'], 'end_exclusive_utc': manifest['end_exclusive_utc'],
                        'retrospective': True, 'historical_model_calls': manifest['historical_model_calls']},
            'as_of_policy': 'publication_time_exclusive; cached judgments were produced later and are retrospective',
            'new_model_calls': 0, 'telegram_fetches': 0}
