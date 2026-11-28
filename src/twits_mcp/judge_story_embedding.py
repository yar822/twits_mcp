"""Collect rule-screened story evidence selected by independent dense retrieval."""
from array import array
from collections import OrderedDict
from contextlib import closing
from datetime import timedelta
from heapq import nlargest
import math
import operator
from pathlib import Path
import sqlite3
from threading import Lock

from . import gold_story_embedding_index as index
from .gold_story_embedding_relevance import VERSION as RELEVANCE_VERSION, classify
from .gold_story_metadata import source_rows
from .judge_story_collection import DEFAULT_LOOKBACK_DAYS, MAX_LOOKBACK_DAYS
from .judge_story_context import cutoff_time
from .judged_datasets_v2 import MODES, eligible, manifest as read_manifest, segments
from .judged_messages import PROJECT, digest, instant, local

SHORTLIST = 32
dot = getattr(math, 'sumprod', lambda left, right: math.fsum(map(operator.mul, left, right)))
_queries = OrderedDict()
_query_lock = Lock()


def cached_query(revision, text):
    cache_key = (revision, digest(text.encode()))
    with _query_lock:
        existing = _queries.get(cache_key)
        if existing is not None:
            _queries.move_to_end(cache_key)
            return existing, False
    index.verify_model()
    vector = index.embed([index.PREFIX + text])[0]
    with _query_lock:
        _queries[cache_key] = vector
        _queries.move_to_end(cache_key)
        if len(_queries) > 256:
            _queries.popitem(last=False)
    return vector, True


def neighbors(conn, start, end, sid, vector, boundary, allowed):
    query = array('f')
    query.frombytes(vector)
    if len(query) != index.WIDTH:
        raise ValueError('Query vector width changed')

    def scores():
        for row in conn.execute('SELECT * FROM documents WHERE published>=? AND published<=? AND id<>?',
                                (index.encode_time(start), index.encode_time(end), sid)):
            if (boundary is None and instant(row['time']) == end) or not allowed(row):
                continue
            candidate = array('f')
            candidate.frombytes(row['vector'])
            if len(candidate) != index.WIDTH:
                raise ValueError('Indexed vector width changed')
            yield dot(query, candidate), row['id'], row

    return nlargest(SHORTLIST, scores(), key=lambda value: (value[0], -value[1]))


