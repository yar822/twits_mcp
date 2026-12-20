"""Read an accepted local Background output without registering/publicizing it."""
from collections import Counter
import hashlib
import json
from pathlib import Path
from twits_mcp import workflow_settings as settings


def read_snapshot(reference, *, project=settings.PROJECT):
    path = settings.local_path(project, reference['path'])
    if settings.digest(path.read_bytes()) != reference['sha256']:
        raise ValueError('Bound Background descriptor changed')
    descriptor = settings.read(path)
    if descriptor.get('schema') != 'background-job-output-v1':
        from .background_publication import read_snapshot as published
        return published(reference, project=project)
    if descriptor.get('status') != 'complete' or descriptor.get('published') is not False:
        raise ValueError('Complete unpublished Background output required')
    def checked(item):
        target = settings.local_path(project, item['path'])
        if settings.digest(target.read_bytes()) != item['sha256']:
            raise ValueError('Bound Background output changed')
        return target
    summary = settings.read(checked(descriptor['summary']))
    rows = [json.loads(line) for line in checked(descriptor['decisions']).read_bytes().splitlines()]
    if (summary['pending'] or summary['scope'] != descriptor['scope'] or len(rows) != summary['candidate_count']
            or dict(Counter(r['decision'] for r in rows)) != summary['counts']
            or summary['files']['decisions.jsonl'] != descriptor['decisions']['sha256']
            or len({r['source_id'] for r in rows}) != len(rows)):
        raise ValueError('Bound Background coverage/count mismatch')
    from .background import instant
    begin, end = map(instant, (descriptor['scope']['start_utc'], descriptor['scope']['end_exclusive_utc']))
    instant(descriptor['available_at_utc'])
    for row in rows:
        if (row['decision'] not in ('include', 'exclude', 'uncertain') or not row['reason'].strip()
                or not row.get('execution_request_id') or not row['source_id'].startswith(descriptor['channel'] + ':')
                or hashlib.sha256(row['text'].encode()).hexdigest() != row['source_text_sha256']
                or not begin <= instant(row['publication_time']) < end):
            raise ValueError('Invalid bound Background decision')
        instant(row['selection_available_at_utc'])
    # Legacy weekly context records publication separately from actual availability.
    # Null means unpublished; never invent a publication time for local output.
    return {**descriptor, 'published_at_utc': None}, summary, rows
