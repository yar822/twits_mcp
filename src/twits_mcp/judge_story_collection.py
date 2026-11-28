"""Collect assigned Judge reports and keyword candidates for a saved story."""
from collections import OrderedDict, defaultdict
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
import re
import sqlite3
from threading import Lock

from . import gold_story_archive_index as archive_fts
from .gold_story_assignment import COLLECTION_DIRECTORY
from .gold_story_collection import VERSION, load
from .gold_story_metadata import source_rows
from . import gold_story_relevance as relevance
from .judge_story_context import canonical_json, cutoff_time
from .judged_datasets_v2 import MODES, eligible, segments
from .judged_messages import PROJECT, digest, instant, local
from .message_loader import load_messages

DEFAULT_LOOKBACK_DAYS = 21
MAX_LOOKBACK_DAYS = 365
_archive_cache = OrderedDict()
_archive_cache_lock = Lock()


def keyword_match(text, groups):
    return all(any(term.search(text) for term in group) for group in groups)


def ranked(rows, start, boundary, publication, route, anchor_text, broad_terms,
           *, archive=False, cpi_actuals=frozenset()):
    name, evidence, _ = route
    terms = relevance.informative(anchor_text)
    pairs = relevance.bigrams(anchor_text)
    candidates = []
    for at, sid, row, text in rows:
        if not start <= at <= boundary or evidence and not evidence.search(text):
            continue
        if name == 'us_cpi' and abs(publication - at) > timedelta(minutes=30):
            # Older commentary must supply a comparable reported reading.
            if not cpi_actuals or not relevance.US.search(text) or not cpi_actuals.intersection(
                    relevance.comparable_cpi(row['text'])):
                continue
        score = relevance.score(name, anchor_text, text, terms, pairs, broad_terms)
        if name == 'bofa_gold_crowding' and score == 1 and (archive or abs(publication - at) > timedelta(days=8)):
            continue
        if name == 'china_tariff_deadline' and score == 1 and archive:
            continue
        if score:
            overlap = len(terms.intersection(relevance.informative(text)))
            candidates.append((score, overlap, at, sid, row))
    candidates.sort(key=lambda item: item[:4], reverse=True)
    return [row for _, _, _, _, row in candidates]


def archive_queries(active):
    plans = {}
    for story, start, stop, _, (name, evidence, _), *_ in active:
        key = (story['tag'], name)
        if key in plans:
            earlier, later, match, terms = plans[key]
            plans[key] = min(start, earlier), max(stop, later), match, terms
        else:
            terms = story['keyword_groups']
            groups = [[re.compile(r'(?<!\w)' + re.escape(relevance.normalized(term)) + r'(?!\w)')
                       for term in group] for group in terms]
            match = evidence.search if evidence else lambda text, groups=groups: keyword_match(text, groups)
            plans[key] = start, stop, match, relevance.ARCHIVE_TERMS.get(name, terms if not evidence else ())
    return plans


def archive_hits(rows, known):
    for row, text in rows:
        sid = int(row['source_id'].rsplit(':', 1)[-1])
        if sid not in known:
            yield instant(row['publication_time']), sid, row, text


def archive_results(active, matches):
    results = []
    for story, start, boundary, publication, route, anchor_text, broad_terms, cpi_actuals, _ in active:
        candidates = ranked(matches[story['tag'], route[0]], start, boundary, publication, route,
                            anchor_text, broad_terms, archive=True, cpi_actuals=cpi_actuals)
        # Expanded fallback history can inform the story without presenting
        # older topic matches as evidence about the anchor's development.
        recent_start = publication - timedelta(days=DEFAULT_LOOKBACK_DAYS)
        background = []
        if route[0] == 'anchor_overlap' and start < recent_start:
            background = [row for row in candidates if instant(row['publication_time']) < recent_start]
            candidates = [row for row in candidates if instant(row['publication_time']) >= recent_start]

        def show(rows):
            return [dict(source_id=int(row['source_id'].rsplit(':', 1)[-1]), publication_time=row['publication_time'],
                         text=row['text'], permalink=row['permalink'], status='keyword_candidate') for row in rows]

        results.append(dict(archive_candidate_count=len(candidates), archive_candidates=show(candidates[:8]),
                            archive_background_count=len(background), archive_background_candidates=show(background[:4])))
    return results


