"""Publish and serve reviewed Gold story-v2 snapshots; no fetch/judge/service calls."""
from __future__ import annotations

import argparse
import copy
import json
from collections import Counter
from datetime import timedelta
from pathlib import Path

from . import worldview_harness as h
from .gold_story_judge import read_jsonl
from .mx_worldview_publish import normalize_ids
from .storage import parse_utc, utc_iso
from .topic_router_benchmark import digest as artifact_hash
from .worldview_archive import (WorldviewArchive, GOLD_VERSION, LEVELS, BTC_SOURCES,
                                jsonbytes, load, sha, validate)

VERSION = 'gold-worldview-export-v2'
FILES = ('metadata.json', 'decisions.jsonl', 'opening.json', 'upstream_pending.jsonl',
         'events.json', 'review.json')


def encode_rows(rows):
    return ''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows).encode('utf8')


def public_utc(value):
    """Normalize source/review/group timestamps without touching headline prose."""
    if isinstance(value, dict):
        for key, item in value.items():
            if isinstance(item, str) and item and (key in ('publication_time', 'ts') or key.endswith('_utc')):
                value[key] = utc_iso(parse_utc(item))
            elif isinstance(item, (dict, list)):
                public_utc(item)
    elif isinstance(value, list):
        for item in value:
            public_utc(item)
    return value


def validate_v2(metadata, rows, opening, upstream, events, review):
    if metadata.get('version') != VERSION or metadata.get('view') != 'worldview_v2':
        raise ValueError('Unexpected worldview_v2 identity')
    # Reuse established classification/UTC/source validation, not v1 group rules.
    validate({**metadata, 'version': GOLD_VERSION}, rows, opening, upstream, [])
    byid = {r['id']: r for r in rows}
    high = {r['id'] for r in rows if r['strength'] == 'high'}
    assigned = set(); event_ids = set()
    for row in rows:
        if (row.get('effective_classification') != row['strength']
                or row.get('materiality_strength') not in (*LEVELS, 'pending')
                or not row.get('source_headline_id')
                or row.get('canonical_event_id') is not None):
            raise ValueError('Invalid reviewed effective/materiality identity')
        if row.get('freshness_status') == 'unresolved':
            if row['strength'] != 'pending' or row['materiality_strength'] != 'high' or not row.get('pending_reasons'):
                raise ValueError('Freshness pending must not enter completed classifications')
        elif row['strength'] != row['materiality_strength']:
            raise ValueError('Unexplained reviewed classification change')
        if (parse_utc(row['classification_available_at_utc']) < parse_utc(row['original_classification_available_at_utc'])
                or parse_utc(row['classification_available_at_utc']) != parse_utc(row.get('source_review_available_at_utc',metadata['review_available_at_utc']))
                or parse_utc(row['classification_available_at_utc']) > parse_utc(metadata['review_available_at_utc'])):
            raise ValueError('Reviewed availability must preserve original availability and review time')
    if {r['id'] for r in rows if r.get('freshness_status') == 'unresolved'} != {
            r['id'] for r in review['freshness_review']['reviews']}:
        raise ValueError('Freshness review/pending identity mismatch')
    for e in events:
        ids = e['high_headline_ids']
        if e['event_id'] in event_ids or not ids or len(set(ids)) != len(ids):
            raise ValueError('Invalid worldview_v2 event identity')
        event_ids.add(e['event_id'])
        if any(i not in high or i in assigned or byid[i].get('review_event_id') != e['event_id'] for i in ids):
            raise ValueError('Invalid worldview_v2 event membership')
        assigned.update(ids)
        if parse_utc(e['earliest_cached_report_utc']) != min(parse_utc(byid[i]['publication_time']) for i in ids):
            raise ValueError('Invalid event first-report time')
        for field, kind in [('fundamental_ids', 'fundamental'), ('market_reaction_ids', 'market_reaction')]:
            if any(i not in ids or byid[i]['impact_kind'] != kind for i in e.get(field, [])):
                raise ValueError('Fundamental/reaction event membership mismatch')
        if set(e.get('fundamental_ids', []) + e.get('market_reaction_ids', [])) != set(ids):
            raise ValueError('Unspecified high event role')
        for i in e.get('important_update_ids', []):
            if i not in byid or byid[i].get('review_event_id') != e['event_id']:
                raise ValueError('Invalid important-update reference')
    if assigned != high:
        raise ValueError('Events do not cover eligible high headlines')
    suppressed = review['dedup_resolutions']
    if len({r['id'] for r in suppressed}) != len(suppressed):
        raise ValueError('Duplicate dedup resolution')
    for r in suppressed:
        if r['id'] in byid or r['prior_id'] not in byid or r['novelty'] != 'repeat':
            raise ValueError('Suppressed repeat still present or representative unavailable')
        if parse_utc(r['prior_publication_time_utc']) >= parse_utc(r['publication_time_utc']):
            raise ValueError('Repeat refers to future evidence')
    return True