def query(*, dataset_id, source_ids, cutoff=None, asset='gold', availability_mode='historical_cutoff',
          lookback_days=DEFAULT_LOOKBACK_DAYS, project=PROJECT):
    if not dataset_id or not 1 <= len(source_ids) <= 500 or any(type(sid) is not int or sid <= 0 for sid in source_ids):
        raise ValueError('Provide an exact dataset_id and 1 to 500 positive source IDs')
    if availability_mode not in MODES:
        raise ValueError('Unknown availability mode')
    if type(lookback_days) is not int or not 1 <= lookback_days <= MAX_LOOKBACK_DAYS:
        raise ValueError(f'lookback_days must be an integer from 1 to {MAX_LOOKBACK_DAYS}')
    assessment = cutoff_time(cutoff) if cutoff is not None else None
    result = dict(dataset_id=dataset_id, asset=asset, retrieval_version=index.VERSION,
                  relevance_version=RELEVANCE_VERSION,
                  lookback_days=lookback_days, availability_mode=availability_mode,
                  cutoff=cutoff, contexts=[], embedding_requests=0, generative_llm_calls=0, telegram_fetches=0)
    if asset != 'gold':
        return dict(result, status='no_embedding_collection')
    project = Path(project).resolve()
    path = local(project, index.INDEX_PATH)
    if not path.is_file():
        return dict(result, status='no_embedding_index')
    entry, rows = source_rows(project, dataset_id)
    manifest = read_manifest(project, entry)
    by_id = {row['source_id']: row for row in rows}
    profile = index.profile_at(project)
    source = local(project, profile['archive_path'])
    strict = availability_mode == 'strict_available'
    with closing(index.connect(path, 'ro')) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN')
        try:
            info = index.metadata(conn)
            state = index.source_state(source, profile['channel_id'])
            index.verify_index(info, profile, state)
        except (ValueError, OSError, sqlite3.Error) as error:
            return dict(result, status='embedding_index_unavailable', detail=str(error))
        coverage_start, coverage_end = (instant(info[key]) for key in ('start', 'end_exclusive'))
        result['index'] = {key: info[key] for key in ('revision', 'start', 'end_exclusive', 'count')}
        result['model'] = index.MODEL_BINDING['model']
        segment_rows = segments(manifest)

        for sid in dict.fromkeys(source_ids):
            context = dict(source_id=sid, related_reports=[], background_candidates=[])
            result['contexts'].append(context)
            anchor = by_id.get(sid)
            if anchor is None:
                context['status'] = 'unknown_source'
                continue
            published = instant(anchor['publication_time'])
            boundary = assessment or published
            context['cutoff'] = boundary.isoformat()
            allowed_segments = {segment['segment_id'] for segment in segment_rows
                                if eligible(segment, boundary, availability_mode, manifest, entry)}

            def judge_visible(row):
                available = row.get('classification_available_at_utc')
                return (row.get('segment_id', 'legacy') in allowed_segments and
                        (not strict or bool(available and instant(available) <= boundary)))

            if published > boundary:
                context['status'] = 'after_cutoff'
                continue
            if not judge_visible(anchor) or strict and instant(info['built_at']) > boundary:
                context['status'] = 'not_available_as_of'
                continue
            if anchor['status'] != 'judged' or anchor['strength'] != 'high':
                context['status'] = 'not_high'
                continue
            start = published - timedelta(days=lookback_days)
            context['coverage_complete'] = start >= coverage_start and boundary < coverage_end
            if boundary < coverage_start or start >= coverage_end:
                context['status'] = 'outside_index_coverage'
                continue

            def matching_judge_row(record):
                judged = by_id.get(record['id'])
                if (judged and judged['text'] == record['original']
                        and instant(judged['publication_time']) == instant(record['time'])):
                    return judged

            def evidence_visible(record):
                judged = matching_judge_row(record)
                return (not strict and judged is None or judged is not None and judge_visible(judged))

            key = digest(anchor['text'].encode())
            saved = conn.execute('SELECT vector FROM anchor_vectors WHERE hash=?', (key,)).fetchone()
            if saved:
                vector = saved['vector']
            else:
                try:
                    vector, requested = cached_query(info['revision'], anchor['text'])
                    result['embedding_requests'] += requested
                except (ValueError, OSError) as error:
                    context.update(status='embedding_unavailable', detail=str(error))
                    continue

            for similarity, candidate_id, record in neighbors(conn, start, boundary, sid, vector,
                                                               assessment, evidence_visible):
                candidate = dict(text=record['original'], publication_time=record['time'])
                match = classify(anchor, candidate)
                if not match:
                    continue
                kind, rule = match
                item = dict(source_id=candidate_id, **candidate, permalink=record['permalink'],
                            similarity=round(similarity, 6), relevance_rule=rule)
                judged = matching_judge_row(record)
                if judged is not None:
                    item['strength'] = judged['strength']
                key = 'related_reports' if kind == 'related' else 'background_candidates'
                limit = 5 if kind == 'related' else 3
                if len(context[key]) < limit:
                    context[key].append(item)
            context['status'] = ('collected' if context['related_reports'] or context['background_candidates']
                                 else 'no_supported_matches')
        try:
            index.verify_index(info, profile, index.source_state(source, profile['channel_id']))
        except (ValueError, OSError, sqlite3.Error) as error:
            return dict(result, status='embedding_index_unavailable', detail=str(error), contexts=[])
    return dict(result, status='ok', count=len(result['contexts']))
