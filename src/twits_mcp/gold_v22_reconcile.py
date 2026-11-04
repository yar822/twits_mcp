"""Publish a source-bound, offline novelty review over an immutable Gold snapshot."""
import argparse
import copy
import json
from collections import Counter
from pathlib import Path

from .storage import parse_utc
from .worldview_archive import jsonbytes, sha
from .worldview_v22_archive import VERSION, WorldviewV22Archive, snapshot_id, validate

REVIEW_VERSION = 'gold-v22-cached-event-review-v1'


def reconcile(root, review_path, archive_type=WorldviewV22Archive):
    root = Path(root)
    archive = archive_type(root)
    meta, original, upstream, opening, old_events, sid, _, _ = archive.load()
    review = json.loads(Path(review_path).read_text(encoding='utf-8'))
    if review.get('version') != REVIEW_VERSION or review.get('source_snapshot_id') != sid:
        raise ValueError('Review must match the exact source snapshot')
    rows = copy.deepcopy(original)
    byid = {r['id']: r for r in rows}
    entries = {r['unit_id']: r for r in review['reviews']}
    if len(entries) != len(review['reviews']) or not set(entries) <= byid.keys():
        raise ValueError('Duplicate/unknown reviewed units')
    missing = {r['id'] for r in rows if r['strength'] == 'high' and any(
        'No pre-event baseline supplied' in f for f in r.get('source_review_flags', []))}
    incremental = review.get('review_scope') == 'remaining_high'
    high_only = review.get('review_scope') == 'all_high'
    if review.get('review_scope', 'initial') not in ('initial', 'remaining_high','all_high'):
        raise ValueError('Unknown review scope')
    if high_only:
        if set(entries)!={r['id'] for r in rows if r['strength']=='high'}:
            raise ValueError('All-High review must cover exactly all High units')
    elif incremental:
        required = {r['id'] for r in rows if r['strength'] == 'high' and r.get('novelty_status') == 'unvalidated'}
        if not meta.get('reconciliation') or set(entries) != required:
            raise ValueError('Incremental review must cover exactly remaining unvalidated High units')
    elif missing != {i for i, e in entries.items() if e.get('missing_baseline_review')}:
        raise ValueError('Review must cover exactly all flagged missing-baseline High units')
    original_byid = {r['id']: r for r in original}
    for row in rows:
        if high_only and row['id'] not in entries:
            continue
        if not incremental:
            row.update(model_novelty=row.get('novelty'), model_canonical_event_id=row.get('canonical_event_id'), novelty_status='unvalidated',
                baseline_status='not_reviewed', refreshes_driver_state=False,
                canonical_event_id=row.get('canonical_event_id') or row.get('parent_event_id') or row['id'],
                event_identity_status='local_unit_only', novelty_review_status='not_reviewed',
                novelty_review_reason='Original dedup new/update is not independent validation of a driver change.',
                novelty_evidence=[], reconciliation_version=REVIEW_VERSION,
                reconciliation_available_at_utc=review['review_available_at_utc'])
        if row['id'] not in entries:
            continue
        e = entries[row['id']]
        if sha(jsonbytes(original_byid[row['id']])) != e['source_unit_hash']:
            raise ValueError('Reviewed unit hash mismatch')
        if (e['novelty'] not in ('new', 'update', 'repeat', 'uncertain')
                or e['novelty_status'] not in ('validated', 'unvalidated')
                or type(e['refreshes_driver_state']) is not bool
                or e['refreshes_driver_state'] and (e['novelty_status'] != 'validated'
                    or e['novelty'] not in ('new', 'update'))):
            raise ValueError('Invalid novelty/state-refresh decision')
        first = min(parse_utc(s['publication_time']) for s in row['source_messages'])
        for evidence in e['evidence']:
            at = parse_utc(evidence['publication_time'])
            if (at > parse_utc(row['publication_time'])
                    or evidence['role'] == 'baseline' and at >= first
                    or not evidence.get('text') or not evidence.get('source_id')):
                raise ValueError('Future/invalid novelty evidence')
        if e['novelty_status'] == 'validated' and not e['evidence']:
            raise ValueError('Validated novelty needs cached evidence')
        if incremental:
            row.setdefault('novelty_review_history', []).append({k:copy.deepcopy(row.get(k)) for k in (
                'novelty','novelty_status','baseline_status','refreshes_driver_state','canonical_event_id',
                'novelty_review_status','novelty_review_reason','novelty_evidence','reconciliation_available_at_utc')})
            row['reconciliation_available_at_utc'] = review['review_available_at_utc']
        row.update({k: e[k] for k in ('novelty', 'novelty_status', 'baseline_status',
                                    'refreshes_driver_state', 'canonical_event_id')})
        row.update(event_identity_status=e.get('event_identity_status', 'reviewed_local_episode'),
            novelty_review_status='reviewed', novelty_review_reason=e['reason'],
            novelty_evidence=e['evidence'], novelty_review_confidence=e['confidence'],
            reviewed_missing_baseline=bool(e.get('missing_baseline_review')),
            novelty_basis='cached_source_review_separate_from_materiality')
        for key in ('novelty_detail','novelty_limits','driver_state_effect','canonical_event_ids',
                    'repeat_of_source_id','reaffirms_source_ids','novelty_scope','reused_review_provenance'):
            if key in e:
                row[key] = copy.deepcopy(e[key])
        if 'novelty_detail' in e and e['novelty_detail'] not in (
                'new_driver_change','incremental_update','same_event_repeat','reaffirmation','observation','unresolved'):
            raise ValueError('Unknown novelty detail')
        if e.get('novelty_detail') in ('same_event_repeat','reaffirmation','observation','unresolved') and e['refreshes_driver_state']:
            raise ValueError('Only new driver changes/incremental driver updates may refresh state')
        if 'canonical_event_ids' in row and (not isinstance(row['canonical_event_ids'],list) or not row['canonical_event_ids']
                or row['canonical_event_id'] not in row['canonical_event_ids']
                or len(set(row['canonical_event_ids'])) != len(row['canonical_event_ids'])):
            raise ValueError('Invalid compound event identities')
        if row.get('repeat_of_source_id') and not any(s['source_id']==row['repeat_of_source_id'] for s in e['evidence']):
            raise ValueError('Repeat source must be exact cited evidence')
        if e.get('event_anchor_unit_id'):
            row['event_anchor_unit_id'] = e['event_anchor_unit_id']
        if e.get('repeat_of_unit_id'):
            prior = byid[e['repeat_of_unit_id']]
            if (parse_utc(prior['publication_time']) > parse_utc(row['publication_time']) or prior['id'] == row['id']
                    or e['novelty'] != 'repeat'):
                raise ValueError('Invalid/future repeat anchor')
            row['repeat_of_unit_id'] = prior['id']
            if not e.get('event_anchor_unit_id'):
                row['event_anchor_unit_id'] = prior['id']
    # Resolve anchors only after every row has its final canonical ID.
    for row in rows:
        if high_only and row['id'] not in entries:
            continue
        prior_id = row.get('repeat_of_unit_id')
        if prior_id and row['canonical_event_id'] not in byid[prior_id].get('canonical_event_ids',[byid[prior_id]['canonical_event_id']]):
            raise ValueError('Repeat and anchor must share a canonical event')
        anchor = byid.get(row.get('event_anchor_unit_id') or prior_id, row)
        visited = set()
        while anchor.get('event_anchor_unit_id') in byid and anchor['event_anchor_unit_id'] != anchor['id']:
            if anchor['id'] in visited:
                raise ValueError('Cyclic event anchor')
            visited.add(anchor['id'])
            anchor = byid[anchor['event_anchor_unit_id']]
        if (row['canonical_event_id'] not in anchor.get('canonical_event_ids',[anchor['canonical_event_id']])
                or parse_utc(anchor['publication_time']) > parse_utc(row['publication_time'])):
            raise ValueError('Invalid event anchor chronology/identity for '+row['id']+' -> '+anchor['id'])
        row['event_anchor_unit_id'] = anchor['id']
        row['event_anchor_publication_time_utc'] = anchor['publication_time']
        row['event_anchor_classification_available_at_utc'] = anchor['classification_available_at_utc']
    # Preserve existing explicit multi-event links; replace only reviewed episode links.
    links = {}
    for event in old_events:
        for ident in event['high_unit_ids']:
            links.setdefault(ident, []).append(event['event_id'])
    events = {}
    for row in rows:
        if row['strength'] != 'high':
            continue
        identities = (row.get('canonical_event_ids',[row['canonical_event_id']]) if row['id'] in entries else links.get(row['id'], [row['canonical_event_id']]))
        for identity in identities:
            event = events.setdefault(identity, {'event_id': identity, 'high_unit_ids': []})
            event['high_unit_ids'].append(row['id'])
    counts = dict(Counter(r['novelty_status'] for r in rows if r['strength'] == 'high'))
    meta = copy.deepcopy(meta)
    if meta.get('reconciliation'):
        meta.setdefault('reconciliation_history', []).append(copy.deepcopy(meta['reconciliation']))
    meta['reconciliation'] = {'version': REVIEW_VERSION, 'source_snapshot_id': sid,
        'review_hash': sha(jsonbytes(review)), 'available_at_utc': review['review_available_at_utc'],
        'reviewed_units': len(entries),
        'missing_baseline_units_reviewed':sum(bool(e.get('missing_baseline_review')) for e in entries.values()),
        'review_scope': review.get('review_scope','initial'),
        'validation_scope':'high_only' if high_only else 'all_rows',
        'high_units_reviewed_this_pass': sum(byid[i]['strength']=='high' for i in entries),
        'high_novelty_detail_counts': dict(Counter(r.get('novelty_detail','prior_review') for r in rows if r['strength']=='high')),
        'high_novelty_status_counts': counts,
        'high_novelty_reviewed_count':sum(r['strength']=='high' and r.get('novelty_review_status')=='reviewed' for r in rows),
        'high_repeats': sum(r['strength'] == 'high' and r['novelty'] == 'repeat' for r in rows),
        'high_reaffirmations':sum(r['strength']=='high' and r.get('novelty_detail')=='reaffirmation' for r in rows),
        'high_same_event_repeats':sum(r['strength']=='high' and r['novelty']=='repeat' and r.get('novelty_detail')!='reaffirmation' for r in rows),
        'high_state_refresh_eligible': sum(r['strength'] == 'high' and r['refreshes_driver_state'] for r in rows),
        'new_llm_calls': 0, 'materiality_changed': False,
        'scope': 'Targeted cached review, not exhaustive global event canonicalization or a trading permission.'}
    meta['quality']['novelty_requires_separate_validation'] = True
    if high_only:
        meta['quality']['novelty']='High units have cached source novelty review; unresolved cases remain explicit. Original model novelty, direction/materiality and all lower/pending units are preserved.'
    meta['quality']['grouping'] = 'Targeted reviewed canonical links plus existing local episode links; not globally canonical events.'
    meta['published_at_utc'] = review['review_available_at_utc']
    events = list(events.values())
    reconciliation=meta['reconciliation']
    if high_only and archive.view=='v2_glm53_low':
        # Older running GLM readers treat a top-level `reconciliation` as an
        # all-row V2.2 contract. Keep this High-only additive review under its
        # own key so lower/pending rows stay byte-identical and old readers can
        # hot-load the data without a service restart. New readers validate it.
        meta['novelty_reconciliation']=meta.pop('reconciliation')
    archive.validate_snapshot(meta, rows, upstream, opening, events)
    content = {'metadata.json': jsonbytes(meta), 'opening.json': jsonbytes(opening),
        'events.json': jsonbytes(events),
        'decisions.jsonl': ''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in rows).encode(),
        'upstream_pending.jsonl': ''.join(json.dumps(r, ensure_ascii=False)+'\n' for r in upstream).encode()}
    hashes = {n: sha(b) for n, b in content.items()}
    new_sid = snapshot_id(hashes)
    folder = root / new_sid
    folder.mkdir(exist_ok=True)
    for name, data in content.items():
        path = folder/name
        if path.exists() and path.read_bytes() != data:
            raise ValueError('Immutable snapshot collision')
        if not path.exists():
            path.write_bytes(data)
    manifest = {'version': archive.version, 'snapshot_id': new_sid, 'files': hashes}
    temporary = root/'manifest.json.tmp'
    temporary.write_bytes(jsonbytes(manifest))
    temporary.replace(root/'manifest.json')
    return {'snapshot_id': new_sid, **reconciliation}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--review', type=Path, required=True)
    parser.add_argument('--view',choices=('worldview_v2.2','v2_glm53_low'),default='worldview_v2.2')
    args = parser.parse_args()
    if args.view=='v2_glm53_low':
        from .glm_gold_archive import GlmGoldArchive
        archive_type=GlmGoldArchive
    else:archive_type=WorldviewV22Archive
    print(json.dumps(reconcile(args.root, args.review, archive_type), indent=2))