def publish(source: Path, output: Path, project_root: Path):
    """Publish one completed reviewed pilot, with provenance and manifest last."""
    source, output, project_root = source.resolve(), output.resolve(), project_root.resolve()
    if source == output or source in output.parents or output in source.parents:
        raise ValueError('Publish outside the analysis source')
    if output == (project_root / 'worldview_output/gold_worldview').resolve():
        raise ValueError('Do not replace the existing worldview publication')
    if (output / 'manifest.json').exists() and load(output / 'manifest.json').get('version') != VERSION:
        raise ValueError('Do not replace another dataset')
    run, reviewed = source / 'run', source / 'source_reviewed'
    summary = load(reviewed / 'summary.json')
    inputs, recipe = load(run / 'inputs.json'), load(run / 'recipe.json')
    complete = load(run / 'complete.json')
    raw = read_jsonl(run / 'judgments.jsonl')
    rows = read_jsonl(reviewed / 'judgments.jsonl')
    events = load(reviewed / 'events.json')
    resolutions = read_jsonl(reviewed / 'dedup_resolutions.jsonl')
    freshness = load(reviewed / 'freshness_review.json')
    if (h.digest(recipe) != complete['recipe_hash']
            or h.digest(load(run / 'summary.json')) != complete['summary_hash']
            or h.digest(inputs) != recipe['input_hash']
            or h.digest(raw) != summary['original_judgments_hash']
            or inputs.get('instrument') != 'GC1!' or inputs.get('channel') != 'marketfeed'
            or inputs.get('wire_protocol') != 'story-v2-simple'):
        raise ValueError('Completed source provenance mismatch')
    original = {r['id']: r for r in raw}
    withheld = {r['id'] for r in resolutions}
    if ({r['id'] for r in rows} != set(original) - withheld
            or len(rows) != summary['reviewed_retained']
            or dict(Counter(r['effective_classification'] for r in rows)) != summary['effective_counts']):
        raise ValueError('Reviewed source counts/IDs mismatch')
    for r in rows:
        prior = original[r['id']]
        if (any(r[k] != prior[k] for k in ('text', 'publication_time', 'model', 'prompt_version', 'prompt_hash'))
                or r['materiality_strength'] != prior['strength']):
            raise ValueError('Review changed original source/model materiality')
        r.update(source_headline_id=r['id'], strength=r['effective_classification'],
                 original_classification_available_at_utc=r['classification_available_at_utc'],
                 classification_available_at_utc=summary['reviewed_at_utc'])
        if r['strength'] == 'pending':
            r.setdefault('pending_reasons', ['semantic_uncertainty'])
    world_path = Path(inputs['provenance']['worldview_file'])
    if not world_path.is_absolute():
        world_path = project_root / world_path
    document = load(world_path)
    if artifact_hash(document) != inputs['provenance']['worldview_hash']:
        raise ValueError('Frozen worldview source hash mismatch')
    opening = copy.deepcopy(inputs['worldview'])
    opening.update(construction_model=document['provenance']['original_model'],
                   classification_available_at_utc=document['available_at_utc'])
    for topic in opening['topics']:
        topic.setdefault('prominence', 'not_calibrated')
        topic.setdefault('sensitivity', 'conditional_not_numerically_calibrated')
    upstream = []
    route_paths = []
    for week in inputs['weeks']:
        route_path = run / 'weeks' / week['id'] / 'routes.jsonl'
        route_paths.append(route_path)
        upstream.extend(r for r in read_jsonl(route_path) if r.get('pending') and not r.get('exact_text_relevance_inherited'))
    counts = dict(Counter(r['strength'] for r in rows))
    metadata = {
        'version': VERSION, 'view': 'worldview_v2', 'instrument': 'GC1!', 'channel': 'marketfeed',
        'channel_id': -1001263412188, 'source_channels': BTC_SOURCES,
        'start_utc': summary['period_start_utc'], 'end_exclusive_utc': summary['period_end_exclusive_utc'],
        'source_coverage': {'marketfeed': {'ranges': [{'start': summary['period_start_utc'],
            'end': utc_iso(parse_utc(summary['period_end_exclusive_utc']) - timedelta(microseconds=1))}]}},
        'counts': counts, 'judged_messages': len(rows), 'upstream_pending_count': len(upstream),
        'model': recipe['policy']['model'], 'provider': recipe['policy']['providers'],
        'batch_size': recipe['policy']['batch_size'], 'pipeline_version': recipe['protocol_version'],
        'worldview_construction_model': opening['construction_model'],
        'worldview_source_cutoff_utc': opening['state_as_of_utc'],
        'worldview_application': 'retrospective_fixed', 'strict_historical_isolation': False,
        'review_available_at_utc': summary['reviewed_at_utc'],
        'published_at_utc': h.now(),
        'review_policy': 'Filter effective classification; preserve original materiality/model provenance. Source-reviewed repeat suppression. Freshness-unresolved high materiality remains pending, not low.',
        'direction_convention': {'positive': 'USD gold rises', 'negative': 'USD gold falls'},
        'target_exposure': 'Gold in USD; no GD RUB/contract translation',
        'quality': {'classification_results_provisional': True,
            'raw_headlines': inputs['provenance']['raw_headlines'],
            'routed_to_selection': inputs['provenance']['sent_to_semantic_selection'],
            'prefilter_excluded_unassessed': inputs['provenance']['prefilter_excluded'],
            'suppressed_repeat_count': len(resolutions), 'reviewed_high_event_count': len(events),
            'limitations': ['Coverage describes the processed source window, not complete recall.',
                'Event IDs are local reviewed episodes; original incident/move times may be unknown.',
                'Channel confidence is a conservative low policy default, not a case-specific model estimate.']}}
    review = {'dedup_resolutions': resolutions, 'freshness_review': freshness, 'summary': summary}
    rows, upstream, events, review = [normalize_ids(x) for x in (rows, upstream, events, review)]
    validate_v2(metadata, rows, opening, upstream, events, review)
    source_paths = [reviewed / n for n in ('summary.json', 'judgments.jsonl', 'events.json',
                    'dedup_resolutions.jsonl', 'freshness_review.json')]
    source_paths += [run / n for n in ('inputs.json', 'recipe.json', 'complete.json', 'summary.json', 'judgments.jsonl')]
    source_paths += route_paths
    metadata['source_files_sha256'] = {str(p.relative_to(source)).replace('\\', '/'): sha(p.read_bytes()) for p in source_paths}
    return write_snapshot(output,metadata,rows,opening,upstream,events,review)


