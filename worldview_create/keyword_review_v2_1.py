"""Bind review roles to model-chosen IDs without prescribing an economic split."""
import copy
import importlib.util
from pathlib import Path

_path = Path(__file__).with_name('keyword_review_v2.py')
_spec = importlib.util.spec_from_file_location('worldview_create._keyword_review_v2_parent', _path)
parent = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(parent)
base = parent.base
VERSION = 'worldview-keyword-review-v2.1-explicit-topic-bindings'


def bind_policy(policy, bindings, worldview):
    roles = {t for c in policy['cases'] for k in ('required_topics', 'forbidden_topics') for t in c.get(k, [])}
    actual = {t['id'] for t in worldview['topics']}
    if set(bindings) != roles or any(not isinstance(v, str) or v not in actual for v in bindings.values()):
        raise ValueError('Every control role needs an explicit existing model-topic binding')
    result = copy.deepcopy(policy)
    for case in result['cases']:
        for key in ('required_topics', 'forbidden_topics'):
            if key in case: case[key] = [bindings[t] for t in case[key]]
    return result


def accept(run, spec_path, output='reviewed_v1'):
    run = Path(run).resolve(); spec = base.load(spec_path); base.runner.verify(run)
    resolved = base.load(run / 'settings/resolved_settings.json')
    def bound(key):
        resource = spec[key]; path = Path(resource['path']).resolve()
        if base.runner.sha(path) != resource['sha256']: raise ValueError('Changed bound review input: ' + key)
        return base.load(path)
    review = bound('retrieval_review_v2')
    policy_path = base.runner.resource(run, resolved, 'mx_keyword_review_policy_v2')
    source = (run / 'outputs' / spec['refinement_subdirectory']).resolve()
    if not source.is_relative_to(run / 'outputs'): raise ValueError('Invalid reviewed source')
    view, _ = base.prior.apply(base.load(source / 'refined.json'), spec['edits'])
    policy = bind_policy(base.load(policy_path), review['topic_bindings'], view)
    direct = bound('retrieval_companion')
    if review.get('worldview_content_sha256') != base.canonical_hash(view): raise ValueError('Review binds different worldview')
    if review.get('direct_policy_sha256') != base.canonical_hash(direct): raise ValueError('Review binds different direct routes')
    if spec.get('keyword_acceptance_component') != VERSION or spec.get('keyword_acceptance_component_sha256') != base.runner.sha(__file__): raise ValueError('Bound v2.1 review component required')
    # Explicitly sealed supplement; processing snapshot and native results remain unchanged.
    for row in spec['review_runtime_files']:
        if base.runner.sha(row['path']) != row['sha256']: raise ValueError('Review runtime changed')
    archive = {x['source_id']: x for x in base.runner.eligible_archive_rows(run)}
    identity = base.load(run / 'protocol.json')['normalizer_id']
    checked = parent.validate(view, direct, policy, review, archive, identity, set(bound('actual_candidate_ids')), set(bound('actual_packet_ids')))
    old_policy = base.load(base.runner.resource(run, resolved, 'mx_keyword_guard_policy'))
    base.validate_review(view, direct, old_policy, bound('keyword_review_input_v1'), archive, identity)
    result = base.prior.accept(run, spec_path, output)
    base.prior.save(run / 'outputs' / output / 'keyword_review_v2_acceptance.json', {**checked, 'version': VERSION, 'topic_bindings': review['topic_bindings']})
    return {**result, 'retrieval_review': checked}
