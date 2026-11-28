"""Expose sealed, saved relationship reviews alongside deterministic timelines."""
from datetime import timedelta
from functools import lru_cache
import json

from .judged_datasets_v2 import eligible, segments, validate_entry
from .judged_messages import digest, instant, local, read_snapshot

PUBLICATION = 'config/judge_story_relationships.json'
SUPPORTED = {'same_event', 'development_of_story', 'background'}
RELATIONSHIPS = SUPPORTED | {'unrelated', 'uncertain'}
EVENT_ROLES = {'repeat', 'additional_detail', 'material_update', 'confirmation', 'contradiction', 'resolution'}


@lru_cache(maxsize=8)
def read_sealed(path, pin, stat):
    raw = path.read_bytes()
    if digest(raw) != pin:
        raise ValueError('Saved story relationship artifact hash mismatch')
    return json.loads(raw)


def artifact(project, reference):
    path = local(project, reference['path'])
    return read_sealed(path, reference['sha256'], (path.stat().st_mtime_ns, path.stat().st_size))


def attach(result, project, registrations, entry, cutoff, mode, lookback_days):
    path = project / PUBLICATION
    if not path.exists() or result['status'] != 'ok':
        return result
    publication = json.loads(path.read_bytes())
    if publication['version'] != 'judge-story-relationships-publication-v1':
        raise ValueError('Unsupported story relationship publication registry')
    binding = publication['datasets'].get(result['asset'], {}).get(result['dataset_id'])
    if binding is None:
        return result
    if binding['judge_manifest_sha256'] != entry['manifest_sha256']:
        raise ValueError('Saved relationship Judge manifest differs')
    packets = artifact(project, binding['packets'])
    evidence = artifact(project, binding['evidence'])
    review = artifact(project, binding['review'])
    original = {int(row['source_id'].rsplit(':', 1)[-1]): row
                for row in evidence['corpus']['messages']}
    by_anchor = {}
    for packet in packets:
        if packet['dataset_id'] != result['dataset_id']:
            continue
        sid = packet['source_id']
        if sid in by_anchor:
            raise ValueError('Duplicate saved relationship anchor')
        by_anchor[sid] = packet
    manifest_path = local(project, entry['manifest_path'])
    manifest = json.loads(manifest_path.read_bytes())
    messages = local(project, manifest['messages_path'])
    stat = lambda p: (p.stat().st_mtime_ns, p.stat().st_size)
    manifest, saved_rows = read_snapshot(str(project), entry['manifest_path'], entry['manifest_sha256'],
                                         stat(manifest_path), stat(messages))
    anchors = {row['source_id']: row for row in saved_rows}
    available = instant(binding['published_at_utc'])
    result['relationship_snapshot'] = dict(
        version=binding['version'], packets_sha256=binding['packets']['sha256'],
        published_at_utc=binding['published_at_utc'], model=binding['model'],
        reasoning=binding['reasoning'], role_status='provisional',
        clock_source='deterministic_story_only')
    history_ids = {r['dataset_id'] for r in result.get('history_datasets', [])} or {result['dataset_id']}
    member_cache = {}

    def judged_evidence(did, sid):
        if did not in member_cache:
            member = registrations['datasets'][result['asset']].get(did)
            if member is None:
                raise ValueError('Unknown saved relationship evidence dataset')
            mp = local(project, member['manifest_path'])
            mm = json.loads(mp.read_bytes())
            rp = local(project, mm['messages_path'])
            mm, rr = read_snapshot(str(project), member['manifest_path'], member['manifest_sha256'],
                                    stat(mp), stat(rp))
            validate_entry(registrations, result['asset'], did, member, mm)
            member_cache[did] = member, mm, {r['source_id']: r for r in rr}
        member, mm, rr = member_cache[did]
        return member, mm, rr.get(sid)
    for context in result['contexts']:
        packet = by_anchor.get(context['source_id'])
        if packet is None or context['status'] not in {'linked', 'no_linked_story'}:
            continue
        anchor = anchors[context['source_id']]
        if any(packet['anchor'][key] != anchor[key] for key in ('text', 'publication_time')):
            raise ValueError('Saved relationship anchor differs from Judge source')
        boundary = cutoff or instant(anchor['publication_time'])
        lower = instant(anchor['publication_time']) - timedelta(days=lookback_days)
        if mode == 'strict_available' and available > boundary:
            context['relationship_status'] = 'not_available_as_of'
            continue
        reports = []
        seen = set()
        for report in packet['reports']:
            sid = report['source_id']
            if sid in seen:
                raise ValueError('Duplicate saved relationship candidate')
            seen.add(sid)
            source = original.get(sid)
            if source is None or any(report[k] != source[k] for k in ('text', 'publication_time')):
                raise ValueError('Saved relationship candidate differs from frozen evidence')
            assessment = report['assessment']
            relation = assessment['relationship']
            if relation not in RELATIONSHIPS:
                raise ValueError('Unknown saved relationship')
            role = assessment['event_role']
            if (relation == 'same_event' and role not in EVENT_ROLES
                    or relation != 'same_event' and role is not None):
                raise ValueError('Invalid saved provisional role')
            if relation not in SUPPORTED:
                continue
            if (not assessment['earlier_quote'].strip() or assessment['earlier_quote'] not in report['text']
                    or not assessment['anchor_quote'].strip()
                    or assessment['anchor_quote'] not in anchor['text']):
                raise ValueError('Saved relationship quote differs from source text')
            at = instant(report['publication_time'])
            if at >= instant(anchor['publication_time']):
                raise ValueError('Saved relationship candidate does not precede anchor')
            if not lower <= at <= boundary:
                continue
            provenance = []
            for saved in report['judge_provenance']:
                did = saved['dataset_id']
                if did not in history_ids:
                    continue
                member, member_manifest, judged = judged_evidence(did, sid)
                if judged is None or any(judged[k] != report[k] for k in ('text', 'publication_time')):
                    raise ValueError('Saved relationship Judge provenance differs from source')
                if mode == 'strict_available':
                    classification = judged.get('classification_available_at_utc')
                    allowed = {s['segment_id'] for s in segments(member_manifest)
                               if eligible(s, boundary, mode, member_manifest, member)}
                    if (judged.get('segment_id', 'legacy') not in allowed or not classification
                            or instant(classification) > boundary):
                        continue
                provenance.append(saved)
            # Frozen archive evidence lacks verifiable historical ingestion time.
            if mode == 'strict_available' and not provenance:
                continue
            reports.append(dict(source_id=sid, publication_time=report['publication_time'],
                text=report['text'], relationship=relation, reason=assessment['reason'],
                earlier_quote=assessment['earlier_quote'], anchor_quote=assessment['anchor_quote'],
                provisional_event_role=role, event_role_status='provisional',
                assessment_status='pilot_provisional',
                review_notes=[c['issue'] for c in review['concerns']
                              if assessment['pair_id'] in c['pair_ids']],
                judge_provenance=provenance,
                source_kind='saved_judge' if provenance else 'eligible_archive',
                permalink=source['permalink']))
        reports.sort(key=lambda r: (instant(r['publication_time']), r['source_id']))
        context.update(relationship_status='available' if reports else 'no_visible_relationships',
                       story_relationships=dict(reports=reports, role_status='provisional',
                                                clock_source='deterministic_story_only'))
    return result
