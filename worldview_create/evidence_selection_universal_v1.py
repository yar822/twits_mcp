"""Render an explicit asset profile into shared selection instructions offline."""
from pathlib import Path
from tempfile import TemporaryDirectory

from llm_backend.execution import ExecutionConfig
from twits_mcp import workflow_settings as settings
from . import evidence_selection as selection

VERSION = 'universal-background-selection-v1'


def render(template, asset, instrument):
    if asset['instrument'] != instrument or not asset.get('profile'):
        raise ValueError('Explicit matching asset profile required')
    if template.count('{{asset_profile}}') != 1:
        raise ValueError('Expected exactly one asset profile placeholder')
    return template.replace('{{asset_profile}}', '\n'.join('- ' + item for item in asset['profile']))


def prepare_from_snapshot(run, *, project=settings.PROJECT):
    run = Path(run).resolve(); resolved = settings.verify_snapshot(run, project=project)
    if (resolved['workflow'], resolved['workflow_version']) != ('asset_background', VERSION):
        raise ValueError('Universal Background snapshot required')
    def copied(name):
        entry = resolved['resources'][name]
        if entry['snapshot'] != 'copy': raise ValueError('Copied resource required')
        return settings.local_path(run, entry['run_path'])
    for name, file in [('background_selection_preparer', __file__), ('background_selection_harness', selection.__file__)]:
        if selection.sha(file) != selection.sha(copied(name)): raise ValueError('Loaded preparation differs from snapshot')
    prepared = run / 'processing'; manifest = settings.read(prepared / 'manifest.json')
    for name, value in manifest['files'].items():
        if selection.sha(prepared/name) != value: raise ValueError('Prepared input changed')
    if (manifest['asset_profile_sha256'] != selection.sha(copied(resolved['asset_settings']['candidate_profile_resource']))
            or manifest['implementation_sha256'] != selection.sha(copied('background_candidate_harness'))
            or manifest['start_utc'] != resolved['scope']['start_utc']
            or manifest['end_exclusive_utc'] != resolved['scope']['end_exclusive_utc']):
        raise ValueError('Prepared input/profile/scope mismatch')
    asset = settings.read(copied('background_mechanism_asset_settings'))
    template = copied('background_selection_prompt').read_text(encoding='utf8')
    rendered = render(template, asset, resolved['asset_settings']['instrument'])
    effective = resolved['effective_settings']
    if effective['output_layout'] != selection.REASON_LAYOUT: raise ValueError('Reason layout required')
    config = ExecutionConfig(backend=effective['backend'], model=effective['model'], reasoning_effort=effective['reasoning'],
        provider_slug=effective['provider_slug'], provider_response_name=effective['provider_response_name'],
        timeout_seconds=effective['timeout_seconds'], max_output_tokens=effective['max_output_tokens'])
    with TemporaryDirectory() as folder:
        path=Path(folder)/'template.txt'; path.write_text(rendered,encoding='utf8')
        return selection.prepare_selection(prepared, run/'selection', config,
            batch_size=effective['batch_size'], concurrency=effective['concurrency'], prompt_template=path,
            asset_settings=asset, output_layout=effective['output_layout'],
            transport_recovery={**selection.TRANSPORT_RECOVERY,'max_connect_attempts':effective['max_connect_attempts']})