def collect_archive(project, profile, active, known, cache_key, use_index):
    plans = archive_queries(active)
    begin = min(start for start, _, _, _ in plans.values())
    end = max(stop for _, stop, _, _ in plans.values()) + timedelta(microseconds=1)
    if use_index:
        try:
            with archive_fts.reader(project, profile, begin, end) as (conn, info):
                key = (project, info['revision'], cache_key) if len(active) <= 20 else None
                with _archive_cache_lock:
                    cached = _archive_cache.get(key)
                    if cached is not None:
                        _archive_cache.move_to_end(key)
                if cached is not None:
                    return deepcopy(cached), 'sqlite_fts5', True, info['revision']
                matches = {}
                for route, (start, stop, match, groups) in plans.items():
                    rows = archive_fts.search(conn, profile['source'], start, stop + timedelta(microseconds=1), groups)
                    matches[route] = [hit for hit in archive_hits(rows, known) if match(hit[3])]
                results = archive_results(active, matches)
            if key is not None:
                with _archive_cache_lock:
                    _archive_cache[key] = deepcopy(results)
                    _archive_cache.move_to_end(key)
                    while len(_archive_cache) > 64:
                        _archive_cache.popitem(last=False)
            return results, 'sqlite_fts5', False, info['revision']
        except (ValueError, OSError, sqlite3.Error):
            # Retain the loader as the authoritative path while an index is
            # absent, unsupported, or waiting for a refresh.
            pass
    archive = load_messages(local(project, profile['archive_path']), channel_id=profile['channel_id'],
                            source_name=profile['source'], start=begin.isoformat(), end_exclusive=end.isoformat())
    matches = defaultdict(list)
    for hit in archive_hits(((row, relevance.normalized(row['text'])) for row in archive['messages']), known):
        for key, (start, stop, match, _) in plans.items():
            if start <= hit[0] <= stop and match(hit[3]):
                matches[key].append(hit)
    return archive_results(active, matches), 'archive_scan', False, None


