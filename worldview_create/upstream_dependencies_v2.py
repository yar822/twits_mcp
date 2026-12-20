"""Source-bound upstream context and deterministic public/retrieval projection.

No topic creation, inference, eligibility filtering or importance grading.
"""
import copy
from .retrieval_normalization_v5 import normalize

VERSION = 'worldview-upstream-dependencies-v2-typed'
FIELDS = {'dependency_id', 'parent_topic_id', 'name', 'event_class', 'support_type',
          'reported_intermediate', 'conditional_transmission', 'inferred_links_and_unknowns',
          'target_price_response_status', 'evidence_ids', 'scope_terms', 'retrieval_rules'}
ACCOUNTING = {'factor', 'disposition', 'topic_ids', 'dependency_ids', 'reason', 'evidence_ids'}


def text(value):
    if not isinstance(value, str) or not value.strip():
        raise ValueError('Nonempty dependency text required')


def refs(value, allowed, nonempty=False):
    if not isinstance(value, list) or (nonempty and not value) or len(value) != len(set(value)):
        raise ValueError('Unique dependency references required')
    if not set(value) <= allowed:
        raise ValueError('Unknown dependency reference')


def validate(dependencies, accounting, worldview, evidence_ids):
    topics = {t['id'] for t in worldview['topics']}
    if not isinstance(dependencies, list) or not isinstance(accounting, list):
        raise ValueError('Dependency and accounting lists required')
    ids = set()
    normalized = []
    for row in dependencies:
        if not isinstance(row, dict) or set(row) != FIELDS:
            raise ValueError('Dependency fields mismatch')
        for field in FIELDS - {'evidence_ids', 'scope_terms', 'retrieval_rules'}:
            text(row[field])
        key = row['dependency_id']
        if key in ids or row['parent_topic_id'] not in topics:
            raise ValueError('Duplicate dependency or unknown parent')
        ids.add(key)
        if row['support_type'] not in {'reported_link', 'association', 'forecast_support'}:
            raise ValueError('Unknown dependency support type')
        if row['target_price_response_status'] not in {'not_reported', 'unmeasured_attributed'}:
            raise ValueError('Dependency must not inherit a numeric parent response')
        if any(type(x) is not int for x in row['evidence_ids']):
            raise ValueError('Numeric original evidence references required')
        refs(row['evidence_ids'], evidence_ids, True)
        scope = row['scope_terms']
        if not isinstance(scope, list) or not scope or not all(isinstance(s, str) and s.strip() for s in scope):
            raise ValueError('Dependency actor/event scope required')
        rules, _ = normalize(row['retrieval_rules'])
        permitted = {s.casefold() for s in scope}
        # Every OR branch requires a scoped actor or concrete event-class group.
        # This disallows a bare RATE DECISION branch beside a Fed-scoped branch.
        for rule in rules:
            groups=rule['include'] if isinstance(rule,dict) else rule
            if not any(all(isinstance(s,str) and s.casefold() in permitted for s in group) for group in groups):
                raise ValueError('Every upstream rule needs its own actor/event scope')
        normalized.append({**copy.deepcopy(row), 'retrieval_rules': rules})
    covered = set()
    for row in accounting:
        if not isinstance(row, dict) or set(row) != ACCOUNTING:
            raise ValueError('Upstream factor accounting fields mismatch')
        text(row['factor']); text(row['reason'])
        if row['disposition'] not in {'standalone', 'dependency', 'gap'}:
            raise ValueError('Invalid upstream disposition')
        refs(row['topic_ids'], topics)
        refs(row['dependency_ids'], ids)
        refs(row['evidence_ids'], evidence_ids, True)
        if row['disposition'] == 'gap' and (row['topic_ids'] or row['dependency_ids']):
            raise ValueError('Gap must not reference retained topics/dependencies')
        if row['disposition'] == 'dependency' and (not row['dependency_ids'] or not row['topic_ids']):
            raise ValueError('Dependency accounting must retain parent and dependency IDs')
        if row['disposition'] == 'standalone' and not row['topic_ids']:
            raise ValueError('Standalone accounting requires a retained topic')
        linked_parents = {d['parent_topic_id'] for d in dependencies if d['dependency_id'] in row['dependency_ids']}
        if not linked_parents <= set(row['topic_ids']):
            raise ValueError('Accounting must reference each dependency parent')
        covered.update(row['dependency_ids'])
    if covered != ids:
        raise ValueError('Every retained dependency needs source accounting')
    return normalized


