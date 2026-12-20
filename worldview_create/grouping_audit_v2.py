"""Private mechanism grouping contract and source-bound continuity review.

No inference, eligibility refresh, service actions or public content mutation.
"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re

VERSION = 'worldview-grouping-audit-v2-attribution-strength'


def load(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def require(value, message):
    if not value:
        raise ValueError(message)


def text(value):
    return isinstance(value, str) and bool(value.strip())


def ids(values, allowed, *, empty=False):
    return (isinstance(values, list) and (empty or bool(values)) and
            all(type(v) is int and v in allowed for v in values) and len(values) == len(set(values)))


def validate_audit(audit, worldview, source_ids):
    require(isinstance(audit, dict) and set(audit) == {'families', 'candidates', 'shared_episodes'}, 'Grouping audit schema')
    topics = {t['id'] for t in worldview['topics']}
    require(isinstance(audit['families'], list) and audit['families'], 'Missing grouping families')
    families, assigned = set(), []
    for family in audit['families']:
        require(isinstance(family, dict) and set(family) == {'family_id', 'label', 'topic_ids', 'grouping_reason'}, 'Family schema')
        key = family['family_id']
        require(text(key) and re.fullmatch(r'[a-z][a-z0-9_]*', key) and key not in families, 'Invalid family ID')
        require(text(family['label']) and text(family['grouping_reason']), 'Missing grouping reason')
        require(isinstance(family['topic_ids'], list) and all(t in topics for t in family['topic_ids']), 'Unknown family card')
        families.add(key)
        assigned.extend(family['topic_ids'])
    require(len(assigned) == len(topics) and set(assigned) == topics, 'Each card must belong to exactly one family')
    require(isinstance(audit['candidates'], list) and audit['candidates'], 'Missing candidates')
    standalone, candidates = [], set()
    memberships = {t: f['family_id'] for f in audit['families'] for t in f['topic_ids']}
    for candidate in audit['candidates']:
        require(isinstance(candidate, dict) and set(candidate) == {'candidate_id', 'family_id', 'primary_process',
            'trigger_types', 'disposition', 'topic_ids', 'evidence_ids', 'reaction_evidence', 'reason',
            'mechanism_support', 'attribution_clarity', 'magnitude_status', 'contrary_evidence_ids'}, 'Candidate schema')
        require(text(candidate['candidate_id']) and candidate['candidate_id'] not in candidates, 'Candidate identity')
        candidates.add(candidate['candidate_id'])
        require(candidate['family_id'] in families, 'Unknown candidate family')
        require(text(candidate['primary_process']) and text(candidate['reason']), 'Missing candidate process/reason')
        require(isinstance(candidate['trigger_types'], list) and candidate['trigger_types'] and
                all(text(t) for t in candidate['trigger_types']), 'Candidate trigger types')
        require(candidate['disposition'] in ('standalone', 'subtopic', 'gap'), 'Candidate disposition')
        require(candidate['reaction_evidence'] in ('material', 'attributed_unmeasured', 'muted', 'indeterminate', 'duplicative'), 'Reaction evidence label')
        require(ids(candidate['evidence_ids'], source_ids), 'Unknown or invalid candidate evidence')
        require(candidate['mechanism_support'] in ('supported', 'inferred', 'unclear'), 'Mechanism support')
        require(candidate['attribution_clarity'] in ('clear', 'shared', 'unclear', 'none'), 'Attribution clarity')
        require(candidate['magnitude_status'] in ('quantified', 'qualitative', 'unreported'), 'Magnitude status')
        require(ids(candidate['contrary_evidence_ids'], source_ids, empty=True), 'Contrary evidence IDs')
        cards = candidate['topic_ids']
        require(isinstance(cards, list) and len(cards) == len(set(cards)) and all(t in topics for t in cards), 'Candidate card IDs')
        require(all(memberships[t] == candidate['family_id'] for t in cards), 'Candidate family/card mismatch')
        if candidate['disposition'] == 'gap':
            require(not cards, 'Gap cannot become a returned card')
        elif candidate['disposition'] == 'standalone':
            require(len(cards) == 1 and candidate['reaction_evidence'] in ('material', 'attributed_unmeasured'), 'Standalone reaction eligibility')
            require(candidate['mechanism_support'] != 'unclear' and candidate['attribution_clarity'] in ('clear', 'shared'), 'Standalone attribution/support')
            require((candidate['reaction_evidence'] == 'attributed_unmeasured') == (candidate['magnitude_status'] == 'unreported'), 'Standalone magnitude classification')
            standalone.extend(cards)
        else:
            require(bool(cards), 'Subtopic needs an existing card')
    require(len(standalone) == len(topics) and set(standalone) == topics, 'Each card needs exactly one standalone candidate')
    require(isinstance(audit['shared_episodes'], list), 'Shared episode schema')
    for episode in audit['shared_episodes']:
        require(isinstance(episode, dict) and set(episode) == {'evidence_ids', 'topic_ids', 'attribution_limit'}, 'Episode fields')
        require(ids(episode['evidence_ids'], source_ids) and text(episode['attribution_limit']), 'Episode evidence/limit')
        require(isinstance(episode['topic_ids'], list) and episode['topic_ids'] and
                len(episode['topic_ids']) == len(set(episode['topic_ids'])) and
                all(t in topics for t in episode['topic_ids']), 'Episode cards')
    return audit


def compare_shared(current_audit, current_sources, previous_audit, previous_sources):
    """Flag decision changes without prescribing a topic disposition."""
    def indexed(rows):
        return {int(str(r['source_id']).split(':')[-1]): r for r in rows}
    current, previous = indexed(current_sources), indexed(previous_sources)
    shared = {i for i in current.keys() & previous.keys() if current[i]['text'] == previous[i]['text']}
    flags = []
    for candidate in current_audit['candidates']:
        for earlier in previous_audit['candidates']:
            overlap = sorted(shared & set(candidate['evidence_ids']) & set(earlier['evidence_ids']))
            if not overlap:
                continue
            if (candidate['disposition'], candidate['reaction_evidence']) != (earlier['disposition'], earlier['reaction_evidence']):
                flags.append({'source_ids': overlap, 'current_candidate_id': candidate['candidate_id'],
                    'previous_candidate_id': earlier['candidate_id'], 'current_family': candidate['family_id'],
                    'previous_family': earlier['family_id'],
                    'finding': 'Exact shared evidence has different candidate eligibility or reaction labels. Check whether process boundaries, other current evidence or a factual correction justify the difference. Apply the common rule independently; previous acceptance is not binding.'})
    return {'version': VERSION, 'shared_exact_source_count': len(shared), 'eligibility_flags': flags,
        'previous_family_labels': [{'family_id': f['family_id'], 'label': f['label']} for f in previous_audit['families']],
        'instructions': 'Alignment and consistency feedback only, never causal evidence or a named keep/drop instruction. Different family labels may describe the same process; explain material splits/merges in changes.'}


def eligibility_review(audit, worldview, source_ids):
    """Expose possible missing-size exclusions for source review, without deciding topics."""
    validate_audit(audit, worldview, source_ids)
    rows, flags = [], []
    for candidate in audit['candidates']:
        rows.append({k: candidate[k] for k in ('candidate_id', 'disposition',
            'mechanism_support', 'attribution_clarity', 'magnitude_status',
            'reaction_evidence', 'contrary_evidence_ids', 'reason')})
        if (candidate['disposition'] == 'gap' and
                candidate['mechanism_support'] != 'unclear' and
                candidate['attribution_clarity'] in ('clear', 'shared') and
                candidate['magnitude_status'] == 'unreported' and
                candidate['reaction_evidence'] not in ('muted', 'duplicative')):
            flags.append({'candidate_id': candidate['candidate_id'],
                'finding': 'Gap has an attributed response with unreported size. Verify that missing size alone did not cause exclusion; compare retained candidates under the same standard. Explain any benchmark, support or attribution boundary from original evidence. No required disposition.'})
    return {'version': VERSION, 'candidates': rows, 'omission_flags': flags,
        'instructions': 'Review equal treatment across retained and omitted candidates. These structural flags are not semantic verdicts or commands to add topics.'}


def build_continuity(run, previous_run=None):
    run = Path(run).resolve()
    out = run / 'outputs'
    report = {'version': VERSION, 'draft_sha256': sha(out / 'draft.json'),
        'audit_sha256': sha(out / 'draft_grouping_audit.json'),
        'source_payload_sha256': sha(run / 'inputs/evidence_payload.json'), 'previous': None,
        'feedback': {'instructions': 'First available preceding-cutoff comparison may be absent. Apply the same independent grouping and evidence rules.'}}
    if previous_run is not None:
        previous = Path(previous_run).resolve()
        p, current = load(previous / 'protocol.json'), load(run / 'protocol.json')
        require(p['asset'] == current['asset'], 'Continuity instrument mismatch')
        require(datetime.fromisoformat(p['cutoff_exclusive_utc'].replace('Z', '+00:00')) <
                datetime.fromisoformat(current['cutoff_exclusive_utc'].replace('Z', '+00:00')), 'Future or equal-cutoff continuity is forbidden')
        files = [previous / 'protocol.json', previous / 'outputs/refined_grouping_audit.json',
                 previous / 'inputs/local_sources.json', previous / 'outputs/refined.json']
        report['previous'] = {'run': str(previous), 'cutoff': p['cutoff_exclusive_utc'],
            'files': {str(f): sha(f) for f in files}}
        report['feedback'] = compare_shared(load(out / 'draft_grouping_audit.json'), load(run / 'inputs/local_sources.json'),
            load(previous / 'outputs/refined_grouping_audit.json'), load(previous / 'inputs/local_sources.json'))
    return report


def refinement_context(run):
    run = Path(run)
    out = run / 'outputs'
    report = load(out / 'consistency_review.json')
    require(report['draft_sha256'] == sha(out / 'draft.json') and
            report['audit_sha256'] == sha(out / 'draft_grouping_audit.json') and
            report['source_payload_sha256'] == sha(run / 'inputs/evidence_payload.json'), 'Unbound continuity review')
    if report['previous']:
        for path, digest in report['previous']['files'].items():
            require(sha(path) == digest, 'Changed preceding-cutoff audit')
        previous = report['previous']['run']
        require(report == build_continuity(run, previous), 'Invalid continuity report')
    else:
        require(report == build_continuity(run), 'Invalid first-window continuity')
    return report['feedback']


def validate_final_review(run):
    run = Path(run)
    out = run / 'outputs'
    review = load(out / 'final_grouping_review.json')
    require(review['decision'] == 'accept' and not review['blocking_issues'], 'Unresolved final grouping review')
    for field, path in [('worldview_sha256', out / 'refined.json'),
                        ('audit_sha256', out / 'refined_grouping_audit.json'),
                        ('continuity_sha256', out / 'consistency_review.json')]:
        require(review[field] == sha(path), 'Final grouping review hash mismatch')
    refinement_context(run)
    sources = {int(r['source_id'].split(':')[-1]) for r in load(run / 'inputs/local_sources.json')}
    validate_audit(load(out / 'refined_grouping_audit.json'), load(out / 'refined.json'), sources)
    expected = eligibility_review(load(out / 'refined_grouping_audit.json'), load(out / 'refined.json'), sources)
    require(load(out / 'refine_eligibility_review.json') == expected, 'Changed eligibility review')
    require(review['eligibility_review_sha256'] == sha(out / 'refine_eligibility_review.json'), 'Unbound eligibility review')
    require(set(review['reviewed_omission_flag_ids']) == {f['candidate_id'] for f in expected['omission_flags']}, 'Unreviewed omission flags')
    return review