def write_snapshot(output,metadata,rows,opening,upstream,events,review):
    """Shared validated writer for a pilot or verified backfill publication."""
    if (output / 'manifest.json').exists() and load(output / 'manifest.json').get('version') != VERSION:
        raise ValueError('Do not replace another dataset')
    validate_v2(metadata,rows,opening,upstream,events,review)
    content = {'metadata.json': jsonbytes(metadata), 'decisions.jsonl': encode_rows(rows),
               'opening.json': jsonbytes(opening), 'upstream_pending.jsonl': encode_rows(upstream),
               'events.json': jsonbytes(events), 'review.json': jsonbytes(review)}
    hashes = {n: sha(content[n]) for n in FILES}
    manifest = {'version': VERSION, 'files': hashes, 'snapshot_id': sha(jsonbytes(hashes))}
    output.mkdir(parents=True, exist_ok=True)
    for name, data in {**content, 'manifest.json': jsonbytes(manifest)}.items():
        tmp = output / (name + '.tmp')
        tmp.write_bytes(data); tmp.replace(output / name)
    return manifest


class WorldviewV2Archive(WorldviewArchive):
    def __init__(self, root):
        super().__init__(root, expected_instrument='GC1!')

    def _signature(self):
        try:
            return tuple((p.stat().st_mtime_ns, p.stat().st_size) for p in (self.root / n for n in (*FILES, 'manifest.json')))
        except FileNotFoundError:
            raise ValueError('Published worldview_v2 dataset unavailable. No Telegram or LLM calls were made.') from None

    def load(self):
        with self.lock:
            signature = self._signature()
            if signature == self.signature:
                return self.snapshot
            try:
                manifest = load(self.root / 'manifest.json')
                content = {n: (self.root / n).read_bytes() for n in FILES}
                hashes = {n: sha(b) for n, b in content.items()}
                if (manifest.get('version') != VERSION or manifest.get('files') != hashes
                        or manifest.get('snapshot_id') != sha(jsonbytes(hashes))):
                    raise ValueError('worldview_v2 snapshot hash mismatch; retry after publication')
                metadata, opening, events, review = [json.loads(content[n]) for n in
                    ('metadata.json', 'opening.json', 'events.json', 'review.json')]
                rows = [json.loads(s) for s in content['decisions.jsonl'].splitlines() if s.strip()]
                upstream = [json.loads(s) for s in content['upstream_pending.jsonl'].splitlines() if s.strip()]
                validate_v2(metadata, rows, opening, upstream, events, review)
                first, last = validate({**metadata, 'version': GOLD_VERSION}, rows, opening, upstream, [])
                if self._signature() != signature:
                    raise ValueError('worldview_v2 snapshot changed while reading; retry')
                metadata['_events'] = events
            except (KeyError, TypeError, json.JSONDecodeError) as exc:
                raise ValueError('Invalid/incomplete worldview_v2 snapshot') from exc
            self.snapshot = (metadata, rows, opening, upstream, [], manifest['snapshot_id'], first, last)
            self.signature = signature
            return self.snapshot

    def query(self, *, start=None, end=None, days=5, classification='high', limit=100,
              cursor=None, format='structured', source_channel=None):
        if source_channel not in (None, 'marketfeed'):
            raise ValueError('worldview_v2 supports GC1! on marketfeed only')
        snapshot = self.load()
        response = super().query(start=start, end=end, days=days, classification=classification,
                                 limit=limit, cursor=cursor, format=format)
        if snapshot[5] != response['worldview_summary']['snapshot_id']:
            raise ValueError('worldview_v2 changed while querying; retry')
        metadata, rows, _, upstream = snapshot[:4]
        left, right = parse_utc(response['start']), parse_utc(response['end'])
        in_period = {r['id']: r for r in rows if left <= parse_utc(r['publication_time']) <= right}
        accepted = {i for i, r in in_period.items() if r['strength'] in LEVELS[response['classification']]}
        pending = response['review_pending']
        freshness = sum('freshness_unresolved' in r.get('pending_reasons', []) for r in pending)
        response.update(view='worldview_v2', event_groups=[])
        response['judgment_pending_summary'].update(freshness_unresolved=freshness,
            semantic_uncertainty=sum('semantic_uncertainty' in r.get('pending_reasons', []) for r in pending))
        for group in metadata['_events']:
            high_ids = [i for i in group['high_headline_ids'] if i in accepted]
            if not high_ids:
                continue
            g = {k: copy.deepcopy(v) for k, v in group.items() if k not in
                 ('messages', 'fundamental_ids', 'market_reaction_ids', 'important_update_ids',
                  'related_rate_repricing_ids', 'suppressed_repeat_ids', 'high_headline_ids')}
            for key in ('high_headline_ids', 'fundamental_ids', 'market_reaction_ids',
                        'important_update_ids', 'related_rate_repricing_ids'):
                g[key] = [i for i in group.get(key, []) if i in accepted]
            g.update(high_headline_count_in_requested_period=len(high_ids),
                     review_available_at_utc=metadata['review_available_at_utc'], retrospective=True,
                     scope='IDs respect requested period/classification; group title and interpretation are retrospective reviewed context, not as-of state.')
            response['event_groups'].append(g)
        response['upstream_review_pending'] = [{**copy.deepcopy(r), 'classification': None,
            'classification_status': 'pending', 'pending': True, 'pending_reasons': ['selection_uncertainty']}
            for r in upstream if left <= parse_utc(r['publication_time']) <= right]
        response['worldview_summary'].update(view_version=VERSION,
            materiality_counts=dict(Counter(r['materiality_strength'] for r in in_period.values())),
            event_group_count=len(response['event_groups']), event_groups_scope='whole requested period, independent of page',
            review_available_at_utc=metadata['review_available_at_utc'],
            published_at_utc=metadata['published_at_utc'],
            classification_basis='effective classification; original materiality_strength is separate')
        response['sync']['mode'] = 'worldview_v2_snapshot_only'
        return public_utc(response)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--output', type=Path, default=Path('worldview_output/gold_worldview_v2'))
    parser.add_argument('--project-root', type=Path, default=Path.cwd())
    args = parser.parse_args()
    print(json.dumps(publish(args.source, args.output, args.project_root), indent=2))
