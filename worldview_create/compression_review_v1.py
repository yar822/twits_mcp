"""Validate complete counterfactual grouping records; never decide topic counts."""
VERSION = 'counterfactual-grouping-review-v1'


def _text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Nonempty grouping explanation required')


def _ids(value, allowed, *, nonempty=False):
    if not isinstance(value, list) or (nonempty and not value):
        raise ValueError('Grouping ID list required')
    if len(set(value)) != len(value) or not set(value) <= allowed:
        raise ValueError('Unknown or duplicate grouping reference')


def _records(value, expected):
    if not isinstance(value, list) or not all(isinstance(x, dict) and set(x) == expected for x in value):
        raise ValueError('Invalid compression record fields')


def validate(review, draft, final, evidence_ids):
    fields = {'draft_accounting', 'compact_alternative', 'alternative_decision',
              'retained_splits', 'dependencies', 'benchmark_review'}
    if not isinstance(review, dict) or set(review) != fields:
        raise ValueError('Complete compression review required')
    old = {t['id'] for t in draft['topics']}
    new = {t['id'] for t in final['topics']}
    _text(review['alternative_decision'])
    _records(review['draft_accounting'], {'draft_topic_id', 'final_topic_ids', 'disposition', 'reason'})
    accounted = []
    for row in review['draft_accounting']:
        accounted.append(row['draft_topic_id'])
        _ids(row['final_topic_ids'], new)
        if row['disposition'] not in {'standalone', 'subtopic', 'gap'}:
            raise ValueError('Invalid draft disposition')
        if (row['disposition'] == 'gap') != (not row['final_topic_ids']):
            raise ValueError('Gap must have no final topic reference')
        _text(row['reason'])
    if len(accounted) != len(old) or set(accounted) != old:
        raise ValueError('Every draft topic must be accounted exactly once')
    _records(review['compact_alternative'], {'member_draft_topic_ids', 'proposed_name', 'tradeoff'})
    alternative = []
    for row in review['compact_alternative']:
        _ids(row['member_draft_topic_ids'], old, nonempty=True)
        alternative.extend(row['member_draft_topic_ids'])
        _text(row['proposed_name']); _text(row['tradeoff'])
    if len(alternative) != len(old) or set(alternative) != old:
        raise ValueError('Compact alternative must cover every draft topic exactly once')
    _records(review['retained_splits'], {'topic_id', 'nearest_topic_id', 'distinct_transmission',
             'opposing_or_reversal_difference', 'lost_interpretation_if_merged', 'evidence_ids'})
    retained = []
    for row in review['retained_splits']:
        retained.append(row['topic_id'])
        neighbor = row['nearest_topic_id']
        if len(new) > 1:
            if neighbor not in new or neighbor == row['topic_id']:
                raise ValueError('A different final neighbor is required')
        elif neighbor is not None:
            raise ValueError('Sole topic must have null neighbor')
        for field in ('distinct_transmission', 'opposing_or_reversal_difference', 'lost_interpretation_if_merged'):
            _text(row[field])
        _ids(row['evidence_ids'], evidence_ids, nonempty=True)
    if len(retained) != len(new) or set(retained) != new:
        raise ValueError('Every retained topic needs a counterfactual split record')
    _records(review['dependencies'], {'from_topic_id', 'to_topic_id', 'relationship', 'shared_evidence_ids'})
    for row in review['dependencies']:
        a, b = row['from_topic_id'], row['to_topic_id']
        if a not in new or b not in new or a == b:
            raise ValueError('Invalid topic dependency')
        _text(row['relationship']); _ids(row['shared_evidence_ids'], evidence_ids)
    _records(review['benchmark_review'], {'topic_id', 'response_scope', 'main_card_justification'})
    benchmarks = []
    for row in review['benchmark_review']:
        benchmarks.append(row['topic_id'])
        if row['response_scope'] not in {'main_target', 'local_benchmark'}:
            raise ValueError('Invalid response scope')
        _text(row['main_card_justification'])
    if len(benchmarks) != len(new) or set(benchmarks) != new:
        raise ValueError('Every final topic needs benchmark review')
    return {'version': VERSION, 'valid': True, 'draft_topics': len(old), 'final_topics': len(new),
            'compact_groups_considered': len(review['compact_alternative']), 'topic_count_quota': False,
            'semantic_claims_require_source_review': True}
