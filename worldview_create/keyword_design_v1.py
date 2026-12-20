"""Asset-independent review of private event rules, original regex and replay deltas.

No topic discovery, morphology, translation, database reads or LLM calls. Real
rows must come from the frozen shared reader; only synthetic probes normalize.
"""
import copy
import hashlib
import json

from twits_mcp.message_matching_v2 import compile_rules, hits, validate_rules
from twits_mcp.keyword_regex_v1 import compile_pattern
from twits_mcp.search_normalization import normalize_text

VERSION = 'worldview-keyword-design-review-v1'


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                    separators=(',', ':')).encode()).hexdigest()


def probe(text, normalizer_id):
    return {'text': text, 'normalized_text': normalize_text(text, normalizer_id=normalizer_id),
            'normalizer_id': normalizer_id}


def regex_terms(node):
    if isinstance(node, dict):
        if node.get('kind') == 'regex':
            yield node
        else:
            for value in node.values():
                yield from regex_terms(value)
    elif isinstance(node, list):
        for value in node:
            yield from regex_terms(value)


def check_classes(owners, review, *, normalizer_id, languages=('ru', 'en')):
    """Every OR branch is owned and tested; do not infer scope from word counts."""
    if review.get('version') != VERSION or review.get('owners_sha256') != digest(owners):
        raise ValueError('Keyword review must bind the exact owner rules')
    if not owners or len(set(languages)) != len(languages) or not languages:
        raise ValueError('Owners and unique configured languages required')
    rules = {key: validate_rules(value) for key, value in owners.items()}
    coverage = {key: set() for key in owners}
    class_ids = set()
    controls = []
    for row in review.get('classes', []):
        if row.get('id') in class_ids or not row.get('id') or row.get('owner') not in owners:
            raise ValueError('Unique class ID and existing owner required')
        class_ids.add(row['id'])
        owner = row['owner']; indices = row.get('branches')
        if not isinstance(indices, list) or not indices or len(set(indices)) != len(indices):
            raise ValueError('Explicit unique branch indices required')
        if any(type(i) is not int or i < 0 or i >= len(rules[owner]) for i in indices):
            raise ValueError('Unknown branch index')
        if coverage[owner].intersection(indices):
            raise ValueError('Assign each branch to one reviewed event class')
        coverage[owner].update(indices)
        if not isinstance(row.get('rationale'), str) or not row['rationale'].strip():
            raise ValueError('Explain the event meaning and scope')
        groups = row.get('scope_groups', {})
        if set(groups) != {str(i) for i in indices}:
            raise ValueError('Every OR branch needs its own declared scope group')
        for i in indices:
            gi = groups[str(i)]
            include = rules[owner][i]['include']
            if type(gi) is not int or gi < 0 or gi >= len(include):
                raise ValueError('Invalid branch scope group')
            if owner.startswith('dependency:') and not all(isinstance(t, str) for t in include[gi]):
                raise ValueError('Dependencies require a literal actor/event scope group')
        compiled = compile_rules([{'id': row['id'], 'keyword_rules': [rules[owner][i] for i in indices]}],
                                 normalizer_id=normalizer_id)
        seen = set(); labels = set(); branch_positives = set()
        for case in row.get('cases', []):
            key = (case.get('language'), case.get('text'))
            if key in seen or key[0] not in languages or not isinstance(key[1], str) or not key[1].strip():
                raise ValueError('Unique nonempty language-labelled controls required')
            seen.add(key)
            if type(case.get('expected')) is not bool:
                raise ValueError('Boolean control expectation required')
            record = probe(case['text'], normalizer_id)
            actual = bool(hits(record, compiled))
            if actual != case['expected']:
                raise ValueError(f"Keyword control failed: {row['id']}: {case['text']}")
            labels.add((case['language'], case.get('state'), case['expected']))
            if actual:
                for i in indices:
                    one = compile_rules([{'id': 'branch', 'keyword_rules': [rules[owner][i]]}], normalizer_id=normalizer_id)
                    if hits(record, one):
                        branch_positives.add(i)
            controls.append({'class_id': row['id'], **case, 'actual': actual})
        for language in languages:
            required = {(language, 'activation', True), (language, 'opposite_or_resolution', True),
                        (language, 'wrong_actor_or_sense', False)}
            if not required <= labels:
                raise ValueError('Each class needs activation, opposite/resolution and wrong-sense controls in every configured language')
        if branch_positives != set(indices):
            raise ValueError('Every OR branch needs a matching positive control')
    if any(coverage[key] != set(range(len(value))) for key, value in rules.items()):
        raise ValueError('Unreviewed owner or retrieval branch')
    actual_regex = {term['pattern'] for value in owners.values() for term in regex_terms(value)}
    reviewed_regex = set()
    regex_controls = []
    for row in review.get('regex_reviews', []):
        pattern = row.get('pattern')
        if pattern not in actual_regex or pattern in reviewed_regex or not row.get('reason'):
            raise ValueError('Each actual regex needs one explicit original-text review')
        reviewed_regex.add(pattern)
        compiled = compile_pattern(pattern)
        for key, expected in [('positive_examples', True), ('negative_examples', False)]:
            examples = row.get(key)
            if not isinstance(examples, list) or not examples or any(not isinstance(t, str) or not t for t in examples):
                raise ValueError('Regex positives and wrong-form/word-boundary negatives required')
            for text in examples:
                actual = any(compiled.search(line) is not None for line in text.splitlines())
                if actual != expected:
                    raise ValueError('Original-text regex control failed: ' + text)
                regex_controls.append({'pattern': pattern, 'text': text, 'expected': expected, 'actual': actual})
    if reviewed_regex != actual_regex:
        raise ValueError('Unreviewed regex family')
    return {'version': VERSION, 'owners_sha256': digest(owners), 'review_sha256': digest(review),
            'classes': len(class_ids), 'branches': sum(len(v) for v in rules.values()),
            'controls': controls, 'regex_controls': regex_controls, 'normalizer_id': normalizer_id}


