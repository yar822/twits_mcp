"""Owner-local reads for the weekly Wind Gate evidence export."""

from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import sqlite3

from . import judged_messages, message_reader_v4, worldview_store


TICK = timedelta(microseconds=1)
GOLD_MATCHER = {
    'worldview_retrieval_v2.py': '2577775b5f5d1c9b84080d87291967206b6826ca5a9e417b5a4429984606fcf1',
    'worldview_inflections_v1.py': 'c23cc66b24d1e249371ab7af5d6087dca8b68a610de4187183ff79adfeb9dd0b',
}
NASDAQ_REVIEW_EXCLUSIONS = frozenset({406861, 480385, 567924})


class EvidencePending(ValueError):
    """The owner has no complete compatible source binding yet."""


def clock(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() is None:
        raise ValueError('Weekly evidence clocks must include a UTC offset')
    return stamp.astimezone(timezone.utc)


def digest(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    return hashlib.sha256(data).hexdigest()


def covers(windows, start, end):
    frontier = start
    for left, right in sorted(windows):
        if left > frontier:
            break
        frontier = max(frontier, right)
        if frontier >= end:
            return True
    return False


def select_worldview(rows, family, cutoff):
    eligible = [r for r in rows if r['construction_version'] == family and r.get('available_at_utc')
                and clock(r['available_at_utc']) < cutoff and clock(r['evidence_end_exclusive_utc']) < cutoff]
    if not eligible:
        raise EvidencePending('No eligible worldview in the selected construction family before the weekly cutoff.')
    latest = max(clock(r['evidence_end_exclusive_utc']) for r in eligible)
    tied = [r for r in eligible if clock(r['evidence_end_exclusive_utc']) == latest]
    if len(tied) == 1:
        return tied[0]
    preferred = [r for r in tied if r['is_preferred_snapshot']]
    if len(preferred) != 1:
        raise EvidencePending('Multiple eligible worldviews share a cutoff without one explicit preference.')
    return preferred[0]


def segment_window(segment):
    end = (clock(segment['publication_end_exclusive_utc']) if segment.get('publication_end_exclusive_utc')
           else clock(segment['publication_end_inclusive_utc']) + TICK)
    return clock(segment['publication_start_utc']), end


def select_dataset(rows, policy, start, end):
    candidates = []
    for row in compatible_datasets(rows, policy):
        if covers([segment_window(s) for s in row['eligible_segments']], start, end):
            candidates.append(row)
    if len(candidates) == 1:
        return candidates[0]
    preferred = [r for r in candidates if r['is_preferred_dataset']]
    if len(preferred) == 1:
        return preferred[0]
    if candidates:
        raise EvidencePending('More than one compatible judge publication covers the week; a unique preference is required.')
    raise EvidencePending('No publication in the selected judge version or lineage covers the full seven-day window.')


def compatible_datasets(rows, policy):
    parent = policy.get('parent_dataset')
    bound = policy.get('worldview_id')
    return [row for row in rows if (parent in (row['dataset_id'], row['dataset'].get('parent_snapshot_id'))
            if parent else row['configuration_version'] == policy['configuration_version'])
            and (bound is None or all(s.get('worldview_id') == bound for s in row['eligible_segments']))]


class WeeklySources:
    def __init__(self, settings):
        self.settings = settings
        self.project = Path(settings.project_root).resolve()

    def worldview(self, policy, cutoff, bound=None):
        fixed = policy.get('worldview_id')
        if fixed is not None and bound not in (None, fixed):
            raise EvidencePending('The saved Judge worldview differs from the exact forward weekly binding')
        bound = bound or fixed
        rows = worldview_store.public_worldview_list(policy['asset'], project=self.project)['worldviews']
        if bound is not None:
            rows = [r for r in rows if r['worldview_id'] == bound]
        selected = select_worldview(rows, policy['worldview_family'], cutoff)
        raw, manifest = worldview_store.get_worldview(selected['worldview_id'], project=self.project)
        if manifest['worldview_sha256'] != selected['worldview_sha256']:
            raise ValueError('The selected worldview changed during weekly preparation')
        return selected, raw

    def recent_judged(self, policy, start, cutoff, at):
        inventory = judged_messages.list_datasets(asset=policy['asset'], project=self.project)
        selected = select_dataset(inventory['datasets'], policy, start, cutoff)
        rows, proof, dataset = self.read_judged(policy, selected, start, cutoff, at)
        if policy['asset'] == 'si':
            ends = dataset.get('source_ends_exclusive_utc', {})
            if any(name not in ends or clock(ends[name]) < cutoff for name in ('marketfeed', 'markettwits')):
                raise EvidencePending('The USD/RUB Judge publication does not cover both sources through cutoff.')
        return rows, proof, dataset

    def read_judged(self, policy, selected, start, cutoff, at):
        rows, resolved, total = [], None, None
        args = dict(asset=policy['asset'], dataset_id=selected['dataset_id'],
                    configuration_version=selected['configuration_version'], start=start.isoformat(),
                    end=(cutoff - TICK).isoformat(), status='all', limit=500, project=self.project)
        cursors = set()
        while True:
            page = judged_messages.query(**args)
            if page['status'] != 'ok' or page['coverage_gaps'] or page['requested_outside_coverage']:
                raise EvidencePending('The bound judge publication returned incomplete weekly coverage.')
            if resolved is None:
                resolved, total = page['resolved'], page['total_count']
            if page['resolved'] != resolved or total != page['total_count']:
                raise ValueError('The weekly judge publication changed during pagination')
            rows.extend(page['messages'])
            cursor = page['next_cursor']
            if not cursor:
                break
            if cursor in cursors or len(cursors) >= 100:
                raise ValueError('Invalid weekly judge pagination')
            cursors.add(cursor)
            args['cursor'] = cursor
        if len(rows) != total or len({r['source_id'] for r in rows}) != total:
            raise ValueError('Weekly judge page inventory differs')
        statuses = Counter(r['status'] for r in rows)
        grades = {'high', 'medium'} if policy['recent'] == 'high-and-medium' else {'high'}
        messages = []
        available = max(clock(selected['registered_at_utc']), clock(selected['dataset']['published_at_utc']))
        for row in rows:
            published = clock(row['publication_time'])
            if not start <= published < cutoff:
                raise ValueError('Judge returned a source outside the requested week')
            if row['status'] != 'judged' or row.get('strength') not in grades:
                continue
            if clock(row['worldview_cutoff_exclusive_utc']) > published:
                raise ValueError('Headline was graded against a future worldview')
            available = max(available, clock(row['classification_available_at_utc']))
            messages.append(row)
        if available > at:
            raise EvidencePending('The selected weekly judge snapshot is not yet available.')
        proof = dict(complete=True, sha256=resolved['manifest_sha256'], available_at_utc=available.isoformat(),
                     dataset_id=resolved['dataset_id'], configuration_version=resolved['configuration_version'],
                     source_status_counts=dict(statuses), selected_count=len(messages))
        from . import judged_datasets_v2
        registry_path = self.project / judged_messages.PUBLICATION
        registry = judged_datasets_v2.registry(json.loads(registry_path.read_bytes()), self.project)
        entry = registry['datasets'][policy['asset']][resolved['dataset_id']]
        if entry['manifest_sha256'] != resolved['manifest_sha256']:
            raise ValueError('The selected Judge manifest changed after collection')
        full = judged_datasets_v2.manifest(self.project, entry)
        dataset = dict(selected['dataset'], messages_sha256=full['messages_sha256'])
        if 'source_ends_exclusive_utc' in full:
            dataset['source_ends_exclusive_utc'] = full['source_ends_exclusive_utc']
        return messages, proof, dataset

    def background_result(self, instrument, channel, version, start, end):
        from worldview_create import background as heuristic, background_publication as publication

        args = (start.isoformat(), (end - TICK).isoformat(), end.isoformat())
        if version == 'v4':
            index, _ = publication.read_index(self.project)
            channels = publication.MULTISOURCE_SCOPES[instrument] if channel == 'all' else [
                (instrument, channel, self.settings.for_channel(channel).channel_id)]
            try:
                results = [publication.get_asset_background(*scope, *args, index=index, project=self.project)
                           for scope in channels]
            except ValueError as exc:
                if str(exc) != 'No Background v4 publication':
                    raise
                raise EvidencePending('The required Background v4 publication is unavailable.') from exc
            result = publication.combine_sources(results) if channel == 'all' else results[0]
        else:
            settings = self.settings.for_channel(channel)
            result = heuristic.get_asset_background(settings.database_path, instrument, channel, settings.channel_id,
                                                    settings.channel_username, *args, version='v1')
        return result

    def background(self, instrument, channel, version, start, end, at):
        result = self.background_result(instrument, channel, version, start, end)
        if not result['coverage']['complete'] or result.get('processing_pending_count') or result.get('review_pending'):
            raise EvidencePending('Background publication or archive coverage has an unresolved gap.')
        if version == 'v4':
            datasets = result['dataset'].get('sources', {channel: result['dataset']})
            provenance = {source: dict(manifest_sha256=meta['manifest_sha256'], revision=meta['revision'],
                                       published_at_utc=meta['published_at_utc']) for source, meta in datasets.items()}
            avail = [clock(item['published_at_utc']) for item in provenance.values()]
            avail.extend(clock(row['selection_available_at_utc']) for row in result['messages'])
            available = max(avail)
        else:
            provenance, available = dict(version='v1', method=result['selection_method']), at
        if available > at:
            raise EvidencePending('Background evidence is not yet available.')
        proof = dict(complete=True, sha256=digest(result), available_at_utc=available.isoformat(),
                     publications=provenance, coverage=result['coverage'])
        rows = result['messages']
        if version == 'v1':
            rows = [r for r in rows if not re.search(r'market news digest|digested by.*marketclaw', r['raw_text'], re.I)
                    and not (instrument == 'NQ1!' and int(r['id'].rsplit(':', 1)[-1]) in NASDAQ_REVIEW_EXCLUSIONS)]
        return rows, proof

    def gold_originals(self, start, cutoff, at, worldview):
        from research.llm_benchmarks import worldview_inflections_v1, worldview_retrieval_v2

        for module in (worldview_retrieval_v2, worldview_inflections_v1):
            path = Path(module.__file__).resolve()
            if (not path.is_relative_to(self.project)
                    or hashlib.sha256(path.read_bytes()).hexdigest() != GOLD_MATCHER[path.name]):
                raise ValueError('Gold v23 archived keyword matcher differs')
        marketfeed = self.settings.for_channel('marketfeed')
        with closing(sqlite3.connect(marketfeed.database_path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
            coverage = [(clock(low), clock(high) + TICK) for low, high in db.execute(
                'SELECT covered_from,covered_to FROM sync_coverage_ranges WHERE channel_id=?', (marketfeed.channel_id,))]
        if not covers(coverage, start, cutoff):
            raise EvidencePending('MarketFeed has not covered the full Gold keyword window.')
        loaded = message_reader_v4.load_messages(marketfeed.database_path, channel_id=marketfeed.channel_id,
            source_name='marketfeed', start=start.isoformat(), end_exclusive=cutoff.isoformat(), normalized=False)
        rules = worldview_retrieval_v2.compiled(worldview.get('result', worldview)['topics'])
        rows = [row for row in loaded['messages'] if worldview_retrieval_v2.hits(row['text'], rules)]
        proof = dict(complete=True, sha256=digest(loaded), available_at_utc=at.isoformat(),
                     eligibility=loaded['provenance'], matcher=GOLD_MATCHER, eligible_originals=len(loaded['messages']))
        return rows, proof

    def verify_gold_background(self, rows, start, cutoff):
        settings = self.settings.for_channel('marketfeed')
        selection = [dict(source_id=r['id'], text=r['raw_text'], ts=r['ts']) for r in rows]
        loaded = message_reader_v4.load_messages(settings.database_path, channel_id=settings.channel_id,
            source_name='marketfeed', start=start.isoformat(), end_exclusive=cutoff.isoformat(),
            selected=selection, normalized=False)
        if loaded['excluded'] or len(loaded['messages']) != len(selection):
            raise ValueError('Published Gold Background differs from accepted original eligibility')
        return loaded['provenance']
