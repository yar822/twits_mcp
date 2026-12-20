"""Bind the generic keyword design review to a frozen construction and its sources."""
from pathlib import Path
from .keyword_design_v1 import check_classes, compare, owners_for, digest


def validate(run, spec, *, base, dependencies, view, direct):
    from . import construction_v31 as runner
    run = Path(run).resolve()
    runner.verify(run)
    resolved = runner.load(run/'settings/resolved_settings.json')
    roles = resolved['asset_settings']['construction_bindings']
    bundle = runner.load(runner.resource(run, resolved, roles['bundle']))
    resource = bundle['keyword_design']['policy_resource']
    policy = runner.load(runner.resource(run, resolved, resource))
    binding = spec.get('keyword_design_review')
    if not isinstance(binding, dict) or set(binding) != {'path', 'sha256'}:
        raise ValueError('Exact keyword-design review is mandatory before acceptance')
    path = Path(binding['path']).resolve()
    if runner.sha(path) != binding['sha256']:
        raise ValueError('Keyword-design review hash mismatch')
    review = runner.load(path)
    # Review the actual projected/final rules, including local edits. Reviewing
    # only the unrendered base could leave new final branches unaudited.
    owners = owners_for(view, dependencies, direct)
    report = check_classes(owners, review, normalizer_id=resolved['asset_settings']['normalizer_id'],
                           languages=tuple(policy['languages']))
    original_direct = runner.load(runner.resource(run, resolved, resolved['asset_settings']['retrieval_companion_resource']))
    rows = runner.eligible_archive_rows(run)
    replay = compare(runner.load(run/'outputs/refined.json')['topics'], view['topics'],
        original_direct['direct_asset_retrieval']['keyword_rules'],
        direct['direct_asset_retrieval']['keyword_rules'], rows,
        normalizer_id=resolved['asset_settings']['normalizer_id'],
        decisions=review.get('original_route_reviews', {}))
    return {**report, 'replay': replay, 'protocol_sha256': runner.sha(run/'protocol.json'),
            'policy_sha256': digest(policy), 'review_file_sha256': binding['sha256'],
            'economic_admission_unchanged': True, 'new_model_calls': 0}
