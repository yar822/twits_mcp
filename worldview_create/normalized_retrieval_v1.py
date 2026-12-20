"""Construction diagnostics using the shared stored-text literal matcher.

Original text is normalized only for synthetic controls. Archive scans consume
the frozen stored representation. No consumer-local language transformations.
"""
import hashlib
import json

from research.llm_benchmarks import worldview_checks_v2 as base
from twits_mcp.message_matching_v1 import compile_rules as _compile_rules, hits
from twits_mcp.search_normalization_v1 import manifest as _legacy_manifest

# Compatibility boundary: this historical workflow keeps its v1 semantics even
# when the shared MCP/preparation default moves to v2. Frozen copies are intact.
def normalizer_identity():
    return _legacy_manifest()['normalizer_id']


def compile_rules(topics, *, normalizer_id=None):
    return _compile_rules(topics, normalizer_id=normalizer_identity() if normalizer_id is None else normalizer_id)


VERSION = 'worldview-normalized-retrieval-v1'
strings = base.strings
refinement_feedback = base.refinement_feedback


def control(text):
    from twits_mcp.search_normalization_v1 import normalize_text
    return {'normalized_text': normalize_text(text), 'normalizer_id': normalizer_identity()}


def matches(text, rules):
    return bool(hits(control(text), compile_rules([{'id': 'probe', 'keyword_rules': rules}])))


def evaluate(worldview, ids, suite, validator, *, include_confirmation=False):
    report = base.evaluate(worldview, ids, {'panels': {'refinement': [], 'confirmation': []}},
                           validator, include_confirmation=include_confirmation)
    report['version'] = VERSION
    topics = worldview.get('topics', [])
    compiled = None if not report['schema_valid'] else compile_rules(topics)
    for panel in report['panels']:
        cases = []
        for case in suite['panels'][panel]:
            found = None if compiled is None else hits(control(case['text']), compiled)
            matched = None if found is None else [{'id': t['id'], 'name': t['name']}
                                                   for t in topics if t['id'] in found]
            passed = None if found is None else bool(found) == case['expected_match']
            cases.append({**case, 'matched_topics': matched, 'passed': passed,
                          'status': 'not_run_invalid_structure' if passed is None else 'pass' if passed else 'fail'})
        report['panels'][panel] = {'cases': cases, 'passed': sum(c['passed'] is True for c in cases),
            'failed': sum(c['passed'] is False for c in cases), 'not_run': sum(c['passed'] is None for c in cases),
            'total': len(cases)}
    report['normalizer_id'] = normalizer_identity()
    return report


def scan(rows, topics):
    identity = rows[0]['normalizer_id'] if rows else normalizer_identity()
    compiled = compile_rules(topics, normalizer_id=identity)
    digest = hashlib.sha256()
    results = []
    for row in rows:
        digest.update((json.dumps(row, ensure_ascii=False, sort_keys=True)+'\n').encode())
        found = hits(row, compiled)
        if found:
            results.append({'source_id': row['source_id'], 'matched_topics': found})
    return {'version': VERSION, 'rows': len(rows), 'matched': len(results),
        'normalizer_id': identity, 'compiled_rules': compiled,
        'archive_stream_sha256': digest.hexdigest(), 'matches': results,
        'limits': 'Exposed lexical diagnostics and workload, not semantic recall or predictive accuracy.'}


def feedback(review, draft, checks):
    assert review['causal_evidence_expanded'] is False
    assert 1 <= len(review['examples']) <= 12
    result = []
    compiled = compile_rules(draft['topics'])
    for case in review['examples']:
        found = hits(case, compiled)
        assert found == case['matched_topics']
        assert isinstance(case['finding'], str) and case['finding'].strip()
        result.append({k: case[k] for k in ('source_id', 'text', 'matched_topics', 'finding')})
    return result