def query(*, dataset_id, source_ids, cutoff=None, asset='gold', availability_mode='historical_cutoff',
          lookback_days=DEFAULT_LOOKBACK_DAYS, project=PROJECT, use_archive_index=True):
    if not dataset_id or not 1 <= len(source_ids) <= 500 or any(type(sid) is not int or sid <= 0 for sid in source_ids):
        raise ValueError('Provide an exact dataset_id and 1 to 500 positive source IDs')
    if availability_mode not in MODES:
        raise ValueError('Unknown availability mode')
    if type(lookback_days) is not int or not 1 <= lookback_days <= MAX_LOOKBACK_DAYS:
        raise ValueError(f'lookback_days must be an integer from 1 to {MAX_LOOKBACK_DAYS}')
    archive_window = timedelta(days=lookback_days)
    assessment = cutoff_time(cutoff) if cutoff is not None else None
    result = dict(dataset_id=dataset_id, asset=asset, cutoff=cutoff, availability_mode=availability_mode,
                  cutoff_mode='assessment' if assessment else 'anchor_publication', contexts=[],
                  lookback_days=lookback_days, new_model_calls=0, telegram_fetches=0)
    if asset != 'gold':
        return dict(result, status='no_story_collection')
    project = Path(project).resolve()
    entry, rows = source_rows(project, dataset_id)
    manifest = load(local(project, entry['manifest_path']))
    path = project/COLLECTION_DIRECTORY/(entry['manifest_sha256'] + '.json')
    if not path.exists():
        return dict(result, status='no_story_collection')
    bundle = load(path)
    seal = bundle.pop('sha256')
    if digest(canonical_json(bundle)) != seal:
        raise ValueError('Story collection integrity mismatch')
    if (bundle['version'], bundle['dataset_id'], bundle['manifest_sha256']) != (
            VERSION, dataset_id, entry['manifest_sha256']):
        raise ValueError('Story collection is bound to a different Judge manifest')
    by_id = {r['source_id']: r for r in rows}
    tags = {s['tag']: s for s in bundle['stories']}
    assigned = {r['source_id']: r for r in bundle['assignments']}
    if len(assigned) != len(bundle['assignments']) or len(tags) != len(bundle['stories']):
        raise ValueError('Story collection contains duplicate IDs or tags')
    reports = defaultdict(list)
    for sid, record in assigned.items():
        if sid not in by_id or any(tag not in tags for tag in record['story_tags']):
            raise ValueError('Story collection contains unknown source or story IDs')
        for tag in record['story_tags']:
            reports[tag].append(by_id[sid])
    for values in reports.values():
        values.sort(key=lambda r: (instant(r['publication_time']), r['source_id']), reverse=True)
    strict = availability_mode == 'strict_available'
    story_available = instant(bundle['available_at'])
    dated_segments = segments(manifest)
    active = []

    def visible(row, boundary, visible_segments):
        available = row.get('classification_available_at_utc')
        return (instant(row['publication_time']) <= boundary
                and row.get('segment_id', 'legacy') in visible_segments
                and (not strict or available and instant(available) <= boundary))

    for sid in dict.fromkeys(source_ids):
        anchor = by_id.get(sid)
        context = dict(source_id=sid, stories=[])
        result['contexts'].append(context)
        if anchor is None:
            context['status'] = 'unknown_source'
            continue
        publication = instant(anchor['publication_time'])
        boundary = assessment or publication
        context['cutoff'] = boundary.isoformat()
        accepted_segments = {segment['segment_id'] for segment in dated_segments
                             if eligible(segment, boundary, availability_mode, manifest, entry)}
        if publication > boundary:
            context['status'] = 'after_cutoff'
        elif (strict and story_available > boundary) or not visible(anchor, boundary, accepted_segments):
            context['status'] = 'not_available_as_of'
        elif anchor['status'] != 'judged' or anchor['strength'] != 'high':
            context['status'] = 'not_high'
        else:
            for tag in assigned.get(sid, {}).get('story_tags', []):
                story = tags[tag]
                if instant(story['discovered_at']) > boundary:
                    continue
                anchor_text = relevance.normalized(anchor['text'])
                route = relevance.identify(tag, anchor_text)
                if route[0] == 'anchor_overlap':
                    anchor_text = relevance.lead(anchor['text'])
                start = publication - route[2]
                forward = timedelta(minutes=30) if route[0] == 'us_cpi' else route[2]
                search_end = min(boundary, publication + forward) if forward < timedelta(days=1) else boundary
                cpi_actuals = relevance.comparable_cpi(anchor['text']) if route[0] == 'us_cpi' else frozenset()
                broad_terms = relevance.informative(relevance.normalized(
                    ' '.join(term for group in story['keyword_groups'] for term in group)))
                same_story = [r for r in reports[tag] if r['source_id'] != sid
                              and visible(r, boundary, accepted_segments)]
                # A comparable CPI print can be filed under the data story
                # while later commentary is filed under the Fed policy story.
                evidence_rows = rows if route[0] == 'us_cpi' and cpi_actuals else same_story
                prior = ranked(((instant(r['publication_time']), r['source_id'], r, relevance.normalized(r['text']))
                                for r in evidence_rows if r['source_id'] != sid and r['status'] == 'judged'
                                and start <= instant(r['publication_time']) <= search_end
                                and visible(r, boundary, accepted_segments)),
                               start, search_end, publication, route, anchor_text, broad_terms,
                               cpi_actuals=cpi_actuals)
                item = dict(tag=tag, description=story['description'], relevance_rule=route[0],
                    same_story_report_count=len(same_story), judged_report_count=len(prior),
                    judged_reports=[{k: row[k] for k in ('source_id', 'publication_time', 'text', 'strength', 'direction')}
                                    for row in prior[:10]], archive_candidates=[])
                context['stories'].append(item)
                lookback = archive_window if route[0] == 'anchor_overlap' else route[2]
                active.append((story, publication - lookback, search_end, publication, route,
                               anchor_text, broad_terms, cpi_actuals, item))
            context['status'] = 'collected' if context['stories'] else 'no_story_assignment'
    result['archive_status'] = 'no_story_search_needed'
    if active and strict:
        result['archive_status'] = 'archive_availability_unverified'
    elif active:
        cache_key = (entry['manifest_sha256'], seal, tuple(dict.fromkeys(source_ids)), assessment, lookback_days)
        try:
            archived, backend, cached, revision = collect_archive(project, bundle['source_profile'], active,
                                                                  by_id, cache_key, use_archive_index)
        except (ValueError, OSError, sqlite3.Error) as error:
            result.update(archive_status='archive_unavailable', archive_detail=str(error))
        else:
            result.update(archive_status='keyword_candidates_unverified', archive_search_backend=backend,
                          archive_cache_hit=cached, archive_index_revision=revision)
            for (*_, item), evidence in zip(active, archived, strict=True):
                item.update(evidence)
    return dict(result, status='ok', count=len(result['contexts']))