def clause(row):
    status = row['target_price_response_status'].replace('_', ' ')
    return (f"Qualified upstream context — {row['name']}: {row['conditional_transmission']} "
            f"Reported basis ({row['support_type'].replace('_', ' ')}): {row['reported_intermediate']} "
            f"Limits: {row['inferred_links_and_unknowns']} Target price response: {status}; "
            "the parent's reaction strength does not calibrate this dependency.")


def project(base, dependencies, accounting, evidence_ids):
    """Return existing topic schema, adding qualified text and independent OR rules."""
    deps = validate(dependencies, accounting, base, evidence_ids)
    result = copy.deepcopy(base)
    log = []
    parents = {t['id']: t for t in result['topics']}
    for topic in result['topics']:
        rules, repairs = normalize(topic['keyword_rules'])
        topic['keyword_rules'] = rules
        if repairs['repairs']:
            log.append({'topic_id': topic['id'], 'lexical_repairs': repairs})
    for row in deps:
        parent = parents[row['parent_topic_id']]
        if parent['mechanism'].count('Reaction strength:') != 1:
            raise ValueError('One parent reaction summary required for projection')
        if 'Qualified upstream context —' in parent['mechanism'] and clause(row) in parent['mechanism']:
            raise ValueError('Project the unrendered base, not an already rendered view')
        before, strength = parent['mechanism'].split('Reaction strength:', 1)
        parent['mechanism'] = before.rstrip() + ' ' + clause(row) + ' Reaction strength:' + strength
        for rule in row['retrieval_rules']:
            if rule not in parent['keyword_rules']:
                parent['keyword_rules'].append(copy.deepcopy(rule))
        log.append({'dependency_id': row['dependency_id'], 'parent_topic_id': row['parent_topic_id'],
                    'projection': 'qualified_text_and_independent_or_branch'})
    validate_projection(result, deps, accounting, evidence_ids)
    return result, {'version': VERSION, 'dependencies': len(deps), 'changes': log,
                    'topics_added': 0, 'reaction_observations_changed': False, 'grade_assigned': False}


def validate_projection(worldview, dependencies, accounting, evidence_ids):
    deps = validate(dependencies, accounting, worldview, evidence_ids)
    parents = {t['id']: t for t in worldview['topics']}
    for row in deps:
        parent = parents[row['parent_topic_id']]
        if parent['mechanism'].count(clause(row)) != 1:
            raise ValueError('Dependency qualification lost from name/mechanism projection')
        if not all(rule in parent['keyword_rules'] for rule in row['retrieval_rules']):
            raise ValueError('Dependency retrieval branch lost from parent projection')
    return {'version': VERSION, 'valid': True, 'dependencies': len(deps), 'topics': len(parents)}


def dependency_hits(record, dependencies):
    """Versioned same-record diagnostics; never normalize incoming evidence here."""
    from twits_mcp.message_matching_v2 import compile_rules,hits
    rules=compile_rules([{'id':d['dependency_id'],'keyword_rules':normalize(d['retrieval_rules'])[0]}for d in dependencies],normalizer_id=record['normalizer_id'])
    found=set(hits(record,rules))
    return [{'dependency_id':d['dependency_id'],'parent_topic_id':d['parent_topic_id']}for d in dependencies if d['dependency_id']in found]
