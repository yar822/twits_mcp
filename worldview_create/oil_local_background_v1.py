"""Read the frozen Oil pilot evidence without publishing incomplete Background."""

from collections import Counter
import json
import re

from twits_mcp.workflow_settings import digest
from .background import instant
from .background_publication import checked_bytes


def read_snapshot(reference, *, project):
    descriptor = json.loads(checked_bytes(project, reference, 'Oil pilot descriptor'))
    if (descriptor.get('instrument'), descriptor.get('channel'), descriptor.get('channel_id')) != (
            'BRN1!', 'marketfeed', -1001263412188):
        raise ValueError('Oil pilot requires Brent and MarketFeed')
    summary = json.loads(checked_bytes(project, descriptor['summary'], 'Oil pilot summary'))
    if summary['scope'] != descriptor['scope'] or summary['status'] != 'completed_with_unresolved':
        raise ValueError('Unexpected Oil Background scope or status')
    begin = instant(summary['scope']['start_utc'])
    end = instant(summary['scope']['end_exclusive_utc'])
    seen = set()
    files = {}
    for kind in ('decisions', 'pending'):
        binding = descriptor[kind]
        raw = checked_bytes(project, binding, f'Oil pilot {kind}')
        if binding['sha256'] != summary['files'][kind + '.jsonl']:
            raise ValueError('Oil Background summary hash mismatch')
        rows = [json.loads(line) for line in raw.splitlines()]
        for row in rows:
            identifier = row['source_id']
            if (not re.fullmatch(r'marketfeed:[1-9][0-9]*', identifier) or identifier in seen
                    or digest(row['text'].encode('utf-8')) != row['source_text_sha256']
                    or not begin <= instant(row['publication_time']) < end):
                raise ValueError('Invalid Oil Background source identity, text or timestamp')
            seen.add(identifier)
            if kind == 'decisions':
                if (row['decision'] not in ('include', 'exclude', 'uncertain')
                        or not row['reason'].strip() or not row['execution_request_id']):
                    raise ValueError('Invalid validated Oil Background decision')
                instant(row['selection_available_at_utc'])
            elif 'decision' in row or not row.get('processing_status'):
                raise ValueError('Unresolved Oil evidence cannot carry a validated decision')
        files[kind] = rows
    if (len(seen) != summary['candidate_count'] or len(files['decisions']) != summary['accepted']
            or len(files['pending']) != summary['pending']
            or dict(Counter(row['decision'] for row in files['decisions'])) != summary['counts']):
        raise ValueError('Oil Background accounting mismatch')
    return descriptor, summary, files['decisions'], files['pending']