def compare(before_topics, after_topics, before_direct, after_direct, rows, *, normalizer_id, decisions):
    """Review every changed real route, including retained OR gains, not just losses."""
    before = compile_rules(before_topics, normalizer_id=normalizer_id)
    after = compile_rules(after_topics, normalizer_id=normalizer_id)
    direct_before = compile_rules([{'id': 'direct', 'keyword_rules': before_direct}], normalizer_id=normalizer_id)
    direct_after = compile_rules([{'id': 'direct', 'keyword_rules': after_direct}], normalizer_id=normalizer_id)
    changes = []; seen = set(); counts = dict(before=0, after=0, topic_before=0, topic_after=0)
    for row in rows:
        sid = row['source_id']
        if sid in seen:
            raise ValueError('Unique channel-qualified frozen IDs required')
        seen.add(sid)
        b, a = hits(row, before), hits(row, after)
        bd, ad = hits(row, direct_before), hits(row, direct_after)
        counts['before'] += bool(b or bd); counts['after'] += bool(a or ad)
        counts['topic_before'] += bool(b); counts['topic_after'] += bool(a)
        if b != a or bd != ad:
            decision = decisions.get(str(sid))
            text_hash = hashlib.sha256(row['text'].encode()).hexdigest()
            kind = ('accept_gain' if not (b or bd) and (a or ad) else
                    'accept_removal' if (b or bd) and not (a or ad) else 'accept_reroute')
            if (not decision or decision.get('source_text_sha256') != text_hash
                    or decision.get('before') != b or decision.get('after') != a
                    or decision.get('direct_before') != bool(bd) or decision.get('direct_after') != bool(ad)
                    or decision.get('decision') != kind
                    or not isinstance(decision.get('reason'), str) or not decision['reason'].strip()):
                raise ValueError('Every changed original route needs an exact text/hash-bound review: ' + str(sid))
            changes.append({'source_id': sid, **decision})
    if set(decisions) != {str(x['source_id']) for x in changes}:
        raise ValueError('Route review contains unknown or unchanged originals')
    return {'version': VERSION, 'rows': len(seen), 'counts': counts, 'changed': changes,
            'inputs_sha256': digest(rows), 'limits': 'Reviewed development replay, not exhaustive semantic recall or predictive accuracy.'}


def owners_for(base, dependencies, direct):
    result = {'topic:' + t['id']: copy.deepcopy(t['keyword_rules']) for t in base['topics']}
    result.update({'dependency:' + d['dependency_id']: copy.deepcopy(d['retrieval_rules']) for d in dependencies})
    result['direct'] = copy.deepcopy(direct['direct_asset_retrieval']['keyword_rules'])
    return result
