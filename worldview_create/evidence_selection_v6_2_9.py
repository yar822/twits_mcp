"""Prepare the mechanism-evidence prompt from a verified Background settings snapshot."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from llm_backend.execution import ExecutionConfig
from twits_mcp import workflow_settings

from . import evidence_selection
from .evidence_candidates_v3_4 import instant


VERSION = 'generic_asset_v6_2_9_draft'
MECHANISM_TOKEN = '{{established_mechanisms}}'


def prepare_from_snapshot(run, *, project=workflow_settings.PROJECT):
    run = Path(run).resolve()
    resolved = workflow_settings.verify_snapshot(run, project=project)
    if (resolved['workflow'], resolved['workflow_version']) != ('asset_background', VERSION):
        raise ValueError('Expected a v6.2.9 Background settings snapshot')

    def copied(name):
        entry = resolved['resources'][name]
        if entry['snapshot'] != 'copy':
            raise ValueError(f'Expected copied resource {name}')
        return workflow_settings.local_path(run, entry['run_path'])

    for resource, path in (
        ('background_selection_preparer', __file__),
        ('background_selection_harness', evidence_selection.__file__),
    ):
        if evidence_selection.sha(Path(path)) != evidence_selection.sha(copied(resource)):
            raise ValueError(f'Loaded {resource} differs from the settings snapshot')

    prepared = run / 'processing'
    candidate = evidence_selection.load(prepared / 'manifest.json')
    profile = copied(resolved['asset_settings']['candidate_profile_resource'])
    harness = copied('background_candidate_harness')
    scope = resolved['scope']
    if (candidate['asset_profile_sha256'] != evidence_selection.sha(profile)
            or candidate['implementation_sha256'] != evidence_selection.sha(harness)
            or instant(candidate['start_utc']) != instant(scope['start_utc'])
            or instant(candidate['end_exclusive_utc']) != instant(scope['end_exclusive_utc'])):
        raise ValueError('Candidate preparation does not match the settings snapshot')

    asset = evidence_selection.load(copied('background_mechanism_asset_settings'))
    mechanisms = asset.get('established_mechanisms')
    if (not isinstance(mechanisms, list) or not mechanisms
            or any(not isinstance(item, str) or not item.strip() for item in mechanisms)):
        raise ValueError('Configure at least one established price mechanism')
    template = copied('background_selection_prompt').read_text(encoding='utf-8')
    if template.count(MECHANISM_TOKEN) != 1:
        raise ValueError('Expected one established mechanisms placeholder')
    partial_prompt = template.replace(MECHANISM_TOKEN, '\n'.join(f'- {item}' for item in mechanisms))

    settings = resolved['effective_settings']
    if settings['output_layout'] != evidence_selection.REASON_LAYOUT:
        raise ValueError('Expected ID, reason and decision output')
    config = ExecutionConfig(
        backend=settings['backend'],
        model=settings['model'],
        reasoning_effort=settings['reasoning'],
        provider_slug=settings['provider_slug'],
        provider_response_name=settings['provider_response_name'],
        timeout_seconds=settings['timeout_seconds'],
        max_output_tokens=settings['max_output_tokens'],
    )
    with TemporaryDirectory() as folder:
        rendered_template = Path(folder) / 'selection_template.txt'
        rendered_template.write_text(partial_prompt, encoding='utf-8')
        return evidence_selection.prepare_selection(
            prepared, run / 'selection', config,
            batch_size=settings['batch_size'], concurrency=settings['concurrency'],
            prompt_template=rendered_template, asset_settings=asset,
            output_layout=settings['output_layout'],
            transport_recovery={
                **evidence_selection.TRANSPORT_RECOVERY,
                'max_connect_attempts': settings['max_connect_attempts'],
            },
        )


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--settings-run', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(prepare_from_snapshot(args.settings_run), indent=2))

