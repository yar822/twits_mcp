"""Offline topic, branch and story-completeness review. No model calls."""
import importlib.util
from pathlib import Path
from twits_mcp.message_matching_v2 import compile_rules, hits

# Both selected files are copied together under settings/files/worldview_create.
# Never fall back to mutable project code when running a frozen completion step.
_parent_path = Path(__file__).with_name('review_acceptance_keyword_guards_v1.py')
_parent_spec = importlib.util.spec_from_file_location('worldview_create._keyword_guard_parent_v1', _parent_path)
base = importlib.util.module_from_spec(_parent_spec)
_parent_spec.loader.exec_module(base)

VERSION = 'worldview-keyword-review-v2-story-completeness'


def trace(record, worldview, normalizer_id):
    """Evaluate every OR branch independently, preserving its exclusions."""
    result = []
    for topic in worldview['topics']:
        for index, rule in enumerate(topic['keyword_rules']):
            compiled = compile_rules([{'id': topic['id'], 'keyword_rules': [rule]}], normalizer_id=normalizer_id)
            if hits(record, compiled):
                result.append({'topic_id': topic['id'], 'rule_index': index})
    return result


def evaluate(worldview, direct, policy, normalizer_id, originals=None):
    from twits_mcp.search_normalization import normalize_text
    rows = []
    for case in policy['cases']:
        if 'source_id' in case:
            record = (originals or {}).get(case['source_id'])
            if not record or record['source_text_sha256'] != case['source_text_sha256']:
                raise ValueError('Missing or changed frozen original')
        else:
            record = {'text': case['text'], 'normalized_text': normalize_text(case['text'], normalizer_id=normalizer_id), 'normalizer_id': normalizer_id}
        branches = trace(record, worldview, normalizer_id)
        topics = {r['topic_id'] for r in branches}
        dc = compile_rules([{'id': 'direct', 'keyword_rules': direct['direct_asset_retrieval']['keyword_rules']}], normalizer_id=normalizer_id)
        admitted = bool(topics or hits(record, dc))
        passed = set(case.get('required_topics', [])) <= topics and not (set(case.get('forbidden_topics', [])) & topics)
        if 'expected_candidate' in case:
            passed = passed and admitted == case['expected_candidate']
        rows.append({'case_id': case['id'], 'topic_ids': sorted(topics), 'matched_branches': branches, 'candidate': admitted, 'passed': passed})
    return rows


def validate_stories(review, archive, candidate_ids, packet_ids):
    if not review.get('stories'):
        raise ValueError('Story update/reversal review required')
    seen = set()
    for story in review['stories']:
        if not story.get('story_id') or not story.get('updates'):
            raise ValueError('Story and full update inventory required')
        states = {x['state'] for x in story['updates']}
        if not states & {'weakening', 'reversal', 'restriction', 'exemption', 'denial', 'cancellation'}:
            raise ValueError('Story needs reviewed counterevidence, not only supporting reports')
        for row in story['updates']:
            key = row['source_id']
            if key in seen:
                raise ValueError('Duplicate story source')
            seen.add(key)
            original = archive.get(key)
            if not original or original['source_text_sha256'] != row['source_text_sha256']:
                raise ValueError('Story must bind complete frozen originals')
            if row.get('assessment') not in ('include', 'background', 'exclude', 'uncertain') or not row.get('reason'):
                raise ValueError('Story disposition and reason required')
            if row.get('assessment') in ('include', 'background', 'uncertain'):
                if key not in candidate_ids or key not in packet_ids:
                    raise ValueError('Material/uncertain story update lost before final packet')
            elif row.get('exclusion_stage') not in ('eligibility', 'cutoff', 'economic_review'):
                raise ValueError('A keyword miss or coverage-gap label cannot clear a lost update')
            if not {'eligibility', 'background', 'retrieval', 'topic_assignment', 'packet'} <= set(row.get('stage_trace', {})) or not row.get('reviewed_text_sha256') == row['source_text_sha256']:
                raise ValueError('Eligibility-to-packet trace and complete-text review required')
    return {'stories': len(review['stories']), 'updates': len(seen)}


def validate(worldview, direct, policy, review, archive, normalizer_id, candidate_ids, packet_ids):
    actual = evaluate(worldview, direct, policy, normalizer_id, archive)
    if not actual or actual != review.get('topic_controls') or not all(r['passed'] for r in actual):
        raise ValueError('Topic/branch controls missing, failed or changed')
    required = {c['id'] for c in policy['cases']}
    if len(required) != len(policy['cases']):
        raise ValueError('Unique control IDs required')
    if not review.get('fresh_sample_review') or not review.get('nonmatch_review'):
        raise ValueError('Fresh retained/rejected and nonmatching-original review required')
    stories = {s['story_id'] for s in review.get('stories', [])}
    if not set(policy.get('required_story_ids', [])) <= stories:
        raise ValueError('Required reviewed stories missing')
    if review.get('unresolved_case_ids') != []:
        raise ValueError('Known audit cases still unresolved')
    return {'version': VERSION, 'controls': len(actual), **validate_stories(review, archive, candidate_ids, packet_ids)}


def accept(run, spec_path, output='reviewed_v1'):
    """Explicit versioned completion step; IDs come from hash-bound actual outputs."""
    run = Path(run).resolve(); spec = base.load(spec_path); base.runner.verify(run)
    resolved = base.load(run / 'settings/resolved_settings.json')
    def bound(key):
        resource = spec[key]; path = Path(resource['path']).resolve()
        if base.runner.sha(path) != resource['sha256']:
            raise ValueError('Changed bound review input: ' + key)
        return base.load(path)
    review = bound('retrieval_review_v2')
    policy_path = base.runner.resource(run, resolved, 'mx_keyword_review_policy_v2')
    policy = base.load(policy_path)
    source = (run / 'outputs' / spec['refinement_subdirectory']).resolve()
    if not source.is_relative_to(run / 'outputs'):
        raise ValueError('Invalid reviewed source')
    view, _ = base.prior.apply(base.load(source / 'refined.json'), spec['edits'])
    direct = bound('retrieval_companion')
    if review.get('worldview_content_sha256') != base.canonical_hash(view):
        raise ValueError('Review binds different worldview')
    if review.get('direct_policy_sha256') != base.canonical_hash(direct):
        raise ValueError('Review binds different direct routes')
    if spec.get('keyword_acceptance_component') != VERSION or spec.get('keyword_acceptance_component_sha256') != base.runner.sha(__file__):
        raise ValueError('Frozen v2 review component required')
    archive = {x['source_id']: x for x in base.runner.eligible_archive_rows(run)}
    identity = base.load(run / 'protocol.json')['normalizer_id']
    candidate_ids = set(bound('actual_candidate_ids'))
    packet_ids = set(bound('actual_packet_ids'))
    checked = validate(view, direct, policy, review, archive, identity, candidate_ids, packet_ids)
    # Keep the original source/rule/hash review as an additional independent gate.
    old_review = bound('keyword_review_input_v1')
    old_policy = base.load(base.runner.resource(run, resolved, 'mx_keyword_guard_policy'))
    base.validate_review(view, direct, old_policy, old_review, archive, identity)
    result = base.prior.accept(run, spec_path, output)
    base.prior.save(run / 'outputs' / output / 'keyword_review_v2_acceptance.json', checked)
    return {**result, 'retrieval_review': checked}
